import { useEffect, useState } from 'react';
import { api } from '../api/client.js';
import { IconInfo } from './icons.jsx';

const POLL_MS = 10000; // the backend pulls Bolna every 10 s

// Polls /api/sync/pulse for the department: a call saved after the first poll -> "New rows added" until the page is
// reloaded (clicking reloads). No connection-problem notice (removed at the user's request). Hidden tabs skip the
// poll; a failed poll is ignored.
export default function LiveNotices({ dept }) {
  const [fresh, setFresh] = useState(false);

  useEffect(() => {
    let base; // the newest call (epoch s, or null) at this department's first poll
    let live = true;
    async function poll() {
      if (document.hidden) return;
      try {
        const r = await api.get(`/api/sync/pulse?dept=${dept}`);
        if (!live) return;
        if (base === undefined) base = r.latest;
        else if (r.latest > base) setFresh(true);
      } catch {
        // ponytail: a missed poll just waits for the next one (no notice, by request)
      }
    }
    poll();
    const t = setInterval(poll, POLL_MS);
    return () => { live = false; clearInterval(t); };
  }, [dept]);

  if (!fresh) return null;
  return (
    <div className="toaster live-notices">
      <div className="toast toast-info" role="status" onClick={() => window.location.reload()}>
        <span className="toast-ic"><IconInfo /></span>
        <span className="toast-msg">New rows added, pls reload</span>
        <button type="button" className="btn-link">Reload</button>
      </div>
    </div>
  );
}
