import { useRef, useState } from 'react';
import { Link, Navigate, useParams, useSearchParams } from 'react-router-dom';
import { download } from '../api/client.js';
import { useFetch } from '../api/useFetch.js';
import { useAuth } from '../contexts/AuthContext.jsx';
import { toast } from '../utils/toast.js';
import { OUTCOME_LABEL, fmtDur, fmtHangup, fmtIST, userDepts } from '../utils/format.js';
import { PageHead, PageState, Card, Empty, OutcomeBadge, SourceBadge, TagBadge, tagColor } from '../components/ui.jsx';
import FilterStrip, { useUrlFilters } from '../components/FilterStrip.jsx';
import { IconDownload } from '../components/icons.jsx';

const PER = 50;
const FILTER_KEYS = ['source', 'agent_id', 'campaign_id', 'outcome', 'tag', 'from', 'to', 'q'];
const SOURCE_LABEL = { console: 'Console', previous: 'Previous (outside console)' };
const OUTCOMES = ['CONNECTED', 'NOT_PICKED', 'VOICEMAIL', 'CARRIER_BLOCKED', 'FAILED', 'BALANCE_LOW', 'UNKNOWN'];
// [facet key, filter name, label of a value]
const SELECTS = [
  ['source', 'Source', (x) => SOURCE_LABEL[x.value] ?? x.value],
  ['agent_id', 'Agent', (x) => x.label],
  ['campaign_id', 'Campaign', (x) => x.label],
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
  // tag cards are a multi-select: ?tag=a,b (ALL clears); outcome is one dropdown right of Filters
  const picked = f.tag ? f.tag.split(',') : [];
  const toggleTag = (t) => uf.onApply({ ...uf.values,
    tag: (picked.includes(t) ? picked.filter((x) => x !== t) : [...picked, t]).join(',') });
  const tagCounts = q.data?.tags ?? [];
  const lastTagCount = useRef(14); // skeleton boxes while loading: as many as last time (7 a row), so nothing jumps
  if (q.data) lastTagCount.current = tagCounts.length + 1;
  const outcomeCounts = q.data?.outcomes ?? {};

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
        total={total} page={page} per={PER} onPage={uf.onPage} onReload={q.reload} loading={q.loading}
        extra={(
          <select className="strip-select" value={f.outcome} onChange={(e) => uf.onApply({ ...uf.values, outcome: e.target.value })} aria-label="Outcome">
            <option value="">All outcomes</option>
            {f.outcome && !OUTCOMES.includes(f.outcome) && <option value={f.outcome}>{f.outcome}</option>}
            {OUTCOMES.map((o) => <option key={o} value={o}>{OUTCOME_LABEL[o]} ({(outcomeCounts[o] ?? 0).toLocaleString('en-IN')})</option>)}
          </select>
        )}>
        {q.error ? null : !q.data ? (
          <div className="stage-counts tag-counts" aria-busy="true" aria-label="Loading tags">
            <div className="stage-pills">
              {Array.from({ length: lastTagCount.current }, (_, i) => (
                <div key={i} className="count-pill count-pill-skel"><div className="skel skel-num" /><div className="skel skel-lbl" /></div>
              ))}
            </div>
          </div>
        ) : (
          <div className="stage-counts tag-counts">
            <div className="stage-pills">
              <button type="button" className={picked.length ? 'count-pill' : 'count-pill count-pill-active'} onClick={() => uf.onApply({ ...uf.values, tag: '' })}>
                <div className="num">{tagCounts.reduce((a, t) => a + t.n, 0).toLocaleString('en-IN')}</div><div className="lbl">ALL TAGGED</div>
              </button>
              {[...tagCounts, ...picked.filter((t) => !tagCounts.some((x) => x.tag === t)).map((t) => ({ tag: t, n: 0 }))].map(({ tag, n }) => (
                <button key={tag} type="button" className={picked.includes(tag) ? 'count-pill count-pill-active' : 'count-pill'}
                  aria-pressed={picked.includes(tag)} onClick={() => toggleTag(tag)}>
                  <div className="num" style={{ color: tagColor(tag) }}>{n.toLocaleString('en-IN')}</div>
                  <div className="lbl" title={tag.replace(/_/g, ' ').toUpperCase()}>{tag.replace(/_/g, ' ').toUpperCase()}</div>
                </button>
              ))}
            </div>
          </div>
        )}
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
