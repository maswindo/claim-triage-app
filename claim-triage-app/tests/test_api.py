import csv
from datetime import date, timedelta
from io import StringIO

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETS_DB_PATH", str(tmp_path / "tickets.db"))
    with TestClient(app) as test_client:
        with db.get_connection() as connection:
            connection.execute("DELETE FROM tickets")
        yield test_client


def create_ticket(client, **overrides):
    payload = {
        "title": "Review benefit claim",
        "description": "Please review the attached benefit claim details.",
        "category": "Claims Inquiry",
        "priority": "Medium",
        "requester_name": "Avery Morgan",
        "requester_email": "avery.morgan@example.org",
    }
    payload.update(overrides)
    return client.post("/api/tickets", json=payload)


def test_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(
    ("priority", "sla_days"),
    [("Critical", 1), ("High", 3), ("Medium", 7), ("Low", 14)],
)
def test_create_generates_ticket_number_due_date_and_created_audit(client, priority, sla_days):
    response = create_ticket(client, priority=priority)

    assert response.status_code == 201
    ticket = response.json()
    assert ticket["ticket_number"].startswith(f"CLM-{date.today().year}-")
    assert ticket["status"] == "New"
    assert ticket["due_date"] == (date.today() + timedelta(days=sla_days)).isoformat()
    detail = client.get(f"/api/tickets/{ticket['id']}").json()
    assert detail["audit_log"][0]["action"] == "Created"
    assert detail["audit_log"][0]["new_value"] == "New"


@pytest.mark.parametrize(
    "overrides",
    [
        {"title": "abc"},
        {"requester_email": "not-an-email"},
        {"category": "Unknown Category"},
    ],
)
def test_create_validation_returns_422(client, overrides):
    assert create_ticket(client, **overrides).status_code == 422


