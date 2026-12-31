# Claim & Ticket Triage Desk

A self-contained intake, triage, and audit-tracking app for public-sector claims and IT tickets. FastAPI serves the REST API and dashboard; SQLite stores tickets and their chronological change history. The frontend is plain HTML, CSS, and JavaScript with no build step or external service dependencies.

## Features

- Validated ticket intake with generated ticket numbers and priority-based due dates.
- Workflow-aware updates, including controlled reopening of resolved and closed tickets.
- Append-only audit events for creation and changed fields.
- Search, status/priority/category filters, overdue view, and queue sorting.
- Live overdue metrics and matching CSV export.
- Data-safe parameterized SQLite queries and temporary-file-backed automated API tests.

## Requirements

- Python 3.11 or later
- No Node.js installation required

## Run locally

### Windows PowerShell

```powershell
cd claim-triage-app
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

### macOS / Linux

```bash
cd claim-triage-app
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) for the dashboard and [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) for Swagger UI. On startup, the app creates `data/tickets.db` and seeds 12 sample tickets only when the ticket table is empty.

For an alternate database location, set `TICKETS_DB_PATH` before starting the server. The configured database directory is created automatically.

## Tests

```powershell
python -m pytest -v
```

Tests set `TICKETS_DB_PATH` to an isolated temporary database and never touch the local application database.

## API and workflow

See [Business rules](docs/business_rules.md) for the status transitions, SLA targets, audit behavior, and endpoint summary.

## Screenshots

_Screenshot placeholder: add dashboard and ticket-detail screenshots here._
