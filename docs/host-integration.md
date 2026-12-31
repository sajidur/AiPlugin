# Host application setup

QueryPilot is separate from the connected application. Your server keeps the user's real session and provides a short-lived signed identity token to the widget.

## 1. Discover and approve API endpoints

In the admin dashboard choose **Data sources → API discovery**, enter the API origin, and optionally supply a read-only bearer credential. Localhost HTTP is supported for testing only; use HTTPS for remote APIs. QueryPilot checks common OpenAPI/Swagger locations (`/openapi.json`, `/swagger.json`, `/api-docs`) and lists supported `GET` and `POST` operations. Review the descriptions and select only endpoints intended for reporting. Unsupported endpoints, including mutating `PUT`, `PATCH`, and `DELETE`, are excluded. Discovery reads documentation metadata; it does not copy application records into QueryPilot.

If the API has no OpenAPI document, add endpoints manually through the connector API and describe their purpose, parameters, and response shape. Endpoint descriptions and sample questions are configuration metadata (“training”), not model fine-tuning.

## 2. Connect user identity

After the host app signs a user in, its backend gets a 10-minute QueryPilot token for that user. The widget fetches it from your app through `data-token-url`. There are two ways to make the token.

**Recommended: ask QueryPilot with a server key.** Create a server key on the dashboard's **Security** tab. A key is shown once and only its hash is stored. Your token route then makes one HTTPS call, and needs no JWT library and no shared secret:

```http
POST https://YOUR_AIPLUGIN_HOST/api/tokens
X-Api-Key: qpk_...            (from your secret store, never sent to the browser)
Content-Type: application/json

{"workspace_id": "WORKSPACE_PUBLIC_ID", "user_id": "host-user-482",
 "roles": ["sales-analyst"], "attributes": {"department": "sales", "region": "west"}}
```

It returns `{"access_token": "...", "expires_in": 600}`. Your route passes that back to the widget unchanged. The Security tab has copy-ready versions of this route for Node.js, ASP.NET Core, Java (Spring), PHP and Python. A key works only for its own workspace and can be revoked at any time. To rotate a key, create a new one, deploy it, then revoke the old one. In development with no `ADMIN_API_KEY` set, `/api/tokens` also works without a key, for local tests (`data-demo="true"`). Production always requires the key.

**Or sign the token yourself** with the deployment's `JWT_SECRET` (HS256). Include a stable user ID, roles, and only the claims needed by access rules:

```json
{
  "iss": "querypilot",
  "aud": "querypilot-embed",
  "sub": "host-user-482",
  "workspace": "WORKSPACE_PUBLIC_ID",
  "roles": ["sales-analyst"],
  "attributes": {"department": "sales", "region": "west"},
  "iat": 1795500000,
  "exp": 1795500600
}
```

The token endpoint must check the host application's session server-side. Do not accept user ID, roles, or attributes from untrusted browser form fields. In the admin, map roles to approved sources and report types. Attribute rules can restrict a role to a department or region. For strict row isolation, enforce filtering in the connected API or database view as well; do not rely on prompt instructions to apply a row filter.

### Authenticated API sources

When an approved API requires a different access token for each user, configure that source to use **User token from signed host token**. The host backend must obtain the upstream API token after checking the user's session, then include it in the signed AiPlugin token under `api_tokens`, keyed by that AiPlugin source's numeric ID:

```json
{
  "sub": "host-user-482",
  "workspace": "WORKSPACE_PUBLIC_ID",
  "roles": ["sales-analyst"],
  "attributes": {"department": "sales"},
  "api_tokens": {"17": "short-lived-upstream-api-token"}
}
```

AiPlugin forwards that token as the upstream API's `Authorization: Bearer` header only for the selected source. Alternatively, choose **Shared service token** and store a read-only API credential in the admin connector. Optional user ID/role headers use verified claims from the signed token. Never capture a bearer token from browser network requests or place it in the embed script.

## 3. Add the one-script integration

