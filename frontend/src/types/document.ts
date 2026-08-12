export type DocumentStatus =
  | 'PENDING'
  | 'PROCESSING'
  | 'PARSING'
  | 'CHUNKING'
  | 'INDEXING'
  | 'PARSED'
  | 'READY'
  | 'RETRYING'
  | 'FAILED'
  | 'MISSING'
  | 'DUPLICATE'
  | 'DELETING'
  | 'DELETED';

export type DocumentJobStatus =
  | 'PENDING'
  | 'RUNNING'
  | 'RETRYING'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'CANCELLED';

export interface KnowledgeDocument {
  id: string;
  filename?: string;
  name?: string;
  parse_status?: DocumentStatus;
  status?: string;
  parse_error?: string;
  storage_key?: string;
  content_hash?: string;
  index_version?: number;
  tags?: string[];
}

export interface DocumentJob {
  id: string;
  document_id: string;
  status: DocumentJobStatus;
  stage: string;
  target_version: number;
  attempts: number;
  max_attempts: number;
  error_code?: string;
  error_message?: string;
}

export interface DocumentAccepted {
  document: KnowledgeDocument;
  job: DocumentJob;
}

export interface DocumentBatchAccepted {
  items: DocumentAccepted[];
}

export interface DocumentChunk {
  id: string;
  title_path: string;
  content: string;
  context_text: string;
}
