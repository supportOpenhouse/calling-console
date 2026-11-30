import { useAuth } from '../contexts/AuthContext.jsx';
import { userDepts } from '../utils/format.js';
import { PageHead, Card } from '../components/ui.jsx';

const ROLE = { ADMIN: 'Owner', HEAD: 'Head', MANAGER: 'Manager', VIEWER: 'Viewer' };

export default function Profile() {
  const { user } = useAuth();
  const depts = userDepts(user).map((d) => d[0].toUpperCase() + d.slice(1));
  return (
    <>
      <PageHead title="Profile" />
      <div style={{ maxWidth: 640 }}>
        <Card title="Account">
          <dl className="kv">
            <dt>Name</dt><dd>{user.name || '—'}</dd>
            <dt>Email</dt><dd>{user.email}</dd>
            <dt>Role</dt><dd>{ROLE[user.role] ?? user.role}</dd>
            <dt>Departments</dt><dd>{depts.join(', ')}</dd>
            <dt>Use cases</dt><dd>{user.use_case_ids.length ? `${user.use_case_ids.length} assigned` : 'All in your departments'}</dd>
          </dl>
        </Card>
      </div>
    </>
  );
}
