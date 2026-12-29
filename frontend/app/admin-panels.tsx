"use client";
import { useEffect, useMemo, useState } from "react";
import { BookOpen, Check, KeyRound, ListChecks, Plus, Search, ShieldCheck, Trash2, TriangleAlert, Upload } from "lucide-react";

type Props = { api: string; workspace: { public_id: string } | null; token: string; sources: any[]; onToken: () => void; onNotice: (text: string) => void };

type RequiredFilter = { table: string; column: string; message: string };
type RowScope = { table: string; column: string; attribute: string; exempt_roles: string[] };
type ValueCheck = { column: string; op: string; value: string; level: string; label: string };
type Rules = {
  completeness: "off" | "warn" | "strict" | "block"; max_rows: number; query_timeout_seconds: number; min_question_words: number;
  blocked_terms: string[]; hidden_columns: string[]; required_filters: RequiredFilter[]; row_scopes: RowScope[];
  value_checks: ValueCheck[]; allow_export: boolean;
};

const COMPLETENESS: [Rules["completeness"], string, string][] = [
  ["off", "Off", "No check."],
  ["warn", "Warn", "Answer, and tell the user which conditions in the question were not applied."],
  ["strict", "Strict (recommended)", "The planner must use every value written in the question (“unpaid”, “2025”, “North”). In a small pilot on a test database, it raised correct answers on 30 questions with conditions from 1 to 30."],
  ["block", "Block", "Strict, and refuse to answer when a value still cannot be applied."],
];

