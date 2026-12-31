from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path
import sqlite3
from typing import Iterator

from app.models import Priority, Status, TicketCategory


PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_DIR / "data" / "tickets.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_number TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL CHECK (length(title) BETWEEN 4 AND 120),
    description TEXT NOT NULL CHECK (length(description) BETWEEN 10 AND 2000),
    category TEXT NOT NULL CHECK (category IN (
        'Claims Inquiry', 'Data Discrepancy', 'Access Request', 'System Bug', 'Compliance Review'
    )),
    priority TEXT NOT NULL CHECK (priority IN ('Low', 'Medium', 'High', 'Critical')),
    status TEXT NOT NULL DEFAULT 'New'
        CHECK (status IN ('New', 'In Review', 'Escalated', 'Resolved', 'Closed')),
    requester_name TEXT NOT NULL,
    requester_email TEXT NOT NULL,
    assignee TEXT,
    due_date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    actor TEXT NOT NULL DEFAULT 'System',
    action TEXT NOT NULL CHECK (action IN (
        'Created', 'Status Changed', 'Assigned', 'Priority Changed', 'Updated'
    )),
    field_name TEXT,
    old_value TEXT,
    new_value TEXT,
    note TEXT,
    timestamp TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status);
CREATE INDEX IF NOT EXISTS idx_tickets_priority ON tickets(priority);
CREATE INDEX IF NOT EXISTS idx_tickets_due_date ON tickets(due_date);
CREATE INDEX IF NOT EXISTS idx_audit_log_ticket ON audit_log(ticket_id, id);
"""

SEED_TICKETS = [
    ("CLM", "Claim payment status inquiry", "Requester asks for an update on a submitted benefit claim.", TicketCategory.CLAIMS_INQUIRY, Priority.MEDIUM, Status.NEW, "Avery Morgan", "avery.morgan@example.org", "Jordan Lee", -1, 7),
    ("DAT", "Incorrect service date on record", "The service date in the case record does not match the source document.", TicketCategory.DATA_DISCREPANCY, Priority.HIGH, Status.IN_REVIEW, "Riley Chen", "riley.chen@example.org", "Sam Rivera", -4, -1),
    ("ACC", "New analyst system access", "A new analyst needs access to the claims review workspace.", TicketCategory.ACCESS_REQUEST, Priority.LOW, Status.NEW, "Morgan Diaz", "morgan.diaz@example.org", None, -2, 12),
    ("BUG", "Dashboard totals fail to refresh", "The operations dashboard continues to show yesterday's ticket totals.", TicketCategory.SYSTEM_BUG, Priority.CRITICAL, Status.ESCALATED, "Taylor Brooks", "taylor.brooks@example.org", "Casey Patel", -2, -1),
    ("CMP", "Quarterly eligibility review", "Review supporting documents and verify the eligibility decision.", TicketCategory.COMPLIANCE_REVIEW, Priority.HIGH, Status.IN_REVIEW, "Jamie Wilson", "jamie.wilson@example.org", "Jordan Lee", -5, 1),
    ("CLM", "Duplicate reimbursement question", "Requester believes two reimbursements may have been issued for one service.", TicketCategory.CLAIMS_INQUIRY, Priority.MEDIUM, Status.RESOLVED, "Parker James", "parker.james@example.org", "Sam Rivera", -10, -3),
    ("DAT", "Member identifier mismatch", "A member identifier differs between the intake form and source system.", TicketCategory.DATA_DISCREPANCY, Priority.CRITICAL, Status.ESCALATED, "Drew Kim", "drew.kim@example.org", "Casey Patel", -3, -2),
    ("ACC", "Role update for transferred staff", "Transferred staff member requires a revised least-privilege role.", TicketCategory.ACCESS_REQUEST, Priority.MEDIUM, Status.CLOSED, "Quinn Davis", "quinn.davis@example.org", "Jordan Lee", -12, -4),
    ("BUG", "Document upload timeout", "Uploading a large supporting document times out before completion.", TicketCategory.SYSTEM_BUG, Priority.HIGH, Status.IN_REVIEW, "Skyler Reed", "skyler.reed@example.org", "Sam Rivera", -6, -2),
    ("CMP", "Exception approval documentation", "Confirm that the required approval is attached to the case record.", TicketCategory.COMPLIANCE_REVIEW, Priority.LOW, Status.RESOLVED, "Rowan Price", "rowan.price@example.org", "Jordan Lee", -18, -4),
    ("CLM", "Claim record needs closure", "The requester confirms the issue is resolved and asks to close the record.", TicketCategory.CLAIMS_INQUIRY, Priority.LOW, Status.CLOSED, "Emery Scott", "emery.scott@example.org", "Sam Rivera", -21, 2),
    ("DAT", "Incorrect provider classification", "Provider classification appears inconsistent with the submitted evidence.", TicketCategory.DATA_DISCREPANCY, Priority.MEDIUM, Status.NEW, "Finley Adams", "finley.adams@example.org", None, 0, 5),
]


def database_path() -> Path:
    configured = os.environ.get("TICKETS_DB_PATH")
    return Path(configured) if configured else DEFAULT_DB_PATH


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database() -> None:
    with get_connection() as connection:
        connection.executescript(SCHEMA)
        if connection.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 0:
            seed_tickets(connection)


def seed_tickets(connection: sqlite3.Connection) -> None:
    today = datetime.now(timezone.utc).date()
    year = today.year
    now = datetime.now(timezone.utc)
    for index, seed in enumerate(SEED_TICKETS, start=1):
        prefix, title, description, category, priority, status, requester, email, assignee, created_offset, due_offset = seed
        created_at = (now - timedelta(days=abs(created_offset), hours=index)).isoformat()
        updated_at = created_at if status is Status.NEW else (now - timedelta(days=max(abs(due_offset), 0), minutes=index)).isoformat()
        cursor = connection.execute(
            """
            INSERT INTO tickets (
                ticket_number, title, description, category, priority, status,
                requester_name, requester_email, assignee, due_date, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"CLM-{year}-{index:04d}", title, description, category.value,
                priority.value, status.value, requester, email, assignee,
                (today + timedelta(days=due_offset)).isoformat(), created_at, updated_at,
            ),
        )
        ticket_id = cursor.lastrowid
        connection.execute(
            """
            INSERT INTO audit_log
                (ticket_id, actor, action, field_name, new_value, timestamp)
            VALUES (?, 'System', 'Created', NULL, ?, ?)
            """,
            (ticket_id, status.value if status is Status.NEW else "New", created_at),
        )
        if status is not Status.NEW:
            connection.execute(
                """
                INSERT INTO audit_log
                    (ticket_id, actor, action, field_name, old_value, new_value, note, timestamp)
                VALUES (?, 'System', 'Status Changed', 'status', 'New', ?, 'Sample ticket status', ?)
                """,
                (ticket_id, status.value, updated_at),
            )
