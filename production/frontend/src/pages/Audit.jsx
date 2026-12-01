import { Navigate, useSearchParams } from 'react-router-dom';
import { useFetch } from '../api/useFetch.js';
import { useAuth } from '../contexts/AuthContext.jsx';
import { fmtIST } from '../utils/format.js';
import { PageHead, PageState, Card, Table } from '../components/ui.jsx';
import FilterStrip, { useUrlFilters } from '../components/FilterStrip.jsx';

const PER = 50;
const FILTER_KEYS = ['user_id', 'action', 'entity', 'from', 'to', 'q'];

export default function Audit() {
  const { user } = useAuth();
  if (user.role !== 'ADMIN') return <Navigate to="/" replace />;
  return <AuditPage />;
}

function AuditPage() {
  const [sp, setSp] = useSearchParams();
  const f = Object.fromEntries(FILTER_KEYS.map((k) => [k, sp.get(k) ?? '']));
  const uf = useUrlFilters(sp, setSp, FILTER_KEYS.filter((k) => k !== 'q'));
  const { page } = uf;
  const qs = new URLSearchParams([...FILTER_KEYS.filter((k) => f[k]).map((k) => [k, f[k]]), ['page', page]]);
  const q = useFetch(`/api/settings/audit?${qs}`);

  const d = q.data;
  const cols = [
    { key: 'created_at', label: 'When', render: (a) => fmtIST(a.created_at, true) },
    { key: 'user_email', label: 'User', render: (a) => a.user_email || 'system' },
    { key: 'action', label: 'Action' },
    { key: 'entity', label: 'Record', render: (a) => (a.entity ? <>{a.entity} <span className="muted mono">{a.entity_id}</span></> : '') },
    { key: 'meta', label: 'Detail', render: (a) => <span className="muted">{a.meta ? JSON.stringify(a.meta).slice(0, 200) : ''}</span> },
  ];
  return (
    <>
      <PageHead title="Audit trail" />
      <FilterStrip q={uf.q} onSearch={uf.onSearch} placeholder="Search record id / detail…"
        filters={[
          { key: 'user_id', label: 'User', options: [...(d?.has_system ? [{ value: 'system', label: 'system' }] : []), ...(d?.users ?? []).map((u) => ({ value: u.id, label: u.email }))] },
          { key: 'action', label: 'Action', options: (d?.actions ?? []).map((x) => ({ value: x, label: x })) },
          { key: 'entity', label: 'Record type', options: (d?.entities ?? []).map((x) => ({ value: x, label: x })) },
        ]}
        date={{ label: 'When (IST)' }} values={uf.values} onApply={uf.onApply}
        total={d?.total ?? 0} page={page} per={PER} onPage={uf.onPage} onReload={q.reload} loading={q.loading} />
      <Card>
        <PageState loading={q.loading} error={q.error} onRetry={q.reload} />
        {d && (d.items.length ? <Table cols={cols} rows={d.items} /> : <div className="muted">No entries match.</div>)}
      </Card>
    </>
  );
}
