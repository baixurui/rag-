import React from "react";

export function renderContent(
  text: string,
  onCiteClick?: (index: number) => void
): React.ReactNode {
  const regex = /\[(\d+)\]/g;
  const nodes: React.ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let keyIndex = 0;

  while ((match = regex.exec(text)) !== null) {
    // Push text before this match
    if (match.index > lastIndex) {
      nodes.push(<span key={`text-${keyIndex++}`}>{text.slice(lastIndex, match.index)}</span>);
    }
    // Push the citation marker
    const num = parseInt(match[1], 10);
    nodes.push(
      <sup
        key={`cite-${keyIndex++}-${num}`}
        className="citation-marker"
        onClick={() => onCiteClick?.(num)}
        title={`查看引用 [${num}]`}
        style={{ cursor: "pointer", color: "#2563eb", margin: "0 1px" }}
      >
        [{num}]
      </sup>
    );
    lastIndex = regex.lastIndex;
  }

  // Push remaining text after last match
  if (lastIndex < text.length) {
    nodes.push(<span key={`text-${keyIndex++}`}>{text.slice(lastIndex)}</span>);
  }

  return <>{nodes}</>;
}
