from datetime import date, datetime, timedelta, timezone

from app.models import Priority, Status


SLA_DAYS = {
    Priority.CRITICAL: 1,
    Priority.HIGH: 3,
    Priority.MEDIUM: 7,
    Priority.LOW: 14,
}

ALLOWED_STATUS_TRANSITIONS = {
    Status.NEW: {Status.IN_REVIEW, Status.ESCALATED, Status.CLOSED},
    Status.IN_REVIEW: {Status.ESCALATED, Status.RESOLVED, Status.CLOSED},
    Status.ESCALATED: {Status.IN_REVIEW, Status.RESOLVED, Status.CLOSED},
    Status.RESOLVED: {Status.CLOSED, Status.IN_REVIEW},
    Status.CLOSED: {Status.IN_REVIEW},
}


def calculate_due_date(priority: Priority, start_date: date | None = None) -> date:
    start = start_date or datetime.now(timezone.utc).date()
    return start + timedelta(days=SLA_DAYS[priority])


def is_overdue(due_date: str | date | None, status: str, today: date | None = None) -> bool:
    if not due_date or status in {Status.RESOLVED.value, Status.CLOSED.value}:
        return False
    due = date.fromisoformat(due_date) if isinstance(due_date, str) else due_date
    return due < (today or datetime.now(timezone.utc).date())


def validate_status_transition(current: Status, target: Status, note: str | None) -> None:
    if target not in ALLOWED_STATUS_TRANSITIONS[current]:
        raise ValueError(f"Status cannot change from '{current.value}' to '{target.value}'.")
    if current is Status.CLOSED and target is Status.IN_REVIEW and not (note and note.strip()):
        raise ValueError("A non-empty note is required to reopen a closed ticket.")
