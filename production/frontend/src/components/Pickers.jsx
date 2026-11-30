// Pickers that replace free typing where a wrong value silently breaks something.
import { useEffect, useRef, useState } from 'react';

// Chosen tags as removable chips + a dropdown of the agent's tags (count = calls that returned it). `blocked` are
// tags taken elsewhere (another bucket): not offered. "Other tag…" covers a tag no call has returned yet.
export function TagPicker({ options, value, onChange, blocked = [], placeholder = '+ add tags' }) {
  const chosen = value ?? [];
  const free = options.filter((o) => !blocked.includes(o.tag) || chosen.includes(o.tag));
  function addOther() {
    const tag = (window.prompt('Tag (exactly as the agent returns it)') || '').trim().toLowerCase();
    if (!tag || chosen.includes(tag)) return;
    if (blocked.includes(tag)) { window.alert(`"${tag}" is already used in another list.`); return; }
    onChange([...chosen, tag]);
  }
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
      {chosen.map((t) => (
        <span key={t} className="chip" style={{ display: 'inline-flex', gap: 4, alignItems: 'center' }}>
          {t}
          <button type="button" className="modal-close" style={{ fontSize: 15 }} aria-label={`Remove ${t}`}
            onClick={() => onChange(chosen.filter((x) => x !== t))}>×</button>
        </span>
      ))}
      <MultiSelect placeholder={placeholder} value={chosen} onChange={onChange}
        options={free.map((o) => [o.tag, `${o.tag}${o.n ? ` · ${o.n} calls` : ''}`])}
        footer={<button type="button" className="btn-ghost" onClick={addOther}>Other tag…</button>} />
    </div>
  );
}

// Dropdown of checkboxes: tick several in one go. options = [[value, label]].
export function MultiSelect({ options, value, onChange, placeholder, footer }) {
  const ref = useRef(null);
  const [pos, setPos] = useState(null); // fixed to the window, so a scrolling/clipping card can't cut the menu off
  useEffect(() => {
    if (!pos) return undefined;
    const close = (e) => { if (ref.current && !ref.current.contains(e.target)) { ref.current.open = false; setPos(null); } };
    const onScroll = (e) => { if (!ref.current?.contains(e.target)) { ref.current.open = false; setPos(null); } };
    document.addEventListener('mousedown', close);
    window.addEventListener('scroll', onScroll, true);
    window.addEventListener('resize', onScroll);
    return () => {
      document.removeEventListener('mousedown', close);
      window.removeEventListener('scroll', onScroll, true);
      window.removeEventListener('resize', onScroll);
    };
  }, [pos]);
  function onToggle(e) {
    if (!e.currentTarget.open) { setPos(null); return; }
    const r = e.currentTarget.querySelector('summary').getBoundingClientRect();
    const below = window.innerHeight - r.bottom;
    setPos(below >= 300 || below >= r.top
      ? { left: r.left, top: r.bottom + 4, maxHeight: Math.min(280, below - 12) }
      : { left: r.left, bottom: window.innerHeight - r.top + 4, maxHeight: Math.min(280, r.top - 12) });
  }
  const chosen = value ?? [];
  return (
    <details ref={ref} className="multi-select" onToggle={onToggle}>
      <summary>{placeholder}</summary>
      {pos && (
        <div className="multi-select-menu" style={pos}>
          {options.map(([v, l]) => (
            <label key={v}>
              <input type="checkbox" checked={chosen.includes(v)}
                onChange={() => onChange(chosen.includes(v) ? chosen.filter((x) => x !== v) : [...chosen, v])} /> {l}
            </label>
          ))}
          {footer}
        </div>
      )}
    </details>
  );
}

// A fixed list of [value, label] options; a stored value outside the list stays selectable.
export function OptionSelect({ value, onChange, options, emptyLabel, format = (v) => String(v) }) {
  const has = value === undefined || value === null || value === '' || options.some(([v]) => v === value);
  return (
    <select value={value ?? ''} onChange={(e) => {
      const raw = e.target.value;
      if (raw === '') { onChange(undefined); return; }
      const hit = options.find(([v]) => String(v) === raw);
      onChange(hit ? hit[0] : raw);
    }}>
      {emptyLabel && <option value="">{emptyLabel}</option>}
      {!has && <option value={value}>{format(value)}</option>}
      {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  );
}

export const minutesLabel = (m) => (m % 1440 === 0 ? `${m / 1440} day${m === 1440 ? '' : 's'}` : m % 60 === 0 ? `${m / 60} hour${m === 60 ? '' : 's'}` : `${m} min`);
export const REDIAL_AFTER = [30, 60, 120, 180, 360, 720, 1440, 2880, 4320, 10080].map((m) => [m, minutesLabel(m)]);
export const EVERY_MINUTES = [60, 120, 180, 240, 360, 720].map((m) => [m, `every ${minutesLabel(m)}`]);
export const DELAY_HOURS = [1, 2, 4, 6, 12, 24, 48, 72, 168].map((h) => [h, minutesLabel(h * 60)]);
export const PRIORITY = [1, 2, 3, 4, 5, 6, 7, 8, 9].map((p) => [p, p === 1 ? '1 · first' : p === 9 ? '9 · last' : String(p)]);
export const CAP = [25, 50, 100, 250, 500, 1000, 2000, 5000].map((n) => [n, `${n.toLocaleString('en-IN')} people`]);
export const ATTEMPTS = [0, 1, 2, 3, 4, 5].map((n) => [n, n === 0 ? 'never called' : `at most ${n}`]);
