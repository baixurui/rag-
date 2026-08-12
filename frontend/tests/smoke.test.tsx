import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AppRouter } from '../src/app/router';

describe('frontend skeleton', () => {
  it('renders brand and dashboard', () => {
    render(<AppRouter />);
    expect(screen.getByText('企业 RAG')).toBeTruthy();
    expect(screen.getByText('首页 Dashboard')).toBeTruthy();
  });
});