```html
<div id="aiplugin-search"></div>
<script src="https://YOUR_AIPLUGIN_HOST/embed/v1.js"
  data-api="https://YOUR_AIPLUGIN_HOST"
  data-workspace="WORKSPACE_PUBLIC_ID"
  data-token-url="/api/aiplugin/token"
  data-target="#aiplugin-search"
  data-monitor="true"
  data-sample-rate="1"></script>
```

The same script adds the search box and optionally monitors `fetch()` route, status, method, duration, and page metadata. It never reads Authorization headers or request bodies. The host token route should return `{ "access_token": "..." }`. Keep signing keys and API/database credentials server-side. Configure allowed origins and network egress rules for the deployed service.

## 4. Show results inside your application

By default the widget shows results in its floating panel as a formatted table: column labels, numbers with thousands separators, localized dates, and a simple bar chart for grouped totals. To show results in your own page instead, point the script at an element:

```html
<div id="report-results"></div>
<script src="https://YOUR_AIPLUGIN_HOST/embed/v1.js"
  data-api="https://YOUR_AIPLUGIN_HOST"
  data-workspace="WORKSPACE_PUBLIC_ID"
  data-token-url="/api/aiplugin/token"
  data-results-target="#report-results"></script>
```

The table is drawn with `.aiplugin-*` CSS classes, so your stylesheet can restyle it. Values are written as text, never as HTML.

### Reports: table, summary, grouped, pivot, chart

Every result comes with a toolbar. A search box above every view filters the rows, across all columns or within one.

- **Table**: click a column header to sort (ascending, then descending, then off; empty values stay last). A totals row shows **Sum**, **Average**, **Min**, **Max** or **Count**. Columns whose labels share a first word ("Total amount", "Total tax") get a two-level header.
- **Summary**: cards with the row count, a total per number column (with average, min and max), and the most common values of the first text columns.
- **Grouped**: rows grouped by a column you choose, with a subtotal under each group and a grand total. Click a group to fold it.
- **Pivot**: rows × **Columns** × an optional second level (**then by**), for one value or **All values**. The headers merge into up to three levels, with row, column and grand totals.
- **Chart**: **Bar**, **Stacked bar**, **Horizontal bar** (ranked, for long names), **Line**, **Area** or **Donut**. Pick the X axis and value; **Compare by** draws one series per value of a second column. Hover a bar, slice or point to see its values.
- **Export** (the view you are looking at): **CSV**, **Excel** (a real `.xlsx` file, so numbers stay numbers and pivot headers stay merged) and **Print / PDF** (a clean printable page; choose "Save as PDF" in the print dialog).

Validation results appear above the report: a yellow notice when the answer may not match the question (for example a condition that could not be applied, or rows cut by the row limit), a blue note for business terms learned from your documents, and status icons on values that fail an admin value check (▲ critical, ! warning, ✓ good).

The floating panel shows example questions (set your own with `data-examples="Sales by month|Top 10 customers|Open orders page"`) and the questions asked during this visit, which are never stored. While a question runs, **Ask** becomes **Cancel**. **Esc** closes the panel and returns focus to where the user was, ⤢ widens it for large reports, and a failed request offers **Try again**.

The question decides the starting view:

| Question | Report |
|---|---|
| "monthly qty by status" | month × status (line chart and pivot) |
| "compare purchase amount by supplier" | grouped totals (bar chart) |
| "total amount by supplier and business unit" | two grouping columns |
| "compare 2023 vs 2024 payments" | one total per year |

Time words (monthly, yearly, daily, trend, by month) group a date column by period.

To use only the report viewer, for example in an admin page, load the script with `data-mode="renderer"`. It then adds no assistant panel and just exposes `AiPlugin.render(result, element, { view: "table" | "summary" | "grouped" | "pivot" | "chart" })`.

### Use your own search box or rendering

The script exposes `window.AiPlugin` and fires DOM events on `document`:

