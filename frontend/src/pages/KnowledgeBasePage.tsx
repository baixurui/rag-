import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { KnowledgeBaseList } from '../components/knowledge-base/KnowledgeBaseList';
import { DocumentList } from '../components/knowledge-base/DocumentList';
import { DocumentPreview } from '../components/knowledge-base/DocumentPreview';
import { ChunkPreview } from '../components/knowledge-base/ChunkPreview';
import { FileUploadPanel } from '../components/knowledge-base/FileUploadPanel';
import { TagFilterBar } from '../components/knowledge-base/TagFilterBar';
import * as kbApi from '../api/knowledgeBases';
import * as docApi from '../api/documents';
import type { KnowledgeBase } from '../types/knowledgeBase';
import type { KnowledgeDocument } from '../types/document';

export function KnowledgeBasePage() {
  const [name, setName] = useState('');
  const [items, setItems] = useState<KnowledgeBase[]>([]);
  const [selectedKb, setSelectedKb] = useState<string | null>(null);
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([]);
  const [selectedTag, setSelectedTag] = useState<string | null>(null);
  const [preview, setPreview] = useState({ text: '', chunkText: '', chunks: [] as any[] });
  const [availableTags, setAvailableTags] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [uploading, setUploading] = useState(false);
  const [selectedDoc, setSelectedDoc] = useState<string | null>(null);
  const didInit = useRef(false);
  const docsRequestRef = useRef(0);

  const filteredDocs = useMemo(() => {
    if (!selectedTag) return documents;
    return documents.filter(d => (d.tags || []).includes(selectedTag));
  }, [documents, selectedTag]);

  // Secondary tags (课题研究/技术支持/...) only apply to 研究中心
  const currentKbName = useMemo(() => {
    const kb = items.find(i => i.id === selectedKb);
    return kb?.name ?? '';
  }, [items, selectedKb]);
  const isResearchCenter = currentKbName === '研究中心' || currentKbName === '研究中心知识库';

  // Navigate to a specific doc from citation link (?doc=xxx)
  const navigateToDoc = useCallback(async (docId: string) => {
    setError('');
    try {
      const allKbs = await kbApi.listKnowledgeBases();
      for (const kb of allKbs) {
        const docs = await docApi.listDocuments(kb.id);
        const found = docs.find((d: any) => d.id === docId);
        if (found) {
          const chunks = await docApi.getChunks(docId);
          const chunkList = chunks?.chunks || [];
          setItems(allKbs);
          setSelectedKb(kb.id);
          setSelectedTag(null);
          setDocuments(docs);
          setSelectedDoc(found.id || docId);
          setPreview({
            text: chunks?.previewText || `已选择：${found.name || found.filename || ''}`,
            chunkText: chunkList.map((c: any) => c.text).join('\n---\n') || '',
            chunks: chunkList,
          });
          return;
        }
      }
      setError('未找到对应文档: ' + docId.slice(0, 8) + '...');
    } catch (e: any) { setError('跳转失败: ' + (e.message || '网络错误')); }
  }, []);

  useEffect(() => {
    const check = () => {
      const raw = window.location.hash.replace(/^#/, '');
      const match = raw.match(/[?&]doc=([^&]+)/);
      if (match) {
        navigateToDoc(decodeURIComponent(match[1]));
        return true;
      }
      return false;
    };

    if (!didInit.current) {
      didInit.current = true;
      if (!check()) loadKbs();
    }

    const onHash = () => {
      if (!check()) loadKbs();
    };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, [navigateToDoc]);

  useEffect(() => {
    if (selectedKb) loadDocs(selectedKb);
  }, [selectedKb]);

  async function loadKbs() {
    try {
      setItems(await kbApi.listKnowledgeBases());
      setAvailableTags((await docApi.fetchTags()).tags);
    } catch (e: any) { setError('加载知识库失败: ' + (e.message || '网络错误')); }
  }

  async function loadDocs(kbId: string) {
    const requestId = docsRequestRef.current + 1;
    docsRequestRef.current = requestId;
    try {
      const nextDocuments = await docApi.listDocuments(kbId);
      if (docsRequestRef.current === requestId) setDocuments(nextDocuments);
    } catch (e: any) { setError('加载文档失败: ' + (e.message || '网络错误')); }
  }

  async function createKb() {
    if (!name.trim()) return;
    setError('');
    try {
      await kbApi.createKnowledgeBase({ name: name.trim() });
      setName('');
      await loadKbs();
    } catch (e: any) { setError(e.message); }
  }

  async function renameKb(id: string, name: string) {
    try {
      await kbApi.updateKnowledgeBase(id, { name });
      setItems(prev => prev.map(kb => kb.id === id ? { ...kb, name } : kb));
    } catch (e: any) { setError(e.message); }
  }

  async function deleteKb(id: string) {
    try {
      await kbApi.deleteKnowledgeBase(id);
      if (selectedKb === id) { setSelectedKb(null); setDocuments([]); }
      await loadKbs();
    } catch (e: any) { setError(e.message); }
  }

  async function handleUpload(files: File[], tags: string[]): Promise<void> {
    if (!selectedKb) return;
    setUploading(true);
    setError('');

    const uploads = files.map(file => ({
      file,
      tempId: `upload-${crypto.randomUUID()}`,
    }));
    const placeholders: KnowledgeDocument[] = uploads.map(({ file, tempId }) => ({
      id: tempId,
      filename: file.name,
      parse_status: 'PENDING',
      status: 'parsing',
      tags,
    }));
    setDocuments(prev => [...placeholders, ...prev]);

    for (const { file, tempId } of uploads) {
      try {
        const accepted = await docApi.uploadDocument(selectedKb, file);
        const doc = accepted.document;
        if (tags.length > 0) {
          try {
            await docApi.setDocumentTags(doc.id, tags);
            doc.tags = tags;
          } catch (e: any) {
            setError(`设置标签失败: ${e.message || '网络错误'}`);
          }
        }
        setDocuments(prev => prev.map(item => item.id === tempId ? doc : item));
        void docApi.waitForDocument(doc.id).then(finalDocument => {
          setDocuments(prev => prev.map(
            item => item.id === doc.id ? finalDocument : item,
          ));
        }).catch((e: any) => {
          setError(`文档处理失败: ${e.message || '网络错误'}`);
        });
      } catch (e: any) {
        setDocuments(prev => prev.filter(item => item.id !== tempId));
        setError(`上传失败: ${e.message || '网络错误'}`);
      }
    }

    setUploading(false);

    try {
      setDocuments(await docApi.listDocuments(selectedKb));
    } catch (e: any) {
      setError(`刷新文档列表失败: ${e.message || '网络错误'}`);
    }
  }

  async function deleteDoc(id: string) {
    try {
      await docApi.deleteDocument(id);
      setDocuments(prev => prev.filter(d => d.id !== id));
    } catch (e: any) { setError(e.message); }
  }

  async function viewDoc(id: string) {
    try {
      const doc = await docApi.getDocument(id);
      const chunks = await docApi.getChunks(id);
      const filename = doc?.name || (doc as any)?.filename || '';
      const chunkList = chunks?.chunks || [];
      setPreview({
        text: chunks?.previewText || `已选择：${filename}`,
        chunkText: chunkList.map((c: any) => c.text).join('\n---\n') || '',
        chunks: chunkList,
      });
    } catch (e: any) {
      setError(`预览文档失败: ${e.message || '网络错误'}`);
    }
  }

  return (
    <section className="kb-page">
      <header>
        <h1>知识库管理</h1>
        <div className="inline-form">
          <label>知识库名称
            <input aria-label="知识库名称" value={name} onChange={e => setName(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && createKb()} />
          </label>
          <button onClick={createKb}>新建知识库</button>
        </div>
        {error && <p className="error" onClick={() => setError('')}>{error} ✕</p>}
      </header>
      {selectedKb && (
        <FileUploadPanel
          onUpload={handleUpload}
          uploading={uploading}
          availableTags={availableTags}
          defaultTag={selectedTag}
          showTagPrompt={isResearchCenter}
        />
      )}
      {selectedKb && isResearchCenter && (
        <TagFilterBar tags={availableTags} selected={selectedTag} onSelect={setSelectedTag} />
      )}
      <div className="kb-grid">
        <KnowledgeBaseList items={items} selected={selectedKb} onDelete={deleteKb} onSelect={(id) => { setSelectedKb(id); setSelectedTag(null); }} onRename={renameKb} />
        <DocumentList documents={filteredDocs} selectedDoc={selectedDoc} onDelete={deleteDoc} onSelect={(id) => { setSelectedDoc(id); viewDoc(id); }} />
        <DocumentPreview text={preview.text} />
        <ChunkPreview text={preview.chunkText} chunks={preview.chunks} />
      </div>
    </section>
  );
}
