import { API_BASE_URL, getToken, parseApiError, requestJson } from './client';
import type {
  DocumentAccepted,
  DocumentBatchAccepted,
  DocumentJob,
  KnowledgeDocument,
} from '../types/document';

export function listDocuments(kbId: string): Promise<KnowledgeDocument[]> {
  return requestJson<KnowledgeDocument[]>(`/knowledge-bases/${kbId}/documents`);
}

export function uploadDocument(kbId: string, file: File): Promise<DocumentAccepted> {
  const formData = new FormData();
  formData.append('file', file);
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers['Authorization'] = `Bearer ${token}`;

  return fetch(
    `${API_BASE_URL}/knowledge-bases/${kbId}/documents`,
    { method: 'POST', headers, body: formData },
  ).then(async (resp) => {
    if (!resp.ok) throw await parseApiError(resp);
    const payload = await resp.json() as DocumentBatchAccepted;
    const accepted = payload.items[0];
    if (!accepted) throw new Error('上传响应未包含文档任务');
    return accepted;
  });
}

export function getDocument(documentId: string): Promise<KnowledgeDocument> {
  return requestJson<KnowledgeDocument>(`/documents/${documentId}`);
}

export function getLatestDocumentJob(documentId: string): Promise<DocumentJob> {
  return requestJson<DocumentJob>(`/documents/${documentId}/jobs/latest`);
}

export async function waitForDocument(
  documentId: string,
  options: {
    intervalMs?: number;
    timeoutMs?: number;
    signal?: AbortSignal;
  } = {},
): Promise<KnowledgeDocument> {
  const intervalMs = options.intervalMs ?? 1_000;
  const timeoutMs = options.timeoutMs ?? 10 * 60_000;
  const startedAt = Date.now();

  while (Date.now() - startedAt < timeoutMs) {
    if (options.signal?.aborted) throw new Error('文档任务已取消');
    const job = await getLatestDocumentJob(documentId);
    if (job.status === 'SUCCEEDED') return getDocument(documentId);
    if (job.status === 'FAILED' || job.status === 'CANCELLED') {
      throw new Error(job.error_message || `文档任务${job.status.toLowerCase()}`);
    }
    await new Promise(resolve => window.setTimeout(resolve, intervalMs));
  }
  throw new Error('文档处理超时，请稍后刷新查看');
}

export function getPreview(documentId: string): Promise<{ id: string; filename: string; content: string }> {
  return requestJson<{ id: string; filename: string; content: string }>(`/documents/${documentId}/preview`);
}

export async function downloadDocument(documentId: string, filename?: string): Promise<void> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  const resp = await fetch(`${API_BASE_URL}/documents/${documentId}/download`, { headers });
  if (!resp.ok) throw new Error('下载失败');

  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename || 'document';
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function deleteDocument(documentId: string): Promise<void> {
  return requestJson<void>(`/documents/${documentId}`, { method: 'DELETE' });
}

export function getChunks(documentId: string): Promise<any> {
  return requestJson<any>(`/documents/${documentId}/chunks`);
}

export function reindexDocument(documentId: string): Promise<DocumentAccepted> {
  return requestJson<DocumentAccepted>(`/documents/${documentId}/reindex`, { method: 'POST' });
}

export function fetchTags(): Promise<{ tags: string[] }> {
  return requestJson<{ tags: string[] }>('/tags');
}

export function setDocumentTags(documentId: string, tags: string[]): Promise<{ ok: boolean }> {
  return requestJson<{ ok: boolean }>(`/tags/documents/${documentId}`, {
    method: 'PUT',
    body: JSON.stringify({ tags }),
  });
}
