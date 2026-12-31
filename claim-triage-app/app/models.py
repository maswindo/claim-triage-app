from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, EmailStr, Field, field_validator


class AuditAction(str, Enum):
    CREATED = "Created"
    STATUS_CHANGED = "Status Changed"
    ASSIGNED = "Assigned"
    PRIORITY_CHANGED = "Priority Changed"
    UPDATED = "Updated"


class TicketCategory(str, Enum):
    CLAIMS_INQUIRY = "Claims Inquiry"
    DATA_DISCREPANCY = "Data Discrepancy"
    ACCESS_REQUEST = "Access Request"
    SYSTEM_BUG = "System Bug"
    COMPLIANCE_REVIEW = "Compliance Review"


class Priority(str, Enum):
    LOW = "Low"
    MEDIUM = "Medium"
    HIGH = "High"
    CRITICAL = "Critical"


class Status(str, Enum):
    NEW = "New"
    IN_REVIEW = "In Review"
    ESCALATED = "Escalated"
    RESOLVED = "Resolved"
    CLOSED = "Closed"


class SortOrder(str, Enum):
    NEWEST = "newest"
    OLDEST = "oldest"
    DUE_SOON = "due_soon"
    PRIORITY = "priority"


class TicketCreate(BaseModel):
    title: str = Field(min_length=4, max_length=120)
    description: str = Field(min_length=10, max_length=2000)
    category: TicketCategory
    priority: Priority
    requester_name: str = Field(min_length=1, max_length=100)
    requester_email: EmailStr
    assignee: str | None = Field(default=None, max_length=100)
    due_date: date | None = None

    @field_validator("title", "description", "requester_name", mode="before")
    @classmethod
    def trim_required_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("assignee", mode="before")
    @classmethod
    def trim_assignee(cls, value: object) -> object:
        return value.strip() or None if isinstance(value, str) else value


class TicketUpdate(BaseModel):
    status: Status | None = None
    priority: Priority | None = None
    assignee: str | None = Field(default=None, max_length=100)
    category: TicketCategory | None = None
    due_date: date | None = None
    actor: str = Field(default="Triage Analyst", min_length=1, max_length=100)
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("assignee", "note", mode="before")
    @classmethod
    def trim_optional_text(cls, value: object) -> object:
        return value.strip() or None if isinstance(value, str) else value

    @field_validator("actor", mode="before")
    @classmethod
    def trim_actor(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class AuditEntryResponse(BaseModel):
    id: int
    ticket_id: int
    actor: str
    action: AuditAction
    field_name: str | None
    old_value: str | None
    new_value: str | None
    note: str | None
    timestamp: datetime


class TicketResponse(BaseModel):
    id: int
    ticket_number: str
    title: str
    description: str
    category: TicketCategory
    priority: Priority
    status: Status
    requester_name: str
    requester_email: EmailStr
    assignee: str | None
    due_date: date
    created_at: datetime
    updated_at: datetime
    is_overdue: bool


class TicketDetailResponse(TicketResponse):
    audit_log: list[AuditEntryResponse]


class TicketMetrics(BaseModel):
    total: int
    open: int
    overdue: int
    critical_open: int
    by_status: dict[str, int]
    by_priority: dict[str, int]
    by_category: dict[str, int]
