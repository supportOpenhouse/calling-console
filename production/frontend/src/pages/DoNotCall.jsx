import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api/client.js';
import { useFetch } from '../api/useFetch.js';
import { useAuth } from '../contexts/AuthContext.jsx';
import { fmtIST, queuedWarning } from '../utils/format.js';
import { toast } from '../utils/toast.js';
import { PageHead, PageState, Card, Table, Modal, Why } from '../components/ui.jsx';
import FilterStrip, { useUrlFilters } from '../components/FilterStrip.jsx';
import { IconPlus } from '../components/icons.jsx';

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
  const uf = useUrlFilters(sp, setSp, ['source']);
  const { q, page } = uf;
  const { source } = uf.values;
  const [phone, setPhone] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const closeAdd = () => { setAdding(false); setPhone(''); setReason(''); };
  const qs = new URLSearchParams([...(q ? [['q', q]] : []), ...(source ? [['source', source]] : []), ['page', page]]);
  const f = useFetch(`/api/dnc?${qs}`);
  const { reload } = f;
  useEffect(() => { const t = setInterval(reload, 10000); return () => clearInterval(t); }, [reload]);

  async function add(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const warning = queuedWarning(await api.put(`/api/dnc/${encodeURIComponent(phone.trim())}`, { reason: reason.trim() || null }, { silent: true }));
      toast(warning ? `Blocked. ${warning}` : 'Blocked everywhere', warning ? 'error' : 'success');
      closeAdd(); reload();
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
      <PageHead title="Do-not-call"
        actions={canAdd && <button type="button" className="btn-primary" onClick={() => setAdding(true)}><IconPlus size={16} /> Add number</button>} />
      <Modal open={adding} onClose={closeAdd} title="Add a number to do-not-call">
        <form onSubmit={add}>
          <div className="form-grid">
            <div><label>Phone number</label><input value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="98100 43058" autoFocus /></div>
            <div><label>Reason (optional)</label><input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="asked not to be called" /></div>
          </div>
          <div className="page-hint">The number is never dialed again, in any dataset or department.</div>
          <div className="modal-actions">
            <Why reason={!phone.trim() && 'Enter a phone number.'}><button type="submit" className="btn-danger" disabled={busy || !phone.trim()}>Block everywhere</button></Why>
            <button type="button" className="btn-ghost" onClick={closeAdd}>Cancel</button>
          </div>
        </form>
      </Modal>
      <FilterStrip q={q} onSearch={uf.onSearch} placeholder="Search phone / reason…"
        filters={[{ key: 'source', label: 'How it was added', options: (d?.sources ?? []).map((x) => ({ value: x.source, label: SOURCE[x.source] ?? x.source, n: x.n })) }]}
        values={uf.values} onApply={uf.onApply}
        total={d?.total ?? 0} page={page} per={d?.per ?? 50} onPage={uf.onPage} onReload={reload} loading={f.loading} />
      <Card>
        <PageState loading={f.loading} error={f.error} onRetry={reload} />
        {d && (d.items.length ? <Table cols={cols} rows={d.items} /> : <div className="muted">No numbers match.</div>)}
      </Card>
    </>
  );
}
