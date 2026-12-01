import { useEffect, useState } from 'react';
import { Modal, Skel } from './ui.jsx';
import { IconFilter, IconReload, IconSearch } from './icons.jsx';

// Direct Inventory's list header (InventoryBoard / Leads): one line of [tabs] · search + Search · Filters (n) · Reset,
// then "Showing a–b of N" with ← Prev · Page [n] / N · Next → · reload above the table. Filters open in a popup.
//   q / onSearch: the applied search text and its setter (submit, not live — like DI).
//   tabs: optional { options: [[value, label]], value, onChange } (quick segments, like DI's city tabs).
//   filters: [{ key, label, options: [{ value, label, n? }] }] — only real values, with their counts when known.
//   date: optional { label } — adds From / To (keys `from`, `to`).
//   values: the applied filter values ({ key: value }); onApply(values) replaces them all ({} = reset).
//   total, page (1-based), per, onPage(p), onReload, loading. children: shown between the strip and the pager
//   (DI's stage-count cards). extra: controls right of the Filters button (e.g. Calls' Outcome dropdown).
export default function FilterStrip({
  q, onSearch, placeholder, tabs, filters = [], date, values, onApply, total, page, per, onPage, onReload, loading, children,
  extra,
}) {
  const [qInput, setQInput] = useState(q);
  useEffect(() => { setQInput(q); }, [q]);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(values);
  const keys = [...filters.map((f) => f.key), ...(date ? ['from', 'to'] : [])];
  const count = keys.filter((k) => values[k]).length;
  const pages = Math.max(1, Math.ceil(total / per));
  const [pageInput, setPageInput] = useState(String(page));
  useEffect(() => { setPageInput(String(page)); }, [page]);
  const goTo = () => { const n = Number(pageInput); if (n && n !== page) onPage(n); else setPageInput(String(page)); };
  const first = total === 0 ? 0 : (page - 1) * per + 1;

  return (
    <>
      <div className="toolbar strip">
        {tabs && (
          <div className="city-tabs">
            {tabs.options.map(([v, label]) => (
              <button key={v} type="button" className={tabs.value === v ? 'tab tab-active' : 'tab'} onClick={() => tabs.onChange(v)}>{label}</button>
            ))}
          </div>
        )}
        <form className="search-form" onSubmit={(e) => { e.preventDefault(); onSearch(qInput.trim()); }}>
          <input value={qInput} onChange={(e) => setQInput(e.target.value)} placeholder={placeholder} aria-label="Search" />
          <button type="submit" className="btn-primary"><IconSearch size={16} /> Search</button>
          {q && <button type="button" className="btn-ghost" onClick={() => { setQInput(''); onSearch(''); }}>Clear</button>}
        </form>
        {keys.length > 0 && (
          <button type="button" className="btn-ghost" onClick={() => { setForm(values); setOpen(true); }}>
            <IconFilter size={16} /> Filters{count ? ` (${count})` : ''}
          </button>
        )}
        {extra}
        {count > 0 && <button type="button" className="btn-link" onClick={() => onApply({})}>Reset</button>}
      </div>

      {children}
      <div className="filtered-header">
        {/* loading = no answer for these filters yet: the counts shimmer instead of a false "0 of 0" */}
        <span className="muted">Showing {loading ? <Skel w={90} h={12} /> : <>{first}–{Math.min(page * per, total)} of {total.toLocaleString('en-IN')}</>}</span>
        <span className="toolbar-spacer" />
        <button type="button" className="btn-ghost" disabled={page <= 1} onClick={() => onPage(page - 1)}>← Prev</button>
        <span className="page-num">
          <span className="page-of">Page</span>
          <input className="page-input" type="text" inputMode="numeric" value={pageInput} aria-label="Go to page"
            onChange={(e) => {
              const v = e.target.value.replace(/\D/g, '');
              setPageInput(v === '' ? '' : String(Math.min(pages, Math.max(1, Number(v)))));
            }}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); goTo(); } }} onBlur={goTo} />
          <span className="page-of">/ {loading ? <Skel w={20} h={12} /> : pages}</span>
        </span>
        <button type="button" className="btn-ghost" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next →</button>
        {onReload && (
          <button type="button" className="icon-btn" onClick={onReload} disabled={loading} aria-label="Reload">
            <span className={`reload-icon ${loading ? 'reload-icon-spinning' : ''}`}><IconReload size={16} /></span>
          </button>
        )}
      </div>

      <Modal open={open} onClose={() => setOpen(false)} title="Filters" className="filter-modal">
        <div className="filter-grid">
          {filters.map((f) => (
            <div key={f.key} className="filter-block">
              <label>{f.label}</label>
              <select value={form[f.key] ?? ''} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}>
                <option value="">Any</option>
                {form[f.key] && !f.options.some((o) => o.value === form[f.key]) && <option value={form[f.key]}>{form[f.key]} (0)</option>}
                {f.options.map((o) => <option key={o.value} value={o.value}>{o.label}{o.n != null ? ` (${o.n.toLocaleString('en-IN')})` : ''}</option>)}
              </select>
            </div>
          ))}
          {date && (
            <div className="filter-block" style={{ gridColumn: '1 / -1' }}>
              <label>{date.label}</label>
              <div className="range-row">
                <input type="date" value={form.from ?? ''} max={form.to || undefined} onChange={(e) => setForm({ ...form, from: e.target.value })} aria-label="From (IST)" />
                <span className="muted">to</span>
                <input type="date" value={form.to ?? ''} min={form.from || undefined} onChange={(e) => setForm({ ...form, to: e.target.value })} aria-label="To (IST)" />
              </div>
            </div>
          )}
        </div>
        <div className="modal-actions">
          <button type="button" className="btn-primary" onClick={() => { onApply(form); setOpen(false); }}>Apply</button>
          <button type="button" className="btn-link" onClick={() => setForm({})}>Reset</button>
          <button type="button" className="btn-ghost" style={{ marginLeft: 'auto' }} onClick={() => setOpen(false)}>Cancel</button>
        </div>
      </Modal>
    </>
  );
}

// URL-backed state for a server-paged list: filter values, q and page live in the query string.
export function useUrlFilters(sp, setSp, keys) {
  const values = Object.fromEntries(keys.map((k) => [k, sp.get(k) ?? '']));
  const page = Math.max(1, Number(sp.get('page')) || 1);
  const write = (patch, keepPage = false) => {
    const next = new URLSearchParams(sp);
    for (const [k, v] of Object.entries(patch)) { if (v) next.set(k, v); else next.delete(k); }
    if (!keepPage) next.delete('page');
    setSp(next);
  };
  return {
    values, page, q: sp.get('q') ?? '',
    onSearch: (v) => write({ q: v }),
    onApply: (vals) => write(Object.fromEntries(keys.filter((k) => k !== 'q').map((k) => [k, vals[k] ?? '']))),
    onPage: (p) => write({ page: String(p) }, true),
  };
}
