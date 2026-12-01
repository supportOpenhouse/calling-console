import { useState } from 'react';
import { api } from '../api/client.js';
import { useFetch } from '../api/useFetch.js';
import { fmtIST } from '../utils/format.js';
import { toast } from '../utils/toast.js';
import { Card, Modal, PageState, Table, Why } from './ui.jsx';

// Owner tools for one agent on Bolna (agent v2 API, all but delete): partial edit (PATCH), the full configuration
// (PUT / save as version), versions, pronunciation status and stopping queued calls.
const TELEPHONY = ['twilio', 'plivo', 'exotel', 'vobiz', 'trunk', 'sip-trunk', 'default'];
const pretty = (x) => JSON.stringify(x, null, 2);

function parseJson(text, what) {
  try { return JSON.parse(text); } catch (e) { throw new Error(`${what} is not valid JSON: ${e.message}`); }
}

async function run(fn, done) {
  try {
    const r = await fn();
    if (done) toast(typeof done === 'function' ? done(r) : done, 'success');
    return r;
  } catch (err) {
    toast(err.message, 'error');
    return null;
  }
}

export default function AgentBolna({ agent, onChanged }) {
  const q = useFetch(`/api/agents/${agent.id}/bolna`);
  const reload = () => { q.reload(); onChanged(); };
  return (
    <>
      <PageState loading={q.loading} error={q.error} onRetry={q.reload} />
      {q.data && (
        <>
          <Card title="Edit on Bolna" action={<Pronunciation agentId={agent.id} />}>
            <PatchForm key={q.data.agent.updated_at} agentId={agent.id} a={q.data.agent} onSaved={reload} />
          </Card>
          <Card title="Full configuration (JSON)">
            <FullConfig key={q.data.agent.updated_at} agentId={agent.id} editable={q.data.editable} onSaved={reload} />
          </Card>
          <Card title="Versions"><Versions agentId={agent.id} onLive={reload} /></Card>
          <Card title="Queued calls"><StopQueued agentId={agent.id} /></Card>
        </>
      )}
    </>
  );
}

function Pronunciation({ agentId }) {
  const q = useFetch(`/api/agents/${agentId}/pronunciation-status`);
  const s = q.data?.status;
  const cls = s === 'active' ? 'badge-green' : s === 'pending' ? 'badge-amber' : s === 'failed' ? 'badge-red' : '';
  return q.data ? <span className={`badge ${cls}`} title="Pronunciation word list">pronunciation: {s ?? 'none'}</span> : null;
}

