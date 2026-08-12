import type { ChatMessage, Citation } from '../../types/chat';
import { renderContent } from './renderContent';
import { FeedbackButtons } from './FeedbackButtons';

interface Props {
  messages: ChatMessage[];
  onCiteClick?: (index: number, citations: Citation[]) => void;
  onOpenDocument?: (documentId: string) => void;
}

export function MessageList({ messages, onCiteClick, onOpenDocument }: Props) {
  const handleCiteClick = (index: number, msg: ChatMessage) => {
    onCiteClick?.(index, msg.citations || []);
  };

  const handleSourceClick = (index: number, msg: ChatMessage, citation: Citation) => {
    if (citation.document_id && onOpenDocument) {
      onOpenDocument(citation.document_id);
      return;
    }
    handleCiteClick(index, msg);
  };

  return (
    <div className="message-list">
      {messages.map(msg => {
        const isUserRole = /user/i.test(msg.role);
        const side = isUserRole ? 'user' : 'assistant';
        return (
        <article className={`message ${side}`} key={msg.id}>
          <div className="message-role">{isUserRole ? '用户' : '小助手'}</div>
          <div className="message-text">
            {msg.content
              ? (isUserRole
                  ? msg.content
                  : renderContent(msg.content, (index) => handleCiteClick(index, msg)))
              : <span className="streaming-cursor">▊</span>}
          </div>
          {!isUserRole && msg.content && (
            <FeedbackButtons messageId={msg.id} initialFeedback={msg.feedback ?? null} />
          )}
          {!isUserRole && msg.citations && msg.citations.length > 0 && (
            <details className="citations-inline">
              <summary>引用来源 ({msg.citations.length})</summary>
              {msg.citations.map((c, i) => (
                <button
                  className="citation-item citation-link"
                  key={i}
                  type="button"
                  onClick={() => handleSourceClick(i + 1, msg, c)}
                  title={c.document_id ? "点击打开源文件" : "点击查看引用段落"}
                >
                  <strong>{c.document_name}</strong>
                  <p>{c.snippet}</p>
                </button>
              ))}
            </details>
          )}
        </article>
        );
      })}
    </div>
  );
}
