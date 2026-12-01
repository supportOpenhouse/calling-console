import { useState } from 'react';
import { api } from '../api/client.js';
import { toast } from '../utils/toast.js';
import { Modal, Why } from './ui.jsx';
import { useFetch } from '../api/useFetch.js';
import { OptionSelect, PRIORITY, TagPicker } from './Pickers.jsx';

const TAX = [['good', 'Good'], ['soft', 'Soft'], ['retry', 'Retry'], ['terminal', 'Final'], ['dnc', 'DNC']];

// uc = existing use case (edit) or null (create). Every taxonomy list is sent, even when empty.
export default function UseCaseEditor({ dept, uc, agents, onClose, onSaved }) {
  const [v, setV] = useState(() => ({
    name: uc?.name ?? '',
    description: uc?.description ?? '',
    default_agent_id: uc?.default_agent_id ?? '',
    priority: uc?.priority ?? 5,
    color: uc?.color ?? (dept === 'supply' ? '#12315C' : '#FA531B'),
    active: uc?.active ?? true,
    tax: Object.fromEntries(TAX.map(([k]) => [k, uc?.tag_taxonomy?.[k] ?? []])),
  }));
  const [busy, setBusy] = useState(false);
  const set = (k, x) => setV((p) => ({ ...p, [k]: x }));
  const tagsQ = useFetch(v.default_agent_id ? `/api/agents/${v.default_agent_id}/tags` : null);
  const tagOptions = tagsQ.data?.tags ?? [];

  async function save() {
    setBusy(true);
    try {
      const body = {
        name: v.name,
        description: v.description || null,
        default_agent_id: v.default_agent_id || null,
        priority: Number(v.priority),
        color: v.color,
        active: v.active,
        tag_taxonomy: v.tax,
      };
      if (uc) await api.put(`/api/use-cases/${uc.id}`, { ...body, key: uc.key }, { silent: true });
      else await api.post(`/api/departments/${dept}/use-cases`, { ...body, key: v.name }, { silent: true });
      toast(uc ? 'Use case saved' : 'Use case added', 'success');
      onSaved();
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={uc ? `Edit ${uc.name}` : 'Add a use case'}>
      <div className="form-grid">
        <div><label>Name</label><input value={v.name} onChange={(e) => set('name', e.target.value)} placeholder="Seller qualification" /></div>
        <div>
          <label>Default agent</label>
          <select value={v.default_agent_id} onChange={(e) => set('default_agent_id', e.target.value)}>
            <option value="">—</option>
            {agents.filter((a) => a.vertical === dept.toUpperCase() || a.vertical === 'BOTH').map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </div>
        <div className="form-wide-2"><label>Description</label><input value={v.description} onChange={(e) => set('description', e.target.value)} placeholder="Who we call and what a win looks like" /></div>
        <div><label>Priority</label><OptionSelect value={Number(v.priority)} options={PRIORITY} onChange={(x) => set('priority', x)} /></div>
        <div><label>Colour</label><input type="color" value={v.color} onChange={(e) => set('color', e.target.value)} /></div>
        <div className="form-wide-2"><label><input type="checkbox" checked={v.active} onChange={(e) => set('active', e.target.checked)} /> Active</label></div>
        <div className="form-wide-2 page-hint" style={{ marginTop: 0 }}>
          Pick the tags the default agent returns (count = calls so far). A tag can sit in one list only. Supply calls tagged want_to_sell / want_to_sell_later go to Direct Inventory on their own; retry is redialled; final is never called again for this use case; DNC is blocked everywhere.
          {!v.default_agent_id && ' Choose the default agent first to see its tags.'}
        </div>
        {TAX.map(([k, label]) => (
          <div key={k}>
            <label>{label}</label>
            <TagPicker options={tagOptions} value={v.tax[k]} onChange={(x) => set('tax', { ...v.tax, [k]: x })}
              blocked={TAX.filter(([o]) => o !== k).flatMap(([o]) => v.tax[o])} />
          </div>
        ))}
      </div>
      <div style={{ display: 'flex', gap: 8, marginTop: 18 }}>
        <Why reason={!v.name.trim() && 'Give the use case a name.'}><button type="button" className="btn-primary" disabled={busy || !v.name.trim()} onClick={save}>{uc ? 'Save' : 'Add use case'}</button></Why>
        <button type="button" className="btn-ghost" onClick={onClose}>Cancel</button>
      </div>
    </Modal>
  );
}
