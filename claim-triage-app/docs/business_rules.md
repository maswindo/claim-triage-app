# Business rules

## Status workflow

Status changes are validated on every ticket update. Unsupported transitions return `409 Conflict`. Reopening a closed ticket requires a non-empty audit note.

| Current status | Allowed next status |
| --- | --- |
| New | In Review, Escalated, Closed |
| In Review | Escalated, Resolved, Closed |
| Escalated | In Review, Resolved, Closed |
| Resolved | Closed, In Review (reopen) |
| Closed | In Review (reopen with a note) |

Resolved and Closed tickets are not counted as open and cannot be overdue.

## Response targets

When a ticket is created without a due date, the due date is calculated from the current UTC date:

| Priority | Target |
| --- | --- |
| Critical | 1 day |
| High | 3 days |
| Medium | 7 days |
| Low | 14 days |

A ticket is overdue when its ISO due date is earlier than the current UTC date and its status is neither Resolved nor Closed. An explicitly supplied due date is retained.

## Audit trail

Ticket creation writes a `Created` event. Every changed field in a PATCH writes an audit row with its actor, action, field, previous and new values, optional note, and UTC timestamp. No-op updates do not add audit events. Deleting a ticket cascades to its audit history.

## REST API

Interactive OpenAPI documentation is available at `/docs`.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Check application health |
| `GET` | `/api/metrics` | Retrieve total, open, overdue, critical-open, and grouped counts |
| `GET` | `/api/tickets` | List tickets; accepts `status`, `priority`, `category`, `search`, `overdue_only`, and `sort` filters |
| `POST` | `/api/tickets` | Validate and create a ticket with an initial audit event |
| `GET` | `/api/tickets/{id}` | Retrieve a ticket and its chronological audit history |
| `PATCH` | `/api/tickets/{id}` | Update status, priority, assignee, category, or due date |
| `DELETE` | `/api/tickets/{id}` | Delete a ticket and its audit entries |
| `GET` | `/api/tickets/export/csv` | Download tickets using the list filters |

Status, priority, and category use the enumerated values shown in the dashboard. Invalid payloads return `422`, missing ticket IDs return `404`, and invalid workflow transitions return `409`. Search covers ticket number, title, requester name, and assignee. Sort options are `newest`, `oldest`, `due_soon`, and `priority`.
