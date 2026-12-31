"use client";
import { useEffect, useRef, useState } from "react";
import { Activity, ArrowUpRight, BarChart3, Braces, Check, ChevronDown, CircleHelp, Code2, Compass, Database, Download, History, KeyRound, LockKeyhole, Plus, Search, Settings2, ShieldCheck, Sparkles, ThumbsDown, ThumbsUp, Workflow, X, ScanSearch, Users, ListChecks, BookOpen, Wand2 } from "lucide-react";
import { DocumentsPanel, RulesPanel } from "./admin-panels";
import { LearnedReportsPanel } from "./actions-panel";
import { SecurityPanel } from "./security-panel";

// Empty in the all-in-one Docker image: the API is the server this dashboard came from.
const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8002";
const API_NAME = API || "this server";
// Absolute address for code that runs elsewhere (embed snippet, token-route snippets).
const apiAddress = () => API || (typeof window !== "undefined" ? window.location.origin : "http://localhost:8000");
type Workspace = { id: number; name: string; public_id: string };
type Source = { id: number; name: string; kind: string; config: Record<string, any> };
type Tab = "Overview" | "Data sources" | "Observed APIs" | "Pages" | "Access control" | "Rules" | "Documents" | "Learned reports" | "Learning" | "Security" | "Embed";
type Platform = { version: string; environment: string; sign_in: "open" | "key" };
// Report formats of the embedded widget; a role's policy chooses which ones its users get.
const REPORT_FORMATS: [string, string][] = [["table", "Table"], ["summary", "Summary cards"], ["grouped", "Grouped with subtotals"], ["pivot", "Pivot (multi-level headers)"], ["chart", "Charts"]];
type AppPage = { id: number; label: string; path: string; source: string; roles: string[]; enabled: boolean; last_seen: string | null };
type Field = { key: string; label: string; type: "number" | "date" | "text" };

const numberFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
/** Same display rules as the embed widget: numbers grouped (not IDs/codes), dates localized, blanks as a dash. */
function formatCell(value: any, field: Field): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "object") return JSON.stringify(value);
  const text = String(value);
  if (field.type === "number" && !/(^id$|_id$|_ids$|_no$|code$)/i.test(field.key) && Number.isFinite(Number(value))) return numberFormat.format(Number(value));
  if (field.type === "date") {
    const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
    if (dateOnly) return new Date(+dateOnly[1], +dateOnly[2] - 1, +dateOnly[3]).toLocaleDateString();
    const parsed = new Date(text);
    if (!isNaN(parsed.getTime())) return /T00:00(:00(\.0+)?)?$/.test(text) ? parsed.toLocaleDateString() : parsed.toLocaleString();
  }
  return text;
}
function fieldsOf(answer: any): Field[] {
  if (answer?.fields?.length) return answer.fields;
  return (answer?.columns || []).map((key: string) => ({ key, label: key, type: "text" as const }));
}

