/**
 * Voli — AI volleyball coach companion.
 * Appears as a floating button; click to open a chat panel.
 *
 * Props:
 *   mode      'general' | 'match'
 *   videoId   required when mode === 'match'
 */
import { useState, useEffect, useRef } from 'react';
import { getVoliOpening, sendMatchChat, sendGeneralChat } from '../services/api';
import type { ChatMessage } from '../services/api';
import { VoliAvatar } from './VoliAvatar';

interface Props {
  mode: 'general' | 'match';
  videoId?: number;
}

const PLACEHOLDER_GENERAL = 'Ask Voli about volleyball…';
const PLACEHOLDER_MATCH   = 'Ask Voli about this match…';

const WELCOME_GENERAL = "Hi! I'm Voli, your AI volleyball coach. Ask me anything — technique, tactics, training, rules. I'm here to help!";

function formatCoachError(error: unknown, fallback: string) {
  if (typeof error !== 'object' || error === null || !('response' in error)) {
    return fallback;
  }

  const response = (error as { response?: { status?: number; data?: { detail?: string } } }).response;
  const status = response?.status;
  const detail = response?.data?.detail;

  if (detail) {
    return detail;
  }
  if (status === 503) {
    return 'AI coach is unavailable right now. The server is missing a dependency or API key.';
  }
  if (status === 502) {
    return 'AI coach request failed while contacting the model provider. Please try again in a moment.';
  }
  if (status === 404) {
    return 'Match analytics are not ready yet, so Voli cannot load match context.';
  }
  return fallback;
}

export function VoliChat({ mode, videoId }: Props) {
  const [open, setOpen]               = useState(false);
  const [messages, setMessages]       = useState<ChatMessage[]>([]);
  const [input, setInput]             = useState('');
  const [loading, setLoading]         = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [openingReady, setOpeningReady] = useState(false);
  const [openingLoading, setOpeningLoading] = useState(false);
  const initialized                   = useRef(false);
  const bottomRef                     = useRef<HTMLDivElement>(null);
  const inputRef                      = useRef<HTMLInputElement>(null);

  // Pre-generate opening message in the background (match mode only)
  useEffect(() => {
    if (mode !== 'match' || !videoId || initialized.current) return;
    initialized.current = true;
    setOpeningLoading(true);
    setErrorMessage(null);
    getVoliOpening(videoId)
      .then(res => {
        setMessages([{ role: 'assistant', content: res.reply }]);
        setOpeningReady(true);
      })
      .catch((error) => {
        const message = formatCoachError(
          error,
          "Hi! I'm Voli. I couldn't load your match context, but you can still ask me general volleyball questions.",
        );
        setErrorMessage(message);
        setMessages([{ role: 'assistant', content: message }]);
        setOpeningReady(true);
      })
      .finally(() => setOpeningLoading(false));
  }, [mode, videoId]);

  // General mode: set welcome message once
  useEffect(() => {
    if (mode !== 'general' || initialized.current) return;
    initialized.current = true;
    setErrorMessage(null);
    setMessages([{ role: 'assistant', content: WELCOME_GENERAL }]);
    setOpeningReady(true);
  }, [mode]);

  // Scroll to bottom on new messages
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, loading]);

  // Focus input when panel opens
  useEffect(() => {
    if (open) setTimeout(() => inputRef.current?.focus(), 150);
  }, [open]);

  const sendMessage = async () => {
    const text = input.trim();
    if (!text || loading) return;

    const userMsg: ChatMessage = { role: 'user', content: text };
    const nextHistory = [...messages, userMsg];
    setMessages(nextHistory);
    setInput('');
    setLoading(true);
    setErrorMessage(null);

    try {
      const history = messages; // history = everything before this message
      const res = mode === 'match' && videoId
        ? await sendMatchChat(videoId, text, history)
        : await sendGeneralChat(text, history);
      setMessages([...nextHistory, { role: 'assistant', content: res.reply }]);
    } catch (error) {
      const message = formatCoachError(
        error,
        "Sorry, I ran into an issue talking to the AI coach. Try again in a moment.",
      );
      setErrorMessage(message);
      setMessages([...nextHistory, { role: 'assistant', content: message }]);
    } finally {
      setLoading(false);
    }
  };

  const handleKey = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  const isMatchReady = mode === 'match' && openingReady;
  const showBadge    = !open && (isMatchReady || mode === 'general');

  return (
    <div className="voli-wrapper">
      {/* Chat panel */}
      {open && (
        <div className="voli-panel">
          <div className="voli-panel-header">
            <span className="voli-panel-title">
              <VoliAvatar size={26} /> Voli
              <span className="voli-subtitle">AI Coach</span>
            </span>
            <button
              type="button"
              className="voli-close"
              onClick={() => setOpen(false)}
              aria-label="Close Voli"
            >
              ×
            </button>
          </div>

          {openingLoading && (
            <div className="voli-status voli-status--loading">Loading match context…</div>
          )}
          {!openingLoading && errorMessage && !messages.length && (
            <div className="voli-status voli-status--error">{errorMessage}</div>
          )}

          <div className="voli-messages">
            {messages.length === 0 && openingLoading && (
              <div className="voli-msg voli-msg--assistant">
                <span className="voli-typing">
                  <span /><span /><span />
                </span>
              </div>
            )}
            {messages.map((msg, i) => (
              <div
                key={i}
                className={`voli-msg voli-msg--${msg.role}`}
              >
                {msg.role === 'assistant' && (
                  <VoliAvatar size={22} />
                )}
                <span className="voli-msg-text">{msg.content}</span>
              </div>
            ))}
            {loading && (
              <div className="voli-msg voli-msg--assistant">
                <span className="voli-avatar">🏐</span>
                <span className="voli-typing">
                  <span /><span /><span />
                </span>
              </div>
            )}
            <div ref={bottomRef} />
          </div>

          <div className="voli-input-row">
            <input
              ref={inputRef}
              type="text"
              className="voli-input"
              placeholder={mode === 'match' ? PLACEHOLDER_MATCH : PLACEHOLDER_GENERAL}
              value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={handleKey}
              disabled={loading}
            />
            <button
              type="button"
              className="voli-send"
              onClick={sendMessage}
              disabled={loading || !input.trim()}
              aria-label="Send"
            >
              ➤
            </button>
          </div>
          {!errorMessage && loading && (
            <div className="voli-status voli-status--loading">Voli is thinking…</div>
          )}
        </div>
      )}

      {/* Floating trigger button */}
      <button
        type="button"
        className={`voli-trigger${open ? ' voli-trigger--open' : ''}`}
        onClick={() => setOpen(v => !v)}
        aria-label="Open Voli AI coach"
      >
        <VoliAvatar size={30} />
        <span className="voli-trigger-label">Voli</span>
        {showBadge && <span className="voli-trigger-badge" />}
      </button>
    </div>
  );
}