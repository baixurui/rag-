import { useState } from 'react';
import { requestJson } from '../../api/client';

interface Props {
  messageId: string;
  initialFeedback: 'LIKE' | 'DISLIKE' | null;
}

export function FeedbackButtons({ messageId, initialFeedback }: Props) {
  const [value, setValue] = useState<'LIKE' | 'DISLIKE' | null>(initialFeedback);
  const [error, setError] = useState('');

  const submit = async (rating: 'LIKE' | 'DISLIKE') => {
    const previous = value;
    setValue(rating);
    setError('');
    try {
      await requestJson(`/messages/${messageId}/feedback`, {
        method: 'PUT',
        body: JSON.stringify({ value: rating }),
      });
    } catch (e: any) {
      setValue(previous);
      setError(e.message || '反馈提交失败');
    }
  };

  return (
    <div className="feedback-buttons" title={error || undefined}>
      <button aria-label="点赞" className={value === 'LIKE' ? 'active' : ''} onClick={() => submit('LIKE')}>👍</button>
      <button aria-label="点踩" className={value === 'DISLIKE' ? 'active' : ''} onClick={() => submit('DISLIKE')}>👎</button>
      {error && <span role="alert">{error}</span>}
    </div>
  );
}