export default function Home() {
  const [tab, setTab] = useState<Tab>("Overview");
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [sources, setSources] = useState<Source[]>([]);
  const [policies, setPolicies] = useState<any[]>([]);
  const [modal, setModal] = useState<"workspace" | "source" | "edit-source" | "policy" | null>(null);
  const [editingSource, setEditingSource] = useState<Source | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<any>(null);
  const [token, setToken] = useState("");
  const [demoUser, setDemoUser] = useState("demo-admin");
  const [endpoints, setEndpoints] = useState<any[]>([]);
  const [observed, setObserved] = useState<any[]>([]);
  const [history, setHistory] = useState<any>(null);
  const [pages, setPages] = useState<AppPage[]>([]);
  const [feedbackSent, setFeedbackSent] = useState<Record<number, number>>({});
  // Dashboard sign-in: every admin call carries this session (ADMIN_API_KEY; open in development without one).
  const [platform, setPlatform] = useState<Platform | null>(null);
  const [adminToken, setAdminToken] = useState("");
  const [signInError, setSignInError] = useState("");
  const [newKey, setNewKey] = useState<{ workspace: string; key: string } | null>(null);
  const sessionRef = useRef("");
  const platformRef = useRef<Platform | null>(null);
  function startSession(value: string, expiresIn: number) {
    sessionRef.current = value; setAdminToken(value); setSignInError("");
    try { sessionStorage.setItem("qp-admin-session", JSON.stringify({ token: value, until: Date.now() + expiresIn * 1000 - 60_000 })); } catch { /* private mode */ }
  }
  async function signIn(key = "") {
    setBusy(true); setSignInError("");
    try {
      const res = await fetch(`${API}/api/admin/session`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key }) });
      const data = await res.json(); if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not sign in");
      startSession(data.access_token, data.expires_in);
    } catch (e: any) { setSignInError(e.message === "Failed to fetch" ? `Could not reach the QueryPilot API at ${API_NAME}.` : e.message); } finally { setBusy(false); }
  }
  function signOut(message = "") {
    sessionRef.current = ""; setAdminToken(""); setToken(""); setHistory(null);
    try { sessionStorage.removeItem("qp-admin-session"); } catch { /* private mode */ }
    setSignInError(message);
    if (platformRef.current?.sign_in === "open") signIn("");
  }
  async function adminFetch(path: string, init: RequestInit = {}) {
    const res = await fetch(`${API}${path}`, { ...init, headers: { ...(init.body ? { "Content-Type": "application/json" } : {}), ...(init.headers as Record<string, string> || {}), Authorization: `Bearer ${sessionRef.current}` } });
    if (res.status === 401 && sessionRef.current) signOut("Your session ended. Sign in again.");
    return res;
  }
  useEffect(() => {
    fetch(`${API}/api/admin/status`).then(r => r.json()).then((status: Platform) => {
      setPlatform(status); platformRef.current = status;
      try { const saved = JSON.parse(sessionStorage.getItem("qp-admin-session") || "null"); if (saved?.token && saved.until > Date.now()) { sessionRef.current = saved.token; setAdminToken(saved.token); return; } } catch { /* ignore */ }
      if (status.sign_in === "open") signIn("");
    }).catch(() => setSignInError(`Could not reach the QueryPilot API at ${API_NAME}. Check that the backend is running.`));
  }, []);
  // Results use the same report viewer as the embedded widget (table, summary, grouped, pivot, charts; CSV/Excel/print).
  const reportRef = useRef<HTMLDivElement>(null);
  const [rendererReady, setRendererReady] = useState(false);
  useEffect(() => {
    if ((window as any).AiPlugin?.render) { setRendererReady(true); return; }
    const script = document.createElement("script");
    script.src = "/embed/v1.js";
    script.dataset.mode = "renderer";
    script.onload = () => setRendererReady(!!(window as any).AiPlugin?.render);
    document.body.appendChild(script);
  }, []);
  useEffect(() => {
    if (answer && rendererReady && reportRef.current) (window as any).AiPlugin.render(answer, reportRef.current, { feedback: false });
  }, [answer, rendererReady]);

  async function load() {
    try {
      let ws = await adminFetch(`/api/workspaces`).then(r => r.json());
      if (!Array.isArray(ws)) throw new Error("Invalid workspace response");
      if (ws.length === 0) {
        const created = await adminFetch(`/api/workspaces`, { method: "POST", body: JSON.stringify({ name: "My application" }) }).then(r => r.json());
        if (!created.public_id) throw new Error("Could not create initial workspace");
        ws = [created];
        if (created.server_key) setNewKey({ workspace: created.name, key: created.server_key });
        setNotice("Created your first workspace. Copy its generated ID from Integrate AiPlugin.");
      }
      setWorkspaces(ws);
      if (ws.length) { const selected = ws.find((w: Workspace) => w.public_id === workspace?.public_id) || ws[0]; setWorkspace(selected); }
    } catch { setNotice(`Could not connect to the QueryPilot API at ${API_NAME}. Check that it is running.`); }
  }
  async function loadWorkspace(w: Workspace) {
    setWorkspace(w);
    try {
      const [s, p, ep, obs] = await Promise.all([adminFetch(`/api/workspaces/${w.public_id}/sources`).then(r => r.json()), adminFetch(`/api/workspaces/${w.public_id}/policies`).then(r => r.json()), adminFetch(`/api/workspaces/${w.public_id}/endpoints`).then(r => r.json()), adminFetch(`/api/workspaces/${w.public_id}/observed-endpoints`).then(r => r.json())]);
      setSources(Array.isArray(s) ? s : []); setPolicies(Array.isArray(p) ? p : []); setEndpoints(Array.isArray(ep) ? ep : []); setObserved(Array.isArray(obs) ? obs : []);
      adminFetch(`/api/workspaces/${w.public_id}/pages`).then(r => r.json()).then(list => setPages(Array.isArray(list) ? list : [])).catch(() => setPages([]));
    } catch { setSources([]); setPolicies([]); }
  }
  useEffect(() => { if (adminToken) load(); }, [adminToken]);
  useEffect(() => { if (workspace) loadWorkspace(workspace); }, [workspace?.public_id]);

  async function createWorkspace(name: string) {
    setBusy(true); try { const res = await adminFetch(`/api/workspaces`, { method: "POST", body: JSON.stringify({ name }) }); const data = await res.json(); if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data)); if (!data.public_id) throw new Error("Server did not return the workspace ID"); if (data.server_key) setNewKey({ workspace: data.name, key: data.server_key }); const ws = [...workspaces, data]; setWorkspaces(ws); setWorkspace(data); await loadWorkspace(data); setModal(null); setNotice(`Workspace “${data.name}” created.`); } catch (e: any) { setNotice(e.message || `Could not create workspace via ${API_NAME}`); } finally { setBusy(false); }
  }
  async function createSource(form: HTMLFormElement) {
    if (!workspace) return; const data = new FormData(form); const kind = String(data.get("kind"));
    let databaseUrl = String(data.get("url") || "");
    if (kind === "oracle") {
      const username = encodeURIComponent(String(data.get("oracle_user") || "").trim());
      const host = String(data.get("oracle_host") || "").trim();
      const port = Number(data.get("oracle_port") || 1521);
      const service = encodeURIComponent(String(data.get("oracle_service") || "").trim());
      if (!username || !host || !service || !Number.isInteger(port) || port < 1 || port > 65535) { setNotice("Enter a valid Oracle username, host, port, and service name."); return; }
      databaseUrl = `oracle+oracledb://${username}@${host}:${port}/?service_name=${service}`;
    }
    const config = kind === "api" ? { base_url: data.get("base_url"), path: data.get("path") || "/", method: data.get("method"), results_key: data.get("results_key") || "results", params: {} } : { url: databaseUrl, tables: String(data.get("tables")).split(",").map(v => v.trim()).filter(Boolean) };
    setBusy(true); try { const res = await adminFetch(`/api/workspaces/${workspace.public_id}/sources`, { method: "POST", body: JSON.stringify({ name: data.get("name"), kind, config, credential: data.get("credential") || null }) }); const json = await res.json(); if (!res.ok) throw new Error(json.detail); await loadWorkspace(workspace); setModal(null); setNotice("Data source added."); } catch (e: any) { setNotice(e.message || "Could not add source"); } finally { setBusy(false); }
  }
  async function updateSource(form: HTMLFormElement) {
    if (!workspace || !editingSource) return;
    const data = new FormData(form); const kind = editingSource.kind;
    let config: Record<string, any>;
    if (kind === "api") {
      config = { ...editingSource.config, base_url: data.get("base_url"), path: data.get("path") || "/", method: data.get("method"), results_key: data.get("results_key") || "results" };
    } else {
      let databaseUrl = String(data.get("url") || "");
      if (kind === "oracle") {
        const username = encodeURIComponent(String(data.get("oracle_user") || "").trim());
        const host = String(data.get("oracle_host") || "").trim();
        const port = Number(data.get("oracle_port") || 1521);
        const service = encodeURIComponent(String(data.get("oracle_service") || "").trim());
        if (!username || !host || !service || !Number.isInteger(port) || port < 1 || port > 65535) { setNotice("Enter a valid Oracle username, host, port, and service name."); return; }
        databaseUrl = `oracle+oracledb://${username}@${host}:${port}/?service_name=${service}`;
      }
      config = { ...editingSource.config, url: databaseUrl, tables: String(data.get("tables") || "").split(",").map(v => v.trim()).filter(Boolean) };
    }
    setBusy(true);
    try {
      const res = await adminFetch(`/api/workspaces/${workspace.public_id}/sources/${editingSource.id}`, { method: "PUT", body: JSON.stringify({ name: data.get("name"), kind, config, credential: data.get("credential") || null }) });
      const json = await res.json(); if (!res.ok) throw new Error(json.detail);
      await loadWorkspace(workspace); setModal(null); setEditingSource(null); setNotice("Data source updated.");
    } catch (e: any) { setNotice(e.message || "Could not update data source"); } finally { setBusy(false); }
  }
  async function discoverApi(baseUrl: string, credential: string) {
    setBusy(true); try { const res = await adminFetch(`/api/discovery/openapi`, { method: "POST", body: JSON.stringify({ base_url: baseUrl, credential: credential || null }) }); const data = await res.json(); if (!res.ok) throw new Error(data.detail); setNotice(`Found ${data.endpoints.length} endpoints in ${data.title}. Review and select the endpoints to enable.`); return data; } catch (e: any) { setNotice(e.message || "Discovery failed"); throw e; } finally { setBusy(false); }
  }
  async function saveDiscoveredApi(name: string, baseUrl: string, credential: string, selected: any[], options: any = {}) {
    if (!workspace) return; setBusy(true); try { const res = await adminFetch(`/api/workspaces/${workspace.public_id}/discovered-api`, { method: "POST", body: JSON.stringify({ name, credential: credential || null, ...options, endpoints: selected.map(ep => ({ ...ep, _base_url: baseUrl })) }) }); const data = await res.json(); if (!res.ok) throw new Error(data.detail); await loadWorkspace(workspace); setModal(null); setNotice(`API connected with ${data.endpoints} approved endpoints.`); } catch (e: any) { setNotice(e.message || "Could not save API endpoints"); } finally { setBusy(false); }
  }
  async function savePolicy(form: HTMLFormElement) {
    if (!workspace) return; const data = new FormData(form); const ids = sources.map(s => String(s.id)).filter(id => data.get(`source-${id}`) === "on").map(Number);
    const attributeKey = String(data.get("attribute_key") || "").trim(); const attributeValue = String(data.get("attribute_value") || "").trim();
    const reports = REPORT_FORMATS.map(([key]) => key).filter(key => data.get(`report-${key}`) === "on");
    if (!reports.length) { setNotice("Choose at least one report format."); return; }
    setBusy(true); try { const res = await adminFetch(`/api/workspaces/${workspace.public_id}/policies`, { method: "POST", body: JSON.stringify({ role: data.get("role"), allowed_source_ids: ids, allowed_reports: reports, user_attribute_rules: attributeKey && attributeValue ? { [attributeKey]: attributeValue } : {} }) }); const json = await res.json(); if (!res.ok) throw new Error(json.detail); await loadWorkspace(workspace); setModal(null); setNotice("Access policy saved."); } catch (e: any) { setNotice(e.message || "Could not save policy"); } finally { setBusy(false); }
  }
  async function createDemoToken() {
    if (!workspace) return; setBusy(true); try { const res = await adminFetch(`/api/tokens`, { method: "POST", body: JSON.stringify({ workspace_id: workspace.public_id, user_id: demoUser, roles: ["admin"] }) }); const data = await res.json(); if (!res.ok) throw new Error(data.detail); setToken(data.access_token); setNotice(`Test token ready for ${Math.round((data.expires_in || 600) / 60)} minutes.`); } catch (e: any) { setNotice(e.message || "Could not create token"); } finally { setBusy(false); }
  }
  async function search(q = question) {
    if (!workspace || !token || !q.trim()) { setNotice("Generate a demo token and add a data source first."); return; }
    setBusy(true); setAnswer(null); try { const res = await fetch(`${API}/api/search`, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` }, body: JSON.stringify({ workspace_id: workspace.public_id, question: q }) }); const data = await res.json(); if (!res.ok) throw new Error(data.detail); setAnswer(data); } catch (e: any) { setNotice(e.message || "Search failed"); } finally { setBusy(false); }
  }
  async function sendFeedback(searchId: number, helpful: boolean) {
    if (!workspace || !token) return;
    try { const res = await fetch(`${API}/api/search/${searchId}/feedback`, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` }, body: JSON.stringify({ workspace_id: workspace.public_id, helpful }) }); const data = await res.json(); if (!res.ok) throw new Error(data.detail); setFeedbackSent(prev => ({ ...prev, [searchId]: data.feedback })); } catch (e: any) { setNotice(e.message || "Could not save feedback"); }
  }
  async function loadHistory() {
    if (!workspace || !adminToken) return;
    try { const res = await adminFetch(`/api/workspaces/${workspace.public_id}/search-history?limit=100`); const data = await res.json(); if (!res.ok) throw new Error(data.detail); setHistory(data); } catch (e: any) { setNotice(e.message || "Could not load search history"); }
  }
  async function savePage(method: "POST" | "PUT", path: string, body: any) {
    if (!workspace) return;
    try {
      const res = await adminFetch(`/api/workspaces/${workspace.public_id}/pages${path}`, { method, body: JSON.stringify(body) });
      const data = await res.json(); if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not save page");
      setPages(prev => [...prev.filter(p => p.id !== data.id), data].sort((a, b) => a.label.localeCompare(b.label)));
    } catch (e: any) { setNotice(e.message || "Could not save page"); }
  }
  async function downloadTrainingData() {
    if (!workspace || !adminToken) return;
    try {
      const res = await adminFetch(`/api/workspaces/${workspace.public_id}/training-data.jsonl`);
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || "Download failed");
      const url = URL.createObjectURL(await res.blob());
      const link = document.createElement("a"); link.href = url; link.download = "querypilot-training.jsonl"; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e: any) { setNotice(e.message || "Could not download training data"); }
  }
  useEffect(() => { if (adminToken && (tab === "Learning" || tab === "Overview")) loadHistory(); }, [adminToken, tab, workspace?.public_id, answer?.search_id]);

  if (!adminToken) return <main className="signin-shell"><div className="signin-card">
    <div className="brand"><div className="brand-icon"><Sparkles size={18}/></div><span>querypilot</span></div>
    <h1>Sign in to the dashboard</h1>
    {platform?.sign_in === "key" ? <form onSubmit={e => { e.preventDefault(); signIn(String(new FormData(e.currentTarget).get("key") || "")); }}>
      <label>Admin key<input name="key" type="password" autoComplete="current-password" required autoFocus placeholder="ADMIN_API_KEY from the server"/></label>
      <button className="primary-btn wide-btn" disabled={busy}><LockKeyhole size={15}/> {busy ? "Signing in…" : "Sign in"}</button>
    </form> : !signInError && <p className="subtitle">Connecting…</p>}
    {signInError && <div className="inline-error">{signInError}</div>}
    {platform && <small className="signin-meta">{platform.environment === "production" ? "Production" : "Development"} · version {platform.version}</small>}
  </div></main>;

  return <main className="shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-icon"><Sparkles size={18}/></div><span>querypilot</span><span className="brand-badge">BETA</span></div>
      <div className="side-label">WORKSPACE</div>
      <button className="workspace-switch" onClick={() => workspaces.length ? setWorkspace(workspaces[(workspaces.findIndex(w => w.id === workspace?.id) + 1) % workspaces.length]) : setModal("workspace")}><div className="workspace-avatar">{workspace?.name?.slice(0,1).toUpperCase() || "Q"}</div><span className="workspace-name">{workspace?.name || "Create workspace"}</span><ChevronDown size={14}/></button>
      <div className="side-label nav-label">PLATFORM</div>
      <nav>{([["Overview", BarChart3], ["Data sources", Database], ["Observed APIs", Activity], ["Pages", Compass], ["Access control", ShieldCheck], ["Rules", ListChecks], ["Documents", BookOpen], ["Learned reports", Wand2], ["Learning", History], ["Security", LockKeyhole], ["Embed", Code2]] as const).map(([name, Icon]) => <button key={name} className={`nav-item ${tab === name ? "active" : ""}`} onClick={() => setTab(name)}><Icon size={17}/><span>{name}</span>{name === "Data sources" && <span className="nav-count">{sources.length}</span>}{name === "Observed APIs" && <span className="nav-count">{observed.length}</span>}{name === "Learning" && history && <span className="nav-count">{history.summary.searches}</span>}{name === "Pages" && <span className="nav-count">{pages.length}</span>}</button>)}</nav>
      <div className="side-bottom"><div className="status-card"><div className="status-top"><span className="status-dot"/>All systems operational</div><div className="status-meta">Ollama · MySQL · API</div></div><button className="nav-item muted"><Settings2 size={16}/><span>Settings</span></button><div className="profile"><div className="profile-avatar">SA</div><div><strong>Workspace Admin</strong><small>admin@workspace.dev</small></div><ChevronDown size={14}/></div></div>
    </aside>
    <section className="main-area">
      <header className="topbar"><div className="crumb">{tab === "Overview" ? "Workspace" : "Configure"}<span>/</span><b>{tab}</b></div><div className="top-actions"><div className={`env-pill ${platform?.environment === "production" ? "prod" : ""}`}><i/>{platform?.environment === "production" ? "Production" : "Development"}</div>{platform?.sign_in === "key" && <button className="small-outline" onClick={() => signOut()}>Sign out</button>}<button className="icon-btn" title="Help"><CircleHelp size={17}/></button><button className="user-chip"><span>SA</span><ChevronDown size={13}/></button></div></header>
      {notice && <div className="notice"><span>{notice}</span><button onClick={() => setNotice("")}><X size={15}/></button></div>}
      {newKey && <div className="key-reveal page-level"><div><b>Server key for {newKey.workspace}: copy it now</b><span>Your app's server sends it in the X-Api-Key header to get user tokens (see Security). It is shown only once.</span></div><code>{newKey.key}</code><button className="small-outline" onClick={() => navigator.clipboard.writeText(newKey.key)}>Copy</button><button className="icon-btn" onClick={() => setNewKey(null)} aria-label="Hide the key"><X size={15}/></button></div>}
      <div className="content">
        {tab === "Overview" && <>
          <div className="page-title-row"><div><div className="eyebrow"><span className="green-mark"/> AI DATA LAYER</div><h1>Good afternoon, Admin <span className="wave">✦</span></h1><p className="subtitle">Your data, ready to answer the questions that matter.</p></div><button className="primary-btn" onClick={() => setModal("source")}><Plus size={16}/> Add data source</button></div>
          <div className="stats-grid"><Stat icon={<Database size={17}/>} label="Connected sources" value={String(sources.length).padStart(2,"0")} change={sources.length ? "Ready for queries" : "Connect your first source"} tint="violet"/><Stat icon={<ShieldCheck size={17}/>} label="Access policies" value={String(policies.length).padStart(2,"0")} change="Role based access" tint="mint"/><Stat icon={<Activity size={17}/>} label="Searches answered" value={history ? String(history.summary.succeeded).padStart(2,"0") : "—"} change={history ? `${history.summary.reused} reused from history` : "Generate a demo token to load"} tint="blue"/><Stat icon={<Workflow size={17}/>} label="Workspace status" value="Live" change="Ollama · Local inference" tint="amber"/></div>
          <div className="dashboard-grid"><div className="card query-card"><div className="card-head"><div><div className="card-title"><div className="ai-icon"><Sparkles size={15}/></div>Ask your data</div><div className="card-desc">Search across your connected systems using natural language.</div></div><span className="local-pill"><span/> LOCAL AI</span></div>
          <div className="demo-token-row"><input value={demoUser} onChange={e => setDemoUser(e.target.value)} placeholder="User ID"/><button className="soft-btn" onClick={createDemoToken} disabled={busy}><KeyRound size={14}/>{token ? "Refresh demo token" : "Generate demo token"}</button>{token && <span className="token-ok"><Check size={13}/> token ready</span>}</div>
            <div className="searchbox"><Search size={17}/><input value={question} onChange={e => setQuestion(e.target.value)} onKeyDown={e => e.key === "Enter" && search()} placeholder="Try: Show monthly revenue by region this year"/><button onClick={() => search()} disabled={busy}>{busy ? "Working…" : <ArrowUpRight size={17}/>}</button></div>
            <div className="suggestion-label">TRY ASKING</div><div className="suggestions"><button onClick={() => { setQuestion("Show the latest records"); search("Show the latest records"); }}>Show latest records <ArrowUpRight size={12}/></button><button onClick={() => { setQuestion("Summarize the data by category"); search("Summarize the data by category"); }}>Summarize by category <ArrowUpRight size={12}/></button><button onClick={() => { setQuestion("What changed this month?"); search("What changed this month?"); }}>What changed this month? <ArrowUpRight size={12}/></button></div>
            {answer && <div className="result">{rendererReady ? <div ref={reportRef} className="report-host"/> : <><div className="result-head"><b><Sparkles size={14}/> Answer</b><span>Source: {answer.sources?.join(", ")} · {answer.row_count ?? answer.rows?.length ?? 0} rows{answer.duration_ms ? ` · ${(answer.duration_ms / 1000).toFixed(1)} s` : ""}{answer.planner === "reused" ? " · reused from history" : ""}</span></div><p>{answer.answer}</p></>}{!rendererReady && answer.rows?.length ? <div className="table-wrap"><table><thead><tr>{fieldsOf(answer).map(f => <th key={f.key} className={f.type === "number" ? "num" : ""}>{f.label}</th>)}</tr></thead><tbody>{answer.rows.slice(0,50).map((r: any,i: number) => <tr key={i}>{fieldsOf(answer).map(f => <td key={f.key} className={f.type === "number" ? "num" : ""}>{formatCell(r[f.key], f)}</td>)}</tr>)}</tbody></table></div> : !rendererReady ? <p className="muted-line">No matching rows.</p> : null}{answer.search_id ? <div className="feedback-row">{feedbackSent[answer.search_id] ? <span>{feedbackSent[answer.search_id] > 0 ? "Thanks — this answer will be reused for the same question." : "Thanks — this answer won't be reused."}</span> : <><span>Was this helpful?</span><button className="small-outline" onClick={() => sendFeedback(answer.search_id, true)}><ThumbsUp size={13}/> Yes</button><button className="small-outline" onClick={() => sendFeedback(answer.search_id, false)}><ThumbsDown size={13}/> No</button></>}</div> : null}</div>}
          </div><div className="card setup-card"><div className="card-head"><div><div className="card-title">Get started</div><div className="card-desc">A few steps to bring your data to life.</div></div><span className="progress-label">{sources.length ? "2" : "1"} / 4</span></div><div className="progress-track"><span style={{width: `${sources.length ? 48 : 24}%`}}/></div><div className="steps"><Step n="01" title="Create workspace" done={!!workspace}/><Step n="02" title="Connect a data source" done={sources.length > 0} action={() => setModal("source")}/><Step n="03" title="Set access policies" done={policies.length > 0} action={() => setModal("policy")}/><Step n="04" title="Embed search widget" done={false} action={() => setTab("Embed")}/></div><button className="text-link" onClick={() => setTab("Embed")}>View integration guide <ArrowUpRight size={14}/></button></div></div>
          <div className="bottom-grid"><div className="card sources-card"><div className="section-head"><div><div className="card-title">Your data sources</div><div className="card-desc">Systems connected to this workspace.</div></div><button className="small-outline" onClick={() => setModal("source")}><Plus size={14}/> Add source</button></div>{sources.length ? sources.map(s => <div className="source-row" key={s.id}><div className={`source-logo ${s.kind}`}>{s.kind === "mysql" ? <Database size={16}/> : <Braces size={16}/>}</div><div className="source-info"><b>{s.name}</b><small>{s.kind === "mysql" ? `${(s.config.tables || []).join(", ") || "MySQL database"}` : `${s.config.base_url}${s.config.path || ""}`}</small></div><span className="connected"><i/>Connected</span><button className="dots">···</button></div>) : <div className="empty-source"><div className="empty-icon"><Database size={18}/></div><div><b>No data sources yet</b><small>Connect a database or API to start asking questions.</small></div><button className="text-link" onClick={() => setModal("source")}>Connect <ArrowUpRight size={13}/></button></div>}<div className="source-foot"><span><span className="status-dot"/> {sources.length} source{sources.length === 1 ? "" : "s"} active</span><button onClick={() => setTab("Data sources")}>Manage sources <ArrowUpRight size={13}/></button></div></div>
          <div className="card activity-card"><div className="section-head"><div><div className="card-title">Recent activity</div><div className="card-desc">A live look at your workspace.</div></div><button className="small-outline" onClick={() => setNotice("Activity is recorded by the backend audit log.")}>View log <ArrowUpRight size={13}/></button></div><div className="activity-empty"><div className="activity-art"><div className="art-ring ring1"/><div className="art-ring ring2"/><div className="art-spark"><Sparkles size={18}/></div></div><b>Quiet for now</b><span>Your workspace activity will show up here.</span></div></div></div>
        </>}
        {tab === "Data sources" && <Panel title="Data sources" subtitle="Configure the APIs and databases QueryPilot can search." action={<button className="primary-btn" onClick={() => setModal("source")}><Plus size={16}/> Add source</button>}><div className="source-list">{sources.length ? sources.map(s=><div className="source-row" key={s.id}><div className={`source-logo ${s.kind}`}>{s.kind === "mysql" ? <Database size={16}/> : <Braces size={16}/>}</div><div className="source-info"><b>{s.name}</b><small>{s.kind === "api" ? `${s.config.base_url}${s.config.path || ""}` : `${s.kind.toUpperCase()} · ${(s.config.tables || []).join(", ")}`}</small></div><span className="connected"><i/>Enabled</span><button className="small-outline" onClick={() => { setEditingSource(s); setModal("edit-source"); }}>Edit</button></div>) : <div className="empty-panel"><Database/><b>No sources configured</b><span>Add a database or API to start.</span><button className="primary-btn" onClick={() => setModal("source")}><Plus size={15}/> Add source</button></div>}</div><div className="info-note"><LockKeyhole size={15}/> Use read-only database credentials. API sources are restricted to HTTPS and public hosts.</div></Panel>}
        {tab === "Observed APIs" && <Panel title="Observed APIs" subtitle="Routes the frontend monitor has seen. Exercise your app to discover more routes." action={<button className="small-outline" onClick={() => workspace && loadWorkspace(workspace)}><Activity size={14}/> Refresh</button>}><div className="info-note"><LockKeyhole size={15}/> AiPlugin collects method, host/path, status, duration, and time only. It does not collect authorization headers, request bodies, or passwords. Observed routes are not enabled for search until an admin reviews them.</div><div className="observed-table"><div className="observed-head"><span>METHOD</span><span>ENDPOINT</span><span>REQUESTS</span><span>LAST STATUS</span><span>AVG TIME</span></div>{observed.length ? observed.map((item:any,index:number)=><div className="observed-row" key={`${item.method}:${item.route}:${index}`}><span className={`method ${item.method.toLowerCase()}`}>{item.method}</span><code>{item.route}</code><span>{item.request_count}</span><span>{item.last_status ?? "—"}</span><span>{item.avg_duration_ms} ms</span></div>) : <div className="empty-panel"><Activity/><b>No API calls observed yet</b><span>Install the single embed script and use your app. Routes appear as requests happen.</span></div>}</div></Panel>}        {tab === "Access control" && <Panel title="Access control" subtitle="Map host application roles to the data sources they can query." action={<button className="primary-btn" onClick={() => setModal("policy")}><Plus size={16}/> Add policy</button>}><div className="policy-list">{policies.length ? policies.map((p:any)=><div className="policy-row" key={p.role}><div className="policy-icon"><ShieldCheck size={18}/></div><div className="source-info"><b>{p.role}</b><small>{p.allowed_source_ids?.length || 0} source(s) · Reports: {(p.allowed_reports || []).join(", ")}</small></div><span className="policy-state">Active</span></div>) : <div className="empty-panel"><ShieldCheck/><b>No policies configured</b><span>Search is denied until a role has an explicit source grant.</span><button className="primary-btn" onClick={() => setModal("policy")}><Plus size={15}/> Add policy</button></div>}</div><div className="info-note"><LockKeyhole size={15}/> Policies are enforced by the backend using verified short-lived user tokens.</div></Panel>}
        {tab === "Pages" && <Panel title="App pages" subtitle={"Pages users can open by asking, e.g. “open loan request page”. Learned from the menu links on each page where the widget is used."} action={<button className="small-outline" onClick={() => workspace && loadWorkspace(workspace)}><Activity size={14}/> Refresh</button>}>
          <div className="info-note"><LockKeyhole size={15}/> A user is only offered pages that someone with one of their roles had in their menu. Logout and delete links are never learned. Opening a page grants nothing: your app still checks access.</div>
          {pages.length ? <div className="table-wrap history-table"><table><thead><tr><th>Page</th><th>Path</th><th>Learned from</th><th>Roles</th><th>Status</th></tr></thead><tbody>{pages.map(p => <tr key={p.id}><td>{p.label}</td><td><code>{p.path}</code></td><td>{p.source === "manual" ? "Added by admin" : p.source === "menu" ? "Menu link" : "Visited page"}</td><td>{p.roles.length ? p.roles.map(r => r === "*no-role*" ? "(no role)" : r).join(", ") : "Everyone"}</td><td><button className="small-outline" onClick={() => savePage("PUT", `/${p.id}`, { enabled: !p.enabled })}>{p.enabled ? "Enabled" : "Hidden"}</button></td></tr>)}</tbody></table></div> : <div className="empty-panel"><Compass/><b>No pages learned yet</b><span>Pages appear after someone asks the assistant a question from a page with a menu.</span></div>}
          <form className="form-row" onSubmit={e => { e.preventDefault(); const f = new FormData(e.currentTarget); savePage("POST", "", { label: f.get("label"), path: f.get("path"), roles: String(f.get("roles") || "").split(",").map(v => v.trim()).filter(Boolean) }); e.currentTarget.reset(); }}><label>Page name<input name="label" required placeholder="Loan Request"/></label><label>Path<input name="path" required placeholder="/hr/loan-requests"/></label><label>Roles <span className="optional">(blank = everyone)</span><input name="roles" placeholder="hr-officer, admin"/></label><button className="primary-btn" disabled={busy}><Plus size={15}/> Add page</button></form>
        </Panel>}
        {tab === "Learning" && <Panel title="Learning" subtitle="Every search is remembered with the plan that answered it. Repeated questions reuse a working plan instantly; similar ones guide the model." action={<div className="top-actions"><button className="small-outline" onClick={loadHistory} disabled={!adminToken}><Activity size={14}/> Refresh</button><button className="primary-btn" onClick={downloadTrainingData} disabled={!adminToken}><Download size={15}/> Training data (.jsonl)</button></div>}>{!history ? <div className="empty-panel"><History/><b>Loading history…</b></div> : <><div className="stats-grid"><Stat icon={<Search size={17}/>} label="Searches" value={String(history.summary.searches)} change={`${history.summary.failed} failed`} tint="violet"/><Stat icon={<Check size={17}/>} label="Answered" value={String(history.summary.succeeded)} change={`${history.summary.reused} reused instantly`} tint="mint"/><Stat icon={<ThumbsUp size={17}/>} label="Marked helpful" value={String(history.summary.helpful)} change="Preferred as examples" tint="blue"/><Stat icon={<ThumbsDown size={17}/>} label="Marked not helpful" value={String(history.summary.not_helpful)} change="Never reused" tint="amber"/></div>{history.searches.length ? <div className="table-wrap history-table"><table><thead><tr><th>Question</th><th>Result</th><th>Table</th><th className="num">Rows</th><th className="num">Time</th><th>Feedback</th><th>When</th></tr></thead><tbody>{history.searches.map((s: any) => <tr key={s.id}><td title={s.question}>{s.question}</td><td title={s.error || ""}>{s.status === "ok" ? (s.planner === "reused" ? "Reused" : "Answered") : "Failed"}</td><td>{s.table || "—"}</td><td className="num">{s.row_count ?? "—"}</td><td className="num">{(s.duration_ms / 1000).toFixed(1)} s</td><td>{s.feedback === 1 ? "👍" : s.feedback === -1 ? "👎" : "—"}</td><td>{s.created_at ? new Date(s.created_at + "Z").toLocaleString() : "—"}</td></tr>)}</tbody></table></div> : <div className="empty-panel"><History/><b>No searches yet</b><span>Ask a question on the Overview page or from the embedded widget.</span></div>}<div className="info-note"><LockKeyhole size={15}/> Stores questions, plans and outcomes only — never result rows. Kept for {history.retention_days > 0 ? `${history.retention_days} days` : "ever"} (SEARCH_LOG_RETENTION_DAYS); turn off with SEARCH_LEARNING_ENABLED=false.</div></>}</Panel>}
        {tab === "Rules" && <Panel bare title="Validation rules" subtitle="What the assistant must respect on every search: conditions, limits, hidden columns, row access and value checks."><RulesPanel api={API} workspace={workspace} token={adminToken} sources={sources} onToken={() => signOut("Your session ended. Sign in again.")} onNotice={setNotice}/></Panel>}
        {tab === "Documents" && <Panel bare title="Document training" subtitle="Upload glossaries and business notes so questions can use your organization's own words."><DocumentsPanel api={API} workspace={workspace} token={adminToken} sources={sources} onToken={() => signOut("Your session ended. Sign in again.")} onNotice={setNotice}/></Panel>}
        {tab === "Learned reports" && <Panel bare title="Learned reports" subtitle="Reports your app runs, learned from real use. Approve one to answer questions with the same call, options and headers."><LearnedReportsPanel api={API} workspace={workspace} token={adminToken} sources={sources} onToken={() => signOut("Your session ended. Sign in again.")} onNotice={setNotice}/></Panel>}
        {tab === "Security" && <Panel bare title="Security" subtitle="Server keys for your app's token route, the production checklist and the audit log."><SecurityPanel api={API} address={apiAddress()} workspace={workspace} token={adminToken} onNotice={setNotice}/></Panel>}
        {tab === "Embed" && <Panel title="Integrate AiPlugin" subtitle="Add request monitoring and a user-aware search widget to your application." action={<span className="local-pill"><span/> VERSION 1</span>}><EmbedGuide workspace={workspace} onToken={createDemoToken} token={token}/></Panel>}
      </div>
      <footer><span>QueryPilot <b>·</b> AI data layer</span><span><i className="status-dot"/> All systems operational</span><span>Built for your data, kept in your control.</span></footer>
    </section>
    {modal && <Modal title={modal === "workspace" ? "Create workspace" : modal === "source" ? "Connect an API or database" : modal === "edit-source" ? `Edit ${editingSource?.name || "data source"}` : "Configure user access"} onClose={() => { setModal(null); setEditingSource(null); }}>{modal === "workspace" ? <form onSubmit={e => {e.preventDefault(); createWorkspace(String(new FormData(e.currentTarget).get("name")));}}><label>Workspace name<input name="name" required minLength={2} placeholder="Acme Analytics"/></label><div className="modal-actions"><button type="button" className="small-outline" onClick={() => setModal(null)}>Cancel</button><button className="primary-btn" disabled={busy}>{busy ? "Creating…" : "Create workspace"}</button></div></form> : modal === "source" ? <SourceForm busy={busy} onSubmit={createSource} onDiscover={discoverApi} onSaveDiscovered={saveDiscoveredApi}/> : modal === "edit-source" && editingSource ? <EditSourceForm source={editingSource} busy={busy} onSubmit={updateSource} onCancel={() => { setModal(null); setEditingSource(null); }}/> : <PolicyForm sources={sources} busy={busy} onSubmit={savePolicy}/>}</Modal>}
  </main>;
}