```js
// Run a search from your own UI. It renders into data-results-target (or the panel) unless render is false.
const result = await AiPlugin.search("total purchase order amount by supplier", { render: false });

// Draw any result into any element with the built-in table, or build your own from result.fields.
AiPlugin.render(result, document.querySelector("#my-report"));

document.addEventListener("aiplugin:loading", e => showSpinner(e.detail.question));
document.addEventListener("aiplugin:result", e => myGrid.load(e.detail.result.fields, e.detail.result.rows));
document.addEventListener("aiplugin:error", e => showError(e.detail.message));

AiPlugin.open();  // open the floating panel; AiPlugin.close() hides it
```

### Search response

`POST /api/search` returns everything needed to map the result into a grid or chart:

```json
{
  "answer": "Total amount per supplier id in purchase orders.",
  "fields": [
    {"key": "supplier_id", "label": "Supplier id", "type": "number"},
    {"key": "sum_total_amount", "label": "Total amount", "type": "number"}
  ],
  "columns": ["supplier_id", "sum_total_amount"],
  "rows": [{"supplier_id": 17, "sum_total_amount": 125000.5}],
  "row_count": 1,
  "chart": {"type": "bar", "x": "supplier_id", "y": "sum_total_amount"},
  "sources": ["Transaction DB"],
  "search_id": 42,
  "planner": "model",
  "duration_ms": 19100
}
```

- `fields` lists the columns in display order. `type` is `number`, `date` or `text`. Each `key` matches a key in `rows`.
- `chart` appears only when a bar chart makes sense (a total per group).
- `planner` is `reused` when an earlier answer to the same question was reused. That takes about 1 s instead of a model call. It is `validation` when an admin rule answered instead, with `action: "message"` (for example a blocked word or a missing required condition).
- `warnings` lists what the user should know about the answer, such as `Not applied: “unpaid”.` or a row limit.
- `views` lists the report formats the user's role allows; `export` is `false` when an admin turned exports off.
- `checks` lists admin value checks, each tied to a result column `key`: `{"key": "qty", "op": "<", "value": "10", "level": "critical", "label": "Low stock"}`.
- `terms` lists the business terms from uploaded documents that were used to read the question.

### Feedback and learning

Every search is saved with its question, the plan that answered it and the outcome. Result rows are never stored. An identical question that worked before is answered again from that plan. Similar past successes are shown to the model as examples.

Users rate answers with the widget's 👍/👎 buttons, or from your own UI with `AiPlugin.feedback(result.search_id, true)`. The underlying call is `POST /api/search/{search_id}/feedback` with `{"workspace_id": "...", "helpful": true}`. A 👎 stops that answer being reused for that question.

Admins see the history on the dashboard's **Learning** tab. It is also available from `GET /api/workspaces/{id}/search-history`, which needs a token with the `admin` role. `GET /api/workspaces/{id}/training-data.jsonl` exports the question → plan → SQL pairs that worked, for fine-tuning on a GPU machine.

The backend `.env` controls learning:

- `SEARCH_LOG_RETENTION_DAYS` (default `90`) sets how long searches are kept.
- `SEARCH_LEARNING_ENABLED=false` turns learning off entirely.

## 5. Open pages by asking

Users can type **"open loan request page"**, **"go to purchase orders"** or **"loan approval screen"**. The widget opens the matching page of your app instantly, without a model call. If the request is ambiguous ("go to loan"), it shows the closest pages as buttons instead.

**How pages are learned.** With every question, the widget sends the links in the current page's menus: `nav`, `aside`, `header`, and anything with a menu, sidebar or nav class or role. It also sends the current path and title.

- Only same-site links are kept.
- Logout and delete links are never stored.
- Query strings are dropped from the current page's path.

Each page is stored with the roles of the users who saw it. A user is only offered pages that someone with one of their roles has in their menu. Opening a page grants nothing; your app still checks access as usual. Admins can review, hide or add pages on the dashboard's **Pages** tab, or with `POST /api/workspaces/{id}/pages` (admin token).

