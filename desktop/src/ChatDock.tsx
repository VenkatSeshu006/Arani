import { useRef, useState, type FormEvent, type PointerEvent, type ReactNode } from 'react'
import {
  CircleAlert,
  MessageSquare,
  Minimize2,
  PanelRight,
  Paperclip,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react'

export type ChatDockMode = 'bubble' | 'popup' | 'dock'

export function ChatComposer({
  isConnected,
  prompt,
  setPrompt,
  sending,
  canSubmit,
  requestError,
  onClearError,
  onSubmit,
}: {
  isConnected: boolean
  prompt: string
  setPrompt: (value: string) => void
  sending: boolean
  canSubmit: boolean
  requestError: string | null
  onClearError: () => void
  onSubmit: (event: FormEvent<HTMLFormElement>) => void
}) {
  return (
    <div className="chat-dock-composer">
      {requestError && (
        <div className="composer-feedback" role="alert">
          <CircleAlert size={14} />
          <span>{requestError}</span>
          <button type="button" onClick={onClearError} aria-label="Dismiss error"><X size={13} /></button>
        </div>
      )}
      <form className={`message-composer${!isConnected ? ' is-unavailable' : ''}`} onSubmit={onSubmit}>
        <textarea
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="Message Arani — describe the outcome you need…"
          aria-label="Message Arani"
          rows={2}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              e.currentTarget.form?.requestSubmit()
            }
          }}
        />
        <div className="composer-toolbar">
          <div className="composer-hints">
            <button type="button" className="composer-tool-button" disabled title="Attachments require an active Arani API connection">
              <Paperclip size={14} /><span>Attach</span>
            </button>
            <span className="composer-mode"><Sparkles size={12} /> Auto</span>
          </div>
          <button type="submit" className="send-button" disabled={!canSubmit} aria-label={sending ? 'Sending task' : 'Send task'}>
            {sending ? <RefreshCw size={15} className="spin" /> : <Send size={15} />}
          </button>
        </div>
      </form>
      <p className="composer-footnote">
        <ShieldCheck size={12} />
        {isConnected ? 'Local API connected · protected actions ask approval.' : 'API offline — connect to send.'}
      </p>
    </div>
  )
}

export function ChatDock({
  mode,
  setMode,
  isConnected,
  prompt,
  setPrompt,
  sending,
  canSubmit,
  requestError,
  onClearError,
  onSubmit,
  unreadCount,
  children,
}: {
  mode: ChatDockMode
  setMode: (mode: ChatDockMode) => void
  isConnected: boolean
  prompt: string
  setPrompt: (value: string) => void
  sending: boolean
  canSubmit: boolean
  requestError: string | null
  onClearError: () => void
  onSubmit: (event: FormEvent<HTMLFormElement>) => void
  unreadCount: number
  children: ReactNode
}) {
  const [pos, setPos] = useState<{ x: number; y: number }>(() => {
    try {
      const saved = JSON.parse(window.localStorage.getItem('arani-chat-pos') || 'null')
      if (saved && typeof saved.x === 'number' && typeof saved.y === 'number') return saved
    } catch {
      // ignore invalid saved coords
    }
    return { x: Math.max(24, window.innerWidth - 92), y: Math.max(24, window.innerHeight - 96) }
  })
  const dragRef = useRef<{ dx: number; dy: number; moved: boolean } | null>(null)

  function onPointerDown(e: PointerEvent<HTMLElement>, ignoreChildButtons: boolean) {
    if (mode === 'dock') return
    if (ignoreChildButtons && (e.target as HTMLElement).closest('button')) return
    dragRef.current = { dx: e.clientX - pos.x, dy: e.clientY - pos.y, moved: false }
    e.currentTarget.setPointerCapture(e.pointerId)
  }

  function onPointerMove(e: PointerEvent<HTMLElement>) {
    if (!dragRef.current || mode === 'dock') return
    const nx = Math.max(12, Math.min(window.innerWidth - 72, e.clientX - dragRef.current.dx))
    const ny = Math.max(12, Math.min(window.innerHeight - 72, e.clientY - dragRef.current.dy))
    if (Math.abs(nx - pos.x) > 3 || Math.abs(ny - pos.y) > 3) dragRef.current.moved = true
    setPos({ x: nx, y: ny })
  }

  function onPointerUp(toggleOnClick: boolean) {
    if (!dragRef.current) return
    const moved = dragRef.current.moved
    dragRef.current = null
    window.localStorage.setItem('arani-chat-pos', JSON.stringify(pos))
    if (toggleOnClick && !moved) setMode('popup')
  }

  function closeToCorner() {
    const corner = { x: 20, y: Math.max(20, window.innerHeight - 76) }
    setPos(corner)
    try {
      window.localStorage.setItem('arani-chat-pos', JSON.stringify(corner))
    } catch {
      // ignore storage errors
    }
    setMode('bubble')
  }

  const composer = (
    <ChatComposer
      isConnected={isConnected}
      prompt={prompt}
      setPrompt={setPrompt}
      sending={sending}
      canSubmit={canSubmit}
      requestError={requestError}
      onClearError={onClearError}
      onSubmit={onSubmit}
    />
  )

  if (mode === 'bubble') {
    return (
      <button
        type="button"
        className="chat-fab"
        style={{ left: pos.x, top: pos.y }}
        onPointerDown={(e) => onPointerDown(e, false)}
        onPointerMove={onPointerMove}
        onPointerUp={() => onPointerUp(true)}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setMode('popup') } }}
        aria-label="Open Arani chat"
        title="Drag to move · Click to open Arani chat"
      >
        <MessageSquare size={22} />
        {unreadCount > 0 && <span className="chat-fab-badge">{unreadCount}</span>}
      </button>
    )
  }

  return (
    <section
      className={mode === 'dock' ? 'chat-pane-docked' : 'chat-popup-window'}
      style={mode === 'popup' ? { left: Math.max(16, Math.min(window.innerWidth - 404, pos.x - 320)), top: Math.max(16, Math.min(window.innerHeight - 540, pos.y - 460)) } : undefined}
      aria-label="Arani Chat"
    >
      <header
        className="chat-dock-head"
        onPointerDown={(e) => onPointerDown(e, true)}
        onPointerMove={onPointerMove}
        onPointerUp={() => onPointerUp(false)}
      >
        <div className="chat-dock-title">
          <MessageSquare size={15} />
          <strong>Arani Chat</strong>
        </div>
        <div className="chat-dock-actions">
          <button
            type="button"
            className="icon-button"
            onClick={() => setMode(mode === 'dock' ? 'popup' : 'dock')}
            title={mode === 'dock' ? 'Undock to floating popup' : 'Stick chat to right pane'}
            aria-label={mode === 'dock' ? 'Undock chat' : 'Dock chat right'}
          >
            <PanelRight size={15} />
          </button>
          <button
            type="button"
            className="icon-button"
            onClick={() => setMode('bubble')}
            title="Minimize to draggable icon"
            aria-label="Minimize chat"
          >
            <Minimize2 size={15} />
          </button>
          <button
            type="button"
            className="icon-button"
            onClick={closeToCorner}
            title="Close to bottom-left corner"
            aria-label="Close chat window"
          >
            <X size={15} />
          </button>
        </div>
      </header>
      <div className="chat-dock-body">{children}</div>
      {composer}
    </section>
  )
}

export default ChatDock
