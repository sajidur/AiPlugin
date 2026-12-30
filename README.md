# QueryPilot

An embeddable, self-hosted AI search and reporting plugin. Next.js provides the admin dashboard and embeddable UI; FastAPI handles configuration, identity, connector execution, and Ollama-backed query planning. MySQL stores plugin configuration, policies, and audit metadata. The connected application's database/API remains external.

## Local development

1. Copy `.env.example` to `.env` and replace all secrets before exposing the service.
2. For a quick local run without Docker/MySQL, use the checked-in `.env` defaults (`SQLite` plugin storage), install backend packages (Python 3.12 to 3.14 on Windows, macOS or Linux; no C++ build tools needed) with `python -m pip install -r backend/requirements.txt`, then run `cd backend; python -m uvicorn app.main:app --reload --port 8002`.
3. In another terminal run `cd frontend; npm install; npm run dev:local` while editing, or run `npm run build; npm run start:local` for production mode. Do not run `next build` while the dev server is using the same `.next` folder; stop the dev server first.
4. Open `http://localhost:3000`. Backend docs: `http://localhost:8002/docs`. With Ollama running locally, pull a model using `ollama pull qwen2.5:3b`.
5. For the container setup, set `DATABASE_URL=mysql+pymysql://querypilot:<password>@mysql:3306/querypilot` and `OLLAMA_BASE_URL=http://ollama:11434`, then run `docker compose up --build` and `docker compose exec ollama ollama pull qwen2.5:3b`.

The API creates plugin tables on startup. Do not use `create_all` as a production migration strategy; migrate to reviewed Alembic revisions before production. Connectors default to read-only behavior and validate configured hosts, selected tables, and generated SQL. Use a dedicated read-only account for each data source.

## Embed

The admin UI shows a sample embed. API sources can be discovered from OpenAPI/Swagger and endpoints must be reviewed and selected by an administrator. In production, the host app's backend signs a short-lived token carrying the verified user ID, roles, and optional attributes. Never put source credentials or signing keys in browser code. See [host integration](docs/host-integration.md).

## Current scope

Includes workspace/source configuration, OpenAPI endpoint discovery and admin selection, MySQL, Microsoft SQL Server, and Oracle query connectors, role and attribute policies (with report formats per role), JWT identity, Ollama planning, HTTP JSON API fetching, and audit events. Reports come as table, summary cards, grouped report with subtotals, pivot with multi-level headers, and six chart types, with CSV, Excel and print/PDF export. Admins can impose validation rules (condition completeness, row limits, query time limits, blocked words, hidden columns, required conditions, row access by user attribute, value checks) and teach business terms from uploaded glossaries; see [host integration](docs/host-integration.md#6-validation-rules-and-document-training). With `data-learn="true"` the widget learns the app's own report calls from real use (options with their labels and choices, where the rows are, and the page's column labels and header rows, never row values). Once an admin approves a learned report, questions like "sales summary for Dhaka last month" run the same call with the same options and show the app's own report layout; see [learning reports from real use](docs/host-integration.md#7-learn-reports-from-real-use). Backend checks: `cd backend; .venv/Scripts/python.exe tests/test_rules_and_documents.py; .venv/Scripts/python.exe tests/test_actions.py`. SQL Server uses SQLAlchemy's `mssql+pyodbc` dialect and requires the Microsoft ODBC driver on the host; Oracle uses `oracle+oracledb` in thin mode. Discovery inspects endpoint documentation; it does not automatically grant access to every user or endpoint. The admin must approve endpoint and role access, while the host app signs each user's identity. This is still a starter: protect admin routes, add migrations, enforce egress rules, and use a read-only database account before connecting sensitive data.