function Stat({icon,label,value,change,tint}:any){return <div className="stat-card"><div className={`stat-icon ${tint}`}>{icon}</div><div className="stat-label">{label}</div><div className="stat-value">{value}</div><div className="stat-change"><span className="tiny-dot"/>{change}</div></div>}
function Step({n,title,done,action}:any){return <button className="step" onClick={action}><span className={`step-num ${done ? "done" : ""}`}>{done ? <Check size={13}/> : n}</span><span>{title}</span>{done && <Check className="step-check" size={14}/>}</button>}
function Panel({title,subtitle,action,children,bare}:any){return <><div className="page-title-row"><div><div className="eyebrow"><span className="green-mark"/> WORKSPACE SETTINGS</div><h1>{title}</h1><p className="subtitle">{subtitle}</p></div>{action}</div>{bare ? children : <div className="card panel-card">{children}</div>}</>}
function Modal({title,onClose,children}:any){return <div className="modal-backdrop" onMouseDown={e=>e.target===e.currentTarget&&onClose()}><div className="modal"><div className="modal-head"><div><b>{title}</b><small>Configure your QueryPilot workspace.</small></div><button onClick={onClose}><X size={18}/></button></div>{children}</div></div>}
function EditSourceForm({source,busy,onSubmit,onCancel}:any){
  const parseOracle = () => { try { const u = new URL(source.config.url); return { user: decodeURIComponent(u.username), host: u.hostname, port: u.port || "1521", service: decodeURIComponent(u.searchParams.get("service_name") || u.pathname.replace(/^\//, "")) }; } catch { return { user: "", host: "", port: "1521", service: "" }; } };
  const oracle = parseOracle();
  return <form onSubmit={e=>{e.preventDefault();onSubmit(e.currentTarget);}}><label>Source name<input name="name" required minLength={2} defaultValue={source.name}/></label>{source.kind === "api" ? <><label>API base URL<input name="base_url" type="url" required defaultValue={source.config.base_url}/></label><div className="form-row"><label>Path<input name="path" defaultValue={source.config.path || "/"}/></label><label>Method<select name="method" defaultValue={source.config.method || "GET"}><option>GET</option><option>POST</option></select></label></div><label>Results key<input name="results_key" defaultValue={source.config.results_key || "results"}/></label></> : <>{source.kind === "oracle" ? <><div className="form-row"><label>Oracle host<input name="oracle_host" required defaultValue={oracle.host}/></label><label>Port<input name="oracle_port" type="number" min="1" max="65535" required defaultValue={oracle.port}/></label></div><div className="form-row"><label>Oracle username<input name="oracle_user" required defaultValue={oracle.user}/></label><label>Service name<input name="oracle_service" required defaultValue={oracle.service}/></label></div></> : <label>SQLAlchemy connection URL<input name="url" required defaultValue={source.config.url}/><small>Keep the password out of this URL.</small></label>}<label>Allowlisted tables<input name="tables" required defaultValue={(source.config.tables || []).join(", ")}/><small>Comma-separated table names.</small></label></>}<label>{source.kind === "api" ? "API bearer token" : "Database password"}<input name="credential" type="password" autoComplete="new-password" placeholder="Leave blank to keep the saved password"/></label><div className="warning-note"><LockKeyhole size={15}/> The password stays encrypted. To replace it, enter a new value here.</div><div className="modal-actions"><button type="button" className="small-outline" onClick={onCancel}>Cancel</button><button className="primary-btn" disabled={busy}>{busy?"Saving…":"Save changes"}</button></div></form>;
}
function SourceForm({busy,onSubmit,onDiscover,onSaveDiscovered}:any){const [kind,setKind]=useState("api");const [dbKind,setDbKind]=useState("mysql");const [discovery,setDiscovery]=useState<any>(null);const [selected,setSelected]=useState<Record<string,boolean>>({});const [error,setError]=useState("");const [base,setBase]=useState("");const [credential,setCredential]=useState("");const [authMode,setAuthMode]=useState("service");const [forwardUser,setForwardUser]=useState(false);const [forwardRoles,setForwardRoles]=useState(false);const [name,setName]=useState("Application API");const placeholders:any={mysql:"mysql+pymysql://user@db-host:3306/database",sqlserver:"mssql+pyodbc://user@db-host/database?driver=ODBC+Driver+18+for+SQL+Server",oracle:"oracle+oracledb://user@db-host:1521/?service_name=service"};return <div><div className="setup-tabs"><button className={kind==="api"?"selected":""} onClick={()=>setKind("api")}><Braces size={14}/> API discovery</button><button className={kind==="database"?"selected":""} onClick={()=>setKind("database")}><Database size={14}/> SQL databases</button></div>{kind==="api"?<div className="discovery-form"><label>API base URL<input value={base} onChange={e=>setBase(e.target.value)} type="url" placeholder="http://localhost:5173 or https://api.example.com"/></label><div className="inline-empty">HTTP is enabled for localhost testing only. Use HTTPS for remote APIs.</div><label>API bearer token <span className="optional">(optional)</span><input type="password" value={credential} onChange={e=>setCredential(e.target.value)} autoComplete="new-password"/></label><button className="soft-btn discover-btn" disabled={busy||!base} onClick={async()=>{setError("");try{const result=await onDiscover(base,credential);setDiscovery(result);setSelected(Object.fromEntries(result.endpoints.map((ep:any)=>[`${ep.method}:${ep.path}`,ep.method==="GET"])));setName(result.title||"Application API");}catch(e:any){setError(e.message);}}}><ScanSearch size={15}/>{busy?"Discovering…":"Discover endpoints"}</button>{error&&<div className="inline-error">{error}</div>}{discovery&&<><div className="discovery-summary"><b>{discovery.title}</b><span>{discovery.endpoints.length} found · select endpoints</span></div><label>Connection name<input value={name} onChange={e=>setName(e.target.value)}/></label><div className="endpoint-list">{discovery.endpoints.map((ep:any)=><label className="endpoint-item" key={`${ep.method}:${ep.path}`}><input type="checkbox" checked={!!selected[`${ep.method}:${ep.path}`]} onChange={e=>setSelected({...selected,[`${ep.method}:${ep.path}`]:e.target.checked})}/><span className={`method ${ep.method.toLowerCase()}`}>{ep.method}</span><span className="endpoint-detail"><b>{ep.name}</b><code>{ep.path}</code>{ep.description&&<small>{ep.description}</small>}</span></label>)}</div><label>API authentication<select value={authMode} onChange={e=>setAuthMode(e.target.value)}><option value="service">Shared service token</option><option value="user_token">User token from signed host token</option></select><small>User token mode expects the host backend to include api_tokens keyed by this AiPlugin source ID.</small></label><label className="check-row"><input type="checkbox" checked={forwardUser} onChange={e=>setForwardUser(e.target.checked)}/><span>Send verified user ID as X-User-ID</span></label><label className="check-row"><input type="checkbox" checked={forwardRoles} onChange={e=>setForwardRoles(e.target.checked)}/><span>Send verified roles as X-User-Roles</span></label><button className="primary-btn wide-btn" disabled={busy||!Object.values(selected).some(Boolean)} onClick={()=>onSaveDiscovered(name,base,credential,discovery.endpoints.filter((ep:any)=>selected[`${ep.method}:${ep.path}`]),{auth_mode:authMode,forward_user_id:forwardUser,forward_roles:forwardRoles})}><Check size={15}/>Save approved endpoints</button></>}</div>:<form onSubmit={e=>{e.preventDefault();const f=e.currentTarget;const fd=new FormData(f);fd.set("kind",dbKind);const hidden=f.querySelector('[name="kind"]') as HTMLInputElement|null;if(hidden)hidden.value=dbKind;onSubmit(f);}}><label>Database type<select value={dbKind} onChange={e=>setDbKind(e.target.value)}><option value="mysql">MySQL</option><option value="sqlserver">Microsoft SQL Server</option><option value="oracle">Oracle Database</option></select></label><input type="hidden" name="kind" value={dbKind}/><label>Source name<input name="name" required placeholder="Reporting database"/></label>{dbKind === "oracle" ? <><div className="form-row"><label>Oracle host<input name="oracle_host" required placeholder="db.example.com"/></label><label>Port<input name="oracle_port" type="number" min="1" max="65535" defaultValue="1521" required/></label></div><div className="form-row"><label>Oracle username<input name="oracle_user" required placeholder="Database username"/></label><label>Service name<input name="oracle_service" required placeholder="ORCLPDB1"/></label></div></> : <label>SQLAlchemy connection URL<input name="url" required placeholder={placeholders[dbKind]}/><small>Put password in the password field; keep it out of this URL.</small></label>}<label>Allowlisted tables<input name="tables" required placeholder="orders, customers, products"/><small>Comma-separated table names; use table names without schema prefixes.</small></label><label>Database password<input name="credential" type="password" autoComplete="new-password"/></label><div className="warning-note"><LockKeyhole size={15}/> Install the matching driver and use a read-only database account.</div><div className="modal-actions"><button type="button" className="small-outline" onClick={()=>document.querySelector(".modal-backdrop")?.dispatchEvent(new MouseEvent("mousedown",{bubbles:true}))}>Cancel</button><button className="primary-btn" disabled={busy}>{busy?"Saving…":"Connect database"}</button></div></form>}</div>}function PolicyForm({sources,busy,onSubmit}:any){return <form onSubmit={e=>{e.preventDefault();onSubmit(e.currentTarget);}}><label>Host application role<input name="role" required placeholder="analyst"/></label><div className="field-title">Allowed data sources</div>{sources.length?sources.map((s:Source)=><label className="check-row" key={s.id}><input type="checkbox" name={`source-${s.id}`}/><span>{s.name}<small>{s.kind.toUpperCase()}</small></span></label>):<div className="inline-empty">Add a data source first.</div>}<div className="field-title">Report formats in the widget</div><div className="report-formats">{REPORT_FORMATS.map(([key,label])=><label className="check-row" key={key}><input type="checkbox" name={`report-${key}`} defaultChecked/><span>{label}</span></label>)}</div><div className="user-map"><div><Users size={15}/><b>Optional user attribute rule</b></div><p>Match a verified claim from your host app, such as team or region.</p><div className="form-row"><label>Claim name<input name="attribute_key" placeholder="department"/></label><label>Required value<input name="attribute_value" placeholder="sales"/></label></div></div><div className="warning-note"><ShieldCheck size={15}/> User ID, roles, and attributes must come from a verified host-app token. Never trust browser form values as identity.</div><div className="modal-actions"><button type="button" className="small-outline" onClick={()=>document.querySelector(".modal-backdrop")?.dispatchEvent(new MouseEvent("mousedown",{bubbles:true}))}>Cancel</button><button className="primary-btn" disabled={busy||!sources.length}>{busy?"Saving…":"Save policy"}</button></div></form>}
function EmbedGuide({workspace}:any){const [copied,setCopied]=useState(false);const host=typeof window!=="undefined"?window.location.origin:"http://localhost:3000";const code=`<script src="${host}/embed/v1.js"
  data-api="${apiAddress()}"
  data-workspace="${workspace?.public_id||"WORKSPACE_PUBLIC_ID"}"
  data-token-url="/api/aiplugin/token"
  data-learn="true"
  data-monitor="true"></script>`;return <div className="embed-content"><div className="guide-intro"><div className="guide-intro-icon"><Activity size={18}/></div><div><b>One script: search bot, report learning and request monitor</b><span>The bot opens from the bottom-right. Your app's token route (Security tab) turns each signed-in user into a 10-minute token; <code>data-learn</code> learns your app's reports for approval.</span></div></div><div className="single-embed"><pre>{code}</pre><button className="primary-btn" onClick={()=>{navigator.clipboard.writeText(code);setCopied(true);setTimeout(()=>setCopied(false),1600)}}>{copied?<Check size={15}/>:<Code2 size={15}/>} {copied?"Copied":"Copy one embed script"}</button></div><div className="info-note"><LockKeyhole size={15}/> Local test without a token route: replace data-token-url with data-demo="true". Demo tokens only work in development; production requires a server key.</div><div className="info-note"><Code2 size={15}/> To show results inside your own page, add data-results-target="#your-element". Your code can also call AiPlugin.search(question) and listen for the aiplugin:result event (see docs/host-integration.md).</div></div>}