def test_valid_status_transition_is_audited(client):
    ticket = create_ticket(client).json()
    response = client.patch(
        f"/api/tickets/{ticket['id']}",
        json={"status": "In Review", "actor": "Jordan Lee", "note": "Initial review started"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "In Review"
    audit = client.get(f"/api/tickets/{ticket['id']}").json()["audit_log"]
    assert audit[-1]["action"] == "Status Changed"
    assert audit[-1]["old_value"] == "New"
    assert audit[-1]["new_value"] == "In Review"
    assert audit[-1]["actor"] == "Jordan Lee"
    assert audit[-1]["note"] == "Initial review started"


def test_each_changed_field_gets_its_own_audit_entry(client):
    ticket = create_ticket(client).json()
    due_date = (date.today() + timedelta(days=14)).isoformat()
    response = client.patch(
        f"/api/tickets/{ticket['id']}",
        json={
            "priority": "Low",
            "category": "Access Request",
            "assignee": "Sam Rivera",
            "due_date": due_date,
        },
    )

    assert response.status_code == 200
    with db.get_connection() as connection:
        rows = connection.execute(
            "SELECT action, field_name FROM audit_log WHERE ticket_id = ? ORDER BY id",
            (ticket["id"],),
        ).fetchall()
    assert [(row["action"], row["field_name"]) for row in rows] == [
        ("Created", None),
        ("Priority Changed", "priority"),
        ("Updated", "category"),
        ("Assigned", "assignee"),
        ("Updated", "due_date"),
    ]


def test_invalid_transition_returns_409(client):
    ticket = create_ticket(client).json()
    response = client.patch(f"/api/tickets/{ticket['id']}", json={"status": "Resolved"})
    assert response.status_code == 409
    assert "cannot change" in response.json()["detail"].lower()


def test_search_treats_sql_syntax_as_plain_text(client):
    create_ticket(client, title="Search-safe ticket")
    response = client.get("/api/tickets", params={"search": "' OR 1=1 --"})
    assert response.status_code == 200
    assert response.json() == []


def test_closed_ticket_requires_note_to_reopen(client):
    ticket = create_ticket(client).json()
    close_response = client.patch(f"/api/tickets/{ticket['id']}", json={"status": "Closed"})
    assert close_response.status_code == 200

    rejected = client.patch(
        f"/api/tickets/{ticket['id']}", json={"status": "In Review", "note": "  "}
    )
    assert rejected.status_code == 409
    reopened = client.patch(
        f"/api/tickets/{ticket['id']}",
        json={"status": "In Review", "note": "Requester provided additional documentation"},
    )
    assert reopened.status_code == 200
    assert reopened.json()["status"] == "In Review"


def test_filters_support_status_priority_search_and_overdue(client):
    overdue = create_ticket(
        client,
        title="Overdue claim response",
        priority="Critical",
        due_date=(date.today() - timedelta(days=1)).isoformat(),
    ).json()
    create_ticket(client, title="Standard access review", category="Access Request", priority="Low")
    resolved = create_ticket(client, title="Resolved data question").json()
    client.patch(f"/api/tickets/{resolved['id']}", json={"status": "In Review"})
    client.patch(f"/api/tickets/{resolved['id']}", json={"status": "Resolved"})

    assert [row["id"] for row in client.get("/api/tickets", params={"status": "New"}).json()] == [
        overdue["id"] + 1, overdue["id"]
    ]
    assert [row["id"] for row in client.get("/api/tickets", params={"priority": "Low"}).json()] == [
        overdue["id"] + 1
    ]
    assert client.get("/api/tickets", params={"search": "access"}).json()[0]["category"] == "Access Request"
    overdue_results = client.get("/api/tickets", params={"overdue_only": "true"}).json()
    assert [row["id"] for row in overdue_results] == [overdue["id"]]
    assert overdue_results[0]["is_overdue"] is True
    assert client.get("/api/tickets", params={"sort": "due_soon"}).status_code == 200


def test_metrics_counts_match_database(client):
    first = create_ticket(client, priority="Critical").json()
    create_ticket(client, priority="High", due_date=(date.today() - timedelta(days=2)).isoformat())
    closed = create_ticket(client, priority="Critical").json()
    client.patch(f"/api/tickets/{closed['id']}", json={"status": "Closed"})

    metrics = client.get("/api/metrics").json()
    assert metrics["total"] == 3
    assert metrics["open"] == 2
    assert metrics["overdue"] == 1
    assert metrics["critical_open"] == 1
    assert metrics["by_status"]["New"] == 2
    assert metrics["by_status"]["Closed"] == 1
    assert metrics["by_priority"]["Critical"] == 2
    assert sum(metrics["by_category"].values()) == 3
    assert client.get(f"/api/tickets/{first['id']}").json()["is_overdue"] is False


def test_csv_export_uses_filters_and_includes_header(client):
    create_ticket(client, title="Export matching ticket", priority="High")
    create_ticket(client, title="Do not export this", priority="Low")

    response = client.get("/api/tickets/export/csv", params={"priority": "High"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(StringIO(response.text)))
    assert [row["title"] for row in rows] == ["Export matching ticket"]
    assert rows[0]["ticket_number"].startswith("CLM-")


def test_delete_removes_ticket_and_cascades_audit(client):
    ticket = create_ticket(client).json()
    ticket_id = ticket["id"]

    response = client.delete(f"/api/tickets/{ticket_id}")
    assert response.status_code == 204
    assert client.get(f"/api/tickets/{ticket_id}").status_code == 404
    with db.get_connection() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM audit_log WHERE ticket_id = ?", (ticket_id,)
        ).fetchone()[0] == 0


def test_database_seeds_twelve_tickets_only_when_empty(client):
    db.initialize_database()
    with db.get_connection() as connection:
        count = connection.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        statuses = {
            row[0] for row in connection.execute("SELECT DISTINCT status FROM tickets")
        }
        categories = {
            row[0] for row in connection.execute("SELECT DISTINCT category FROM tickets")
        }
        audit_count = connection.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    assert count == 12
    assert statuses == {"New", "In Review", "Escalated", "Resolved", "Closed"}
    assert len(categories) == 5
    assert audit_count > count

    db.initialize_database()
    with db.get_connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 12
