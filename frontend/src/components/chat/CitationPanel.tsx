import { ScrollArea } from '../layout/ScrollArea';
import type { Citation } from '../../types/chat';

export function CitationPanel({ citations }: { citations: Citation[] }) {
  return (
    <ScrollArea className="citation-panel" testId="citation-panel">
      <h2>引用文本块</h2>
      {citations.map((citation) => (
        <article className="citation-card" key={`${citation.document_name}-${citation.snippet}`}>
          <strong>{citation.document_name}</strong>
          <p>{citation.snippet}</p>
        </article>
      ))}
    </ScrollArea>
  );
}
