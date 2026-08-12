import React from 'react';

interface Column {
  key: string;
  label: string;
  maxWidth?: number;
}

interface Props {
  columns: Column[];
  rows: Record<string, any>[];
  maxCellWidth?: number;
}

export function DataTable({ columns, rows, maxCellWidth = 200 }: Props) {
  if (!rows.length) return <p>暂无数据</p>;

  return (
    <table style={{ width: '100%', borderCollapse: 'collapse' }}>
      <thead>
        <tr>
          {columns.map(col => (
            <th key={col.key} style={{ textAlign: 'left', padding: '4px 8px', borderBottom: '2px solid #e5e7eb' }}>
              {col.label}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row, i) => (
          <tr key={i}>
            {columns.map(col => {
              const text = String(row[col.key] ?? '');
              const limit = col.maxWidth ?? maxCellWidth;
              return (
                <td
                  key={col.key}
                  title={text.length > limit ? text : undefined}
                  style={{
                    maxWidth: limit,
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                    padding: '4px 8px',
                    borderBottom: '1px solid #f3f4f6',
                  }}
                >
                  {text.length > limit ? text.slice(0, limit) + '…' : text}
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
