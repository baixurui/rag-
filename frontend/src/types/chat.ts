export interface ChatMessage {
  id: string;
  role: 'USER' | 'ASSISTANT';
  content: string;
  citations?: Citation[];
  feedback?: 'LIKE' | 'DISLIKE' | null;
}

export interface Citation {
  document_name: string;
  document_id?: string | null;
  chunk_id?: string | null;
  chunkId?: string | number | null;
  snippet: string;
}
