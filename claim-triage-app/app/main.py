import csv
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from io import StringIO
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app import db
from app.models import (
    Priority,
    SortOrder,
    Status,
    TicketCategory,
    TicketCreate,
    TicketDetailResponse,
    TicketMetrics,
    TicketResponse,
    TicketUpdate,
)
from app.rules import calculate_due_date, is_overdue, validate_status_transition


STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
PRIORITY_ORDER = "CASE priority WHEN 'Critical' THEN 0 WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END"
SORT_CLAUSES = {
    SortOrder.NEWEST: "created_at DESC, id DESC",
    SortOrder.OLDEST: "created_at ASC, id ASC",
    SortOrder.DUE_SOON: "due_date ASC, id ASC",
    SortOrder.PRIORITY: f"{PRIORITY_ORDER}, created_at ASC",
}


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.initialize_database()
    yield


app = FastAPI(title="Claim & Ticket Triage Desk", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ticket_dict(row: sqlite3.Row | dict) -> dict:
    ticket = dict(row)
    ticket["is_overdue"] = is_overdue(ticket.get("due_date"), ticket["status"])
    return ticket


def filtered_tickets(
    status: Status | None,
    priority: Priority | None,
    category: TicketCategory | None,
    search: str | None,
    overdue_only: bool,
    sort: SortOrder,
) -> list[dict]:
    clauses: list[str] = []
    parameters: list[str] = []
    if status is not None:
        clauses.append("status = ?")
        parameters.append(status.value)
    if priority is not None:
        clauses.append("priority = ?")
        parameters.append(priority.value)
    if category is not None:
        clauses.append("category = ?")
        parameters.append(category.value)
    if search and search.strip():
        clauses.append(
            "(ticket_number LIKE ? OR title LIKE ? OR requester_name LIKE ? OR assignee LIKE ?)"
        )
        term = f"%{search.strip()}%"
        parameters.extend((term, term, term, term))
    if overdue_only:
        clauses.append("due_date < ? AND status NOT IN ('Resolved', 'Closed')")
        parameters.append(utc_now().date().isoformat())
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.get_connection() as connection:
        rows = connection.execute(
            f"SELECT * FROM tickets {where_sql} ORDER BY {SORT_CLAUSES[sort]}",
            parameters,
        ).fetchall()
    return [ticket_dict(row) for row in rows]


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/metrics", response_model=TicketMetrics)
def metrics() -> dict:
    with db.get_connection() as connection:
        rows = connection.execute(
            "SELECT status, priority, category, due_date FROM tickets"
        ).fetchall()
    by_status = {item.value: 0 for item in Status}
    by_priority = {item.value: 0 for item in Priority}
    by_category = {item.value: 0 for item in TicketCategory}
    today = utc_now().date()
    overdue = open_count = critical_open = 0
    for row in rows:
        status_value = row["status"]
        priority_value = row["priority"]
        by_status[status_value] += 1
        by_priority[priority_value] += 1
        by_category[row["category"]] += 1
        if status_value not in {Status.RESOLVED.value, Status.CLOSED.value}:
            open_count += 1
            if priority_value == Priority.CRITICAL.value:
                critical_open += 1
            if is_overdue(row["due_date"], status_value, today):
                overdue += 1
    return {
        "total": len(rows),
        "open": open_count,
        "overdue": overdue,
        "critical_open": critical_open,
        "by_status": by_status,
        "by_priority": by_priority,
        "by_category": by_category,
    }


@app.get("/api/tickets", response_model=list[TicketResponse])
def list_tickets(
    status: Status | None = None,
    priority: Priority | None = None,
    category: TicketCategory | None = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
    overdue_only: bool = False,
    sort: SortOrder = SortOrder.NEWEST,
) -> list[dict]:
    return filtered_tickets(status, priority, category, search, overdue_only, sort)


@app.get("/api/tickets/export/csv")
def export_tickets_csv(
    status: Status | None = None,
    priority: Priority | None = None,
    category: TicketCategory | None = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
    overdue_only: bool = False,
    sort: SortOrder = SortOrder.NEWEST,
) -> StreamingResponse:
    tickets = filtered_tickets(status, priority, category, search, overdue_only, sort)
    output = StringIO(newline="")
    columns = [
        "ticket_number", "title", "description", "category", "priority", "status",
        "requester_name", "requester_email", "assignee", "due_date", "is_overdue",
        "created_at", "updated_at",
    ]
    writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(tickets)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="tickets.csv"'},
    )


