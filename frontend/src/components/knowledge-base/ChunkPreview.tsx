import { ScrollArea } from '../layout/ScrollArea';

interface ChunkItem {
  id: number;
  tokens: number;
  text: string;
}

export function ChunkPreview({ text, chunks }: { text: string; chunks?: ChunkItem[] }) {
  const hasChunks = chunks && chunks.length > 0;

  return (
    <section className="card preview-panel chunk-preview-panel">
      <h2>
        文件切块预览
        {hasChunks && <span className="chunk-count-badge">{chunks.length} 块</span>}
      </h2>

      {hasChunks ? (
        <ScrollArea className="preview-scroll chunks-scroll" testId="chunk-preview-scroll">
          {chunks.map((c, i) => (
            <article className="chunk-card" key={i}>
              <div className="chunk-card-header">
                <span className="chunk-idx">块 {c.id}</span>
                <span className="chunk-tokens">{c.tokens} tokens</span>
              </div>
              <p className="chunk-card-text">{c.text}</p>
            </article>
          ))}
        </ScrollArea>
      ) : (
        <ScrollArea className="preview-scroll" testId="chunk-preview-scroll">
          <pre>{text || '选择文件后在此处查看切块信息'}</pre>
        </ScrollArea>
      )}
    </section>
  );
}
