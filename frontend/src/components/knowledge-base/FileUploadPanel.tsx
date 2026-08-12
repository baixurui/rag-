import { useRef, useState } from 'react';
import TagSelector from './TagSelector';

interface Props {
  onUpload: (files: File[], tags: string[]) => Promise<void>;
  uploading: boolean;
  availableTags: string[];
  defaultTag: string | null;
  showTagPrompt: boolean;
}

export function FileUploadPanel({ onUpload, uploading, availableTags, defaultTag, showTagPrompt }: Props) {
  const [dragOver, setDragOver] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [pendingFiles, setPendingFiles] = useState<File[]>([]);
  const [pendingTags, setPendingTags] = useState<string[]>(defaultTag ? [defaultTag] : []);
  const inputRef = useRef<HTMLInputElement>(null);

  const handleFiles = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    const list = Array.from(files);
    setSelectedFiles(list);

    // If tag selection is required and none chosen, pause to let user pick tags
    if (showTagPrompt && pendingTags.length === 0) {
      setPendingFiles(list);
    } else {
      doUpload(list, pendingTags);
    }
  };

  const doUpload = (files: File[], tags: string[]) => {
    setPendingFiles([]);
    onUpload(files, tags).finally(() => setSelectedFiles([]));
  };

  const confirmTagsAndUpload = () => {
    if (pendingFiles.length === 0) return;
    if (pendingTags.length === 0) return; // user must pick at least one tag
    doUpload(pendingFiles, pendingTags);
  };

  return (
    <section>
      {/* Tag prompt banner — shown when user dropped files but hasn't picked tags yet */}
      {pendingFiles.length > 0 && (
        <div style={{
          border: '1px solid #f59e0b',
          borderRadius: 8,
          padding: 16,
          marginBottom: 12,
          background: '#fffbeb',
        }}>
          <p style={{ margin: '0 0 8px 0', fontWeight: 600, color: '#92400e' }}>
            ⚠️ 请先选择分类标签，再确认上传
          </p>
          <p style={{ fontSize: 13, color: '#92400e', margin: '0 0 8px 0' }}>
            已选择 {pendingFiles.length} 个文件，请为它们指定分类：
          </p>
          <TagSelector
            selected={pendingTags}
            available={availableTags}
            onChange={setPendingTags}
            single
          />
          <div style={{ marginTop: 12, display: 'flex', gap: 8 }}>
            <button
              onClick={confirmTagsAndUpload}
              disabled={pendingTags.length === 0}
              style={{
                padding: '6px 16px',
                borderRadius: 6,
                border: 'none',
                background: pendingTags.length === 0 ? '#d1d5db' : '#2563eb',
                color: '#fff',
                fontWeight: 600,
                cursor: pendingTags.length === 0 ? 'default' : 'pointer',
              }}
            >
              确认上传
            </button>
            <button
              onClick={() => { setPendingFiles([]); setSelectedFiles([]); }}
              style={{
                padding: '6px 16px',
                borderRadius: 6,
                border: '1px solid #d1d5db',
                background: '#fff',
                color: '#6b7280',
                cursor: 'pointer',
              }}
            >
              取消
            </button>
          </div>
        </div>
      )}

      {/* Main upload zone */}
      <section
        className="upload-zone"
        onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => { e.preventDefault(); setDragOver(false); handleFiles(e.dataTransfer.files); }}
        onClick={() => !uploading && pendingFiles.length === 0 && inputRef.current?.click()}
        style={{
          border: dragOver ? '2px dashed #2563eb' : '2px dashed #cbd5e1',
          borderRadius: 8,
          padding: '32px 24px',
          textAlign: 'center',
          cursor: uploading || pendingFiles.length > 0 ? 'default' : 'pointer',
          background: dragOver ? '#eff6ff' : '#fafbfc',
          transition: 'all 0.2s ease',
          marginBottom: 16,
        }}
      >
        {uploading ? (
          <>
            <div style={{ fontSize: 28, marginBottom: 8 }}>⏳</div>
            <p style={{ fontWeight: 600, color: '#374151', margin: '0 0 4px 0' }}>
              上传解析中...
            </p>
            <p style={{ fontSize: 13, color: '#6b7280', margin: 0 }}>
              {selectedFiles.length > 0
                ? `正在处理 ${selectedFiles.length} 个文件`
                : '正在处理文件'}
            </p>
          </>
        ) : (
          <>
            <div style={{ fontSize: 28, marginBottom: 8 }}>📁</div>
            <p style={{ fontWeight: 600, color: '#374151', margin: '0 0 4px 0' }}>
              拖拽文件到此处，或点击选择
            </p>
            <p style={{ fontSize: 13, color: '#9ca3af', margin: '0 0 12px 0' }}>
              支持 PDF / Word / Markdown / Excel / 文本文件，单文件不超过 100MB
            </p>
            {showTagPrompt && defaultTag && (
              <p style={{ fontSize: 12, color: '#2563eb', margin: '0 0 8px 0' }}>
                将自动标记为「{defaultTag}」
              </p>
            )}
            <label
              onClick={(e) => e.stopPropagation()}
              style={{
                display: 'inline-block',
                padding: '6px 20px',
                borderRadius: 6,
                border: '1px solid #2563eb',
                color: '#2563eb',
                fontWeight: 600,
                fontSize: 14,
                cursor: 'pointer',
                background: '#fff',
              }}
            >
              选择文件
              <input
                ref={inputRef}
                type="file"
                multiple
                accept=".pdf,.docx,.doc,.md,.txt,.xlsx,.xls"
                style={{ display: 'none' }}
                onChange={(e) => handleFiles(e.target.files)}
              />
            </label>
            {selectedFiles.length > 0 && !uploading && pendingFiles.length === 0 && (
              <p style={{ fontSize: 12, color: '#6b7280', marginTop: 8 }}>
                已选择 {selectedFiles.length} 个文件
              </p>
            )}
          </>
        )}
      </section>
    </section>
  );
}
