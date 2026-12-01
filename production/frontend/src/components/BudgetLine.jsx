import { useFetch } from '../api/useFetch.js';

const usd = (cents) => `$${(cents / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

// The Bolna wallet against this agent's cost per dial (GET /api/agents/<id>/budget; cents). With `dials` (a run's
// size or cap), warns when the run costs more than the balance and names the dials that fit — the backend refuses
// that run (budget.require), so this is the suggestion before you press the button.
export default function BudgetLine({ agentId, dials }) {
  const q = useFetch(`/api/agents/${agentId}/budget?dials=${dials || 0}`);
  const b = q.data;
  if (q.error) return <div className="budget-line budget-bad">Bolna balance unavailable: {q.error.message ?? String(q.error)}</div>;
  if (!b) return <div className="budget-line muted">Checking the Bolna balance…</div>;
  if (b.blocked_since) {
    return (
      <div className="budget-line budget-bad">
        Dialling is blocked: Bolna refused a call for low balance ({usd(b.wallet)} left). Top up Bolna; runs start again
        once the balance goes up.
      </div>
    );
  }
  const over = dials > 0 && b.projected !== null && b.projected > b.wallet;
  return (
    <div className={`budget-line ${over ? 'budget-bad' : ''}`}>
      Bolna balance <strong>{usd(b.wallet)}</strong>
      {b.per_dial === null ? ' · no cost history for this agent yet'
        : <> · about {b.per_dial.toFixed(2)}¢ a dial → covers about <strong>{b.affordable.toLocaleString('en-IN')}</strong> dials</>}
      {dials > 0 && b.projected !== null && (over
        ? (
          <div>
            A run of {dials.toLocaleString('en-IN')} dials ≈ {usd(b.projected)}, more than the balance. Lower it to{' '}
            <strong>{b.affordable.toLocaleString('en-IN')}</strong> dials (cap per run), or top up Bolna.
          </div>
        )
        : <> · this run ({dials.toLocaleString('en-IN')} dials) ≈ {usd(b.projected)}</>)}
    </div>
  );
}
