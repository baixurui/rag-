interface Props {
  tags: string[];
  selected: string | null;
  onSelect: (tag: string | null) => void;
}

export function TagFilterBar({ tags, selected, onSelect }: Props) {
  if (!tags.length) return null;

  return (
    <section className="card" style={{ marginBottom: 12 }}>
      <h3 style={{ margin: '0 0 8px 0', fontSize: 14 }}>二级标签筛选</h3>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
        <span
          onClick={() => onSelect(null)}
          style={{
            padding: '4px 12px',
            borderRadius: 14,
            fontSize: 13,
            cursor: 'pointer',
            border: selected === null ? '2px solid #2563eb' : '1px solid #d1d5db',
            background: selected === null ? '#eff6ff' : '#fff',
            color: selected === null ? '#2563eb' : '#374151',
            fontWeight: selected === null ? 600 : 400,
          }}
        >
          全部
        </span>
        {tags.map(tag => {
          const active = selected === tag;
          return (
            <span
              key={tag}
              onClick={() => onSelect(active ? null : tag)}
              style={{
                padding: '4px 12px',
                borderRadius: 14,
                fontSize: 13,
                cursor: 'pointer',
                border: active ? '2px solid #2563eb' : '1px solid #d1d5db',
                background: active ? '#eff6ff' : '#fff',
                color: active ? '#2563eb' : '#374151',
                fontWeight: active ? 600 : 400,
              }}
            >
              {tag}
            </span>
          );
        })}
      </div>
    </section>
  );
}
