import { requestJson, getToken, API_BASE_URL } from './client';
import type { Citation } from '../types/chat';

export function listSessions() {
  return requestJson('/chat/sessions');
}

export function createSession(payload: { title: string; kb_ids: string[] }) {
  return requestJson('/chat/sessions', { method: 'POST', body: JSON.stringify(payload) });
}

export function renameSession(sessionId: string, title: string) {
  return requestJson(`/chat/sessions/${sessionId}`, { method: 'PATCH', body: JSON.stringify({ title }) });
}

export function deleteSession(sessionId: string) {
  return requestJson(`/chat/sessions/${sessionId}`, { method: 'DELETE' });
}

export function listMessages(sessionId: string) {
  return requestJson(`/chat/sessions/${sessionId}/messages`);
}

export function sendMessage(sessionId: string, content: string) {
  return requestJson(`/chat/sessions/${sessionId}/messages`, {
    method: 'POST',
    body: JSON.stringify({ content }),
  });
}

interface StreamDone {
  message_id?: string;
  citations?: Citation[];
}

function parseSseBlock(block: string): { event: string; data: any } {
  let event = 'message';
  const dataLines: string[] = [];
  for (const line of block.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim();
    if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart());
  }
  const raw = dataLines.join('\n');
  if (!raw) return { event, data: {} };
  try {
    return { event, data: JSON.parse(raw) };
  } catch {
    return { event, data: raw };
  }
}

export function streamMessage(
  sessionId: string,
  content: string,
  onDelta: (text: string) => void,
  onDone: (payload?: StreamDone) => void,
  onError?: (error: Error) => void,
  onCitation?: (citation: Citation) => void,
): AbortController {
  const controller = new AbortController();
  const token = getToken();
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;

  fetch(`${API_BASE_URL}/chat/sessions/${sessionId}/messages/stream`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ content }),
    signal: controller.signal,
  })
    .then(async (resp) => {
      if (!resp.ok) throw new Error(`消息流请求失败 (${resp.status})`);
      const reader = resp.body?.getReader();
      if (!reader) throw new Error('消息流不可用');
      const decoder = new TextDecoder();
      let buffer = '';

      const handleBlock = (block: string) => {
        const { event, data } = parseSseBlock(block);
        if (event === 'delta' && typeof data?.text === 'string') {
          onDelta(data.text);
        } else if (event === 'citation') {
          onCitation?.(data as Citation);
        } else if (event === 'done') {
          onDone(data as StreamDone);
        } else if (event === 'error') {
          throw new Error(
            typeof data?.message === 'string'
              ? data.message
              : '回答生成失败',
          );
        }
      };

      while (true) {
        const { done, value } = await reader.read();
        if (value) buffer += decoder.decode(value, { stream: !done });
        if (done) buffer += decoder.decode();
        buffer = buffer.replace(/\r\n/g, '\n');

        let boundary = buffer.indexOf('\n\n');
        while (boundary >= 0) {
          const block = buffer.slice(0, boundary).trim();
          buffer = buffer.slice(boundary + 2);
          if (block) handleBlock(block);
          boundary = buffer.indexOf('\n\n');
        }
        if (done) {
          const tail = buffer.trim();
          if (tail) handleBlock(tail);
          break;
        }
      }
    })
    .catch((error) => {
      if (!controller.signal.aborted) {
        onError?.(
          error instanceof Error
            ? error
            : new Error('消息流请求失败'),
        );
      }
    });

  return controller;
}
