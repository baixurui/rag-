import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { AppLayout } from '../src/app/layout';
import { saveUser } from '../src/stores/authStore';

describe('sidebar', () => {
  afterEach(() => localStorage.clear());

  it('shows admin badge for admin users', () => {
    saveUser({ id: '1', username: 'admin', email: 'admin@example.com', role: 'ADMIN' });
    render(<AppLayout path="/dashboard" />);
    expect(screen.getByText('管理员')).toBeTruthy();
  });

  it('no admin badge for regular users', () => {
    saveUser({ id: '2', username: 'user', email: 'user@example.com', role: 'USER' });
    render(<AppLayout path="/dashboard" />);
    expect(screen.queryByText('管理员')).toBeNull();
  });

  it('shows login link when no user', () => {
    localStorage.clear();
    render(<AppLayout path="/dashboard" />);
    expect(screen.getByText('登录')).toBeTruthy();
  });
});
