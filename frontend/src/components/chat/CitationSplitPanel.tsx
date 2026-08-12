import { useEffect, useMemo, useRef, useState } from "react";
import type { Citation } from "../../types/chat";
import { downloadDocument, getPreview } from "../../api/documents";

interface Props {
  citations: Citation[];
  activeIndex: number;
  onClose: () => void;
  onSwitch: (index: number) => void;
  onOpenDocument?: (documentId: string) => void;
}

interface PreviewState {
  text: string;
  loading: boolean;
  error: string;
}

function findSnippetRange(text: string, snippet: string): { start: number; end: number } | null {
  if (!text || !snippet.trim()) return null;

  const exactIndex = text.indexOf(snippet);
  if (exactIndex >= 0) return { start: exactIndex, end: exactIndex + snippet.length };

  const normalizedSnippet = snippet.replace(/\s+/g, " ").trim();
  if (!normalizedSnippet) return null;

  const normalizedText = text.replace(/\s+/g, " ");
  const normalizedIndex = normalizedText.indexOf(normalizedSnippet);
  if (normalizedIndex < 0) return null;

  let normalizedCount = 0;
  let start = -1;
  let end = -1;
  for (let i = 0; i < text.length; i += 1) {
    const char = text[i];
    const contributes = !/\s/.test(char) || (i > 0 && !/\s/.test(text[i - 1]));
    if (contributes) {
      if (normalizedCount === normalizedIndex) start = i;
      if (normalizedCount === normalizedIndex + normalizedSnippet.length) {
        end = i;
        break;
      }
      normalizedCount += 1;
    }
  }

  if (start >= 0) return { start, end: end >= 0 ? end : text.length };
  return null;
}

function HighlightedPreview({ text, snippet }: { text: string; snippet: string }) {
  const range = useMemo(() => findSnippetRange(text, snippet), [text, snippet]);
  if (!range) {
    return <div>{text}</div>;
  }

  return (
    <>
      <span>{text.slice(0, range.start)}</span>
      <mark
        data-testid="citation-highlight"
        style={{ background: "#fef3c7", padding: "2px 4px", borderRadius: 4 }}
      >
        {text.slice(range.start, range.end)}
      </mark>
      <span>{text.slice(range.end)}</span>
    </>
  );
}

export default function CitationSplitPanel({ citations, activeIndex, onClose, onSwitch, onOpenDocument }: Props) {
  const citation = citations[activeIndex];
  const [preview, setPreview] = useState<PreviewState>({ text: "", loading: false, error: "" });
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    if (!citation?.document_id) {
      setPreview({ text: "", loading: false, error: "" });
      return;
    }

    setPreview({ text: "", loading: true, error: "" });
    getPreview(citation.document_id)
      .then(result => {
        if (!cancelled) setPreview({ text: result.content || "", loading: false, error: "" });
      })
      .catch(() => {
        if (!cancelled) setPreview({ text: "", loading: false, error: "无法加载源文档预览" });
      });

    return () => { cancelled = true; };
  }, [citation?.document_id]);

  useEffect(() => {
    if (preview.loading) return;

    const frame = window.requestAnimationFrame(() => {
      const highlight = panelRef.current?.querySelector<HTMLElement>('[data-testid="citation-highlight"]');
      highlight?.scrollIntoView({ block: "center", inline: "nearest" });
    });

    return () => window.cancelAnimationFrame(frame);
  }, [activeIndex, preview.loading, preview.text, citation?.snippet]);

  if (!citation) return null;

  const displayText = preview.text || citation.snippet;
  const hasHighlight = Boolean(findSnippetRange(displayText, citation.snippet));
  const status = preview.loading
    ? "正在加载源文档预览..."
    : preview.error || (!preview.text ? "以下为引用片段" : (!hasHighlight ? "未能自动定位，以下为源文档预览" : "已定位到源文档对应段落"));

  return (
    <div ref={panelRef} className="citation-panel" style={{ width: 360, borderLeft: "1px solid #e5e7eb", padding: 16, overflowY: "auto" }}>
      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 12 }}>
        <strong>引用溯源</strong>
        <button onClick={onClose} style={{ border: "none", background: "none", cursor: "pointer", fontSize: 18 }}>✕</button>
      </div>

      <div style={{ display: "flex", gap: 4, marginBottom: 12, overflowX: "auto", paddingBottom: 4 }}>
        {citations.map((c, i) => (
          <button
            key={i}
            onClick={() => onSwitch(i)}
            style={{
              padding: "4px 8px",
              fontSize: 12,
              whiteSpace: "nowrap",
              borderRadius: 4,
              border: i === activeIndex ? "2px solid #2563eb" : "1px solid #d1d5db",
              background: i === activeIndex ? "#eff6ff" : "#fff",
              cursor: "pointer",
            }}
          >
            {c.document_name || `[${i + 1}]`}
          </button>
        ))}
      </div>

      <div style={{ fontSize: 12, color: "#6b7280", marginBottom: 8 }}>{status}</div>
      <div style={{ fontSize: 14, lineHeight: 1.7, whiteSpace: "pre-wrap", marginBottom: 16 }}>
        {preview.loading ? citation.snippet : <HighlightedPreview text={displayText} snippet={citation.snippet} />}
      </div>

      <div style={{ fontSize: 13, color: "#6b7280", borderTop: "1px solid #e5e7eb", paddingTop: 12 }}>
        <div>📄 {citation.document_name}</div>
        {(citation.chunk_id || citation.chunkId) && <div>🔖 {citation.chunk_id || citation.chunkId}</div>}
        {citation.document_id && (
          <div style={{ display: "flex", gap: 12, marginTop: 6 }}>
            {onOpenDocument && (
              <button
                type="button"
                onClick={() => onOpenDocument(citation.document_id!)}
                style={{ color: "#2563eb", border: "none", background: "none", padding: 0, cursor: "pointer", fontSize: 12 }}
              >
                打开源文件
              </button>
            )}
            <button
              type="button"
              onClick={() => downloadDocument(citation.document_id!, citation.document_name).catch(() => {})}
              style={{ color: "#2563eb", border: "none", background: "none", padding: 0, cursor: "pointer", fontSize: 12 }}
            >
              下载文档
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
