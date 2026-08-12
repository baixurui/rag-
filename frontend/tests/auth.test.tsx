import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { LoginPage } from '../src/pages/LoginPage';
import { RegisterPage } from '../src/pages/RegisterPage';

describe('auth pages', () => {
  it('renders login form', () => {
    localStorage.clear();
    render(<LoginPage />);
    expect(screen.getByRole('heading', { name: '登录企业 RAG 知识库' })).toBeTruthy();
    expect(screen.getByLabelText('用户名')).toBeTruthy();
    expect(screen.getByLabelText('密码')).toBeTruthy();
  });

  it('renders register form', () => {
    localStorage.clear();
    render(<RegisterPage />);
    expect(screen.getByRole('heading', { name: '注册账号' })).toBeTruthy();
    expect(screen.getByLabelText('邮箱')).toBeTruthy();
  });
});