function PatchForm({ agentId, a, onSaved }) {
  const g0 = a.calling_guardrails ?? {};
  const init = {
    agent_name: a.agent_name ?? '', agent_welcome_message: a.agent_welcome_message ?? '', webhook_url: a.webhook_url ?? '',
    telephony_provider: a.telephony_provider ?? '', start: g0.call_start_hour ?? '', end: g0.call_end_hour ?? '',
    call_summary_enabled: Boolean(a.call_summary_enabled),
    synthesizer: pretty(a.tasks?.[0]?.tools_config?.synthesizer ?? a.synthesizer ?? {}),
    ingest_source_config: pretty(a.ingest_source_config ?? null),
  };
  const [v, setV] = useState(init);
  const [busy, setBusy] = useState(false);
  const set = (k, x) => setV((p) => ({ ...p, [k]: x }));

  function body() {
    const c = {};
    for (const k of ['agent_name', 'agent_welcome_message']) if (v[k] !== init[k]) c[k] = v[k];
    if (v.webhook_url !== init.webhook_url) c.webhook_url = v.webhook_url.trim() || null;
    if (v.telephony_provider !== init.telephony_provider) c.telephony_provider = v.telephony_provider;
    if (String(v.start) !== String(init.start) || String(v.end) !== String(init.end)) {
      c.calling_guardrails = { call_start_hour: Number(v.start), call_end_hour: Number(v.end) };
    }
    if (v.call_summary_enabled !== init.call_summary_enabled) c.call_summary_enabled = v.call_summary_enabled;
    if (v.synthesizer !== init.synthesizer) c.synthesizer = parseJson(v.synthesizer, 'Voice (synthesizer)');
    if (v.ingest_source_config !== init.ingest_source_config) c.ingest_source_config = parseJson(v.ingest_source_config, 'Ingest source');
    return { agent_config: c };
  }

  async function save() {
    let b;
    try { b = body(); } catch (err) { toast(err.message, 'error'); return; }
    const keys = Object.keys(b.agent_config);
    if (!keys.length) { toast('Nothing changed', 'info'); return; }
    if (!window.confirm(`Change ${keys.join(', ')} on Bolna? Only these change; calls use them from now on.`)) return;
    setBusy(true);
    if (await run(() => api.patch(`/api/agents/${agentId}/bolna`, b, { silent: true }), 'Saved on Bolna')) onSaved();
    setBusy(false);
  }

  return (
    <div className="form-grid">
      <div className="form-wide-2"><label>Agent name</label><input value={v.agent_name} onChange={(e) => set('agent_name', e.target.value)} /></div>
      <div className="form-wide-2"><label>Welcome message</label><input value={v.agent_welcome_message} onChange={(e) => set('agent_welcome_message', e.target.value)} /></div>
      <div className="form-wide-2"><label>Webhook URL (empty = remove)</label><input type="url" value={v.webhook_url} onChange={(e) => set('webhook_url', e.target.value)} /></div>
      <div><label>Telephony provider</label>
        <select value={v.telephony_provider} onChange={(e) => set('telephony_provider', e.target.value)}>
          {!v.telephony_provider && <option value="">—</option>}
          {TELEPHONY.map((t) => <option key={t} value={t}>{t}</option>)}
        </select></div>
      <div><label>Call summary</label>
        <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontWeight: 400 }}>
          <input type="checkbox" checked={v.call_summary_enabled} onChange={(e) => set('call_summary_enabled', e.target.checked)} style={{ width: 'auto' }} /> enabled
        </label></div>
      <div><label>Calls allowed from (hour, 0-23)</label><input type="number" min="0" max="23" value={v.start} onChange={(e) => set('start', e.target.value)} /></div>
      <div><label>Calls allowed until (hour, 0-23)</label><input type="number" min="0" max="23" value={v.end} onChange={(e) => set('end', e.target.value)} /></div>
      <div className="form-wide-2"><label>Voice (synthesizer, incl. pronunciation_rules)</label>
        <textarea className="prompt-edit mono" rows={10} value={v.synthesizer} onChange={(e) => set('synthesizer', e.target.value)} /></div>
      <div className="form-wide-2"><label>Ingest source config</label>
        <textarea className="prompt-edit mono" rows={4} value={v.ingest_source_config} onChange={(e) => set('ingest_source_config', e.target.value)} /></div>
      <div className="form-wide-2"><button type="button" className="btn-primary" disabled={busy} onClick={save}>Save changes</button></div>
    </div>
  );
}

function FullConfig({ agentId, editable, onSaved }) {
  const [text, setText] = useState(pretty(editable));
  const [name, setName] = useState('');
  const [tags, setTags] = useState('');
  const [busy, setBusy] = useState(false);

  async function replace() {
    let b;
    try { b = parseJson(text, 'The configuration'); } catch (err) { toast(err.message, 'error'); return; }
    if (!window.confirm('Replace the live agent with this whole configuration (PUT)? Every call uses it from now on. The current one is kept in the audit trail.')) return;
    setBusy(true);
    if (await run(() => api.put(`/api/agents/${agentId}/bolna`, b, { silent: true }), 'Live configuration replaced')) onSaved();
    setBusy(false);
  }
  async function saveVersion() {
    let b;
    try { b = parseJson(text, 'The configuration'); } catch (err) { toast(err.message, 'error'); return; }
    const t = tags.split(',').map((x) => x.trim()).filter(Boolean);
    setBusy(true);
    await run(() => api.post(`/api/agents/${agentId}/versions`, { ...b, ...(name.trim() ? { version_name: name.trim() } : {}), ...(t.length ? { tags: t } : {}) }, { silent: true }),
      (r) => `Saved as ${r.version_name ?? 'a new version'} · the live agent did not change`);
    setBusy(false);
  }
  return (
    <>
      <textarea className="prompt-edit mono" rows={22} value={text} onChange={(e) => setText(e.target.value)} />
      <div className="form-grid mt">
        <div><label>Version name (optional)</label><input value={name} onChange={(e) => setName(e.target.value)} placeholder="next number" /></div>
        <div><label>Tags (comma separated)</label><input value={tags} onChange={(e) => setTags(e.target.value)} /></div>
      </div>
      <div className="mt" style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
        <button type="button" className="btn-ghost" disabled={busy} onClick={saveVersion}>Save as new version</button>
        <button type="button" className="btn-danger" disabled={busy} onClick={replace}>Replace live (PUT)</button>
        <button type="button" className="btn-link" disabled={busy} onClick={() => setText(pretty(editable))}>Reset</button>
      </div>
    </>
  );
}

