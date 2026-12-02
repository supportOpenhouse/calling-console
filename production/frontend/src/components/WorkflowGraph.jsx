import { useLayoutEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { describeTrigger } from '../utils/format.js';
import { minutesLabel } from './Pickers.jsx';

// Fixed-layout picture of one workflow: trigger → who → call → one branch per rule → its actions, then the use case's
// built-in branches (greyed: sellers -> Direct Inventory on Supply, the use case's DNC tags) and the follow-up steps. onSelect(key) makes boxes clickable; onAddRule / onRemoveRule
// turn on the edit controls (builder only).

const ACTION_LABEL = {
  whatsapp: (a) => (a.by ? `WhatsApp · by ${a.by} (${Object.keys(a.templates ?? {}).length})` : `WhatsApp · ${a.template || 'no template'}`),
  redial: (a) => `Redial in ${a.after_minutes ? minutesLabel(a.after_minutes) : '?'}`,
  dnc: () => 'Do-not-call everywhere',
  stop: () => 'Stop trying',
  next_step: () => 'Continue to follow-up step',
};
const TONE = { dnc: 'bad', stop: 'bad', redial: 'warn', whatsapp: 'info', next_step: 'info' };

function condition(r) {
  const parts = [
    ...(r.when.outcomes ?? []).map((o) => `outcome ${o.toLowerCase().replace('_', ' ')}`),
    ...(r.when.tags ?? []).map((t) => `tag ${t}`),
  ];
  return parts.length ? parts : ['pick a tag / outcome'];
}

function Box({ id, k, title, lines, tone, selected, onSelect, muted, tip, children, boxRef }) {
  const click = onSelect && k ? () => onSelect(k) : undefined;
  return (
    <div ref={boxRef} data-node={id} data-tip={tip}
      className={`wf-node ${tone ? `wf-${tone}` : ''} ${selected ? 'wf-sel' : ''} ${muted ? 'wf-muted' : ''} ${click ? 'wf-click' : ''}`}
      onClick={click} role={click ? 'button' : undefined} tabIndex={click ? 0 : undefined}
      onKeyDown={click ? (e) => { if (e.key === 'Enter') click(); } : undefined}>
      <div className="wf-title">{title}</div>
      {lines?.map((l, i) => <div key={i} className="wf-line">{l}</div>)}
      {children}
    </div>
  );
}

export default function WorkflowGraph({
  trigger, parentName, who, call, rules, taxonomy = {}, steps = [], supply = false, selected, onSelect, onAddRule, onRemoveRule,
  addStepHref, stepHref,
}) {
  const wrap = useRef(null);
  const [paths, setPaths] = useState([]);
  const editable = Boolean(onAddRule);
  const defaults = [
    // the backend's di_push.SELL_TAGS: DI turns these calls into inventory leads
    ...(supply ? [{ id: 'd-di', cond: ['tag want_to_sell', 'tag want_to_sell_later'], act: 'Direct Inventory', tone: 'good' }] : []),
    ...(taxonomy.dnc?.length ? [{ id: 'd-dnc', cond: taxonomy.dnc.map((t) => `tag ${t}`), act: 'Do-not-call everywhere', tone: 'bad' }] : []),
  ];
  const branchRows = rules.length + defaults.length + (editable ? 1 : 0) + (steps.length || addStepHref ? 1 : 0);

  // edges as [fromId, toId, dashed]
  const edges = [['trigger', 'who'], ['who', 'call']];
  rules.forEach((r, i) => {
    edges.push(['call', `c${i}`]);
    (r.actions.length ? r.actions : [null]).forEach((_, k) => edges.push([`c${i}`, `a${i}-${k}`]));
  });
  defaults.forEach((d) => { edges.push(['call', `${d.id}c`, true]); edges.push([`${d.id}c`, `${d.id}a`, true]); });
  steps.forEach((s) => edges.push(['call', `s-${s.id}`, true]));

  const edgeKey = JSON.stringify(edges);
  useLayoutEffect(() => {
    const el = wrap.current;
    if (!el) return undefined;
    const draw = () => {
      const base = el.getBoundingClientRect();
      const at = (id) => el.querySelector(`[data-node="${id}"]`)?.getBoundingClientRect();
      setPaths(JSON.parse(edgeKey).flatMap(([f, t, dashed]) => {
        const a = at(f); const b = at(t);
        if (!a || !b) return [];
        const x1 = a.right - base.left; const y1 = a.top + a.height / 2 - base.top;
        const x2 = b.left - base.left; const y2 = b.top + b.height / 2 - base.top;
        const mx = (x1 + x2) / 2;
        return [{ d: `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`, dashed, key: `${f}>${t}` }];
      }));
    };
    draw();
    const ro = new ResizeObserver(draw);
    ro.observe(el);
    return () => ro.disconnect();
  }, [edgeKey, rules, steps]);

  const span = { gridRow: `1 / span ${Math.max(1, branchRows)}` };
  let row = 0;
  return (
    <div className="wf-graph-scroll">
      <div className="wf-graph" ref={wrap}>
        <svg className="wf-edges" aria-hidden="true">
          {paths.map((p) => <path key={p.key} d={p.d} className={p.dashed ? 'wf-dash' : ''} />)}
        </svg>
        <div style={{ ...span, gridColumn: 1 }} className="wf-cell">
          <Box id="trigger" k="trigger" title="Trigger" tone="info" selected={selected === 'trigger'} onSelect={onSelect}
            lines={[describeTrigger(trigger), ...(trigger.type === 'AFTER_STEP' ? [`after ${parentName || '— pick —'}`] : [])]} />
        </div>
        <div style={{ ...span, gridColumn: 2 }} className="wf-cell">
          <Box id="who" k={who.k} title={who.title} lines={who.lines} selected={selected === who.k} onSelect={onSelect} />
        </div>
        <div style={{ ...span, gridColumn: 3 }} className="wf-cell">
          <Box id="call" k="agent" title={call.title} lines={call.lines} tone="accent" selected={selected === 'agent' || selected === 'policy'} onSelect={onSelect}>
            {onSelect && <button type="button" className="wf-link" onClick={(e) => { e.stopPropagation(); onSelect('policy'); }}>Redial policy</button>}
          </Box>
        </div>
        {rules.map((r, i) => {
          row += 1;
          const k = `rule:${i}`;
          return (
            <div key={`r${i}`} className="wf-branch" style={{ gridRow: row }}>
              <Box id={`c${i}`} k={k} title={`Rule ${i + 1}`} lines={condition(r)} selected={selected === k} onSelect={onSelect}>
                {editable && <button type="button" className="wf-x" aria-label={`Remove rule ${i + 1}`}
                  onClick={(e) => { e.stopPropagation(); onRemoveRule(i); }}>×</button>}
              </Box>
              <div className="wf-actions">
                {r.actions.length
                  ? r.actions.map((a, j) => <Box key={j} id={`a${i}-${j}`} k={k} title={ACTION_LABEL[a.type]?.(a) ?? a.type} tone={TONE[a.type]} selected={selected === k} onSelect={onSelect} />)
                  : <Box id={`a${i}-0`} k={k} title="no action" muted onSelect={onSelect} />}
              </div>
            </div>
          );
        })}
        {defaults.map((d) => {
          row += 1;
          return (
            <div key={d.id} className="wf-branch" style={{ gridRow: row }}>
              <Box id={`${d.id}c`} tip="fixed, not editable" title={d.id === 'd-di' ? 'Seller' : 'Use case'} lines={d.cond.length > 3 ? [...d.cond.slice(0, 3), `+${d.cond.length - 3} more`] : d.cond} muted />
              <div className="wf-actions"><Box id={`${d.id}a`} tip="fixed, not editable" title={d.act} tone={d.tone} muted /></div>
            </div>
          );
        })}
        {editable && (
          <div className="wf-branch" style={{ gridRow: (row += 1) }}>
            <button type="button" className="btn-ghost wf-add" onClick={onAddRule}>+ rule</button>
          </div>
        )}
        {(steps.length > 0 || addStepHref) && (
          <div className="wf-branch" style={{ gridRow: (row += 1) }}>
            <div className="wf-steps">
              {steps.map((s) => (
                <Link key={s.id} to={stepHref(s.id)} data-node={`s-${s.id}`} className="wf-node wf-click wf-step">
                  <div className="wf-title">↳ {s.name}</div>
                  <div className="wf-line">{describeTrigger(s.trigger)}</div>
                </Link>
              ))}
              {addStepHref && <Link to={addStepHref} className="btn-ghost wf-add">+ follow-up step</Link>}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
