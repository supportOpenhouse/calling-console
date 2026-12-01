import { useState } from 'react';
import { Link, Navigate, useParams, useSearchParams } from 'react-router-dom';
import { download } from '../api/client.js';
import { useFetch } from '../api/useFetch.js';
import { useAuth } from '../contexts/AuthContext.jsx';
import { toast } from '../utils/toast.js';
import { OUTCOME_LABEL, fmtDur, fmtHangup, fmtIST, userDepts } from '../utils/format.js';
import { PageHead, PageState, Card, Empty, OutcomeBadge, SourceBadge, TagBadge } from '../components/ui.jsx';
import FilterStrip, { useUrlFilters } from '../components/FilterStrip.jsx';
import { IconDownload } from '../components/icons.jsx';

const PER = 50;
const FILTER_KEYS = ['source', 'agent_id', 'campaign_id', 'outcome', 'tag', 'from', 'to', 'q'];
const SOURCE_LABEL = { console: 'Console', previous: 'Previous (outside console)' };
// The outcome cards (DI's stage counts), in funnel order, each in its colour.
const OUTCOME_CARDS = [
  ['CONNECTED', 'var(--green)'], ['NOT_PICKED', 'var(--amber)'], ['VOICEMAIL', 'var(--purple)'],
  ['CARRIER_BLOCKED', 'var(--red)'], ['FAILED', 'var(--red-fg)'], ['BALANCE_LOW', 'var(--brand)'], ['UNKNOWN', 'var(--text-muted)'],
];
// [facet key, filter name, label of a value]
const SELECTS = [
  ['source', 'Source', (x) => SOURCE_LABEL[x.value] ?? x.value],
  ['agent_id', 'Agent', (x) => x.label],
  ['campaign_id', 'Campaign', (x) => x.label],
  ['tag', 'Call tag', (x) => x.value],
];

export default function Calls() {
  const { dept } = useParams();
  const { user } = useAuth();
  if (!userDepts(user).includes(dept)) return <Navigate to="/" replace />;
  return <CallsFor key={dept} dept={dept} />;
}

function CallsFor({ dept }) {
  const [sp, setSp] = useSearchParams();
  const f = Object.fromEntries(FILTER_KEYS.map((k) => [k, sp.get(k) ?? '']));
  const uf = useUrlFilters(sp, setSp, FILTER_KEYS.filter((k) => k !== 'q'));
  const { page } = uf;
  const [busy, setBusy] = useState(false);

  const filterQs = () => new URLSearchParams(FILTER_KEYS.filter((k) => f[k]).map((k) => [k, f[k]]));
  const q = useFetch(`/api/departments/${dept}/calls?${new URLSearchParams([...filterQs(), ['page', page]])}`);
  const facets = useFetch(`/api/departments/${dept}/calls/facets`).data;
  // outcome cards are a multi-select: ?outcome=A,B (ALL clears)
  const picked = f.outcome ? f.outcome.split(',') : [];
  const toggleOutcome = (o) => uf.onApply({ ...uf.values,
    outcome: (picked.includes(o) ? picked.filter((x) => x !== o) : [...picked, o]).join(',') });

  async function exportCsv() {
    setBusy(true);
    try {
      const blob = await download(`/api/departments/${dept}/calls/export.csv?${filterQs()}`);
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `calls_${Date.now()}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(a.href);
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      setBusy(false);
    }
  }

  const items = q.data?.items ?? [];
  const total = q.data?.total ?? 0;

  return (
    <>
      <PageHead title="Calls"
        actions={<button type="button" className="btn-ghost" disabled={busy} onClick={exportCsv}><IconDownload size={16} /> Export CSV</button>} />
      <FilterStrip q={uf.q} onSearch={uf.onSearch} placeholder="Search phone / name / transcript…"
        filters={SELECTS.map(([key, label, lab]) => ({ key, label, options: (facets?.[key] ?? []).map((x) => ({ value: x.value, label: lab(x), n: x.n })) }))}
        date={{ label: 'Called (IST)' }} values={uf.values} onApply={uf.onApply}
        total={total} page={page} per={PER} onPage={uf.onPage} onReload={q.reload} loading={q.loading}>
        <div className="stage-counts">
          <div className="stage-pills">
            <button type="button" className={picked.length ? 'count-pill' : 'count-pill count-pill-active'} onClick={() => uf.onApply({ ...uf.values, outcome: '' })}>
              <div className="num">{Object.values(q.data?.outcomes ?? {}).reduce((a, n) => a + n, 0).toLocaleString('en-IN')}</div><div className="lbl">ALL</div>
            </button>
            {OUTCOME_CARDS.map(([o, color]) => (
              <button key={o} type="button" className={picked.includes(o) ? 'count-pill count-pill-active' : 'count-pill'}
                aria-pressed={picked.includes(o)} onClick={() => toggleOutcome(o)}>
                <div className="num" style={{ color }}>{(q.data?.outcomes?.[o] ?? 0).toLocaleString('en-IN')}</div>
                <div className="lbl">{OUTCOME_LABEL[o].toUpperCase()}</div>
              </button>
            ))}
          </div>
        </div>
      </FilterStrip>
      <Card>
        <PageState loading={q.loading} error={q.error} onRetry={q.reload} />
        {q.data && !items.length && <Empty>No calls match.</Empty>}
        {items.length > 0 && (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr><th>When</th><th>Source</th><th>Phone</th><th>Name</th><th>Agent / campaign</th><th>Outcome</th><th>Hangup</th><th className="num">Dur.</th><th>Tag</th><th>Rec.</th></tr>
              </thead>
              <tbody>
                {items.map((c) => (
                  <tr key={c.id}>
                    <td style={{ whiteSpace: 'nowrap' }}><Link to={`/calls/${c.id}`}>{fmtIST(c.started_at)}</Link></td>
                    <td><SourceBadge previous={c.source === 'previous'} /></td>
                    <td><code>{c.phone}</code></td>
                    <td>{c.lead_name || '—'}</td>
                    <td>{c.agent_name ?? '—'}<div className="muted">{c.campaign_name}</div></td>
                    <td><OutcomeBadge o={c.outcome} /></td>
                    <td className="muted">{fmtHangup(c.hangup_code, c.status)}</td>
                    <td className="num">{fmtDur(c.duration_sec)}{c.human_turns ? <div className="muted">{c.human_turns} turns</div> : null}</td>
                    <td><TagBadge tag={c.tag} /></td>
                    <td>{c.has_recording ? <Link to={`/calls/${c.id}`}>▶ play</Link> : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}