function Versions({ agentId, onLive }) {
  const [page, setPage] = useState(1);
  const q = useFetch(`/api/agents/${agentId}/versions?page=${page}`);
  const [open, setOpen] = useState(null);
  const base = `/api/agents/${agentId}/versions`;

  async function rename(v) {
    const name = window.prompt('Version name', v.version_name ?? '');
    if (name === null) return;
    const tags = window.prompt('Tags (comma separated; replaces them)', (v.tags ?? []).join(', '));
    if (tags === null) return;
    const t = tags.split(',').map((x) => x.trim()).filter(Boolean);
    const body = { ...(name.trim() && name.trim() !== v.version_name ? { version_name: name.trim() } : {}), tags: t };
    if (await run(() => api.patch(`${base}/${v.id}`, body, { silent: true }), 'Version updated')) q.reload();
  }
  async function live(v) {
    if (!window.confirm(`Make ${v.version_name} live? Its configuration replaces the agent's for every call from now on.`)) return;
    if (await run(() => api.post(`${base}/${v.id}/set-current`, {}, { silent: true }), `${v.version_name} is live`)) { q.reload(); onLive(); }
  }
  async function remove(v) {
    if (!window.confirm(`Delete ${v.version_name} and every save under its name?`)) return;
    if (await run(() => api.del(`${base}/${v.id}`, { silent: true }), 'Version deleted')) q.reload();
  }
  const d = q.data;
  const cols = [
    { key: 'version_name', label: 'Version', render: (v) => (
      <>
        <div>{v.version_name}{v.is_current && <> <span className="badge badge-green">live</span></>}</div>
        <div className="muted">{v.version_status} · {fmtIST(v.updated_at ?? v.created_at)}{v.tags?.length ? ` · ${v.tags.join(', ')}` : ''}</div>
      </>
    ) },
    { key: 'actions', label: '', render: (v) => (
      <span style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
        <button type="button" className="btn-link" onClick={() => setOpen(v)}>View / edit</button>
        <button type="button" className="btn-link" onClick={() => rename(v)}>Rename / tags</button>
        {!v.is_current && <button type="button" className="btn-link" onClick={() => live(v)}>Make live</button>}
        {!v.is_current && <button type="button" className="btn-link" onClick={() => remove(v)}>Delete</button>}
      </span>
    ) },
  ];
  return (
    <>
      <PageState loading={q.loading} error={q.error} onRetry={q.reload} />
      {d && (d.versions.length ? <Table cols={cols} rows={d.versions} /> : <div className="muted">No saved versions.</div>)}
      {d && (page > 1 || d.has_more) && (
        <div className="pager"><span>{d.total} versions · page {page}</span><span>
          <button type="button" className="btn-ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}>← Prev</button>{' '}
          <button type="button" className="btn-ghost" disabled={!d.has_more} onClick={() => setPage(page + 1)}>Next →</button>
        </span></div>
      )}
      {open && <VersionModal base={base} v={open} onClose={() => setOpen(null)} onSaved={() => { setOpen(null); q.reload(); }} />}
    </>
  );
}

function VersionModal({ base, v, onClose, onSaved }) {
  const q = useFetch(`${base}/${v.id}`);
  const [text, setText] = useState(null);
  const [busy, setBusy] = useState(false);
  const shown = text ?? (q.data ? pretty(q.data.editable) : '');
  async function save() {
    let b;
    try { b = parseJson(shown, 'The configuration'); } catch (err) { toast(err.message, 'error'); return; }
    setBusy(true);
    if (await run(() => api.put(`${base}/${v.id}`, b, { silent: true }), 'Version updated')) onSaved();
    setBusy(false);
  }
  return (
    <Modal open onClose={onClose} title={`Version ${v.version_name}`}>
      <PageState loading={q.loading} error={q.error} onRetry={q.reload} />
      {q.data && (
        <>
          <textarea className="prompt-edit mono" rows={22} value={shown} readOnly={v.is_current} onChange={(e) => setText(e.target.value)} />
          <div className="mt" style={{ display: 'flex', gap: 8 }}>
            {v.is_current
              ? <span className="muted">The live version: edit it under Full configuration.</span>
              : <Why reason={text === null && 'Edit the text first: nothing has changed.'}><button type="button" className="btn-primary" disabled={busy || text === null} onClick={save}>Save version</button></Why>}
            <button type="button" className="btn-ghost" onClick={onClose}>Close</button>
          </div>
        </>
      )}
    </Modal>
  );
}

function StopQueued({ agentId }) {
  const [busy, setBusy] = useState(false);
  async function stop() {
    if (!window.confirm('Stop EVERY call Bolna has queued for this agent, in all its batches (console campaigns too)?')) return;
    setBusy(true);
    await run(() => api.post(`/api/agents/${agentId}/stop-queued`, {}, { silent: true }), (r) => `${r.stopped_executions.length} queued call(s) stopped`);
    setBusy(false);
  }
  return <button type="button" className="btn-danger" disabled={busy} onClick={stop}>Stop all queued calls</button>;
}

