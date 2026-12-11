import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../api/client.js';
import { useFetch } from '../api/useFetch.js';
import { useAuth } from '../contexts/AuthContext.jsx';
import { fmtIST } from '../utils/format.js';
import { toast } from '../utils/toast.js';
import { PageHead, PageState, Card, Table, Empty, Modal } from '../components/ui.jsx';
import { IconPlus, IconReload } from '../components/icons.jsx';

export default function Agents() {
  const { user } = useAuth();
  const q = useFetch('/api/agents');
  const [busy, setBusy] = useState(false);
  const [creating, setCreating] = useState(false);

  async function refresh() {
    setBusy(true);
    try {
      const r = await api.post('/api/agents/refresh', undefined, { silent: true });
      const n = await api.post('/api/numbers/refresh', undefined, { silent: true });
      toast(`${r.count} agents and ${n.count} numbers synced`, 'success');
      q.reload();
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      setBusy(false);
    }
  }

  const cols = [
    { key: 'name', label: 'Agent', render: (a) => <Link to={`/agents/${a.id}`}>{a.name}</Link> },
    { key: 'vertical', label: 'Department', render: (a) => (a.vertical === 'BOTH' ? 'Both' : a.vertical.toLowerCase()) },
    { key: 'caller_name', label: 'Caller name', render: (a) => a.caller_name || '—' },
    { key: 'default_from_number', label: 'Default number', render: (a) => a.default_from_number || '—' },
    { key: 'variables', label: 'Variables', render: (a) => a.variables.join(', ') || '—' },
    { key: 'last_synced_at', label: 'Synced', render: (a) => fmtIST(a.last_synced_at) },
  ];

  return (
    <>
      <PageHead title="Agents"
        actions={user.role === 'ADMIN' && (
          <span style={{ display: 'flex', gap: 8 }}>
            <button type="button" className="btn-ghost" disabled={busy} onClick={refresh}><IconReload size={16} /> Refresh from Bolna</button>
            <button type="button" className="btn-primary" onClick={() => setCreating(true)}><IconPlus size={16} /> New agent</button>
          </span>
        )} />
      {creating && <NewAgent agents={q.data?.items ?? []} onClose={() => setCreating(false)} />}
      <PageState loading={q.loading} error={q.error} onRetry={q.reload} />
      {q.data && (q.data.items.length
        ? <Card><Table cols={cols} rows={q.data.items} /></Card>
        : <Empty>No agents yet.</Empty>)}
    </>
  );
}

// Bolna's documented minimal create body (POST /v2/agent).
const MINIMAL = {
  agent_config: {
    agent_name: 'My First Agent',
    agent_welcome_message: 'Hi! How can I help you today?',
    tasks: [{
      task_type: 'conversation',
      toolchain: { execution: 'sequential', pipelines: [['transcriber', 'llm', 'synthesizer']] },
      tools_config: {
        llm_agent: { agent_type: 'simple_llm_agent', agent_flow_type: 'streaming',
          llm_config: { provider: 'openai', model: 'gpt-5.4-mini', max_tokens: 150, temperature: 1 } },
        synthesizer: { provider: 'elevenlabs', provider_config: { voice: 'Angelica', voice_id: 'IkSv4tkouLJ6kYsQA7XD', model: 'eleven_turbo_v2_5' },
          stream: true, buffer_size: 250, audio_format: 'wav' },
        transcriber: { provider: 'deepgram', model: 'nova-3', language: 'en', stream: true, encoding: 'linear16', sampling_rate: 16000, endpointing: 250 },
        input: { provider: 'plivo', format: 'wav' },
        output: { provider: 'plivo', format: 'wav' },
      },
      task_config: { call_terminate: 90, hangup_after_silence: 10 },
    }],
  },
  agent_prompts: { task_1: { system_prompt: 'You are a helpful assistant. Keep replies short and friendly.' } },
};

function NewAgent({ agents, onClose }) {
  const nav = useNavigate();
  const [text, setText] = useState(JSON.stringify(MINIMAL, null, 2));
  const [busy, setBusy] = useState(false);

  async function copyFrom(id) {
    if (!id) { setText(JSON.stringify(MINIMAL, null, 2)); return; }
    try {
      const r = await api.get(`/api/agents/${id}/bolna`, { fresh: true });
      const e = r.editable;
      setText(JSON.stringify({ ...e, agent_config: { ...e.agent_config, agent_name: `${e.agent_config.agent_name} (copy)` } }, null, 2));
    } catch (err) {
      toast(err.message, 'error');
    }
  }
  async function create() {
    let body;
    try { body = JSON.parse(text); } catch (e) { toast(`Not valid JSON: ${e.message}`, 'error'); return; }
    setBusy(true);
    try {
      const r = await api.post('/api/agents', body, { silent: true });
      toast(`Created on Bolna · set its department on its page`, 'success');
      if (r.id) nav(`/agents/${r.id}`); else onClose();
    } catch (err) {
      toast(err.message, 'error');
      setBusy(false);
    }
  }
  return (
    <Modal open onClose={onClose} title="New agent">
      <label>Start from</label>
      <select onChange={(e) => copyFrom(e.target.value)} defaultValue="">
        <option value="">Bolna's minimal example</option>
        {agents.map((a) => <option key={a.id} value={a.id}>Copy of {a.name}</option>)}
      </select>
      <label className="mt">agent_config + agent_prompts (JSON)</label>
      <textarea className="prompt-edit" rows={24} value={text} onChange={(e) => setText(e.target.value)} />
      <div className="mt" style={{ display: 'flex', gap: 8 }}>
        <button type="button" className="btn-primary" disabled={busy} onClick={create}>Create on Bolna</button>
        <button type="button" className="btn-ghost" onClick={onClose}>Cancel</button>
      </div>
    </Modal>
  );
}
