interface Props {
  selected: string[];
  available: string[];
  onChange: (tags: string[]) => void;
  single?: boolean;
}

export default function TagSelector({ selected, available, onChange, single }: Props) {
  const toggle = (tag: string) => {
    if (single) {
      onChange(selected.includes(tag) ? [] : [tag]);
    } else {
      if (selected.includes(tag)) {
        onChange(selected.filter((t) => t !== tag));
      } else {
        onChange([...selected, tag]);
      }
    }
  };

  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
      {available.map((tag) => {
        const active = selected.includes(tag);
        return (
          <span
            key={tag}
            onClick={() => toggle(tag)}
            style={{
              padding: "2px 8px",
              borderRadius: 12,
              fontSize: 12,
              cursor: "pointer",
              border: active ? "1px solid #2563eb" : "1px solid #d1d5db",
              background: active ? "#eff6ff" : "#fff",
              color: active ? "#2563eb" : "#374151",
            }}
          >
            {tag}
          </span>
        );
      })}
    </div>
  );
}
