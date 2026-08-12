import { useState } from 'react';
import { AuthHero } from '../components/auth/AuthHero';
import { login } from '../api/auth';
import { loadUser } from '../stores/authStore';

export function LoginPage() {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  if (loadUser()) {
    window.location.hash = '#/dashboard';
    return null;
  }

  async function handleLogin() {
    if (!username.trim() || !password) return;
    setError('');
    setLoading(true);
    try {
      await login({ username: username.trim(), password });
      window.location.hash = '#/dashboard';
    } catch (e: any) {
      setError(e.message || '登录失败');
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="auth-page">
      <AuthHero />
      <section className="auth-panel card">
        <h1>登录企业 RAG 知识库</h1>
        {error && <p className="error">{error}</p>}
        <label>用户名<input aria-label="用户名" value={username} onChange={e => setUsername(e.target.value)} onKeyDown={e => e.key === 'Enter' && handleLogin()} /></label>
        <label>密码<input aria-label="密码" type="password" value={password} onChange={e => setPassword(e.target.value)} onKeyDown={e => e.key === 'Enter' && handleLogin()} /></label>
        <button onClick={handleLogin} disabled={loading}>{loading ? '登录中...' : '登录'}</button>
        <p style={{marginTop:12}}>没有账号？<a href="#/register">去注册</a></p>
      </section>
    </main>
  );
}
