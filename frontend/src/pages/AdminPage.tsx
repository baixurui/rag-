import { useEffect, useState } from 'react';
import { API_BASE_URL } from '../api/client';
import { loadUser } from '../stores/authStore';

interface UserItem { id: string; username: string; email: string; role: string; }
interface KnowledgeBaseItem { id: string; name: string; document_count?: number; }
interface KbAdminItem { id: string; username: string; email: string; }
interface QuestionRecord { anonymized_user: string; answer: string; feedback: string | null; citations: any[]; }

async function authed(method: string, path: string, body?: any) {
  const token = (window as any).__accessToken;
  const headers: Record<string, string> = {};
  if (token) headers['Authorization'] = `Bearer ${token}`;
  if (body) headers['Content-Type'] = 'application/json';
  const resp = await fetch(`${API_BASE_URL}${path}`, { method, headers, body: body ? JSON.stringify(body) : undefined });
  if (!resp.ok) throw new Error(`${method} ${path} ${resp.status}`);
  if (resp.status === 204) return null;
  return resp.json();
}

export function AdminPage() {
  const currentUser = loadUser();
  const isSuperAdmin = currentUser?.role === 'SUPER_ADMIN';
  const [tab, setTab] = useState<'users' | 'kb-admins' | 'questions'>(isSuperAdmin ? 'users' : 'questions');
  const [users, setUsers] = useState<UserItem[]>([]);
  const [knowledgeBases, setKnowledgeBases] = useState<KnowledgeBaseItem[]>([]);
  const [kbAdmins, setKbAdmins] = useState<KbAdminItem[]>([]);
  const [questions, setQuestions] = useState<QuestionRecord[]>([]);
  const [kbId, setKbId] = useState('');
  const [selectedUserId, setSelectedUserId] = useState('');
  const [msg, setMsg] = useState('');

  useEffect(() => {
    if (tab === 'users' && isSuperAdmin) loadUsers();
    if (tab === 'questions') loadQuestions();
  }, [tab, isSuperAdmin]);

  async function loadUsers() {
    if (!isSuperAdmin) return;
    try { setUsers(await authed('GET', '/admin/users?size=50')); } catch (e: any) { setMsg(e.message); }
  }
  async function loadKnowledgeBases() {
    try {
      const items = await authed('GET', '/knowledge-bases');
      setKnowledgeBases(items);
      if (!kbId && items.length > 0) setKbId(items[0].id);
    } catch (e: any) { setMsg(e.message); }
  }
  async function openKnowledgeBasePermissions() {
    setTab('kb-admins');
    if (isSuperAdmin && users.length === 0) await loadUsers();
    await loadKnowledgeBases();
  }
  async function changeRole(userId: string, role: string) {
    try { await authed('PATCH', `/admin/users/${userId}/role`, { role }); loadUsers(); } catch (e: any) { setMsg(e.message); }
  }
  async function loadKbAdmins() {
    if (!kbId) return;
    try { setKbAdmins(await authed('GET', `/admin/kb-admins/${kbId}`)); } catch (e: any) { setMsg(e.message); }
  }
  async function addKbAdmin(userId: string = selectedUserId) {
    if (!kbId || !userId) { setMsg('请选择知识库和用户'); return; }
    try { await authed('POST', '/admin/kb-admins', { user_id: userId, kb_id: kbId }); loadKbAdmins(); } catch (e: any) { setMsg(e.message); }
  }
  async function removeKbAdmin(uid: string) {
    try { await authed('DELETE', `/admin/kb-admins/${uid}/${kbId}`); loadKbAdmins(); } catch (e: any) { setMsg(e.message); }
  }
  async function loadQuestions() {
    try { setQuestions(await authed('GET', '/admin/questions')); } catch (e: any) { setMsg(e.message); }
  }

  return (
    <section>
      <h1>后台管理</h1>
      {msg && <p className="error" onClick={() => setMsg('')}>{msg}</p>}
      <div style={{ display: 'flex', gap: 8, marginBottom: 16 }}>
        {isSuperAdmin && <button onClick={() => setTab('users')} style={{ fontWeight: tab === 'users' ? 'bold' : 'normal' }}>用户管理</button>}
        <button onClick={openKnowledgeBasePermissions} style={{ fontWeight: tab === 'kb-admins' ? 'bold' : 'normal' }}>知识库权限</button>
        <button onClick={() => { setTab('questions'); loadQuestions(); }} style={{ fontWeight: tab === 'questions' ? 'bold' : 'normal' }}>提问记录</button>
      </div>

      {tab === 'users' && (
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead><tr><th>用户名</th><th>邮箱</th><th>角色</th><th>操作</th></tr></thead>
          <tbody>
            {users.map(u => (
              <tr key={u.id}>
                <td>{u.username}</td>
                <td>{u.email}</td>
                <td>
                  <select value={u.role} onChange={e => changeRole(u.id, e.target.value)}>
                    <option value="USER">用户</option>
                    <option value="ADMIN">管理员</option>
                    <option value="AUDITOR">审核员</option>
                    <option value="SUPER_ADMIN">超级管理员</option>
                  </select>
                </td>
                <td><button onClick={() => changeRole(u.id, u.role)}>保存</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {tab === 'kb-admins' && (
        <div>
          <div style={{ marginBottom: 12, display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <label>选择知识库
              <select value={kbId} onChange={e => { setKbId(e.target.value); setKbAdmins([]); }}>
                <option value="">请选择知识库</option>
                {knowledgeBases.map(kb => <option key={kb.id} value={kb.id}>{kb.name}</option>)}
              </select>
            </label>
            <button onClick={loadKbAdmins}>查询已分配用户</button>
            {isSuperAdmin && (
              <>
                <label>选择用户
                  <select value={selectedUserId} onChange={e => setSelectedUserId(e.target.value)}>
                    <option value="">请选择用户</option>
                    {users.map(u => <option key={u.id} value={u.id}>{u.username}（{u.email}）</option>)}
                  </select>
                </label>
                <button onClick={() => addKbAdmin()}>分配知识库权限</button>
              </>
            )}
          </div>
          {kbAdmins.map(a => (
            <div key={a.id} style={{ display: 'flex', justifyContent: 'space-between', padding: 4, borderBottom: '1px solid #e5e7eb' }}>
              <span>{a.username} ({a.email})</span>
              {isSuperAdmin && <button onClick={() => removeKbAdmin(a.id)}>移除</button>}
            </div>
          ))}
        </div>
      )}

      {tab === 'questions' && (
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead><tr><th>提问者</th><th>回答摘要</th><th>赞/踩</th></tr></thead>
          <tbody>
            {questions.map((q, i) => (
              <tr key={i}>
                <td>{q.anonymized_user}</td>
                <td style={{ maxWidth: 400, overflow: 'hidden', textOverflow: 'ellipsis' }} title={q.answer}>{q.answer?.slice(0, 100)}</td>
                <td>{q.feedback || '-'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
