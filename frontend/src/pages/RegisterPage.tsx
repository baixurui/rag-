import { useState } from 'react';
import { AuthHero } from '../components/auth/AuthHero';
import { register } from '../api/auth';
import { loadUser } from '../stores/authStore';

export function RegisterPage() {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  if (loadUser()) {
    window.location.hash = '#/dashboard';
    return null;
  }

  async function handleRegister() {
    if (!name.trim() || !email.trim() || !password) return;
    setError('');
    setLoading(true);
    try {
      await register({ name: name.trim(), email: email.trim(), password });
      window.location.hash = '#/dashboard';
    } catch (e: any) {
      setError(e.message || '注册失败');
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="auth-page">
      <AuthHero />
      <section className="auth-panel card">
        <h1>注册账号</h1>
        {error && <p className="error">{error}</p>}
        <label>用户名<input aria-label="用户名" value={name} onChange={e => setName(e.target.value)} /></label>
        <label>邮箱<input aria-label="邮箱" value={email} onChange={e => setEmail(e.target.value)} /></label>
        <label>密码<input aria-label="密码" type="password" value={password} onChange={e => setPassword(e.target.value)} /></label>
        <button onClick={handleRegister} disabled={loading}>{loading ? '注册中...' : '注册'}</button>
        <p style={{marginTop:12}}>已有账号？<a href="#/login">去登录</a></p>
      </section>
    </main>
  );
}
