import { useEffect, useState } from 'react';
import { requestJson } from '../api/client';

interface AuditRecord { id: string; anonymized_user: string; action: string; detail: string; kb_id: string | null; created_at: string | null; }

export function AuditLogPage() {
  const [logs, setLogs] = useState<AuditRecord[]>([]);
  const [actionFilter, setActionFilter] = useState('');
  const [page, setPage] = useState(1);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [error, setError] = useState('');

  async function load(pageNum: number = 1) {
    setError('');
    try {
      let qs = `page=${pageNum}&size=20`;
      if (actionFilter) qs += `&action=${actionFilter}`;
      const data = await requestJson<AuditRecord[]>(`/admin/audit-logs?${qs}`);
      setLogs(data);
      setPage(pageNum);
    } catch (e: any) { setError(e.message); }
  }

  useEffect(() => { load(1); }, []);

  return (
    <section>
      <h1>操作日志</h1>
      {error && <p className="error">{error}</p>}
      <div style={{ marginBottom: 12, display: 'flex', gap: 8 }}>
        <select value={actionFilter} onChange={e => setActionFilter(e.target.value)}>
          <option value="">全部操作</option>
          <option value="chat">对话</option>
          <option value="upload">上传</option>
          <option value="delete">删除</option>
          <option value="login">登录</option>
        </select>
        <button onClick={() => load(1)}>查询</button>
      </div>
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead><tr><th>用户</th><th>操作</th><th>时间</th><th>详情</th></tr></thead>
        <tbody>
          {logs.map(log => (
            <tr key={log.id}>
              <td>{log.anonymized_user}</td>
              <td>{log.action}</td>
              <td>{log.created_at?.slice(0, 19) || '-'}</td>
              <td>
                <button onClick={() => setExpanded(expanded === log.id ? null : log.id)}>
                  {expanded === log.id ? '收起' : '详情'}
                </button>
              </td>
            </tr>
          ))}
          {logs.length === 0 && <tr><td colSpan={4}>暂无日志</td></tr>}
        </tbody>
      </table>
      {expanded && (
        <pre style={{ marginTop: 12, padding: 12, background: '#f3f4f6', borderRadius: 4, maxHeight: 300, overflow: 'auto' }}>
          {logs.find(l => l.id === expanded)?.detail || '无详情'}
        </pre>
      )}
      <div style={{ marginTop: 12, display: 'flex', gap: 8 }}>
        <button disabled={page <= 1} onClick={() => load(page - 1)}>上一页</button>
        <span>第 {page} 页</span>
        <button disabled={logs.length < 20} onClick={() => load(page + 1)}>下一页</button>
      </div>
    </section>
  );
}
