interface Kpi { key: string; label: string; value: string; }

const cardRoutes: Record<string, string> = {
  knowledge_bases: '/knowledge-bases',
  documents: '/knowledge-bases',
  api_calls_today: '/chat',
};

export function SummaryCards({ kpis }: { kpis: Kpi[] }) {
  const map = Object.fromEntries(kpis.map(k => [k.key, k.value]));

  const items = [
    { key: 'knowledge_bases', label: '知识库', value: map.knowledge_bases || '0' },
    { key: 'documents', label: '文档', value: map.documents || '0' },
    { key: 'api_calls_today', label: '问答', value: map.api_calls_today || '0' },
  ];

  return (
    <div className="summary-grid">
      {items.map(item => (
        <a
          key={item.key}
          className="card summary-card clickable"
          href={`#${cardRoutes[item.key]}`}
        >
          <span>{item.label}</span>
          <strong>{item.value}</strong>
          <span className="card-arrow">→</span>
        </a>
      ))}
    </div>
  );
}
