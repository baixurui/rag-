import type { KnowledgeDocument } from '../../types/document';
import { downloadDocument } from '../../api/documents';

interface Props {
  documents: KnowledgeDocument[];
  selectedDoc: string | null;
  onDelete: (id: string) => void;
  onSelect: (id: string) => void;
}

export function DocumentList({ documents, selectedDoc, onDelete, onSelect }: Props) {
  const download = (doc: KnowledgeDocument) => {
    downloadDocument(doc.id, doc.name || doc.filename).catch(() => {});
  };

  return (
    <section className="card document-list" style={{ overflow: 'hidden' }}>
      <h2>文件列表</h2>

      {documents.length === 0 && (
        <p style={{ padding: 12, color: '#9ca3af' }}>暂无文件</p>
      )}

      {documents.length > 0 && (
        <div>
          {/* header */}
          <div style={{ display: 'flex', padding: '6px 0', borderBottom: '2px solid #e5e7eb', fontWeight: 600, fontSize: 13, color: '#374151' }}>
            <span style={{ flex: 2, paddingLeft: 4 }}>文件名称</span>
            <span style={{ flex: 1 }}>标签</span>
            <span style={{ width: 168, textAlign: 'right', paddingRight: 4 }}>操作</span>
          </div>
          {/* rows */}
          {documents.map(doc => (
            <div
              key={doc.id}
              onClick={() => onSelect(doc.id)}
              style={{
                display: 'flex', alignItems: 'center', padding: '8px 0',
                borderBottom: '1px solid #f3f4f6', cursor: 'pointer', fontSize: 13,
                background: selectedDoc === doc.id ? '#eff6ff' : 'transparent',
              }}
            >
              <span style={{ flex: 2, paddingLeft: 4, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                📄 {doc.name || doc.filename}
              </span>
              <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {(doc.tags || []).length > 0 ? (doc.tags || []).join(' / ') : '-'}
              </span>
              <span style={{ width: 168, textAlign: 'right', paddingRight: 4 }} onClick={e => e.stopPropagation()}>
                <button onClick={() => download(doc)}>下载</button>
                <button onClick={() => onSelect(doc.id)} style={{ marginLeft: 4 }}>详情</button>
                <button onClick={() => onDelete(doc.id)} style={{ marginLeft: 4 }}>删除</button>
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