**Menus built from buttons instead of `<a href>` links.** Register the pages yourself:

```js
AiPlugin.registerPages([
  { label: "Loan Request", url: "/hr/loan-requests" },
  { label: "Loan Approval", url: "/hr/loan-requests/approval" }
]);
```

**No full reload.** A page opens the way a menu click does. The widget tries these in order:

1. **Click your app's own link to that page**, if one is in the DOM (even inside a collapsed menu). React Router, Vue Router, Angular `routerLink` and Next.js `<Link>` all handle that click, so the window does not reload.
2. **Change the route in place** if there is no link. This uses `history.pushState` plus a `popstate` event, which React Router, Vue Router and Angular all re-render on; `#/…` hash routes are set directly. The widget then checks that your page actually changed.
3. **Load the page normally** if nothing reacted within 0.6 s. That only happens in a multi-page app, where a load is needed anyway.

To route it yourself instead, cancel the event:

```js
document.addEventListener("aiplugin:navigate", e => {
  e.preventDefault();
  router.push(e.detail.url);  // e.detail = { url, label }
});
```

Setting `window.AiPluginConfig = { navigate: url => router.push(url) }` before the script loads also works. Add `data-navigation="reload"` to the script tag to always do a normal page load.

**Questions use the page they're asked on.** The current page's title and path steer which tables a data question searches. On the Supplier Payments page, "show the latest ones" searches supplier payments. Remembered answers to questions like "show these" or "pending ones here" are kept separately for each page.

The search response for page requests uses these fields:

- `action: "navigate"` with `navigation: {"label", "url"}`, plus other close matches in `suggestions`;
- `action: "message"` when no single page matched. `suggestions` then lists the closest pages.

## 6. Validation rules and document training

Both are set in the dashboard (the **Rules** and **Documents** tabs) and enforced by the API on every search, including searches from host apps that call it directly. Their API routes need an admin token for the workspace.

**Validation rules** (`GET`/`PUT /api/workspaces/{id}/rules`):

| Rule | What it does |
|---|---|
| Conditions in the question | `off`, `warn` (default: tell the user which values were not applied), `strict` (the planner must place every value written in the question in a filter, with the operator its neighbouring words imply: "above 500" is `> 500`, "in 2025" is the year 2025) or `block` (strict, and refuse when a value still cannot be applied) |
| Maximum rows, query time limit | Rows per answer (1 to 200). The time limit (1 to 60 s) is set on the database session: MySQL `MAX_EXECUTION_TIME`, the pyodbc query timeout for SQL Server, the python-oracledb call timeout for Oracle |
| Minimum words, blocked words | Short questions get a request for more detail; questions with a blocked word or phrase are refused before anything runs |
| Hidden columns | `table.column` or `column`. Removed from the schema the AI sees, so they can be neither shown nor filtered on, and removed from API rows |
| Required conditions | A question about the table must filter that column (for example a date range on a large transactions table); otherwise the user is asked to add one |
| Row access by user attribute | Every query on the table adds `column = <the user's token attribute>`, bound as a parameter. Users without the attribute are refused; listed roles see all rows |
| Value checks | Highlight cells in reports, e.g. `qty < 10` is critical. A check on a column also applies to its totals (`sum_qty`) |
| Export | Shows or hides the widget's CSV, Excel and print buttons. Users still see the rows on screen, so this is a convenience switch, not a security control |

Saving returns `problems` for rules that name a table or column the cached schema does not have.

Report formats per role are chosen in **Access control**: table, summary, grouped, pivot and chart. Policies saved before this choice existed keep every format.

**Document training** (`/api/workspaces/{id}/documents`): upload a glossary as text, Markdown, CSV/TSV or JSON (up to 200 KB). Terms are extracted by rules, not by a model: `Term: meaning` lines, `## Term` headings with a paragraph, Markdown tables, or CSV columns `term, meaning, table, column, synonyms`. Each term is linked to the table or column its meaning names (`invoices.balance`). When a question uses a term or a synonym, its table is offered to the planner first and its meaning is added to the prompt, so "total debtors by branch" finds the receivables table. `POST /api/workspaces/{id}/glossary/test` shows which terms a question would use.

