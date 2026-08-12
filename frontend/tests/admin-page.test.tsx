import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AdminPage } from '../src/pages/AdminPage';
import { saveUser } from '../src/stores/authStore';

describe('admin page permissions', () => {
  afterEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('does not request super-admin user list for knowledge-base admins', async () => {
    saveUser({ id: 'kbadmin-1', username: 'kbadmin', email: 'kbadmin@test.com', role: 'ADMIN' });
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response('[]', { status: 200, headers: { 'Content-Type': 'application/json' } }),
    );

    render(<AdminPage />);

    expect(screen.getByRole('heading', { name: '后台管理' })).toBeTruthy();
    await waitFor(() => expect(fetchMock).not.toHaveBeenCalledWith(
      expect.stringContaining('/admin/users?size=50'),
      expect.anything(),
    ));
  });

  it('uses Chinese knowledge-base assignment labels instead of KB ID text', async () => {
    saveUser({ id: 'root-1', username: 'admin', email: 'admin@example.com', role: 'SUPER_ADMIN' });
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/admin/users')) {
        return new Response(JSON.stringify([
          { id: 'normal-1', username: 'normaluser', email: 'normal@test.com', role: 'USER' },
        ]), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      if (url.includes('/knowledge-bases')) {
        return new Response(JSON.stringify([
          { id: 'kb-1', name: '管理员自建知识库', document_count: 0 },
        ]), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      if (url.includes('/admin/kb-admins/kb-1')) {
        return new Response(JSON.stringify([]), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      return new Response(JSON.stringify([]), { status: 200, headers: { 'Content-Type': 'application/json' } });
    });

    render(<AdminPage />);
    fireEvent.click(screen.getByRole('button', { name: '知识库权限' }));

    expect(await screen.findByText('选择知识库')).toBeTruthy();
    expect(screen.getByText('选择用户')).toBeTruthy();
    expect(screen.queryByText('KB 管理员')).toBeNull();
    expect(screen.queryByPlaceholderText('输入 KB ID')).toBeNull();
  });
});
