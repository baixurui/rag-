export type Role = 'SUPER_ADMIN' | 'ADMIN' | 'AUDITOR' | 'USER';

export function isStaffRole(role?: Role | null): boolean {
  return role === 'SUPER_ADMIN' || role === 'ADMIN' || role === 'AUDITOR';
}

export function isAdminRole(role?: Role | null): boolean {
  return role === 'SUPER_ADMIN' || role === 'ADMIN';
}

export interface AuthUser {
  id: string;
  username: string;
  email: string;
  role: Role;
}

const KEY = 'my-rag-user';

export function loadUser(): AuthUser | null {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as AuthUser) : null;
  } catch {
    return null;
  }
}

export function saveUser(user: AuthUser | null) {
  if (user) {
    localStorage.setItem(KEY, JSON.stringify(user));
  } else {
    localStorage.removeItem(KEY);
    localStorage.removeItem('my-rag-token');
  }
}

export function loadToken(): string | null {
  return localStorage.getItem('my-rag-token');
}

export function saveToken(token: string | null) {
  if (token) {
    localStorage.setItem('my-rag-token', token);
  } else {
    localStorage.removeItem('my-rag-token');
  }
}