async function call(api: string, token: string, path: string, method = "GET", body?: unknown) {
  const res = await fetch(`${api}${path}`, { method, headers: { Authorization: `Bearer ${token}`, ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) throw new Error("The demo token expired. Generate a new one.");
  if (!res.ok) {
    const detail = Array.isArray(data.detail) ? data.detail.map((d: any) => `${(d.loc || []).slice(1).join(" › ")}: ${d.msg}`).join("; ") : data.detail;
    throw new Error(detail || `Request failed (${res.status})`);
  }
  return data;
}

/** Allowlisted tables and their columns, from the sources' cached schema. */
function useSchema(sources: any[]) {
  return useMemo(() => {
    const tables: Record<string, string[]> = {};
    sources.forEach(s => {
      const allowed = new Set((s.config?.tables || []).map((t: string) => String(t).toLowerCase()));
      (s.config?.schema || []).forEach((t: any) => {
        if (t?.name && allowed.has(String(t.name).toLowerCase())) tables[t.name] = (t.columns || []).map((c: any) => c.name).filter(Boolean);
      });
    });
    return tables;
  }, [sources]);
}

function NeedToken({ onToken, what }: { onToken: () => void; what: string }) {
  return <div className="empty-panel"><KeyRound/><b>Admin token required</b><span>{what} are admin settings. Generate a 10-minute demo admin token to continue.</span><button className="primary-btn" onClick={onToken}><KeyRound size={15}/> Generate demo token</button></div>;
}

const lines = (text: string) => text.split(/[\n,]/).map(s => s.trim()).filter(Boolean);

export function RulesPanel({ api, workspace, token, sources, onToken, onNotice }: Props) {
  const [rules, setRules] = useState<Rules | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [blocked, setBlocked] = useState("");
  const [hidden, setHidden] = useState("");
  const [saving, setSaving] = useState(false);
  const schema = useSchema(sources);
  const tableNames = Object.keys(schema);
  const allColumns = Array.from(new Set(Object.values(schema).flat()));

  function apply(data: { rules: Rules; problems: string[] }) {
    setRules(data.rules); setProblems(data.problems || []);
    setBlocked(data.rules.blocked_terms.join("\n")); setHidden(data.rules.hidden_columns.join("\n"));
  }
  useEffect(() => {
    if (!workspace || !token) return;
    call(api, token, `/api/workspaces/${workspace.public_id}/rules`).then(apply).catch(e => onNotice(e.message));
  }, [workspace?.public_id, token]);

  if (!token) return <NeedToken onToken={onToken} what="Validation rules"/>;
  if (!rules) return <div className="inline-empty">Loading rules…</div>;
  const set = (patch: Partial<Rules>) => setRules({ ...rules, ...patch });
  const update = <K extends "required_filters" | "row_scopes" | "value_checks">(key: K, index: number, patch: Partial<Rules[K][number]>) =>
    set({ [key]: rules[key].map((item, i) => i === index ? { ...item, ...patch } : item) } as Partial<Rules>);
  const remove = (key: "required_filters" | "row_scopes" | "value_checks", index: number) => set({ [key]: rules[key].filter((_, i) => i !== index) } as Partial<Rules>);

  async function save() {
    if (!workspace || !rules) return;
    setSaving(true);
    try {
      const body = { ...rules, blocked_terms: lines(blocked), hidden_columns: lines(hidden),
        row_scopes: rules.row_scopes.map(s => ({ ...s, exempt_roles: s.exempt_roles.filter(Boolean) })) };
      const data = await call(api, token, `/api/workspaces/${workspace.public_id}/rules`, "PUT", body);
      apply(data);
      onNotice(data.problems?.length ? "Rules saved, with warnings: see the list at the top." : "Validation rules saved. They apply to the next search.");
    } catch (e: any) { onNotice(e.message || "Could not save rules"); } finally { setSaving(false); }
  }

  return <div className="qp-rules">
    <datalist id="qp-tables">{tableNames.map(t => <option key={t} value={t}/>)}</datalist>
    <datalist id="qp-columns">{allColumns.map(c => <option key={c} value={c}/>)}</datalist>
    {problems.length > 0 && <div className="qp-problems" role="alert"><TriangleAlert size={15}/><div><b>These rules name tables or columns that were not found</b><ul>{problems.map(p => <li key={p}>{p}</li>)}</ul></div></div>}

    <section className="card qp-section">
      <h3>Conditions in the question</h3>
      <p className="qp-help">Small local models often drop conditions such as “unpaid” or “in 2025” and return too many rows. Choose what happens.</p>
      <div className="qp-options" role="radiogroup" aria-label="Condition check">
        {COMPLETENESS.map(([value, label, help]) => <label key={value} className={`qp-option ${rules.completeness === value ? "selected" : ""}`}>
          <input type="radio" name="completeness" checked={rules.completeness === value} onChange={() => set({ completeness: value })}/>
          <span><b>{label}</b><small>{help}</small></span>
        </label>)}
      </div>
    </section>

    <section className="card qp-section">
      <h3>Limits</h3>
      <div className="qp-grid3">
        <label className="qp-field">Maximum rows per answer<input type="number" min={1} max={200} value={rules.max_rows} onChange={e => set({ max_rows: Number(e.target.value) })}/><small>1 to 200</small></label>
        <label className="qp-field">Query time limit (seconds)<input type="number" min={1} max={60} value={rules.query_timeout_seconds} onChange={e => set({ query_timeout_seconds: Number(e.target.value) })}/><small>Stopped by the database: MySQL, SQL Server and Oracle</small></label>
        <label className="qp-field">Minimum words in a question<input type="number" min={1} max={10} value={rules.min_question_words} onChange={e => set({ min_question_words: Number(e.target.value) })}/><small>Asks for more detail below this</small></label>
      </div>
      <label className="qp-check"><input type="checkbox" checked={rules.allow_export} onChange={e => set({ allow_export: e.target.checked })}/> Allow CSV, Excel and print/PDF export in the widget <small>(a convenience switch: users can still see the rows on screen)</small></label>
    </section>

    <section className="card qp-section qp-grid2">
      <label className="qp-field">Blocked words or phrases<textarea rows={5} value={blocked} onChange={e => setBlocked(e.target.value)} placeholder={"salary\npassword"}/><small>One per line. Questions that contain them are refused before anything runs.</small></label>
      <label className="qp-field">Hidden columns<textarea rows={5} value={hidden} onChange={e => setHidden(e.target.value)} placeholder={"customers.email\ncard_number"}/><small>“table.column”, or a column name for every table. The AI never sees them, so they can be neither shown nor filtered on.</small></label>
    </section>

    <section className="card qp-section">
      <div className="qp-section-head"><h3>Required conditions</h3><button className="small-outline" onClick={() => set({ required_filters: [...rules.required_filters, { table: tableNames[0] || "", column: "", message: "" }] })}><Plus size={13}/> Add</button></div>
      <p className="qp-help">Questions about a large table must name a value for this column, e.g. a date range on transactions. Otherwise the user is asked to add one.</p>
      {rules.required_filters.length ? <table className="qp-table"><thead><tr><th>Table</th><th>Column</th><th>Message to the user (optional)</th><th/></tr></thead><tbody>
        {rules.required_filters.map((rule, i) => <tr key={i}>
          <td><input list="qp-tables" value={rule.table} onChange={e => update("required_filters", i, { table: e.target.value })} aria-label="Table"/></td>
          <td><input list="qp-columns" value={rule.column} onChange={e => update("required_filters", i, { column: e.target.value })} aria-label="Column"/></td>
          <td><input value={rule.message} maxLength={200} onChange={e => update("required_filters", i, { message: e.target.value })} placeholder="Please give a date range, e.g. “in March 2025”." aria-label="Message"/></td>
          <td><button className="qp-icon" onClick={() => remove("required_filters", i)} aria-label="Remove rule"><Trash2 size={14}/></button></td>
        </tr>)}</tbody></table> : <div className="inline-empty">No required conditions.</div>}
    </section>

    <section className="card qp-section">
      <div className="qp-section-head"><h3>Row access by user attribute</h3><button className="small-outline" onClick={() => set({ row_scopes: [...rules.row_scopes, { table: tableNames[0] || "", column: "", attribute: "", exempt_roles: ["admin"] }] })}><Plus size={13}/> Add</button></div>
      <p className="qp-help">Every query on the table is limited to rows where the column equals the user’s attribute from the signed host-app token (e.g. branch = the user’s branch). Users without the attribute are refused. The value is bound as a parameter, never pasted into SQL.</p>
      {rules.row_scopes.length ? <table className="qp-table"><thead><tr><th>Table</th><th>Column</th><th>Token attribute</th><th>Roles that see all rows</th><th/></tr></thead><tbody>
        {rules.row_scopes.map((scope, i) => <tr key={i}>
          <td><input list="qp-tables" value={scope.table} onChange={e => update("row_scopes", i, { table: e.target.value })} aria-label="Table"/></td>
          <td><input list="qp-columns" value={scope.column} onChange={e => update("row_scopes", i, { column: e.target.value })} aria-label="Column"/></td>
          <td><input value={scope.attribute} onChange={e => update("row_scopes", i, { attribute: e.target.value })} placeholder="branch" aria-label="Token attribute"/></td>
          <td><input value={scope.exempt_roles.join(", ")} onChange={e => update("row_scopes", i, { exempt_roles: e.target.value.split(",").map(s => s.trim()) })} placeholder="admin, auditor" aria-label="Exempt roles"/></td>
          <td><button className="qp-icon" onClick={() => remove("row_scopes", i)} aria-label="Remove rule"><Trash2 size={14}/></button></td>
        </tr>)}</tbody></table> : <div className="inline-empty">No row access rules: users see every row of the tables their role allows.</div>}
    </section>

    <section className="card qp-section">
      <div className="qp-section-head"><h3>Value checks (highlighted in reports)</h3><button className="small-outline" onClick={() => set({ value_checks: [...rules.value_checks, { column: "", op: "<", value: "", level: "warning", label: "" }] })}><Plus size={13}/> Add</button></div>
      <p className="qp-help">Cells that meet a check get an icon and a label in the table, grouped and summary views, e.g. stock below 10 is critical. Checks on a column also apply to its totals.</p>
      {rules.value_checks.length ? <table className="qp-table"><thead><tr><th>Column</th><th>Is</th><th>Value</th><th>Level</th><th>Label</th><th/></tr></thead><tbody>
        {rules.value_checks.map((check, i) => <tr key={i}>
          <td><input list="qp-columns" value={check.column} onChange={e => update("value_checks", i, { column: e.target.value })} aria-label="Column"/></td>
          <td><select value={check.op} onChange={e => update("value_checks", i, { op: e.target.value })} aria-label="Comparison">{[[">", "greater than"], [">=", "at least"], ["<", "less than"], ["<=", "at most"], ["=", "equal to"], ["!=", "not equal to"], ["empty", "empty"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></td>
          <td><input value={check.value} disabled={check.op === "empty"} onChange={e => update("value_checks", i, { value: e.target.value })} aria-label="Value"/></td>
          <td><select value={check.level} onChange={e => update("value_checks", i, { level: e.target.value })} aria-label="Level"><option value="critical">▲ Critical</option><option value="warning">! Warning</option><option value="good">✓ Good</option></select></td>
          <td><input value={check.label} maxLength={80} onChange={e => update("value_checks", i, { label: e.target.value })} placeholder="Low stock" aria-label="Label"/></td>
          <td><button className="qp-icon" onClick={() => remove("value_checks", i)} aria-label="Remove check"><Trash2 size={14}/></button></td>
        </tr>)}</tbody></table> : <div className="inline-empty">No value checks.</div>}
    </section>

    <div className="qp-save-row"><div className="info-note"><ShieldCheck size={15}/> Rules are enforced by the API on every search, also for host apps that call it directly. Report formats per role are set in Access control.</div><button className="primary-btn" onClick={save} disabled={saving}><Check size={15}/>{saving ? "Saving…" : "Save rules"}</button></div>
  </div>;
}

const SAMPLE = `AR: accounts receivable, money customers still owe; see invoices.balance. Also called receivables, debtors.
Backorder: an item with quantity 0 in the stock table.

term,meaning,table,column,synonyms
GRN,Goods received note,goods_receipts,,receipt;goods receipt`;

export function DocumentsPanel({ api, workspace, token, onToken, onNotice }: Props) {
  const [documents, setDocuments] = useState<any[]>([]);
  const [open, setOpen] = useState<number | null>(null);
  const [name, setName] = useState("");
  const [content, setContent] = useState("");
  const [busy, setBusy] = useState(false);
  const [question, setQuestion] = useState("");
  const [matched, setMatched] = useState<any[] | null>(null);
  const base = workspace ? `/api/workspaces/${workspace.public_id}` : "";

  async function load() {
    if (!workspace || !token) return;
    try { setDocuments(await call(api, token, `${base}/documents`)); } catch (e: any) { onNotice(e.message); }
  }
  useEffect(() => { load(); }, [workspace?.public_id, token]);
  if (!token) return <NeedToken onToken={onToken} what="Training documents"/>;

  async function readFile(file: File | undefined) {
    if (!file) return;
    if (file.size > 200_000) { onNotice("That file is larger than 200 KB. Split it into smaller glossaries."); return; }
    if (!/\.(txt|md|markdown|csv|tsv|json)$/i.test(file.name)) { onNotice("Upload a .txt, .md, .csv, .tsv or .json file. Save Word or PDF glossaries as text first."); return; }
    setName(file.name); setContent(await file.text());
  }
  async function upload() {
    if (!name.trim() || !content.trim()) { onNotice("Give the document a name and some content."); return; }
    setBusy(true);
    try {
      const doc = await call(api, token, `${base}/documents`, "POST", { name: name.trim(), content });
      setName(""); setContent(""); setOpen(doc.id); await load();
      onNotice(`Learned ${doc.term_count} term${doc.term_count === 1 ? "" : "s"} from ${doc.name}.`);
    } catch (e: any) { onNotice(e.message || "Upload failed"); } finally { setBusy(false); }
  }
  async function toggle(doc: any) {
    try { await call(api, token, `${base}/documents/${doc.id}`, "PUT", { enabled: !doc.enabled }); await load(); } catch (e: any) { onNotice(e.message); }
  }
  async function remove(doc: any) {
    if (!window.confirm(`Delete “${doc.name}” and the ${doc.term_count} terms learned from it?`)) return;
    try { await call(api, token, `${base}/documents/${doc.id}`, "DELETE"); await load(); onNotice("Document deleted."); } catch (e: any) { onNotice(e.message); }
  }
  async function test() {
    if (!question.trim()) return;
    try { setMatched((await call(api, token, `${base}/glossary/test`, "POST", { question })).terms); } catch (e: any) { onNotice(e.message); }
  }

  return <div className="qp-docs">
    <section className="card qp-section qp-grid2">
      <div>
        <h3>Teach your business words</h3>
        <p className="qp-help">Upload a glossary so questions can use the organization’s own terms (“AR”, “GRN”, “backorders”). Each term is linked to the table or column it mentions; when a question uses it, that table is offered to the AI first and the meaning is explained to it. Nothing leaves this server.</p>
        <label className="qp-upload"><Upload size={16}/><span><b>Choose a file</b><small>.txt, .md, .csv, .tsv or .json, up to 200 KB</small></span><input type="file" accept=".txt,.md,.markdown,.csv,.tsv,.json" onChange={e => { readFile(e.target.files?.[0]); e.target.value = ""; }}/></label>
        <label className="qp-field">Document name<input value={name} onChange={e => setName(e.target.value)} placeholder="finance-glossary.md" maxLength={200}/></label>
        <label className="qp-field">Content<textarea rows={8} value={content} onChange={e => setContent(e.target.value)} placeholder={SAMPLE}/></label>
        <button className="primary-btn" onClick={upload} disabled={busy}><BookOpen size={15}/>{busy ? "Reading…" : "Learn terms"}</button>
      </div>
      <div>
        <h3>Accepted formats</h3>
        <ul className="qp-formats">
          <li><b>Lines</b>: <code>Term: meaning</code>, <code>Term = meaning</code> or <code>- **Term** – meaning</code></li>
          <li><b>Headings</b>: <code>## Term</code> followed by a paragraph</li>
          <li><b>Tables</b>: a Markdown table, or CSV/TSV with columns <code>term, meaning, table, column, synonyms</code></li>
          <li><b>JSON</b>: <code>{"{\"Term\": \"meaning\"}"}</code> or a list of objects with those keys</li>
          <li>Synonyms: a synonyms column (separated by ; or |), or “also called …” in the meaning</li>
          <li>Links: write <code>table.column</code> in the meaning, or fill the table/column columns</li>
        </ul>
        <h3>Try a question</h3>
        <div className="qp-test"><input value={question} onChange={e => setQuestion(e.target.value)} onKeyDown={e => e.key === "Enter" && test()} placeholder="total debtors by branch"/><button className="small-outline" onClick={test}><Search size={13}/> Check</button></div>
        {matched && (matched.length ? <ul className="qp-matched">{matched.map(t => <li key={t.term}><b>{t.matched}</b> → {t.term}{t.table ? <code>{t.table}{t.column ? "." + t.column : ""}</code> : null}<small>{t.meaning}</small></li>)}</ul> : <div className="inline-empty">No uploaded term appears in that question.</div>)}
      </div>
    </section>

    <section className="card qp-section">
      <h3>Documents ({documents.length})</h3>
      {documents.length ? documents.map(doc => <div key={doc.id} className={`qp-doc ${doc.enabled ? "" : "disabled"}`}>
        <div className="qp-doc-row">
          <button className="qp-doc-name" onClick={() => setOpen(open === doc.id ? null : doc.id)} aria-expanded={open === doc.id}><BookOpen size={15}/><span><b>{doc.name}</b><small>{doc.term_count} terms · {doc.terms.filter((t: any) => t.linked).length} linked to tables · {doc.created_at ? new Date(doc.created_at + "Z").toLocaleDateString() : ""}</small></span></button>
          <label className="qp-check"><input type="checkbox" checked={doc.enabled} onChange={() => toggle(doc)}/> In use</label>
          <button className="qp-icon" onClick={() => remove(doc)} aria-label={`Delete ${doc.name}`}><Trash2 size={14}/></button>
        </div>
        {open === doc.id && <table className="qp-table qp-terms"><thead><tr><th>Term</th><th>Meaning</th><th>Synonyms</th><th>Points to</th></tr></thead><tbody>
          {doc.terms.map((t: any) => <tr key={t.term}><td><b>{t.term}</b></td><td>{t.meaning}</td><td>{(t.synonyms || []).join(", ") || "—"}</td><td>{t.linked ? <code>{t.table}{t.column ? "." + t.column : ""}</code> : <span className="qp-muted">{t.table ? `${t.table} (not found)` : "not linked"}</span>}</td></tr>)}
        </tbody></table>}
      </div>) : <div className="empty-panel"><ListChecks/><b>No documents yet</b><span>Upload a glossary to teach the assistant your organization’s words.</span></div>}
    </section>
  </div>;
}
