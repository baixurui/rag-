import { describe, expect, it, vi } from 'vitest';
import { resolveApiBaseUrl } from '../src/api/client';
import { streamMessage } from '../src/api/chat';

const remoteLocation = { protocol: 'http:', hostname: 'autodl.example.com' } as Location;

describe('api client', () => {
  it('uses the current browser host when vite api base is not configured', () => {
    expect(resolveApiBaseUrl(undefined, remoteLocation)).toBe('http://autodl.example.com:8010/api/v1');
  });

  it('keeps an explicit vite api base when configured', () => {
    expect(resolveApiBaseUrl('http://api.example.com/api/v1', remoteLocation)).toBe('http://api.example.com/api/v1');
  });
});

describe('chat api', () => {
  it('streams messages with POST body instead of query string content', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('', { status: 200 }));

    streamMessage('session-1', '敏感问题', () => {}, () => {});
    await Promise.resolve();

    const [url, init] = (fetch as any).mock.calls[0];
    expect(url).toContain('/chat/sessions/session-1/messages/stream');
    expect(url).not.toContain('敏感问题');
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toEqual({ content: '敏感问题' });
  });

  it('reports stream errors to the caller', async () => {
    const onError = vi.fn();
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('nope', { status: 500 }));

    streamMessage('session-1', '问题', () => {}, () => {}, onError);
    await new Promise(resolve => setTimeout(resolve, 0));

    expect(onError).toHaveBeenCalled();
  });

  it('surfaces server SSE error events without fake deltas or done', async () => {
    const onDelta = vi.fn();
    const onDone = vi.fn();
    const onError = vi.fn();
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        'event: error\ndata: {"stage":"llm","message":"回答生成失败，请稍后重试"}\n\n',
        { status: 200, headers: { 'Content-Type': 'text/event-stream' } },
      ),
    );

    streamMessage('session-1', '问题', onDelta, onDone, onError);
    await new Promise(resolve => setTimeout(resolve, 10));

    expect(onError).toHaveBeenCalledWith(
      expect.objectContaining({ message: '回答生成失败，请稍后重试' }),
    );
    expect(onDelta).not.toHaveBeenCalled();
    expect(onDone).not.toHaveBeenCalled();
  });

  it('parses citation and done as complete SSE event blocks', async () => {
    const onDone = vi.fn();
    const onCitation = vi.fn();
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        [
          'event: citation',
          'data: {"document_name":"guide.pdf","snippet":"evidence"}',
          '',
          'event: done',
          'data: {"message_id":"message-1","citations":[]}',
          '',
          '',
        ].join('\n'),
        { status: 200, headers: { 'Content-Type': 'text/event-stream' } },
      ),
    );

    streamMessage(
      'session-1',
      '问题',
      () => {},
      onDone,
      undefined,
      onCitation,
    );
    await new Promise(resolve => setTimeout(resolve, 10));

    expect(onCitation).toHaveBeenCalledWith(
      expect.objectContaining({ document_name: 'guide.pdf' }),
    );
    expect(onDone).toHaveBeenCalledTimes(1);
  });
});
