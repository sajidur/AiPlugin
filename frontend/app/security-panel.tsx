"use client";
import { useEffect, useState } from "react";
import { AlertTriangle, Check, Copy, History, KeyRound, Plus, ShieldCheck, Trash2 } from "lucide-react";

type Props = { api: string; address: string; workspace: { public_id: string; name: string } | null; token: string; onNotice: (text: string) => void };

async function call(api: string, token: string, path: string, method = "GET", body?: unknown) {
  const res = await fetch(`${api}${path}`, { method, headers: { Authorization: `Bearer ${token}`, ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) throw new Error("Your session ended. Sign in again.");
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Request failed (${res.status})`);
  return data;
}

const when = (iso: string | null) => iso ? new Date(iso + "Z").toLocaleString() : "—";

/** The host app's own server route that turns its signed-in user into a 10-minute widget token. */
function snippets(api: string, workspace: string): Record<string, [string, string]> {
  return {
    node: ["Node.js (Express)", `// Your app has already signed the user in. Never send the server key to the browser.
app.post("/api/aiplugin/token", requireLogin, async (req, res) => {
  const r = await fetch("${api}/api/tokens", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Api-Key": process.env.QUERYPILOT_SERVER_KEY },
    body: JSON.stringify({ workspace_id: "${workspace}", user_id: String(req.user.id),
      roles: req.user.roles, attributes: { branch: req.user.branch } })
  });
  res.status(r.status).json(await r.json());
});`],
    dotnet: ["ASP.NET Core (C#)", `app.MapPost("/api/aiplugin/token", async (HttpContext ctx, IHttpClientFactory http, IConfiguration config) =>
{
    var user = ctx.User; // signed in by your app
    var client = http.CreateClient();
    client.DefaultRequestHeaders.Add("X-Api-Key", config["QueryPilot:ServerKey"]);
    var response = await client.PostAsJsonAsync("${api}/api/tokens", new
    {
        workspace_id = "${workspace}",
        user_id = user.FindFirst(ClaimTypes.NameIdentifier)!.Value,
        roles = user.FindAll(ClaimTypes.Role).Select(r => r.Value).ToArray()
    });
    return Results.Content(await response.Content.ReadAsStringAsync(), "application/json",
                           statusCode: (int)response.StatusCode);
}).RequireAuthorization();`],
    java: ["Java (Spring)", `@PostMapping("/api/aiplugin/token")
public ResponseEntity<String> aiPluginToken(Authentication auth) {
    var body = Map.of("workspace_id", "${workspace}", "user_id", auth.getName(),
        "roles", auth.getAuthorities().stream().map(GrantedAuthority::getAuthority).toList());
    return RestClient.create().post().uri("${api}/api/tokens")
        .header("X-Api-Key", System.getenv("QUERYPILOT_SERVER_KEY"))
        .contentType(MediaType.APPLICATION_JSON).body(body)
        .retrieve().toEntity(String.class);
}`],
    php: ["PHP", `<?php // /api/aiplugin/token.php: your session already holds the signed-in user
session_start();
if (empty($_SESSION['user'])) { http_response_code(401); exit; }
$ch = curl_init('${api}/api/tokens');
curl_setopt_array($ch, [CURLOPT_POST => true, CURLOPT_RETURNTRANSFER => true,
  CURLOPT_HTTPHEADER => ['Content-Type: application/json', 'X-Api-Key: ' . getenv('QUERYPILOT_SERVER_KEY')],
  CURLOPT_POSTFIELDS => json_encode(['workspace_id' => '${workspace}', 'user_id' => (string)$_SESSION['user']['id'],
                                     'roles' => $_SESSION['user']['roles']])]);
$out = curl_exec($ch);
http_response_code(curl_getinfo($ch, CURLINFO_HTTP_CODE));
header('Content-Type: application/json'); echo $out;`],
    python: ["Python (FastAPI)", `@app.post("/api/aiplugin/token")
async def aiplugin_token(user = Depends(current_user)):
    async with httpx.AsyncClient() as client:
        r = await client.post("${api}/api/tokens",
                              headers={"X-Api-Key": os.environ["QUERYPILOT_SERVER_KEY"]},
                              json={"workspace_id": "${workspace}", "user_id": str(user.id), "roles": user.roles})
    return JSONResponse(r.json(), status_code=r.status_code)`],
  };
}

export function SecurityPanel({ api, address, workspace, token, onNotice }: Props) {
  const [checks, setChecks] = useState<any>(null);
  const [keys, setKeys] = useState<any[]>([]);
  const [events, setEvents] = useState<any[]>([]);
  const [revealed, setRevealed] = useState<{ name: string; key: string } | null>(null);
  const [keyName, setKeyName] = useState("");
  const [lang, setLang] = useState("node");
  const [copied, setCopied] = useState("");
  const base = workspace ? `/api/workspaces/${workspace.public_id}` : "";

  async function load() {
    if (!workspace || !token) return;
    try {
      const [c, k, e] = await Promise.all([call(api, token, "/api/admin/checks").catch(() => null), call(api, token, `${base}/keys`), call(api, token, `${base}/audit-events?limit=100`)]);
      setChecks(c); setKeys(k); setEvents(e);
    } catch (e: any) { onNotice(e.message); }
  }
  useEffect(() => { setRevealed(null); load(); }, [workspace?.public_id, token]);

  async function createKey() {
    try {
      const made = await call(api, token, `${base}/keys`, "POST", { name: keyName.trim() || "Server" });
      setRevealed({ name: made.name, key: made.key }); setKeyName(""); await load();
    } catch (e: any) { onNotice(e.message); }
  }
  async function revoke(key: any) {
    if (!window.confirm(`Revoke “${key.name}” (${key.prefix}…)? Apps using it can no longer get user tokens.`)) return;
    try { await call(api, token, `${base}/keys/${key.id}`, "DELETE"); await load(); onNotice(`${key.name} revoked.`); } catch (e: any) { onNotice(e.message); }
  }
  function copy(text: string, what: string) { navigator.clipboard.writeText(text); setCopied(what); setTimeout(() => setCopied(""), 1500); }

  const code = snippets(address, workspace?.public_id || "WORKSPACE_ID");
  const active = keys.filter(k => !k.revoked);
  return <div className="qp-reports">
    <section className="card qp-section qp-grid2">
      <div>
        <h3><KeyRound size={15}/> Server keys</h3>
        <p className="qp-help">Your app's <b>server</b> sends a server key in the <code>X-Api-Key</code> header to <code>POST /api/tokens</code>, after signing the user in its own way. It gets back a 10-minute token for that user and their roles, which the widget uses through <code>data-token-url</code>. Keys never go to the browser. Only a hash is stored, so a key is shown once.</p>
        {revealed && <div className="key-reveal"><div><b>{revealed.name}: copy it now</b><span>This is the only time the key is shown. Store it in your secret manager as QUERYPILOT_SERVER_KEY.</span></div><code>{revealed.key}</code><button className="small-outline" onClick={() => copy(revealed.key, "key")}>{copied === "key" ? <Check size={13}/> : <Copy size={13}/>} Copy</button></div>}
        <table className="qp-table"><thead><tr><th>Name</th><th>Key</th><th>Created</th><th>Last used</th><th></th></tr></thead><tbody>
          {keys.map(k => <tr key={k.id} className={k.revoked ? "qp-fixed" : ""}><td>{k.name}</td><td><code>{k.prefix}…</code></td><td>{when(k.created_at)}<small className="qp-muted"><br/>{k.created_by}</small></td><td>{k.revoked ? "Revoked" : when(k.last_used_at)}</td><td>{!k.revoked && <button className="qp-icon" onClick={() => revoke(k)} aria-label={`Revoke ${k.name}`}><Trash2 size={14}/></button>}</td></tr>)}
          {!keys.length && <tr><td colSpan={5} className="qp-muted">No server keys yet.</td></tr>}
        </tbody></table>
        <div className="qp-test"><input value={keyName} onChange={e => setKeyName(e.target.value)} maxLength={120} placeholder="Key name, e.g. ERP production"/><button className="small-outline" onClick={createKey} disabled={active.length >= 20}><Plus size={13}/> New key</button></div>
        <p className="qp-help">To rotate a key: create a new one, deploy it, then revoke the old one.</p>
      </div>
      <div>
        <h3>Your app's token route</h3>
        <div className="qp-snippet-tabs" role="tablist">{Object.entries(code).map(([id, [label]]) => <button key={id} role="tab" aria-selected={lang === id} className={lang === id ? "selected" : ""} onClick={() => setLang(id)}>{label}</button>)}</div>
        <pre className="qp-snippet">{code[lang][1]}</pre>
        <button className="small-outline" onClick={() => copy(code[lang][1], "code")}>{copied === "code" ? <Check size={13}/> : <Copy size={13}/>} Copy code</button>
        <p className="qp-help">Then embed the widget with <code>data-token-url="/api/aiplugin/token"</code>. Roles and attributes you send decide what each user may see (Access control, Rules).</p>
      </div>
    </section>

    <section className="card qp-section">
      <h3><ShieldCheck size={15}/> Production checklist</h3>
      {!checks ? <p className="qp-muted">Only platform administrators see the deployment checklist.</p> : <>
        <p className="qp-muted">Running in <b>{checks.environment}</b> · version {checks.version} · database {checks.database} · dashboard sign-in {checks.sign_in === "open" ? "open (development)" : "with the admin key"} · user tokens last {checks.token_minutes} min · limits {checks.rate_limits.search} searches and {checks.rate_limits.api} API calls per minute per user</p>
        {checks.problems.length === 0 && checks.advice.length === 0 && <div className="qp-check-row ok"><Check size={14}/> Ready for production.</div>}
        {checks.problems.map((p: string) => <div key={p} className="qp-check-row problem"><AlertTriangle size={14}/> {p}{checks.environment === "production" ? "" : " (required when APP_ENV=production)"}</div>)}
        {checks.advice.map((p: string) => <div key={p} className="qp-check-row advice"><AlertTriangle size={14}/> {p}</div>)}
        <p className="qp-help">Run <code>python -m app.manage secrets</code> on the server for new random values, and <code>python -m app.manage check</code> to see this list there. With <code>APP_ENV=production</code> the API will not start until the required items are fixed.</p>
      </>}
    </section>

    <section className="card qp-section">
      <h3><History size={15}/> Audit log</h3>
      {events.length ? <div className="table-wrap history-table"><table><thead><tr><th>When</th><th>Who</th><th>What</th><th>Details</th></tr></thead><tbody>
        {events.map(e => <tr key={e.id}><td>{when(e.created_at)}</td><td>{e.actor}</td><td><code>{e.action}</code></td><td title={JSON.stringify(e.detail)}>{Object.entries(e.detail || {}).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ")}</td></tr>)}
      </tbody></table></div> : <p className="qp-muted">No changes recorded yet.</p>}
      <p className="qp-help">Records changes to sources, policies, rules, documents, learned reports and server keys. Passwords and keys are never written here.</p>
    </section>
  </div>;
}
