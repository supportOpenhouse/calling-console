import { useSearchParams } from 'react-router-dom';
import FilterStrip, { useUrlFilters } from './FilterStrip.jsx';

const PER = 50;
const istDay = (t) => (t ? new Date(t).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' }) : '');

// Direct Inventory's list header (FilterStrip) for a list that is loaded whole (campaigns, workflows): searched,
// filtered and paged in the browser, state in the URL. Each filter only offers the values the rows have, with counts.
// selects: [key, label, row => value, value => label]; date: [label, row => timestamp].
// Returns [strip, the page's rows, whether any search / filter is on].
// ponytail: client-side, fine for hundreds of rows; move to the API (like Calls' facets) if a list gets big.
export function useListFilters(rows, { search, placeholder, selects, date, reload, loading }) {
  const [sp, setSp] = useSearchParams();
  const uf = useUrlFilters(sp, setSp, [...selects.map(([k]) => k), 'from', 'to']);
  const v = uf.values;
  const q = uf.q.toLowerCase();
  const filtered = rows.filter((r) => (!q || search(r).toLowerCase().includes(q))
    && selects.every(([k, , val]) => !v[k] || String(val(r) ?? '') === v[k])
    && (!v.from || istDay(date[1](r)) >= v.from) && (!v.to || (istDay(date[1](r)) && istDay(date[1](r)) <= v.to)));
  const pages = Math.max(1, Math.ceil(filtered.length / PER));
  const page = Math.min(uf.page, pages);

  const filters = selects.map(([key, label, val, lab]) => {
    const counts = new Map();
    for (const r of rows) {
      const x = val(r);
      if (x !== null && x !== undefined && x !== '') counts.set(String(x), (counts.get(String(x)) ?? 0) + 1);
    }
    return { key, label, options: [...counts].sort((a, b) => b[1] - a[1]).map(([value, n]) => ({ value, label: lab(value), n })) };
  });
  const strip = (
    <FilterStrip q={uf.q} onSearch={uf.onSearch} placeholder={placeholder} filters={filters} date={{ label: date[0] }}
      values={v} onApply={uf.onApply} total={filtered.length} page={page} per={PER} onPage={uf.onPage}
      onReload={reload} loading={loading} />
  );
  const any = Boolean(uf.q) || Object.values(v).some(Boolean);
  return [strip, filtered.slice((page - 1) * PER, page * PER), any];
}
