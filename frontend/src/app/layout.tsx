import { DashboardPage } from '../pages/DashboardPage';
import { KnowledgeBasePage } from '../pages/KnowledgeBasePage';
import { ChatPage } from '../pages/ChatPage';
import { LoginPage } from '../pages/LoginPage';
import { RegisterPage } from '../pages/RegisterPage';
import { AdminPage } from '../pages/AdminPage';
import { AuditLogPage } from '../pages/AuditLogPage';
import { loadUser, saveUser } from '../stores/authStore';

const pages: Record<string, () => JSX.Element> = {
  '/dashboard': DashboardPage,
  '/knowledge-bases': KnowledgeBasePage,
  '/chat': ChatPage,
  '/login': LoginPage,
  '/register': RegisterPage,
  '/admin': AdminPage,
  '/audit-logs': AuditLogPage,
};

export function AppLayout({ path }: { path: string }) {
  const user = loadUser();
  const isAdmin = user?.role === 'ADMIN' || user?.role === 'SUPER_ADMIN';

  function logout() {
    saveUser(null);
    window.location.hash = '#/login';
  }

  const Page = pages[path] || DashboardPage;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">企业 RAG</div>
        <nav>
          <a href="#/dashboard">首页</a>
          <a href="#/knowledge-bases">知识库管理</a>
          <a href="#/chat">智能问答</a>
          {isAdmin && <a href="#/admin">后台管理</a>}
          {isAdmin && <a href="#/audit-logs">操作日志</a>}
        </nav>
      </aside>
      <div className="main-area">
        <header className="topbar">
          <div className="topbar-spacer" />
          <div className="topbar-user">
            {user ? (
              <div className="user-info">
                <span className="user-name">
                  {user.username}
                  {isAdmin && <span className="admin-badge">管理员</span>}
                </span>
                <button onClick={logout} className="logout-btn">登出</button>
              </div>
            ) : (
              <a href="#/login" className="login-btn">登录</a>
            )}
          </div>
        </header>
        <main className="main-panel">
          <Page />
        </main>
      </div>
    </div>
  );
}