@app.post("/api/tickets", status_code=201, response_model=TicketResponse)
def create_ticket(ticket: TicketCreate) -> dict:
    now = utc_now()
    due_date = ticket.due_date or calculate_due_date(ticket.priority, now.date())
    with db.get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        year_prefix = f"CLM-{now.year}-"
        latest = connection.execute(
            "SELECT MAX(CAST(substr(ticket_number, 10) AS INTEGER)) "
            "FROM tickets WHERE ticket_number LIKE ?",
            (f"{year_prefix}%",),
        ).fetchone()[0]
        ticket_number = f"{year_prefix}{(latest or 0) + 1:04d}"
        cursor = connection.execute(
            """
            INSERT INTO tickets (
                ticket_number, title, description, category, priority, status,
                requester_name, requester_email, assignee, due_date, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'New', ?, ?, ?, ?, ?, ?)
            """,
            (
                ticket_number, ticket.title, ticket.description, ticket.category.value,
                ticket.priority.value, ticket.requester_name, str(ticket.requester_email),
                ticket.assignee, due_date.isoformat(), now.isoformat(), now.isoformat(),
            ),
        )
        ticket_id = cursor.lastrowid
        connection.execute(
            """
            INSERT INTO audit_log (ticket_id, actor, action, new_value, timestamp)
            VALUES (?, 'System', 'Created', 'New', ?)
            """,
            (ticket_id, now.isoformat()),
        )
        row = connection.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    return ticket_dict(row)


@app.get("/api/tickets/{ticket_id}", response_model=TicketDetailResponse)
def get_ticket(ticket_id: int) -> dict:
    with db.get_connection() as connection:
        row = connection.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Ticket not found")
        audit = connection.execute(
            "SELECT * FROM audit_log WHERE ticket_id = ? ORDER BY id ASC", (ticket_id,)
        ).fetchall()
    ticket = ticket_dict(row)
    ticket["audit_log"] = [dict(entry) for entry in audit]
    return ticket


@app.patch("/api/tickets/{ticket_id}", response_model=TicketResponse)
def update_ticket(ticket_id: int, update: TicketUpdate) -> dict:
    fields = update.model_dump(exclude_unset=True)
    requested_changes = {key: value for key, value in fields.items() if key not in {"actor", "note"}}
    has_target = any(
        fields.get(key) is not None for key in ("status", "priority", "category")
    ) or any(key in fields for key in ("assignee", "due_date"))
    if not has_target:
        raise HTTPException(status_code=422, detail="Provide at least one ticket field to update")

    actor = fields.get("actor", "Triage Analyst")
    note = fields.get("note")
    now = utc_now().isoformat()
    with db.get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        current = connection.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if current is None:
            raise HTTPException(status_code=404, detail="Ticket not found")

        updates: dict[str, str | None] = {}
        audit_rows: list[tuple[str, str, str | None, str | None]] = []
        if "status" in requested_changes and update.status is not None:
            old_status = Status(current["status"])
            new_status = update.status
            if old_status != new_status:
                try:
                    validate_status_transition(old_status, new_status, note)
                except ValueError as error:
                    raise HTTPException(status_code=409, detail=str(error)) from error
                updates["status"] = new_status.value
                audit_rows.append(("Status Changed", "status", old_status.value, new_status.value))
        if "priority" in requested_changes and update.priority is not None:
            old_priority = current["priority"]
            if old_priority != update.priority.value:
                updates["priority"] = update.priority.value
                audit_rows.append(("Priority Changed", "priority", old_priority, update.priority.value))
        if "category" in requested_changes and update.category is not None:
            old_category = current["category"]
            if old_category != update.category.value:
                updates["category"] = update.category.value
                audit_rows.append(("Updated", "category", old_category, update.category.value))
        if "assignee" in requested_changes:
            old_assignee = current["assignee"]
            if old_assignee != update.assignee:
                updates["assignee"] = update.assignee
                audit_rows.append(("Assigned", "assignee", old_assignee, update.assignee))
        if "due_date" in requested_changes:
            due_date = update.due_date or calculate_due_date(
                Priority(updates.get("priority", current["priority"])), utc_now().date()
            )
            value = due_date.isoformat()
            if current["due_date"] != value:
                updates["due_date"] = value
                audit_rows.append(("Updated", "due_date", current["due_date"], value))

        if updates:
            assignments = ", ".join(f"{field} = ?" for field in updates)
            connection.execute(
                f"UPDATE tickets SET {assignments}, updated_at = ? WHERE id = ?",
                (*updates.values(), now, ticket_id),
            )
            connection.executemany(
                """
                INSERT INTO audit_log
                    (ticket_id, actor, action, field_name, old_value, new_value, note, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (ticket_id, actor, action, field_name, old_value, new_value, note, now)
                    for action, field_name, old_value, new_value in audit_rows
                ],
            )
        row = connection.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    return ticket_dict(row)


@app.delete("/api/tickets/{ticket_id}", status_code=204)
def delete_ticket(ticket_id: int) -> Response:
    with db.get_connection() as connection:
        cursor = connection.execute("DELETE FROM tickets WHERE id = ?", (ticket_id,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Ticket not found")
    return Response(status_code=204)
