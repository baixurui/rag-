import { loadToken, saveToken } from '../stores/authStore';

const VITE_API = import.meta.env.VITE_API_BASE_URL;

export function resolveApiBaseUrl(
  viteApi: string | undefined,
  location: Pick<Location, 'protocol' | 'hostname'> = window.location,
): string {
  if (viteApi && viteApi !== 'undefined') return viteApi;
  return `${location.protocol}//${location.hostname}:8010/api/v1`;
}

export const API_BASE_URL = resolveApiBaseUrl(VITE_API);

let token = loadToken();
if (token) (window as any).__accessToken = token;

export function setAccessToken(t: string | null) {
  token = t;
  saveToken(t);
  (window as any).__accessToken = t;
}

export function getToken(): string | null {
  return token;
}

export function parseApiErrorBody(body: any): string {
  if (!body) return '请求失败';
  if (typeof body === 'string') return body;
  if (typeof body.message === 'string' && body.message) return body.message;
  if (typeof body.detail === 'string' && body.detail) return body.detail;
  if (Array.isArray(body.detail) && body.detail.length > 0) {
    const first = body.detail[0];
    if (typeof first === 'string') return first;
    if (typeof first?.msg === 'string') return first.msg;
    if (typeof first?.message === 'string') return first.message;
  }
  return '请求失败';
}

export async function parseApiError(resp: Response): Promise<Error> {
  const body = await resp.json().catch(() => null);
  return new Error(parseApiErrorBody(body));
}

export async function requestJson<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (!headers.has('Content-Type') && options.body) {
    headers.set('Content-Type', 'application/json');
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const resp = await fetch(`${API_BASE_URL}${path}`, { ...options, headers });
  if (resp.status === 204) return undefined as T;
  if (!resp.ok) {
    throw await parseApiError(resp);
  }
  return resp.json() as Promise<T>;
}
