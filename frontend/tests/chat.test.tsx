import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, afterEach } from 'vitest';
import { ChatPage } from '../src/pages/ChatPage';
import { MessageList } from '../src/components/chat/MessageList';
import CitationSplitPanel from '../src/components/chat/CitationSplitPanel';
import { FeedbackButtons } from '../src/components/chat/FeedbackButtons';
import * as documentsApi from '../src/api/documents';

describe('chat page', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  it('renders sidebar and welcome area', () => {
    render(<ChatPage />);
    expect(screen.getByText('对话记录')).toBeTruthy();
    expect(screen.getByText('企业 RAG 知识库')).toBeTruthy();
  });

  it('shows new chat button', () => {
    render(<ChatPage />);
    expect(screen.getByText('+ 新建对话')).toBeTruthy();
  });

  it('shows input area', () => {
    render(<ChatPage />);
    expect(screen.getByLabelText('输入问题')).toBeTruthy();
  });

  it('handles shift+enter for newline', () => {
    render(<ChatPage />);
    const input = screen.getByLabelText('输入问题');
    fireEvent.change(input, { target: { value: '第一行' } });
    fireEvent.keyDown(input, { key: 'Enter', shiftKey: true });
    expect((input as HTMLTextAreaElement).value).toContain('\n');
  });

  it('keeps the selected knowledge base aligned with the active session', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/chat/sessions')) {
        return new Response(JSON.stringify([
          {
            id: 'session-finance',
            title: '金融会话',
            kb_ids: ['kb-finance'],
            updatedAt: '2026-08-06T00:00:00Z',
          },
        ]), { status: 200 });
      }
      if (url.endsWith('/knowledge-bases')) {
        return new Response(JSON.stringify([
          { id: 'kb-transport', name: '运输风险知识库' },
          { id: 'kb-finance', name: '金融数据库' },
        ]), { status: 200 });
      }
      if (url.endsWith('/chat/sessions/session-finance/messages')) {
        return new Response(JSON.stringify([
          { id: 'msg-1', role: 'assistant', content: '旧金融回答', citations: [] },
        ]), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: `unexpected request: ${url}` }), { status: 500 });
    });

    render(<ChatPage />);

    const select = await screen.findByDisplayValue('运输风险知识库') as HTMLSelectElement;
    fireEvent.click(await screen.findByText('金融会话'));

    await screen.findByText('旧金融回答');
    expect(select.value).toBe('kb-finance');

    fireEvent.change(select, { target: { value: 'kb-transport' } });

    expect(select.value).toBe('kb-transport');
    expect(screen.queryByText('旧金融回答')).toBeNull();
    expect(screen.getByText('企业 RAG 知识库')).toBeTruthy();
  });

  it('restores the active chat session after leaving and returning', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/chat/sessions')) {
        return new Response(JSON.stringify([
          {
            id: 'session-finance',
            title: '金融会话',
            kb_ids: ['kb-finance'],
            updatedAt: '2026-08-06T00:00:00Z',
          },
        ]), { status: 200 });
      }
      if (url.endsWith('/knowledge-bases')) {
        return new Response(JSON.stringify([
          { id: 'kb-transport', name: '运输风险知识库' },
          { id: 'kb-finance', name: '金融数据库' },
        ]), { status: 200 });
      }
      if (url.endsWith('/chat/sessions/session-finance/messages')) {
        return new Response(JSON.stringify([
          { id: 'msg-1', role: 'assistant', content: '旧金融回答', citations: [] },
        ]), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: `unexpected request: ${url}` }), { status: 500 });
    });

    const firstRender = render(<ChatPage />);
    fireEvent.click(await screen.findByText('金融会话'));
    await screen.findByText('旧金融回答');
    firstRender.unmount();

    render(<ChatPage />);

    expect(await screen.findByText('旧金融回答')).toBeTruthy();
    expect(screen.getByDisplayValue('金融数据库')).toBeTruthy();
  });

  it('opens split panel when clicking a citation marker', () => {
    const citations = [{ document_name: 'a.docx', document_id: 'doc-1', snippet: '引用片段' }];
    const onCiteClick = vi.fn();

    render(
      <MessageList
        messages={[{
          id: 'assistant-1',
          role: 'ASSISTANT',
          content: '回答 [1]',
          citations,
        }]}
        onCiteClick={onCiteClick}
      />
    );

    fireEvent.click(screen.getByTitle('查看引用 [1]'));

    expect(onCiteClick).toHaveBeenCalledWith(1, citations);
  });

  it('opens the source document when clicking an inline citation source', () => {
    const citations = [{ document_name: 'a.docx', document_id: 'doc-1', snippet: '引用片段' }];
    const onCiteClick = vi.fn();
    const onOpenDocument = vi.fn();

    render(
      <MessageList
        messages={[{
          id: 'assistant-1',
          role: 'ASSISTANT',
          content: '回答 [1]',
          citations,
        }]}
        onCiteClick={onCiteClick}
        onOpenDocument={onOpenDocument}
      />
    );

    fireEvent.click(screen.getByText('a.docx'));

    expect(onOpenDocument).toHaveBeenCalledWith('doc-1');
    expect(onCiteClick).not.toHaveBeenCalled();
  });

  it('highlights the cited paragraph in document preview', async () => {
    vi.spyOn(documentsApi, 'getPreview').mockResolvedValue({
      id: 'doc-1',
      filename: 'a.docx',
      content: '前文\n引用片段需要高亮\n后文',
    } as any);

    render(
      <CitationSplitPanel
        citations={[{
          document_name: 'a.docx',
          document_id: 'doc-1',
          chunk_id: 'chunk-1',
          snippet: '引用片段需要高亮',
        }]}
        activeIndex={0}
        onClose={() => undefined}
        onSwitch={() => undefined}
      />
    );

    const highlighted = await screen.findByTestId('citation-highlight');
    expect(highlighted.textContent).toBe('引用片段需要高亮');
  });

  it('scrolls the cited paragraph into view after preview loads', async () => {
    const scrollIntoView = vi
      .spyOn(Element.prototype, 'scrollIntoView')
      .mockImplementation(() => undefined);
    vi.spyOn(documentsApi, 'getPreview').mockResolvedValue({
      id: 'doc-1',
      filename: 'a.docx',
      content: '很长的前文\n'.repeat(30) + '引用片段需要高亮\n后文',
    } as any);

    render(
      <CitationSplitPanel
        citations={[{
          document_name: 'a.docx',
          document_id: 'doc-1',
          chunk_id: 'chunk-1',
          snippet: '引用片段需要高亮',
        }]}
        activeIndex={0}
        onClose={() => undefined}
        onSwitch={() => undefined}
      />
    );

    await screen.findByTestId('citation-highlight');
    await waitFor(() => {
      expect(scrollIntoView).toHaveBeenCalledWith({ block: 'center', inline: 'nearest' });
    });
  });

  it('opens the source document from the citation split panel', async () => {
    vi.spyOn(documentsApi, 'getPreview').mockResolvedValue({
      id: 'doc-1',
      filename: 'a.docx',
      content: '引用片段',
    } as any);
    const onOpenDocument = vi.fn();

    render(
      <CitationSplitPanel
        citations={[{
          document_name: 'a.docx',
          document_id: 'doc-1',
          chunk_id: 'chunk-1',
          snippet: '引用片段',
        }]}
        activeIndex={0}
        onClose={() => undefined}
        onSwitch={() => undefined}
        onOpenDocument={onOpenDocument}
      />
    );

    fireEvent.click(await screen.findByText('打开源文件'));

    expect(onOpenDocument).toHaveBeenCalledWith('doc-1');
  });

  it('submits feedback using the backend value field', async () => {
    const calls: any[] = [];
    vi.spyOn(window, 'fetch').mockImplementation((input, init) => {
      calls.push({ input, init });
      return Promise.resolve(new Response('{}', { status: 200 }));
    });

    render(<FeedbackButtons messageId="msg-1" initialFeedback={null} />);
    fireEvent.click(screen.getByLabelText('点赞'));

    expect(JSON.parse(calls[0].init.body as string)).toEqual({ value: 'LIKE' });
  });
});
