# QueryPilot

An embeddable, self-hosted AI search and reporting plugin. Next.js provides the admin dashboard and embeddable UI; FastAPI handles configuration, identity, connector execution, and Ollama-backed query planning. MySQL stores plugin configuration, policies, and audit metadata. The connected application's database/API remains external.

## Run with Docker

One image holds everything: the API, the dashboard and the widget, on one port. Install [Docker](https://docs.docker.com/get-docker/), then either:

- **With the AI model (recommended).** From a copy of this repository, run `docker compose up -d`. It builds the image, starts Ollama next to it and downloads the model (about 3 GB) on the first start.
- **Just QueryPilot.** Build the image with `docker build -t querypilot .`, then run `docker run -d --name querypilot -p 8000:8000 -v querypilot-data:/data querypilot`. Once [the image workflow](.github/workflows/docker-image.yml) has published it, `ghcr.io/sajidur/aiplugin:latest` works in place of `querypilot` with no copy of the code.

Then open `http://localhost:8000` and sign in with the admin key from `docker logs querypilot` (with compose: `docker compose logs querypilot`).

- **First start.** The container creates `JWT_SECRET`, `CREDENTIAL_ENCRYPTION_KEY` and `ADMIN_API_KEY` in its data volume and prints the admin key once. To show it again, run `docker exec querypilot python -m app.manage admin-key`. Any of the three passed with `-e` is used instead.
- **Keep the volume.** `/data` holds the database and the secrets that unlock saved source passwords, so back them up together. To upgrade, pull or build the new image and start a new container on the same volume.
- **Embed it.** The widget is at `http://localhost:8000/embed/v1.js` and finds the API on the same server. List the sites that embed it: `-e BACKEND_CORS_ORIGINS=https://erp.example.com` (compose: `QUERYPILOT_ALLOWED_ORIGINS`).
- **AI model.** With `docker run`, QueryPilot looks for Ollama on your computer at `http://host.docker.internal:11434`. On Linux, add `--add-host=host.docker.internal:host-gateway`. Without a model, learned reports and opening pages still work.
- **Settings.** The image runs with `APP_ENV=production` and stores data in SQLite. For many users, use MySQL: `docker compose -f docker-compose.yml -f docker-compose.mysql.yml up -d`, or set `DATABASE_URL`. Put HTTPS in front of it (a reverse proxy or load balancer) before people use it over a network. Every setting in `.env.example` can be passed with `-e`.

## Local development

1. Copy `.env.example` to `.env` and replace all secrets before exposing the service.
2. For a quick local run without Docker/MySQL, use the checked-in `.env` defaults (`SQLite` plugin storage), install backend packages (Python 3.12 to 3.14 on Windows, macOS or Linux; no C++ build tools needed) with `python -m pip install -r backend/requirements.txt`, then run `cd backend; python -m uvicorn app.main:app --reload --port 8002`.
3. In another terminal run `cd frontend; npm install; npm run dev:local` while editing, or run `npm run build; npm run start:local` for production mode. Do not run `next build` while the dev server is using the same `.next` folder; stop the dev server first.
4. Open `http://localhost:3000`. Backend docs: `http://localhost:8002/docs`. With Ollama running locally, pull a model using `ollama pull qwen2.5:3b`.
5. For containers, see [Run with Docker](#run-with-docker). `backend/Dockerfile` and `frontend/Dockerfile` remain for running the API and the dashboard as separate services.

In development with no `ADMIN_API_KEY`, the dashboard signs in by itself. Set `ADMIN_API_KEY` (or `APP_ENV=production`) to require the key. Production refuses to start with placeholder secrets: `cd backend; python -m app.manage check` lists what is missing. See [running in production](docs/host-integration.md#8-run-it-in-production).

The API creates plugin tables on startup. Do not use `create_all` as a production migration strategy; migrate to reviewed Alembic revisions before production. Connectors default to read-only behavior and validate configured hosts, selected tables, and generated SQL. Use a dedicated read-only account for each data source.

## Embed

The admin UI shows a sample embed. API sources can be discovered from OpenAPI/Swagger and endpoints must be reviewed and selected by an administrator. In production, the host app's backend gets a short-lived token for the signed-in user, with their user ID, roles, and optional attributes. It calls `POST /api/tokens` with a workspace server key from the dashboard's Security tab, or signs the token itself. Never put source credentials or signing keys in browser code. See [host integration](docs/host-integration.md).

## Current scope

Includes workspace/source configuration, OpenAPI endpoint discovery and admin selection, MySQL, Microsoft SQL Server, and Oracle query connectors, role and attribute policies (with report formats per role), JWT identity, Ollama planning, HTTP JSON API fetching, and audit events. Reports come as table, summary cards, grouped report with subtotals, pivot with multi-level headers, and six chart types, with CSV, Excel and print/PDF export. Admins can impose validation rules (condition completeness, row limits, query time limits, blocked words, hidden columns, required conditions, row access by user attribute, value checks) and teach business terms from uploaded glossaries; see [host integration](docs/host-integration.md#6-validation-rules-and-document-training). With `data-learn="true"` the widget learns the app's own report calls from real use (options with their labels and choices, where the rows are, and the page's column labels and header rows, never row values). Once an admin approves a learned report, questions like "sales summary for Dhaka last month" run the same call with the same options and show the app's own report layout; see [learning reports from real use](docs/host-integration.md#7-learn-reports-from-real-use). Learned reports ask for the options a report needs instead of guessing them. When two reports fit a question equally, they let the user pick one, and they learn from people's questions, picks and 👍/👎. The platform side adds admin sign-in, per-workspace server keys for token minting, guarded configuration routes, an audit log, rate and size limits, request ids with JSON access logs, `/health` and `/ready`, and a production start-up check (see [running in production](docs/host-integration.md#8-run-it-in-production)). Docker: `docker compose up -d` runs the all-in-one image with Ollama (see [Run with Docker](#run-with-docker)). Backend checks: `cd backend; .venv/Scripts/python.exe tests/test_rules_and_documents.py; .venv/Scripts/python.exe tests/test_actions.py; .venv/Scripts/python.exe tests/test_platform.py`. SQL Server uses SQLAlchemy's `mssql+pyodbc` dialect and requires the Microsoft ODBC driver on the host; Oracle uses `oracle+oracledb` in thin mode. Discovery inspects endpoint documentation; it does not automatically grant access to every user or endpoint. The admin must approve endpoint and role access, while the host app signs each user's identity. This is still a starter: protect admin routes, add migrations, enforce egress rules, and use a read-only database account before connecting sensitive data.