## 7. Learn reports from real use

Your app already has report screens: a form with options (branch, dates, warehouse) and a call that returns rows for a table. With learning on, QueryPilot learns those reports while people use them. A question such as "sales summary for Dhaka last month" then runs **the same API call with the same options**, and shows the rows with **your app's own column labels and header rows**.

**Turn it on** by adding `data-learn="true"` to the script tag:

```html
<script src="https://YOUR_AIPLUGIN_HOST/embed/v1.js"
  data-api="https://YOUR_AIPLUGIN_HOST"
  data-workspace="WORKSPACE_PUBLIC_ID"
  data-token-url="/api/aiplugin/token"
  data-learn="true"></script>
```

Reports served from another host can be learned too. List those HTTPS hosts in `data-learn-origins="reports.example.com"`. That API must allow credentialed CORS requests from your app, or the widget cannot run its reports later.

**What the widget sends.** It watches `fetch` and XHR calls (GET or POST) to your own site. When a call's JSON response contains rows, the widget sends this to `POST /api/actions/observe`:

- the route, with ids and dates in the path replaced by placeholders (`/api/orders/{id}`);
- each option's name and value, and where it goes (query, form body, JSON body or path). It also sends the form control's label and type, and the choices of a list ("1 = Dhaka");
- where the rows are in the response (`data.items`), and each column's key and type;
- the table your page drew from the response: its header rows (with merged cells), the column labels and order, and the nearest heading as the report name;
- the label of the button that was clicked, and the page's path and title.

**What it never sends.**

- Row values.
- Cookies or Authorization headers.
- Options whose name looks like a password, token, key, PIN or card number.
- Anti-forgery token values. Only the token's name is kept; the current value is read from the page when the report runs.

Sign-in, sign-out and token routes are never learned. Neither are POST routes whose name says they change data (save, delete, approve, submit, pay and so on). Calls the assistant makes itself are not learned again. Admins can turn learning off for the workspace on the dashboard, or with `learn_from_use: false` in the workspace rules.

**Review and approve.** The assistant does not use a learned report until an admin approves it on the dashboard's **Learned reports** tab. There the admin can:

- rename a report, add other words people use for it, and limit it to some roles;
- correct each option: label, type, list choices, date format, range start or end, default, required, fixed;
- correct each column: label, header group, type, shown or hidden.

Suggested date defaults come from how people used the report: `today`, `start_of_month`, `end_of_last_month` and similar, or `days:-30`. **Try a question** shows which report a question would run, with which options and the exact call. These routes need an admin token:

| Route | Use |
|---|---|
| `GET /api/workspaces/{id}/actions` | Learned reports, with their settings, the suggested settings and what was seen |
| `PUT /api/workspaces/{id}/actions/{action_id}` | Approve (`status: "approved"`), ignore, or change settings |
| `DELETE /api/workspaces/{id}/actions/{action_id}` | Forget a report |
| `POST /api/workspaces/{id}/actions/test` | `{"question": "..."}` returns the matching report, its options and the call |

**How a question is answered.** Before any SQL planning, the question is matched against approved reports by name, other words, page title, labels and glossary terms. No model call is made, so this takes milliseconds. Each option takes the first value it finds here:

1. what the user chose in the options bar;
2. the question ("Sylhet", "October 2025", "last month", "top 20");
3. the default;
4. the fixed value.

If a required option still has no value, the user is asked for it and shown the report's options.

A report runs in one of two ways:

- **In the app, as the user** (the default). The response has `action: "call"` and a `call` object. The widget makes that call itself, with the user's own session cookie, the `X-Requested-With` header and the page's anti-forgery token. Your app checks access exactly as it does on its own screen. The widget then reports the result with `POST /api/search/{search_id}/outcome` and the body `{"workspace_id", "ok", "row_count", "error"}`. No rows are sent.
- **From the server, through an API source.** The backend makes the call with that source's credential and returns the rows with `action: "results"`. Only roles whose policy grants that source can use the report.

