import { useState } from 'react';
import type { KnowledgeBase } from '../../types/knowledgeBase';

interface Props {
  items: KnowledgeBase[];
  selected: string | null;
  onDelete: (id: string) => void;
  onSelect: (id: string) => void;
  onRename: (id: string, name: string) => void;
}

export function KnowledgeBaseList({ items, selected, onDelete, onSelect, onRename }: Props) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState('');

  const startRename = (id: string, name: string) => {
    setEditingId(id); setEditName(name);
  };
  const confirmRename = () => {
    if (editingId && editName.trim()) onRename(editingId, editName.trim());
    setEditingId(null); setEditName('');
  };

  return (
    <section className="card kb-list" style={{ overflow: 'hidden' }}>
      <h2>多知识库管理</h2>

      {items.length === 0 && (
        <p style={{ padding: 12, color: '#9ca3af' }}>暂无知识库</p>
      )}

      {items.length > 0 && (
        <div>
          {items.map(item => (
            <div
              key={item.id}
              onClick={() => onSelect(item.id)}
              style={{
                display: 'flex', alignItems: 'center', padding: '10px 0',
                borderBottom: '1px solid #f3f4f6', cursor: 'pointer', fontSize: 13,
                background: selected === item.id ? '#eff6ff' : 'transparent',
              }}
            >
              {editingId === item.id ? (
                <label style={{ flex: 1, paddingLeft: 4 }} onClick={e => e.stopPropagation()}>
                  <span style={{ position: 'absolute', left: -9999 }}>编辑知识库名称</span>
                  <input
                    aria-label="编辑知识库名称"
                    value={editName}
                    onChange={e => setEditName(e.target.value)}
                    onKeyDown={e => {
                      if (e.key === 'Enter') confirmRename();
                      if (e.key === 'Escape') { setEditingId(null); setEditName(''); }
                    }}
                  />
                </label>
              ) : (
                <span style={{ flex: 1, paddingLeft: 4, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontWeight: selected === item.id ? 600 : 400 }}>
                  📁 {item.name}
                </span>
              )}
              <span style={{ marginLeft: 12, color: '#6b7280', fontSize: 12, whiteSpace: 'nowrap' }}>
                {item.document_count ?? 0} 个文档
              </span>
              <span style={{ width: editingId === item.id ? 132 : 160, textAlign: 'right', paddingRight: 4, marginLeft: 12 }} onClick={e => e.stopPropagation()}>
                {editingId === item.id ? (
                  <>
                    <button onClick={confirmRename}>保存</button>
                    <button onClick={() => { setEditingId(null); setEditName(''); }} style={{ marginLeft: 4 }}>取消</button>
                  </>
                ) : (
                  <>
                    <button onClick={() => startRename(item.id, item.name)}>重命名</button>
                    <button onClick={() => onDelete(item.id)} style={{ marginLeft: 4 }}>删除</button>
                  </>
                )}
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
