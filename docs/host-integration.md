# Host application setup

QueryPilot is separate from the connected application. Your server keeps the user's real session and provides a short-lived signed identity token to the widget.

## 1. Discover and approve API endpoints

In the admin dashboard choose **Data sources â†’ API discovery**, enter the API origin, and optionally supply a read-only bearer credential. Localhost HTTP is supported for testing only; use HTTPS for remote APIs. QueryPilot checks common OpenAPI/Swagger locations (`/openapi.json`, `/swagger.json`, `/api-docs`) and lists supported `GET` and `POST` operations. Review the descriptions and select only endpoints intended for reporting. Unsupported endpoints, including mutating `PUT`, `PATCH`, and `DELETE`, are excluded. Discovery reads documentation metadata; it does not copy application records into QueryPilot.

If the API has no OpenAPI document, add endpoints manually through the connector API and describe their purpose, parameters, and response shape. Endpoint descriptions and sample questions are configuration metadata (â€œtrainingâ€), not model fine-tuning.

## 2. Connect user identity

After the host app authenticates a user, its backend signs a token with the workspace signing secret. Include a stable user ID, roles, and only the claims needed by access rules:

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

### Reports: table, chart, compare

Every result comes with a toolbar:

- **Table**
  - A search box filters rows, either across all columns or within one.
  - Click a column header to sort (ascending, then descending, then off); empty values stay last.
  - A totals row can show **Sum**, **Average**, **Min**, **Max** or **Count**.
- **Chart**: **Bar**, **Line** or **Pie**, with your choice of X axis and value. **Compare by** draws one series per value of a second column, and rows with the same X are combined using the chosen summary.
- **Compare**: a pivot table (rows × columns), with row, column and grand totals.
- **CSV**: downloads the rows currently shown.

The question decides the starting view:

| Question | Report |
|---|---|
| "monthly qty by status" | month × status (line chart and pivot) |
| "compare purchase amount by supplier" | grouped totals (bar chart) |
| "total amount by supplier and business unit" | two grouping columns |
| "compare 2023 vs 2024 payments" | one total per year |

Time words (monthly, yearly, daily, trend, by month) group a date column by period.

To use only the report viewer, for example in an admin page, load the script with `data-mode="renderer"`. It then adds no assistant panel and just exposes `AiPlugin.render(result, element, { view: "table" | "chart" | "pivot" })`.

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
- `planner` is `reused` when an earlier answer to the same question was reused. That takes about 1 s instead of a model call.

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

## Identity and per-user API access

The current integration passes verified user claims into QueryPilot policies. If the upstream API must see the actual user's identity, configure an OAuth/on-behalf-of flow in a future connector; do not reuse a shared admin token as if it were a user's token. The current bearer credential is a service credential. Keep it read-only and restrict it to approved endpoints.

