import { requestJson } from './client';
import type { KnowledgeBase } from '../types/knowledgeBase';

export function listKnowledgeBases(): Promise<KnowledgeBase[]> {
  return requestJson<KnowledgeBase[]>('/knowledge-bases');
}

export function createKnowledgeBase(payload: { name: string; description?: string }): Promise<KnowledgeBase> {
  return requestJson<KnowledgeBase>('/knowledge-bases', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function getKnowledgeBase(kbId: string): Promise<KnowledgeBase> {
  return requestJson<KnowledgeBase>(`/knowledge-bases/${kbId}`);
}

export function updateKnowledgeBase(kbId: string, payload: { name?: string; description?: string }): Promise<KnowledgeBase> {
  return requestJson<KnowledgeBase>(`/knowledge-bases/${kbId}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export function deleteKnowledgeBase(kbId: string): Promise<void> {
  return requestJson<void>(`/knowledge-bases/${kbId}`, { method: 'DELETE' });
}
