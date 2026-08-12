import { useEffect, useState } from 'react';
import { SummaryCards } from '../components/dashboard/SummaryCards';
import { DataTable } from '../components/shared/DataTable';
import { requestJson } from '../api/client';

interface Kpi { key: string; label: string; value: string; delta: string; up: boolean; sub: string; }

export function DashboardPage() {
  const [kpis, setKpis] = useState<Kpi[]>([]);
  const [topQuestions, setTopQuestions] = useState<any[]>([]);
  const [topDocuments, setTopDocuments] = useState<any[]>([]);
  const [feedbackList, setFeedbackList] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([
      requestJson<{ kpis: Kpi[] }>('/dashboard/summary').then(d => setKpis(d.kpis)).catch(() => {}),
      requestJson<any[]>('/dashboard/top-questions').then(setTopQuestions).catch(() => {}),
      requestJson<any[]>('/dashboard/top-documents').then(setTopDocuments).catch(() => {}),
      requestJson<any[]>('/dashboard/feedback-summary').then(setFeedbackList).catch(() => {}),
    ]).finally(() => setLoading(false));
  }, []);

  const topQCols = [
    { key: 'question', label: '问题', maxWidth: 300 },
    { key: 'count', label: '次数', maxWidth: 80 },
  ];
  const topDocCols = [
    { key: 'document', label: '文档', maxWidth: 300 },
    { key: 'count', label: '被引次数', maxWidth: 80 },
  ];
  const fbCols = [
    { key: 'question', label: '问题', maxWidth: 250 },
    { key: 'rating', label: '评价', maxWidth: 60 },
    { key: 'created_at', label: '时间', maxWidth: 160 },
  ];

  return (
    <section>
      <h1>首页 Dashboard</h1>
      <p>查看知识库、文档处理和问答活动概览。</p>
      {loading ? <p>加载中...</p> : (
        <>
          <SummaryCards kpis={kpis} />
          <section style={{ marginTop: 24 }}>
            <h3>高频问题 Top 10</h3>
            <DataTable columns={topQCols} rows={topQuestions} />
          </section>
          <section style={{ marginTop: 24 }}>
            <h3>文档引用 Top 10</h3>
            <DataTable columns={topDocCols} rows={topDocuments} />
          </section>
          <section style={{ marginTop: 24 }}>
            <h3>赞/踩反馈汇总</h3>
            <DataTable columns={fbCols} rows={feedbackList} />
          </section>
        </>
      )}
    </section>
  );
}
