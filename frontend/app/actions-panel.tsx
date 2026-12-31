"use client";
import { useEffect, useState } from "react";
import { Check, ChevronDown, ChevronRight, EyeOff, KeyRound, Play, RotateCcw, Search, ShieldCheck, Trash2, Wand2 } from "lucide-react";

type Props = { api: string; workspace: { public_id: string } | null; token: string; sources: any[]; onToken: () => void; onNotice: (text: string) => void };
type Param = { name: string; location: string; label: string; type: string; format: string; role: string; required: boolean; fixed: boolean; from_page: boolean; default: string; choices: string[][]; json_type: string; ask?: boolean };
type Field = { key: string; label: string; type: string; group: string; show: boolean };
type Config = { params: Param[]; fields: Field[]; rows_path: string; roles: string[]; keywords: string[]; description: string };

const TYPES = [["date", "Date"], ["month", "Month"], ["year", "Year"], ["enum", "List"], ["number", "Number"], ["text", "Text"], ["boolean", "Yes/no"]];
const DATE_FORMATS = ["YYYY-MM-DD", "DD/MM/YYYY", "MM/DD/YYYY", "DD-MM-YYYY", "MM-DD-YYYY", "DD.MM.YYYY", "YYYY/MM/DD", "DD-MMM-YYYY", "YYYYMMDD", "YYYY-MM-DDTHH:mm:ss"];
const MONTH_FORMATS = ["YYYY-MM", "MM/YYYY", "MM-YYYY"];
const STATUS: Record<string, string> = { pending: "Waiting for review", approved: "In use", ignored: "Ignored" };

