import { ScrollArea } from '../layout/ScrollArea';

export function DocumentPreview({ text }: { text: string }) {
  return (
    <section className="card preview-panel">
      <h2>文件预览</h2>
      <ScrollArea className="preview-scroll" testId="document-preview-scroll">
        <pre>{text || '选择文件后在此处查看解析内容'}</pre>
      </ScrollArea>
    </section>
  );
}
