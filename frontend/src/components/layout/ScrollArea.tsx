type ScrollAreaProps = {
  children: React.ReactNode;
  className?: string;
  testId?: string;
};

export function ScrollArea({ children, className = '', testId }: ScrollAreaProps) {
  return <div className={`scroll-area ${className}`} data-testid={testId}>{children}</div>;
}