async function call(api: string, token: string, path: string, method = "GET", body?: unknown) {
  const res = await fetch(`${api}${path}`, { method, headers: { Authorization: `Bearer ${token}`, ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) throw new Error("Your session ended. Sign in again.");
  if (!res.ok) {
    const detail = Array.isArray(data.detail) ? data.detail.map((d: any) => `${(d.loc || []).slice(1).join(" › ")}: ${d.msg}`).join("; ") : data.detail;
    throw new Error(detail || `Request failed (${res.status})`);
  }
  return data;
}

const list = (text: string) => text.split(",").map(s => s.trim()).filter(Boolean);
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const when = (iso: string | null) => iso ? new Date(iso + "Z").toLocaleString() : "—";

/** The table as the host page drew it (header rows with their spans). */
function LayoutPreview({ headers }: { headers: { text: string; span?: number; rows?: number }[][] }) {
  if (!headers?.length) return <div className="inline-empty">The page's table was not found when this report loaded; columns use the response's names.</div>;
  return <table className="qp-layout"><thead>{headers.map((row, r) => <tr key={r}>{row.map((cell, c) => <th key={c} colSpan={cell.span || 1} rowSpan={cell.rows || 1}>{cell.text || "—"}</th>)}</tr>)}</thead></table>;
}

function Editor({ action, sources, onSave, onReset }: { action: any; sources: any[]; onSave: (body: any) => Promise<void>; onReset: () => void }) {
  const [config, setConfig] = useState<Config>(action.config);
  const [name, setName] = useState(action.name);
  const [mode, setMode] = useState(action.mode);
  const [sourceId, setSourceId] = useState<number | null>(action.source_id);
  const [roles, setRoles] = useState((action.config.roles || []).join(", "));
  const [keywords, setKeywords] = useState((action.config.keywords || []).join(", "));
  const [choiceText, setChoiceText] = useState<Record<string, string>>({});
  const [forget, setForget] = useState(false);
  const [busy, setBusy] = useState(false);
  const apiSources = sources.filter(s => s.kind === "api");
  const examples: Record<string, any> = Object.fromEntries((action.learned.params || []).map((p: any) => [p.name, p]));
  const setParam = (i: number, patch: Partial<Param>) => setConfig({ ...config, params: config.params.map((p, j) => j === i ? { ...p, ...patch } : p) });
  const setField = (i: number, patch: Partial<Field>) => setConfig({ ...config, fields: config.fields.map((f, j) => j === i ? { ...f, ...patch } : f) });
  const choicesOf = (p: Param) => choiceText[p.name] ?? p.choices.map(([v, l]) => v === l ? v : `${v} = ${l}`).join("\n");

  async function save(status: string) {
    setBusy(true);
    try {
      const params = config.params.map(p => ({ ...p, choices: p.type !== "enum" ? p.choices : choicesOf(p).split("\n").map(line => line.trim()).filter(Boolean)
        .map(line => { const [v, ...rest] = line.split("="); const value = v.trim(); return [value, rest.join("=").trim() || value]; }) }));
      await onSave({ status, name: name.trim() || action.name, description: config.description || "", mode, source_id: mode === "server" ? sourceId : null,
        roles: list(roles), keywords: list(keywords), rows_path: config.rows_path || "", params, fields: config.fields, forget_learning: forget });
    } finally { setBusy(false); }
  }

  return <div className="qp-report-editor">
    <div className="qp-grid3">
      <label className="qp-field">Report name<input value={name} maxLength={160} onChange={e => setName(e.target.value)}/><small>People can ask for it by this name.</small></label>
      <label className="qp-field">Other words for it<input value={keywords} onChange={e => setKeywords(e.target.value)} placeholder="sales report, invoice list"/><small>Comma separated. Glossary terms also count.</small></label>
      <label className="qp-field">Roles that may use it<input value={roles} onChange={e => setRoles(e.target.value)} placeholder="everyone"/><small>Learned: {action.learned.roles.join(", ") || "—"}. Empty means everyone.</small></label>
    </div>
    <label className="qp-field">Description (optional)<input value={config.description || ""} maxLength={1000} onChange={e => setConfig({ ...config, description: e.target.value })} placeholder="Invoices with net and VAT per branch"/></label>

    <h4>How it runs</h4>
    <div className="qp-options" role="radiogroup" aria-label="How the report runs">
      <label className={`qp-option ${mode === "browser" ? "selected" : ""}`}><input type="radio" checked={mode === "browser"} onChange={() => setMode("browser")}/><span><b>In the app, as the user (recommended)</b><small>The widget makes the same call with the user's own sign-in, so the app checks access as it always does. Works with cookie sessions.</small></span></label>
      <label className={`qp-option ${mode === "server" ? "selected" : ""}`}><input type="radio" checked={mode === "server"} onChange={() => setMode("server")}/><span><b>From the server, through an API source</b><small>The backend calls it with the source's credential. Only roles whose policy grants that source can use it.</small></span></label>
    </div>
    {mode === "server" && <label className="qp-field">API source<select value={sourceId ?? ""} onChange={e => setSourceId(e.target.value ? Number(e.target.value) : null)}><option value="">Choose…</option>{apiSources.map(s => <option key={s.id} value={s.id}>{s.name} ({s.config?.base_url})</option>)}</select><small>{apiSources.length ? "Its base URL should be the app's address, e.g. https://erp.example.com." : "Add an API source in Data sources first."}</small></label>}

    <h4>Options <small className="qp-muted">— filled from the question, or the default; users can change them above the result</small></h4>
    <table className="qp-table qp-report-params"><thead><tr><th>Option</th><th>Label</th><th>Type</th><th>Format / range</th><th>Default</th><th title="When the question does not say, show the options and wait for the user">Ask</th><th>Required</th><th>Fixed</th><th>Seen</th></tr></thead><tbody>
      {config.params.map((p, i) => <tr key={p.name} className={p.fixed ? "qp-fixed" : ""}>
        <td><code>{p.name}</code><small className="qp-muted"> {p.location}</small>{p.from_page && <small className="qp-muted"><br/>read from the page each time</small>}</td>
        <td><input value={p.label} maxLength={120} onChange={e => setParam(i, { label: e.target.value })} aria-label={`Label of ${p.name}`} disabled={p.from_page}/></td>
        <td><select value={p.type} onChange={e => setParam(i, { type: e.target.value })} aria-label={`Type of ${p.name}`} disabled={p.from_page}>{TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
          {p.type === "enum" && !p.fixed && <textarea rows={3} value={choicesOf(p)} onChange={e => setChoiceText({ ...choiceText, [p.name]: e.target.value })} aria-label={`Choices of ${p.name}`} placeholder={"1 = Dhaka\n2 = Chattogram"}/>}</td>
        <td>{p.type === "date" || p.type === "month" ? <>
          <select value={p.format} onChange={e => setParam(i, { format: e.target.value })} aria-label={`Format of ${p.name}`}>{(p.type === "date" ? DATE_FORMATS : MONTH_FORMATS).map(f => <option key={f} value={f}>{f}</option>)}</select>
          <select value={p.role} onChange={e => setParam(i, { role: e.target.value })} aria-label={`Range part of ${p.name}`}><option value="">Single date</option><option value="start">Range start</option><option value="end">Range end</option></select>
        </> : <span className="qp-muted">—</span>}</td>
        <td><input value={p.default} maxLength={200} onChange={e => setParam(i, { default: e.target.value })} aria-label={`Default of ${p.name}`} disabled={p.from_page}
          placeholder={p.type === "date" ? "today, start_of_month, days:-30" : p.type === "enum" ? "a value from the list" : ""}/></td>
        <td><input type="checkbox" checked={!!p.ask} onChange={e => setParam(i, { ask: e.target.checked })} aria-label={`Ask for ${p.name} when the question does not say`} disabled={p.from_page || p.fixed}/></td>
        <td><input type="checkbox" checked={p.required} onChange={e => setParam(i, { required: e.target.checked })} aria-label={`${p.name} is required`} disabled={p.from_page}/></td>
        <td><input type="checkbox" checked={p.fixed} onChange={e => setParam(i, { fixed: e.target.checked })} aria-label={`${p.name} is always sent as its default`} disabled={p.from_page}/></td>
        <td><small>{examples[p.name]?.seen ?? 0}×</small>{(examples[p.name]?.examples || []).length > 0 && <small className="qp-muted"><br/>{examples[p.name].examples.slice(0, 3).join(", ")}</small>}</td>
      </tr>)}
    </tbody></table>
    <p className="qp-help">Date defaults: <code>today</code>, <code>start_of_month</code>, <code>end_of_month</code>, <code>start_of_last_month</code>, <code>end_of_last_month</code>, <code>start_of_year</code>, <code>end_of_year</code>, <code>days:-30</code>, or a date. Fixed options are always sent as their default and are not shown to users. <b>Ask</b>: when the question does not say (“which branch?”), the user sees the options, filled with the default, and presses Run; nothing is guessed. Suggested for list and text options with no clear habit.</p>

    <h4>Learned from questions <small className="qp-muted">— runs that worked, reports people picked, and 👍 / 👎</small></h4>
    {(action.learned.phrases || []).length > 0 ? <p className="qp-chips">{action.learned.phrases.map((w: string) => <span key={w} className="qp-chip">{w}</span>)}</p> : <p className="qp-muted">Nothing yet. When people run this report from questions, their words help it match next time.</p>}
    <p className="qp-muted">{plural(action.learned.runs || 0, "run")} · {plural(action.learned.questions || 0, "question")} remembered · {action.learned.rejected || 0} marked not helpful (never answered with this report again)</p>
    <label className="qp-check"><input type="checkbox" checked={forget} onChange={e => setForget(e.target.checked)}/> Forget what was learned from questions when I save</label>

    <h4>Columns <small className="qp-muted">— as the app's page showed them</small></h4>
    <LayoutPreview headers={action.learned.layout.headers}/>
    <table className="qp-table"><thead><tr><th>Response key</th><th>Label</th><th>Header group</th><th>Type</th><th>Show</th></tr></thead><tbody>
      {config.fields.map((f, i) => <tr key={f.key} className={f.show ? "" : "qp-fixed"}>
        <td><code>{f.key}</code></td>
        <td><input value={f.label} maxLength={120} onChange={e => setField(i, { label: e.target.value })} aria-label={`Label of ${f.key}`}/></td>
        <td><input value={f.group} maxLength={120} onChange={e => setField(i, { group: e.target.value })} aria-label={`Header group of ${f.key}`} placeholder="—"/></td>
        <td><select value={f.type} onChange={e => setField(i, { type: e.target.value })} aria-label={`Type of ${f.key}`}><option value="text">Text</option><option value="number">Number</option><option value="date">Date</option></select></td>
        <td><input type="checkbox" checked={f.show} onChange={e => setField(i, { show: e.target.checked })} aria-label={`Show ${f.key}`}/></td>
      </tr>)}
    </tbody></table>
    <label className="qp-field qp-narrow">Rows in the response at<input value={config.rows_path} onChange={e => setConfig({ ...config, rows_path: e.target.value })} placeholder="data.items"/><small>Empty when the response is the list itself.</small></label>

    <div className="qp-save-row">
      <button className="small-outline" onClick={onReset} disabled={busy}><RotateCcw size={13}/> Reset to what was learned</button>
      <div className="qp-save-actions">
        {action.status !== "ignored" && <button className="small-outline" onClick={() => save("ignored")} disabled={busy}><EyeOff size={13}/> Ignore</button>}
        {action.status === "approved" && <button className="small-outline" onClick={() => save("pending")} disabled={busy}>Stop using</button>}
        <button className="primary-btn" onClick={() => save("approved")} disabled={busy}><Check size={15}/>{action.status === "approved" ? "Save changes" : "Approve and use"}</button>
      </div>
    </div>
  </div>;
}

export function LearnedReportsPanel({ api, workspace, token, sources, onToken, onNotice }: Props) {
  const [actions, setActions] = useState<any[]>([]);
  const [learning, setLearning] = useState(true);
  const [open, setOpen] = useState<number | null>(null);
  const [resets, setResets] = useState<Record<number, number>>({});
  const [question, setQuestion] = useState("");
  const [tested, setTested] = useState<any | null>(null);
  const base = workspace ? `/api/workspaces/${workspace.public_id}` : "";

  async function load() {
    if (!workspace || !token) return;
    try { const data = await call(api, token, `${base}/actions`); setActions(data.actions); setLearning(data.learning); } catch (e: any) { onNotice(e.message); }
  }
  useEffect(() => { load(); }, [workspace?.public_id, token]);
  if (!token) return <div className="empty-panel"><KeyRound/><b>Sign in required</b><span>Learned reports are admin settings.</span><button className="primary-btn" onClick={onToken}><KeyRound size={15}/> Sign in</button></div>;

  async function setLearningOn(on: boolean) {
    try {
      const { rules } = await call(api, token, `${base}/rules`);
      await call(api, token, `${base}/rules`, "PUT", { ...rules, learn_from_use: on });
      setLearning(on);
      onNotice(on ? "Learning from use is on." : "Learning from use is off. Reports already learned stay as they are.");
    } catch (e: any) { onNotice(e.message); }
  }
  async function save(action: any, body: any) {
    try {
      await call(api, token, `${base}/actions/${action.id}`, "PUT", body);
      await load();
      onNotice(body.status === "approved" ? `${body.name} is in use: questions that name it run the app's own report.` : body.status === "ignored" ? `${body.name} is ignored.` : `${body.name} is waiting for review.`);
    } catch (e: any) { onNotice(e.message); }
  }
  async function remove(action: any) {
    if (!window.confirm(`Delete “${action.name}”? It is learned again the next time someone opens it with learning on.`)) return;
    try { await call(api, token, `${base}/actions/${action.id}`, "DELETE"); await load(); onNotice("Learned report deleted."); } catch (e: any) { onNotice(e.message); }
  }
  async function test() {
    if (!question.trim()) return;
    try { setTested(await call(api, token, `${base}/actions/test`, "POST", { question })); } catch (e: any) { onNotice(e.message); }
  }
  function reset(action: any) {
    setActions(actions.map(a => a.id === action.id ? { ...a, config: a.suggested, name: a.name } : a));
    setResets({ ...resets, [action.id]: (resets[action.id] || 0) + 1 });
  }

  const groups = (["pending", "approved", "ignored"] as const).map(status => [status, actions.filter(a => a.status === status)] as const);
  return <div className="qp-reports">
    <section className="card qp-section qp-grid2">
      <div>
        <h3>Learn reports from real use</h3>
        <p className="qp-help">With <code>data-learn="true"</code> on the embed script, the widget notices each report your app loads: the options people choose (with the labels and choices of the app's own form), where the rows are, and the table the page draws (header rows, labels, column order). After you approve a report, a question such as “sales summary for Dhaka last month” runs the same call with those options, shows the app's own headers, and lets the user change the options and run it again.</p>
        <p className="qp-help">Row values are never sent. Passwords, tokens and session values are dropped in the browser; anti-forgery tokens are read from the page at run time and never stored.</p>
        <label className="qp-check"><input type="checkbox" checked={learning} onChange={e => setLearningOn(e.target.checked)}/> Learn from use</label>
      </div>
      <div>
        <h3>Try a question</h3>
        <div className="qp-test"><input value={question} onChange={e => setQuestion(e.target.value)} onKeyDown={e => e.key === "Enter" && test()} placeholder="sales summary for Dhaka last month"/><button className="small-outline" onClick={test}><Search size={13}/> Check</button></div>
        {tested && (tested.action ? <div className="qp-tested">
          {tested.ask_which ? <p className="qp-muted">Close call: the user would be asked which report they mean: <b>{tested.action.name}</b>{tested.others.filter((o: any) => o.score >= tested.score - 0.05).map((o: any) => <span key={o.id}> or <b>{o.name}</b></span>)}. Their pick is remembered for this question.</p> : null}
          <p><b>{tested.action.name}</b> <span className={`qp-status ${tested.action.status}`}>{STATUS[tested.action.status]}</span>{tested.sure && <small className="qp-muted"> · named in the question or answered before</small>}</p>
          {tested.used.length > 0 && <ul>{tested.used.map((u: any) => <li key={u.name}>{u.label}: <b>{u.text || u.value}</b> <small className="qp-muted">({u.from === "question" ? "from the question" : u.from === "default" ? "default" : u.from})</small></li>)}</ul>}
          {tested.missing.length > 0 && <p className="qp-muted">The user is asked for: {tested.missing.join(", ")}{Object.keys(tested.prefill || {}).length ? ` (filled with the usual ${Object.values(tested.prefill).join(", ")})` : ""}, then presses Run.</p>}
          {tested.call && <code className="qp-call">{tested.call.method} {tested.call.path}{Object.keys(tested.call.query || {}).length ? "?" + new URLSearchParams(tested.call.query).toString() : ""}{tested.call.body ? " " + JSON.stringify(tested.call.body) : ""}</code>}
        </div> : <div className="inline-empty">No learned report matches that question; it goes to the normal planner.</div>)}
      </div>
    </section>

    {actions.length === 0 && <section className="card qp-section"><div className="empty-panel"><Wand2/><b>No reports learned yet</b><span>Add <code>data-learn="true"</code> to the embed script, then open a few reports in your app. They appear here for review.</span></div></section>}
    {groups.filter(([, items]) => items.length).map(([status, items]) => <section key={status} className="card qp-section">
      <h3>{STATUS[status]} ({items.length})</h3>
      {items.map(action => <div key={action.id} className="qp-doc">
        <div className="qp-doc-row">
          <button className="qp-doc-name" onClick={() => setOpen(open === action.id ? null : action.id)} aria-expanded={open === action.id}>
            {open === action.id ? <ChevronDown size={15}/> : <ChevronRight size={15}/>}
            <span><b>{action.name}</b><small><span className={`method ${action.method.toLowerCase()}`}>{action.method}</span> <code>{action.origin}{action.route}</code> · seen {action.observations}× · last {when(action.last_seen)}{action.learned.pages.length ? ` · on ${action.learned.pages.join(", ")}` : ""}</small></span>
          </button>
          <span className={`qp-status ${action.status}`}>{action.status === "approved" ? <><Play size={11}/> {action.mode === "server" ? "Server" : "In the app"}</> : STATUS[action.status]}</span>
          <button className="qp-icon" onClick={() => remove(action)} aria-label={`Delete ${action.name}`}><Trash2 size={14}/></button>
        </div>
        {open === action.id && <Editor key={`${action.id}-${resets[action.id] || 0}-${action.status}`} action={action} sources={sources} onSave={body => save(action, body)} onReset={() => reset(action)}/>}
      </div>)}
    </section>)}
    <div className="info-note"><ShieldCheck size={15}/> A learned report is only used after approval. Run in the app, it can return only what the user's own account may see there.</div>
  </div>;
}
