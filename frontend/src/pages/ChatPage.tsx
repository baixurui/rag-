import { useEffect, useRef, useState } from 'react';
import { ChatInput } from '../components/chat/ChatInput';
import { MessageList } from '../components/chat/MessageList';
import CitationSplitPanel from '../components/chat/CitationSplitPanel';
import * as chatApi from '../api/chat';
import * as kbApi from '../api/knowledgeBases';
import { isAdminRole, loadUser } from '../stores/authStore';
import type { ChatMessage, Citation } from '../types/chat';
import type { KnowledgeBase } from '../types/knowledgeBase';

interface SessionItem {
  id: string;
  title: string;
  owner_name?: string;
  owner_id?: string;
  updatedAt?: string;
  kb_ids?: string[];
}

const ACTIVE_CHAT_SESSION_KEY = 'my-rag.activeChatSessionId';
const ACTIVE_CHAT_KB_KEY = 'my-rag.activeChatKbId';

export function ChatPage() {
  const user = loadUser();
  const isAdmin = isAdminRole(user?.role);
  const [input, setInput] = useState('');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [kbs, setKbs] = useState<KnowledgeBase[]>([]);
  const [selectedKb, setSelectedKb] = useState<string>('');
  const [loading, setLoading] = useState(false);
  const [search, setSearch] = useState('');
  const [collapsed, setCollapsed] = useState(false);
  const [citationPanel, setCitationPanel] = useState<{ citations: Citation[]; activeIndex: number } | null>(null);
  const chatEndRef = useRef<HTMLDivElement>(null);
  const streamingRef = useRef(false);
  const sessionRequestRef = useRef(0);
  const didRestoreSessionRef = useRef(false);

  // NOTE: Do NOT add a useEffect that calls setMessages() on sessionId change.
  // Streaming updates use state callbacks keyed to the in-flight assistantMsgId.
  // A bulk setMessages() from loadMessages would overwrite the streaming state,
  // causing the chat to flash blank and lose the streaming response.

  useEffect(() => { loadSessions(); loadKbs(); }, []);
  useEffect(() => { chatEndRef.current?.scrollIntoView?.({ behavior: 'smooth' }); }, [messages]);

  async function loadSessions() {
    try {
      const list = await chatApi.listSessions();
      const nextSessions = list.map((s: any) => ({
        id: s.id,
        title: s.title || '新对话',
        owner_name: s.owner_name,
        owner_id: s.owner_id || s.ownerId,
        updatedAt: s.updatedAt,
        kb_ids: s.kb_ids || s.kbIds || (s.knowledgeBaseId ? [s.knowledgeBaseId] : []),
      }));
      setSessions(nextSessions);

      if (!didRestoreSessionRef.current) {
        didRestoreSessionRef.current = true;
        const activeSessionId = window.sessionStorage.getItem(ACTIVE_CHAT_SESSION_KEY);
        if (activeSessionId && nextSessions.some((s: SessionItem) => s.id === activeSessionId)) {
          void openSession(activeSessionId, nextSessions);
        }
      }
    } catch { setSessions([]); }
  }
  async function loadKbs() {
    try {
      const list = await kbApi.listKnowledgeBases();
      setKbs(list);
      setSelectedKb(current => {
        const stored = window.sessionStorage.getItem(ACTIVE_CHAT_KB_KEY);
        const candidate = current || stored || list[0]?.id || '';
        return list.some(kb => kb.id === candidate) ? candidate : list[0]?.id || '';
      });
    } catch { setKbs([]); }
  }

  function mapMessages(msgs: any[]): ChatMessage[] {
    return msgs.map((m: any) => ({
      id: m.id,
      role: m.role === 'assistant' ? 'ASSISTANT' : 'USER',
      content: m.content || m.text || '',
      feedback: (m.feedback || null) as 'LIKE' | 'DISLIKE' | null,
      citations: (m.citations || []).map((c: any) => ({
        document_name: c.document_name || c.source || '',
        document_id: c.document_id,
        chunk_id: c.chunk_id || c.chunkId || null,
        chunkId: c.chunkId || c.chunk_id || null,
        snippet: c.snippet || c.text || '',
      })),
    }));
  }

  async function openSession(sid: string, sessionList: SessionItem[] = sessions) {
    const requestId = sessionRequestRef.current + 1;
    sessionRequestRef.current = requestId;
    setSessionId(sid);
    window.sessionStorage.setItem(ACTIVE_CHAT_SESSION_KEY, sid);
    const selectedSession = sessionList.find(s => s.id === sid);
    const sessionKb = selectedSession?.kb_ids?.[0];
    if (sessionKb) {
      setSelectedKb(sessionKb);
      window.sessionStorage.setItem(ACTIVE_CHAT_KB_KEY, sessionKb);
    }
    try {
      const msgs = await chatApi.listMessages(sid);
      if (sessionRequestRef.current === requestId) setMessages(mapMessages(msgs));
    } catch (error) {
      console.error('Failed to open session', error);
    }
  }

  async function ensureSession(): Promise<string | null> {
    if (sessionId) return sessionId;
    try {
      const kbIds = selectedKb ? [selectedKb] : [];
      const s = await chatApi.createSession({ title: '新对话', kb_ids: kbIds });
      setSessionId(s.id);
      window.sessionStorage.setItem(ACTIVE_CHAT_SESSION_KEY, s.id);
      if (kbIds[0]) window.sessionStorage.setItem(ACTIVE_CHAT_KB_KEY, kbIds[0]);
      setSessions(prev => [{
        id: s.id,
        title: s.title || '新对话',
        owner_id: user?.id,
        updatedAt: s.updatedAt,
        kb_ids: s.kb_ids || (s.knowledgeBaseId ? [s.knowledgeBaseId] : kbIds),
      }, ...prev]);
      return s.id;
    } catch { return null; }
  }

  async function send() {
    if (!input.trim() || loading) return;
    setLoading(true);
    streamingRef.current = true;
    const text = input.trim();
    setInput('');
    const userMsgId = crypto.randomUUID();
    const assistantMsgId = crypto.randomUUID();
    setMessages(prev => [...prev,
      { id: userMsgId, role: 'USER', content: text },
      { id: assistantMsgId, role: 'ASSISTANT', content: '' },
    ]);

    const sid = await ensureSession();
    if (!sid) { setLoading(false); streamingRef.current = false; return; }

    try {
      let full = '';
      chatApi.streamMessage(sid, text,
        (delta) => {
          full += delta;
          setMessages(prev => prev.map(m => m.id === assistantMsgId ? { ...m, content: full } : m));
        },
        async () => {
          // Fetch citations from DB and patch them into the assistant message
          try {
            const msgs: any[] = await chatApi.listMessages(sid);
            const last = msgs[msgs.length - 1];
            const citationList = (last?.citations || []).map((c: any) => ({
              document_name: c.document_name || c.source || '',
              document_id: c.document_id,
              chunk_id: c.chunk_id || c.chunkId || null,
              chunkId: c.chunkId || c.chunk_id || null,
              snippet: c.snippet || c.text || '',
            }));
            setMessages(prev => prev.map(m =>
              m.id === assistantMsgId
                ? { ...m, content: m.content || full, citations: citationList, id: last?.id || m.id, feedback: (last?.feedback || null) }
                : m
            ));
          } catch (error) {
            console.error('Failed to load assistant citations', error);
          }

          setLoading(false);
          streamingRef.current = false;
          loadSessions();
        },
        (error) => {
          setMessages(prev => prev.map(m => m.id === assistantMsgId ? { ...m, content: error.message || '回答生成失败' } : m));
          setLoading(false);
          streamingRef.current = false;
        },
        (citation) => {
          setMessages(prev => prev.map(m =>
            m.id === assistantMsgId
              ? {
                  ...m,
                  citations: [
                    ...(m.citations || []),
                    {
                      document_name: citation.document_name || '',
                      document_id: citation.document_id,
                      chunk_id: citation.chunk_id || citation.chunkId || null,
                      chunkId: citation.chunkId || citation.chunk_id || null,
                      snippet: citation.snippet || '',
                    },
                  ],
                }
              : m
          ));
        }
      );
    } catch {
      setMessages(prev => prev.map(m => m.id === assistantMsgId ? { ...m, content: '回答生成失败' } : m));
      setLoading(false);
      streamingRef.current = false;
    }
  }

  async function newChat() {
    setSessionId(null);
    setMessages([]);
    setCitationPanel(null);
    window.sessionStorage.removeItem(ACTIVE_CHAT_SESSION_KEY);
  }

  function changeKnowledgeBase(kbId: string) {
    setSelectedKb(kbId);
    setSessionId(null);
    setMessages([]);
    setCitationPanel(null);
    window.sessionStorage.setItem(ACTIVE_CHAT_KB_KEY, kbId);
    window.sessionStorage.removeItem(ACTIVE_CHAT_SESSION_KEY);
  }

  async function deleteSession(id: string) {
    try {
      await chatApi.deleteSession(id);
      if (sessionId === id) newChat();
      setSessions(prev => prev.filter(s => s.id !== id));
    } catch (error) {
      console.error('Failed to delete session', error);
    }
  }

  async function renameSession(id: string, title: string) {
    try {
      await chatApi.renameSession(id, title);
      setSessions(prev => prev.map(s => s.id === id ? { ...s, title } : s));
    } catch (error) {
      console.error('Failed to rename session', error);
    }
  }

  async function clearAll() {
    if (!window.confirm('确定要删除所有对话记录吗？此操作不可恢复。')) return;
    for (const s of sessions) {
      try {
        await chatApi.deleteSession(s.id);
      } catch (error) {
        console.error('Failed to delete session while clearing all', { sessionId: s.id, error });
      }
    }
    setSessions([]);
    newChat();
  }

  function handleCiteClick(index: number, citations: Citation[]) {
    const arrayIndex = index - 1;
    if (arrayIndex >= 0 && arrayIndex < citations.length) {
      setCitationPanel({ citations, activeIndex: arrayIndex });
    }
  }

  function openDocument(documentId: string) {
    if (sessionId) window.sessionStorage.setItem(ACTIVE_CHAT_SESSION_KEY, sessionId);
    if (selectedKb) window.sessionStorage.setItem(ACTIVE_CHAT_KB_KEY, selectedKb);
    window.location.hash = `#/knowledge-bases?doc=${encodeURIComponent(documentId)}`;
  }

  const filtered = sessions.filter(s => {
    if (!search.trim()) return true;
    const q = search.toLowerCase();
    return s.title.toLowerCase().includes(q) || (s.owner_name || '').toLowerCase().includes(q);
  });

  return (
    <div className="chat-shell">
      {/* Left Sidebar */}
      <aside className={`chat-sidebar ${collapsed ? 'collapsed' : ''}`}>
        <div className="chat-sidebar-header">
          <button className="icon-btn" onClick={() => setCollapsed(!collapsed)} title="收起侧栏">
            {collapsed ? '☰' : '✕'}
          </button>
          {!collapsed && <span className="sidebar-title">对话记录</span>}
        </div>

        {!collapsed && (
          <>
            <select className="kb-select" value={selectedKb}
              onChange={e => changeKnowledgeBase(e.target.value)}>
              {kbs.map(kb => <option key={kb.id} value={kb.id}>{kb.name}</option>)}
              {kbs.length === 0 && <option value="">无知识库</option>}
            </select>

            <button className="new-chat-btn" onClick={newChat}>+ 新建对话</button>

            {sessions.length > 0 && (
              <button className="clear-all-btn" onClick={clearAll} title="清空所有对话记录">
                🗑 清空记录
              </button>
            )}

            <input className="session-search" placeholder="搜索对话..."
              value={search} onChange={e => setSearch(e.target.value)} />

            <div className="session-list">
              {filtered.length === 0 && <p className="empty-hint">暂无对话</p>}
              {filtered.map(s => (
                <div
                  key={s.id}
                  className={`session-item ${s.id === sessionId ? 'active' : ''}`}
                  onClick={() => openSession(s.id)}
                >
                  <div className="session-title">{s.title}</div>
                  <div className="session-meta">
                    {s.updatedAt && <span>{s.updatedAt.slice(0, 10)}</span>}
                    {isAdmin && s.owner_name && s.owner_id !== user?.id && (
                      <span className="owner-badge">{s.owner_name}</span>
                    )}
                  </div>
                  <div className="session-actions" onClick={e => e.stopPropagation()}>
                    <button className="mini-btn" title="重命名"
                      onClick={() => {
                        const t = prompt('新标题', s.title);
                        if (t && t.trim()) renameSession(s.id, t.trim());
                      }}>✎</button>
                    <button className="mini-btn danger" title="删除"
                      onClick={() => { if (confirm('删除此对话？')) deleteSession(s.id); }}>✕</button>
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </aside>

      {/* Main chat + optional citation panel */}
      <div className="chat-main-area" style={{ display: 'flex', flex: 1, overflow: 'hidden' }}>
        <div className="chat-body" style={{ flex: 1, display: 'flex', flexDirection: 'column', minWidth: 0 }}>
          <div className="chat-topbar">
            <span className="model-tag">Qwen2.5-7B</span>
            <span className="model-tag dim">BGE-M3 + Reranker</span>
            {kbs.find(k => k.id === selectedKb) && (
              <span className="model-tag dim">📁 {kbs.find(k => k.id === selectedKb)!.name}</span>
            )}
          </div>

          <div className="chat-messages" style={{ flex: 1 }}>
            {messages.length === 0 && (
              <div className="chat-welcome">
                <h2>企业 RAG 知识库</h2>
                <p>选择知识库，输入问题开始对话。</p>
              </div>
            )}
            <MessageList
              messages={messages}
              onCiteClick={handleCiteClick}
              onOpenDocument={openDocument}
            />
            <div ref={chatEndRef} />
          </div>

          <div className="chat-bottom">
            {loading && <div className="typing-indicator">AI 思考中<span className="dots">...</span></div>}
            <ChatInput value={input} onChange={setInput} onSend={send} disabled={loading} />
          </div>
        </div>

        {/* Citation panel — right side, alongside chat */}
        {citationPanel && (
          <CitationSplitPanel
            citations={citationPanel.citations}
            activeIndex={citationPanel.activeIndex}
            onClose={() => setCitationPanel(null)}
            onSwitch={(index) => setCitationPanel(prev => prev ? { ...prev, activeIndex: index } : null)}
            onOpenDocument={openDocument}
          />
        )}
      </div>
    </div>
  );
}
