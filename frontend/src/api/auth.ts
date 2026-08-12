import { requestJson, setAccessToken } from './client';
import { saveUser } from '../stores/authStore';

export interface TokenResponse {
  access_token: string;
  token_type: string;
  user: { id: string; name: string; email: string; role: string; username?: string };
}

export async function login(payload: { username?: string; email?: string; password: string }) {
  const res = await requestJson<TokenResponse>('/auth/login', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  setAccessToken(res.access_token);
  saveUser({ id: res.user.id, username: res.user.name, email: res.user.email, role: res.user.role as any });
  return res;
}

export async function register(payload: { name: string; email: string; password: string }) {
  const res = await requestJson<TokenResponse>('/auth/register', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  setAccessToken(res.access_token);
  saveUser({ id: res.user.id, username: res.user.name, email: res.user.email, role: res.user.role as any });
  return res;
}

export function me() {
  return requestJson('/auth/me');
}