Search response fields for learned reports:

- `planner` is `"action"`.
- `call` holds `method`, `origin`, `path`, `query`, `body`, `body_kind` (`json` or `form`), `from_page` (options read from the page, such as the anti-forgery token), `headers`, `rows_path`, `hidden` (keys to drop) and `max_rows`.
- `report` holds `action_id`, `name`, `used` (each option's value and where it came from) and `options`. The widget shows `options` as an options bar above the result.
- `fields` give each column a `label` and a `group`, so the table shows your app's header rows.

**Run it again with other options.** The options bar's **Run report** button searches again with `action_id` and `arguments`. Your own UI can do the same:

```json
{"workspace_id": "...", "question": "sales summary", "action_id": 3,
 "arguments": {"branch": "2", "from": "2025-11-01", "to": "2025-11-30"}}
```

The training-data export (`training-data.jsonl`) includes these question, report and options lines.

**Options the report needs are asked for, not guessed.** Each option has an **Ask** setting. When the question does not set an option marked Ask ("sales summary for October", with no branch), nothing runs yet. The response has `action: "message"` and `report.missing` lists the options to choose. The widget shows the options bar with those options marked "needed to run". The values the question did give (the dates) and the usual value, if any, are already filled in. The user presses **Run report**. Ask is suggested for list, text and number options that people do not nearly always set the same way, and never for dates, which keep their learned habit. A default is suggested only after at least three uses, so one look at a branch does not make it the default. Lists of more than 12 choices (customers, products) become a box the user types into to search, and the typed name is sent as its value.

**When two reports fit, the user picks.** If two approved reports match a question equally well and the question names neither of them, the assistant asks instead of guessing. The response has `action: "message"` with `choices`: `[{"action_id", "name", "description"}]`. The widget shows them as buttons. A pick searches again with `action_id` and `"picked": true`, and the question is then remembered for that report: the next time it runs that report straight away. A question that names a report ("sales detail for Dhaka") always runs that report.

**Learning from questions.** Every learned report also learns from how it is used:

| What happened | What is learned |
|---|---|
| A question ran the report and the call worked (the widget's outcome, or a server-mode run) | Its topic words count toward the report, and the question is remembered for it |
| The user picked the report from the choices | The same, counted double |
| 👍 on the answer | The same |
| 👎 on the answer | That question never runs this report again; its words count against it |

Only topic words are kept: option values ("Dhaka", "Main store") and dates are removed first, and row values are never seen. Admins see the learned words, the number of remembered questions and those marked not helpful in the report's editor. **Forget what was learned from questions** clears them (`"forget_learning": true` in `PUT /api/workspaces/{id}/actions/{action_id}`). **Try a question** shows whether a question would ask which report it means.

## 8. Run it in production

QueryPilot runs in two modes, set with `APP_ENV`.

| | `development` (default) | `production` |
|---|---|---|
| Starts with unsafe settings | Yes; the dashboard's Security tab lists them | No: it stops at start-up and names what is missing |
| Dashboard sign-in | Open when `ADMIN_API_KEY` is empty | Admin key required |
| `POST /api/tokens` | Open when `ADMIN_API_KEY` is empty (demo tokens) | Workspace server key (`X-Api-Key`) or a signed-in admin |
| `/docs` API explorer | On | Off (`ENABLE_API_DOCS=true` turns it on) |
| HSTS header | No | Yes |

**Before going live:**

1. Run `cd backend && python -m app.manage secrets`. Put the printed `JWT_SECRET`, `ADMIN_API_KEY` and `CREDENTIAL_ENCRYPTION_KEY` in your secret store or `.env`. An installation that already has saved source passwords must keep its current credential key: print it with `python -m app.manage credential-key` and set that value instead of the new one.
2. Set `APP_ENV=production`, `BACKEND_CORS_ORIGINS` to your app and dashboard origins (`https://…`, no `*`), and `DATABASE_URL` to MySQL.
3. Run `python -m app.manage check`. It exits with code 1 while production would refuse to start.
4. Sign in to the dashboard with the admin key, create a server key on the **Security** tab, and add your app's token route.

**Install with Docker.** The root `Dockerfile` builds one image with the API, the dashboard and the widget on port 8000. It runs as a non-root user with a health check on `/ready`, keeps its data in the `/data` volume and starts in production mode.

- `docker compose up -d` starts it with Ollama and downloads the model.
- `docker run -d -p 8000:8000 -v querypilot-data:/data <image>` starts QueryPilot alone.

On the first start the container creates `JWT_SECRET`, `CREDENTIAL_ENCRYPTION_KEY` and `ADMIN_API_KEY` in `/data/secrets.env` (readable only by its user) and prints the admin key once. Values passed as environment variables win, so a secret manager can supply them instead.

- Set `BACKEND_CORS_ORIGINS` to the sites that embed the widget.
- Embed the widget from `https://YOUR_AIPLUGIN_HOST/embed/v1.js`. It uses the server it was loaded from as its API, so `data-api` is optional.
- For MySQL, add `-f docker-compose.mysql.yml`.
- `.github/workflows/docker-image.yml` publishes the image for Intel/AMD and ARM to `ghcr.io/<owner>/aiplugin` on every push to `main` and on `v*` tags, after a start-up smoke test.
- `backend/Dockerfile` and `frontend/Dockerfile` still build the API and the dashboard as separate images, for running them as separate services.

**Built in:**

- **Sign-in and access.** All configuration routes need a signed-in platform admin or a workspace user token with the `admin` role. This covers workspaces, sources, policies, endpoints, observed APIs, pages, rules, documents, learned reports, keys and audit. A dashboard session (`POST /api/admin/session`, 8 hours by default) can never be used as a widget token.
- **Server keys.** `GET`, `POST` and `DELETE /api/workspaces/{id}/keys`. A workspace can have at most 20 active keys. Each shows its last use.
- **Audit log.** `GET /api/workspaces/{id}/audit-events` records who changed sources, policies, rules, documents, learned reports and keys. Passwords and keys are never written to it.
- **Rate limits.** Per user (bearer token), or per IP address without one: 60 searches, 600 API calls and 10 sign-in attempts a minute by default (`RATE_LIMIT_*`). Over the limit, the API answers `429` with `Retry-After`. Limits are counted in each process, so with several workers or replicas, add limits at your gateway too.
- **Requests.** Every response carries `X-Request-ID`; send your own to trace a request across systems. Bodies over `MAX_REQUEST_BYTES` (2 MB) are refused with `413`. Unexpected errors return the request id and no internal details.
- **Logs.** One JSON line per API request, and per failed request of any kind (`LOG_FORMAT=json`): time, request id, method, path without the query string, status, duration and client. Questions, tokens and bodies are not logged.
- **Health.** `/health` reports liveness and version. `/ready` checks the database and returns `503` when it does not answer; point load balancers at `/ready`.
- **Headers.** `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options`, and `Cache-Control: no-store` on API answers.

**Upgrading an existing installation.**

- The dashboard now signs in first. In development with no `ADMIN_API_KEY` this happens automatically.
- Scripts that called configuration routes without a token must now send an admin token.
- Host apps that sign tokens themselves with `JWT_SECRET` keep working.
- Host apps that called `/api/tokens` without a key must add `X-Api-Key` once `ADMIN_API_KEY` is set or `APP_ENV=production`.
- New tables are created at start-up. No existing table changes.

## Identity and per-user API access

The current integration passes verified user claims into QueryPilot policies. If the upstream API must see the actual user's identity, configure an OAuth/on-behalf-of flow in a future connector; do not reuse a shared admin token as if it were a user's token. The current bearer credential is a service credential. Keep it read-only and restrict it to approved endpoints.

