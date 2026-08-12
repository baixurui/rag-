interface Props {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  disabled?: boolean;
}

export function ChatInput({ value, onChange, onSend, disabled }: Props) {
  return (
    <div className="chat-input-wrap">
      <textarea
        className="chat-input-field"
        aria-label="输入问题"
        placeholder="输入问题，Enter 发送，Shift+Enter 换行"
        value={value}
        disabled={disabled}
        onChange={e => onChange(e.target.value)}
        onKeyDown={e => {
          if (e.key === 'Enter' && e.shiftKey) {
            e.preventDefault();
            onChange(`${value}\n`);
          } else if (e.key === 'Enter') {
            e.preventDefault();
            if (!disabled) onSend();
          }
        }}
      />
      <button className="send-btn" onClick={onSend} disabled={disabled || !value.trim()}>
        ↑
      </button>
    </div>
  );
}
