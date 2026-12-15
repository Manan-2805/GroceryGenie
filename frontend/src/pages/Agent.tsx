import { Mic, Send, Sparkles, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';

import { ProductImage } from '../components/ProductImage';
import { useVoiceSession } from '../contexts/VoiceSessionContext';
import { api, notifySessionExpired } from '../services/api';
import type { AssistantEvent, ConversationMessage, ResultRecord } from '../services/assistant';
import { useUIStore } from '../store/uiStore';

type Mode = 'text' | 'voice';
type RenderMessage = ConversationMessage & { key: number };
type Conversation = { id: string; title: string };
type Decision = { confirmation_id: string; approved: boolean };
let messageKey = 0;
const identify = (message: ConversationMessage): RenderMessage => ({
  ...message,
  key: ++messageKey,
});

function ResultCard({ record }: { record: ResultRecord }) {
  if (record.kind === 'product') {
    return (
      <Link to={`/items/${record.id}`} className="assistant-product">
        <ProductImage src={record.image_url} className="h-16 w-16 rounded-lg" />
        <div className="min-w-0">
          <p className="font-semibold text-heading break-words">{record.name}</p>
          <p className="text-sm text-muted">
            {record.package}
            {typeof record.seller === 'string' ? ` · ${record.seller}` : ''}
          </p>
          <p className="text-sm text-accent font-semibold">
            ₹{Number(record.price).toFixed(2)} ·{' '}
            {(record.stock ?? 0) > 0 ? `${record.stock} available` : 'Out of stock'}
          </p>
        </div>
      </Link>
    );
  }
  return (
    <div className="assistant-record">
      <span>{record.name}</span>
      <span className="capitalize text-muted">
        {record.status?.replaceAll('_', ' ') ??
          (record.quantity !== undefined
            ? `× ${record.quantity}`
            : record.stock !== undefined
              ? `${record.stock} in stock`
              : '')}
      </span>
    </div>
  );
}

export function Agent({ role }: { role: string }) {
  const sessionId = useUIStore((state) => state.sessionId);
  const setSessionId = useUIStore((state) => state.setSessionId);
  const [mode, setMode] = useState<Mode>('text');
  const [messages, setMessages] = useState<RenderMessage[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const pending = useRef<AbortController | null>(null);
  const historyRequest = useRef<AbortController | null>(null);
  const scroller = useRef<HTMLDivElement>(null);

  function receive(event: AssistantEvent) {
    if (event.type === 'error') {
      if (event.status === 401) notifySessionExpired();
      else setError(event.text);
      return;
    }
    const message = identify(
      event.type === 'permission_request'
        ? { role: 'assistant', content: event.summary, confirmation_id: event.confirmation_id }
        : {
            role: 'assistant',
            content: event.text,
            records: event.records ?? [],
            choices: event.choices ?? [],
          }
    );
    setMessages((previous) => [...previous, message]);
  }

  const voice = useVoiceSession({
    session: setSessionId,
    speech: (text) => {
      const message = identify({ role: 'user', content: text });
      setMessages((previous) => [...previous, message]);
    },
    event: receive,
  });
  const voiceActive = voice.status !== 'idle' && voice.status !== 'disconnected';

  useEffect(() => {
    const log = scroller.current;
    if (log) log.scrollTop = log.scrollHeight;
  }, [messages]);

  useEffect(() => {
    const controller = new AbortController();
    void api
      .get<Conversation[]>('/chat/conversations', { signal: controller.signal })
      .then((result) => setConversations(result.data))
      .catch(() => undefined);
    const current = useUIStore.getState().sessionId;
    if (current !== null) void loadHistory(current);
    return () => {
      controller.abort();
      pending.current?.abort();
      historyRequest.current?.abort();
    };
  }, []);

  async function listConversations() {
    const result = await api.get<Conversation[]>('/chat/conversations');
    setConversations(result.data);
  }

  async function loadHistory(id: string) {
    historyRequest.current?.abort();
    const controller = new AbortController();
    historyRequest.current = controller;
    try {
      const result = await api.get<{ messages: ConversationMessage[] }>('/chat/history', {
        params: { session_id: id },
        signal: controller.signal,
      });
      if (!controller.signal.aborted && useUIStore.getState().sessionId === id) {
        setMessages(result.data.messages.map(identify));
      }
    } catch {
      if (!controller.signal.aborted) setError('Conversation could not be refreshed.');
    } finally {
      if (historyRequest.current === controller) historyRequest.current = null;
    }
  }

  function selectMode(next: Mode) {
    if (mode === next) return;
    setError('');
    if (next === 'text') {
      voice.endSession();
      const current = useUIStore.getState().sessionId;
      if (current !== null) void loadHistory(current);
    }
    setMode(next);
  }

  async function send(text: string, decision?: Decision) {
    if (pending.current || voiceActive || (!text.trim() && !decision)) return;
    historyRequest.current?.abort();
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setError('');
    setInput('');
    const submitted = decision ? (decision.approved ? 'Confirm' : 'Cancel') : text.trim();
    const entry = identify({ role: 'user', content: submitted });
    setMessages((previous) => [...previous, entry]);
    let id = sessionId;
    const timeout = window.setTimeout(() => controller.abort('timeout'), 32_000);
    try {
      const response = await fetch('/api/v1/chat/text', {
        method: 'POST',
        credentials: 'same-origin',
        signal: controller.signal,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionId, message: submitted, ...decision }),
      });
      if (response.status === 401) notifySessionExpired();
      if (!response.ok) throw new Error('Request failed');
      id = response.headers.get('X-Session-ID');
      if (id !== null) setSessionId(id);
      const payload = (await response.text()).split('\n').find((line) => line.startsWith('data: '));
      if (payload === undefined) throw new Error('Missing response');
      receive(JSON.parse(payload.slice(6)) as AssistantEvent);
      if (id !== sessionId) void listConversations().catch(() => undefined);
    } catch {
      if (!controller.signal.aborted || controller.signal.reason === 'timeout') {
        setError(
          'The request could not finish. Review the refreshed conversation before retrying.'
        );
      }
      if (id !== null) await loadHistory(id);
      else setMessages((previous) => previous.filter((message) => message.key !== entry.key));
    } finally {
      window.clearTimeout(timeout);
      if (pending.current === controller) {
        setBusy(false);
        pending.current = null;
      }
    }
  }

  const examples =
    role === 'seller'
      ? ['Show low stock', 'Show my pending orders', 'Show sales report']
      : ['Find milk under ₹50', 'Show my cart', 'Show my orders'];
  const canChoose = !busy && (!voiceActive || voice.status === 'listening');

  return (
    <section className="assistant-page">
      <header className="assistant-heading">
        <div>
          <h1 className="text-4xl font-medium">GroceryGenie Assistant</h1>
          <p className="mt-2 text-muted">
            {role === 'seller'
              ? 'Review orders, stock, and sales.'
              : 'Find groceries, review your cart, or place an order.'}
          </p>
        </div>
        <div className="assistant-modes" role="group" aria-label="Assistant modes">
          <button
            className="btn-ghost"
            type="button"
            aria-pressed={mode === 'text'}
            disabled={busy}
            onClick={() => selectMode('text')}
          >
            Text Mode
          </button>
          <button
            className="btn-ghost"
            type="button"
            aria-pressed={mode === 'voice'}
            disabled={busy}
            onClick={() => selectMode('voice')}
          >
            <Mic size={16} aria-hidden="true" />
            Voice Mode
          </button>
        </div>
      </header>
      <div className="assistant-toolbar">
        <label className="flex min-w-0 items-center gap-2 text-sm font-semibold">
          Conversation
          <select
            className="field-input min-h-10 max-w-full px-2"
            disabled={busy || voiceActive}
            value={sessionId ?? ''}
            onChange={(event) => {
              const id = event.target.value;
              historyRequest.current?.abort();
              setSessionId(id || null);
              setMessages([]);
              setError('');
              if (id) void loadHistory(id);
            }}
          >
            <option value="">New conversation</option>
            {sessionId !== null && !conversations.some((item) => item.id === sessionId) && (
              <option value={sessionId}>Current conversation</option>
            )}
            {conversations.map((item) => (
              <option key={item.id} value={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        {sessionId !== null && (
          <button
            className="btn-ghost"
            type="button"
            disabled={busy || voiceActive}
            onClick={() => {
              void api
                .delete(`/chat/conversations/${sessionId}`)
                .then(() => {
                  historyRequest.current?.abort();
                  setSessionId(null);
                  setMessages([]);
                  return listConversations();
                })
                .catch(() => setError('Conversation could not be deleted.'));
            }}
          >
            Delete conversation
          </button>
        )}
      </div>
      {mode === 'voice' && (
        <div className="surface-card flex flex-wrap items-center gap-2 p-3">
          {!voiceActive ? (
            <button
              className="btn-primary"
              type="button"
              onClick={() => {
                historyRequest.current?.abort();
                void voice.startSession(sessionId);
              }}
            >
              <Mic size={16} aria-hidden="true" />
              Start voice session
            </button>
          ) : (
            <>
              <button
                className="btn-secondary"
                type="button"
                onClick={() => {
                  voice.endSession();
                  if (sessionId !== null) void loadHistory(sessionId);
                }}
              >
                End voice session
              </button>
              <button
                className="btn-ghost"
                type="button"
                aria-pressed={voice.muted}
                onClick={voice.toggleMute}
              >
                Mute
              </button>
              {['speaking', 'thinking', 'transcribing'].includes(voice.status) && (
                <button className="btn-ghost" type="button" onClick={voice.interrupt}>
                  Interrupt
                </button>
              )}
            </>
          )}
          <span className="capitalize text-sm text-muted" role="status">
            {voice.status === 'idle' ? 'Microphone is off' : voice.status}
          </span>
        </div>
      )}
      {(error || (mode === 'voice' && voice.error)) && (
        <p className="surface-card p-3 text-[var(--danger)]" role="alert">
          {error || voice.error}
        </p>
      )}
      <div
        ref={scroller}
        className="assistant-log surface-panel"
        role="log"
        aria-label="Conversation messages"
      >
        {!messages.length && (
          <div className="assistant-empty">
            <Sparkles aria-hidden="true" size={26} />
            <p>What can I help you with?</p>
            {mode === 'text' && (
              <div className="flex flex-wrap justify-center gap-2">
                {examples.map((example) => (
                  <button
                    key={example}
                    type="button"
                    className="btn-secondary"
                    onClick={() => void send(example)}
                  >
                    {example}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
        {messages.map((message, index) => {
          const active = index === messages.length - 1;
          const confirmation = message.confirmation_id;
          return (
            <article className={`assistant-message ${message.role}`} key={message.key}>
              <p className="mb-1 text-xs font-bold text-accent">
                {message.role === 'assistant' ? 'GroceryGenie' : 'You'}
              </p>
              <p className="whitespace-pre-wrap break-words">{message.content}</p>
              {message.records?.map((record) => (
                <ResultCard key={record.id} record={record} />
              ))}
              {active && (message.choices?.length ?? 0) > 0 ? (
                <div className="mt-2 flex flex-wrap gap-2">
                  {message.choices?.map(([label, value]) => (
                    <button
                      key={value}
                      type="button"
                      className="btn-secondary"
                      disabled={!canChoose}
                      onClick={() => {
                        if (voiceActive) voice.choose(value);
                        else void send(value);
                      }}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              ) : null}
              {active && typeof confirmation === 'string' && (
                <div className="mt-3 flex flex-wrap gap-2">
                  {[true, false].map((approved) => (
                    <button
                      key={String(approved)}
                      className={approved ? 'btn-primary' : 'btn-secondary'}
                      type="button"
                      disabled={!canChoose}
                      onClick={() => {
                        if (voiceActive) voice.confirm(confirmation, approved);
                        else void send('', { confirmation_id: confirmation, approved });
                      }}
                    >
                      {approved ? 'Confirm action' : 'Cancel action'}
                    </button>
                  ))}
                </div>
              )}
            </article>
          );
        })}
      </div>
      {busy && (
        <p role="status" className="text-sm text-muted">
          Processing request…
        </p>
      )}
      {mode === 'text' && (
        <form
          className="assistant-composer surface-card"
          onSubmit={(event) => {
            event.preventDefault();
            void send(input);
          }}
        >
          <label className="sr-only" htmlFor="assistant-message">
            Message
          </label>
          <input
            className="field-input min-h-11 flex-1 px-3"
            id="assistant-message"
            placeholder="Message GroceryGenie"
            value={input}
            maxLength={500}
            onChange={(event) => setInput(event.target.value)}
          />
          {busy ? (
            <button
              className="btn-secondary"
              type="button"
              onClick={() => pending.current?.abort()}
            >
              <X size={16} aria-hidden="true" />
              Cancel
            </button>
          ) : (
            <button className="btn-primary" type="submit" disabled={!input.trim()}>
              <Send size={16} aria-hidden="true" />
              Send
            </button>
          )}
        </form>
      )}
    </section>
  );
}
