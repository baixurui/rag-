import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DocumentList } from '../src/components/knowledge-base/DocumentList';
import { KnowledgeBaseList } from '../src/components/knowledge-base/KnowledgeBaseList';
import { KnowledgeBasePage } from '../src/pages/KnowledgeBasePage';

describe('knowledge base page', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.location.hash = '';
  });

  it('shows heading and input', () => {
    render(<KnowledgeBasePage />);
    expect(screen.getByText('知识库管理')).toBeTruthy();
    expect(screen.getByLabelText('知识库名称')).toBeTruthy();
    expect(screen.getByText('新建知识库')).toBeTruthy();
  });

  it('shows upload panel, document list section, preview and chunk scroll areas', () => {
    render(<KnowledgeBasePage />);
    expect(screen.getByText('多知识库管理')).toBeTruthy();
    expect(screen.getByText('文件列表')).toBeTruthy();
    expect(screen.getByTestId('document-preview-scroll')).toHaveClass('scroll-area');
    expect(screen.getByTestId('chunk-preview-scroll')).toHaveClass('scroll-area');
  });

  it('shows research secondary tags when the seeded knowledge base is selected', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/knowledge-bases')) {
        return new Response(JSON.stringify([
          { id: 'kb-research', name: '研究中心知识库', document_count: 0 },
        ]), { status: 200 });
      }
      if (url.endsWith('/tags')) {
        return new Response(JSON.stringify({ tags: ['课题研究库', '技术支持库'] }), { status: 200 });
      }
      if (url.includes('/documents?kb_id=kb-research')) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: 'unexpected request' }), { status: 500 });
    });

    render(<KnowledgeBasePage />);
    const researchKb = await screen.findByText((_, element) => element?.textContent === '📁 研究中心知识库');
    fireEvent.click(researchKb);

    await waitFor(() => expect(screen.getByText('课题研究库')).toBeTruthy());
    expect(screen.getByText('技术支持库')).toBeTruthy();
  });

  it('opens and selects a document from the doc hash parameter', async () => {
    window.location.hash = '#/knowledge-bases?doc=doc-1';

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/knowledge-bases')) {
        return new Response(JSON.stringify([
          { id: 'kb-1', name: '研究中心知识库', document_count: 1 },
        ]), { status: 200 });
      }
      if (url.endsWith('/knowledge-bases/kb-1/documents')) {
        return new Response(JSON.stringify([
          { id: 'doc-1', name: 'source.pdf', tags: ['课题研究库'] },
        ]), { status: 200 });
      }
      if (url.endsWith('/documents/doc-1/chunks')) {
        return new Response(JSON.stringify({
          previewText: '源文档全文',
          chunks: [{ id: 1, tokens: 8, text: '引用切块内容' }],
        }), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: `unexpected request: ${url}` }), { status: 500 });
    });

    render(<KnowledgeBasePage />);

    expect(await screen.findByText('源文档全文')).toBeTruthy();
    const docName = screen.getByText((_, element) => element?.textContent === '📄 source.pdf');
    expect(docName.closest('div')).toHaveStyle({ background: '#eff6ff' });
    expect(screen.getByText('引用切块内容')).toBeTruthy();
  });
});

describe('knowledge base list buttons', () => {
  it('does not keep the old white inline styling on action buttons', () => {
    render(
      <KnowledgeBaseList
        items={[{ id: 'kb-1', name: '研究中心', document_count: 1 }]}
        selected="kb-1"
        onDelete={() => {}}
        onSelect={() => {}}
        onRename={() => {}}
      />
    );

    const renameButton = screen.getByRole('button', { name: '重命名' });
    const deleteButton = screen.getByRole('button', { name: '删除' });

    expect(renameButton).not.toHaveStyle({ background: '#fff' });
    expect(renameButton).not.toHaveStyle({ border: '1px solid #d1d5db' });
    expect(deleteButton).not.toHaveStyle({ background: '#fff' });
    expect(deleteButton).not.toHaveStyle({ border: '1px solid #fca5a5' });
    expect(deleteButton).not.toHaveStyle({ color: '#dc2626' });
  });

  it('shows text rename controls when clicking the rename button', () => {
    render(
      <KnowledgeBaseList
        items={[{ id: 'kb-1', name: '研究中心', document_count: 1 }]}
        selected="kb-1"
        onDelete={() => {}}
        onSelect={() => {}}
        onRename={() => {}}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: '重命名' }));

    expect(screen.getByLabelText('编辑知识库名称')).toHaveValue('研究中心');
    expect(screen.getByRole('button', { name: '保存' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '取消' })).toBeTruthy();
  });
});

describe('document list buttons', () => {
  it('does not keep the old white inline styling on action buttons', () => {
    render(
      <DocumentList
        documents={[{ id: 'doc-1', name: '测试文件.pdf', tags: ['研究中心'] }]}
        selectedDoc="doc-1"
        onDelete={() => {}}
        onSelect={() => {}}
      />
    );

    const downloadButton = screen.getByRole('button', { name: '下载' });
    const detailButton = screen.getByRole('button', { name: '详情' });
    const deleteButton = screen.getByRole('button', { name: '删除' });

    expect(downloadButton).not.toHaveStyle({ background: '#fff' });
    expect(downloadButton).not.toHaveStyle({ border: '1px solid #d1d5db' });
    expect(detailButton).not.toHaveStyle({ background: '#fff' });
    expect(detailButton).not.toHaveStyle({ border: '1px solid #d1d5db' });
    expect(deleteButton).not.toHaveStyle({ background: '#fff' });
    expect(deleteButton).not.toHaveStyle({ border: '1px solid #fca5a5' });
    expect(deleteButton).not.toHaveStyle({ color: '#dc2626' });
  });
});
