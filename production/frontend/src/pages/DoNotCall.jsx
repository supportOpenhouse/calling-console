import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api/client.js';
import { useFetch } from '../api/useFetch.js';
import { useAuth } from '../contexts/AuthContext.jsx';
import { fmtIST, queuedWarning } from '../utils/format.js';
import { toast } from '../utils/toast.js';
import { PageHead, PageState, Card, Table, Why } from '../components/ui.jsx';

const SOURCE = {
  use_case_tag: 'Use case DNC tag',
  call_tag: 'DNC tag on a call',
  rule: 'Workflow rule',
  manual: 'Added by hand',
  backfill: 'Backfill',
};

// The global do-not-call list. Re-read every 10 s so blocks from workflow rules / call tags show up while open.
export default function DoNotCall() {
  const { user } = useAuth();
  const canAdd = ['ADMIN', 'HEAD', 'MANAGER'].includes(user.role);
  const canRemove = ['ADMIN', 'HEAD'].includes(user.role);
  const [sp, setSp] = useSearchParams();
  const q = sp.get('q') ?? '';
  const source = sp.get('source') ?? '';
  const page = Math.max(1, Number(sp.get('page')) || 1);
  const [qInput, setQInput] = useState(q);
  const [phone, setPhone] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const qs = new URLSearchParams([...(q ? [['q', q]] : []), ...(source ? [['source', source]] : []), ['page', page]]);
  const f = useFetch(`/api/dnc?${qs}`);
  const { reload } = f;
  useEffect(() => { const t = setInterval(reload, 10000); return () => clearInterval(t); }, [reload]);

  function set(k, v) {
    const next = new URLSearchParams(sp);
    if (v) next.set(k, v); else next.delete(k);
    if (k !== 'page') next.delete('page');
    setSp(next);
  }

  async function add(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const warning = queuedWarning(await api.put(`/api/dnc/${encodeURIComponent(phone.trim())}`, { reason: reason.trim() || null }, { silent: true }));
      toast(warning ? `Blocked. ${warning}` : 'Blocked everywhere', warning ? 'error' : 'success');
      setPhone(''); setReason(''); reload();
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      setBusy(false);
    }
  }

  async function remove(p) {
    if (!window.confirm(`Allow calls to ${p} again?`)) return;
    try {
      await api.del(`/api/dnc/${encodeURIComponent(p)}`, { silent: true });
      toast(`${p} removed from the list`, 'success');
      reload();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  const d = f.data;
  const cols = [
    { key: 'phone', label: 'Phone', render: (r) => <span className="mono">{r.phone}</span> },
    { key: 'source', label: 'How', render: (r) => SOURCE[r.source] ?? r.source },
    { key: 'reason', label: 'Reason', render: (r) => <span className="muted">{r.reason ?? ''}</span> },
    { key: 'created_by', label: 'By', render: (r) => r.created_by ?? 'system' },
    { key: 'created_at', label: 'When', render: (r) => fmtIST(r.created_at, true) },
    ...(canRemove ? [{ key: 'x', label: '', render: (r) => <button type="button" className="btn-ghost" onClick={() => remove(r.phone)}>Remove</button> }] : []),
  ];
  return (
    <>
      <PageHead title="Do-not-call" sub={d ? `${d.total.toLocaleString('en-IN')} numbers` : ' '} />
      {canAdd && (
        <form className="toolbar" onSubmit={add}>
          <input value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="phone number" required />
          <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="reason (optional)" />
          <Why reason={!phone.trim() && 'Enter a phone number.'}><button type="submit" className="btn-danger" disabled={busy || !phone.trim()}>Block everywhere</button></Why>
        </form>
      )}
      <div className="toolbar">
        <select value={source} onChange={(e) => set('source', e.target.value)} aria-label="How it was added">
          <option value="">All sources</option>
          {(d?.sources ?? []).map((s) => <option key={s.source} value={s.source}>{SOURCE[s.source] ?? s.source} · {s.n}</option>)}
        </select>
        <form onSubmit={(e) => { e.preventDefault(); set('q', qInput.trim()); }}>
          <input type="search" value={qInput} onChange={(e) => setQInput(e.target.value)} placeholder="phone / reason" />
        </form>
      </div>
      <Card>
        <PageState loading={f.loading} error={f.error} onRetry={reload} />
        {d && (d.items.length ? <Table cols={cols} rows={d.items} /> : <div className="muted">No numbers match.</div>)}
        {d && d.total > d.per && (
          <div className="pager">
            <span>Page {page} of {Math.ceil(d.total / d.per)}</span>
            <span>
              <button type="button" className="btn-ghost" disabled={page <= 1} onClick={() => set('page', page - 1)}>← Prev</button>{' '}
              <button type="button" className="btn-ghost" disabled={page * d.per >= d.total} onClick={() => set('page', page + 1)}>Next →</button>
            </span>
          </div>
        )}
      </Card>
    </>
  );
}
