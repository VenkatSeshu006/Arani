import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Camera, Check, Mic, MicOff, Send, Sparkles, Volume2, VolumeX, X } from 'lucide-react'
import { API_BASE, getErrorMessage, type AraniApproval } from './api'

export default function FloatingSkydive({
  open,
  onClose,
  onSubmitPrompt,
  sending,
  lastAssistantReply,
  executionStatus,
  requestError,
  approvals,
  onResolveApproval,
}: {
  open: boolean
  onClose: () => void
  onSubmitPrompt: (text: string) => void
  sending: boolean
  lastAssistantReply: string | null
  executionStatus: string | null
  requestError?: string | null
  approvals: AraniApproval[]
  onResolveApproval: (id: string, approved: boolean) => void
}) {
  const [input, setInput] = useState('')
  const [listening, setListening] = useState(false)
  const [voiceOutput, setVoiceOutput] = useState(false)
  const [screenPreview, setScreenPreview] = useState<{ image: string; windowTitle: string } | null>(null)
  const [drawMode, setDrawMode] = useState(false)
  const [strokes, setStrokes] = useState<Array<Array<[number, number]>>>([])
  const [markHint, setMarkHint] = useState<string>('')
  const drawingRef = useRef<Array<[number, number]> | null>(null)
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const [speechError, setSpeechError] = useState<string | null>(null)
  const [capturing, setCapturing] = useState(false)
  const lastSpokenRef = useRef<string | null>(null)
  const audioRef = useRef<HTMLAudioElement | null>(null)

  useEffect(() => {
    if (!open || !voiceOutput || !lastAssistantReply || lastAssistantReply === lastSpokenRef.current) {
      return
    }
    lastSpokenRef.current = lastAssistantReply
    let cancelled = false
    void fetch(`${API_BASE}/speech/speak`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: lastAssistantReply, play_local: false }),
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (cancelled || !data?.audio_base64) return
        audioRef.current?.pause()
        const audio = new Audio(`data:${String(data.mime_type || 'audio/wav')};base64,${String(data.audio_base64)}`)
        audioRef.current = audio
        void audio.play().catch(() => undefined)
      })
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [open, voiceOutput, lastAssistantReply])

  if (!open) return null

  async function listenWithArani() {
    if (listening) return
    setListening(true)
    setSpeechError(null)
    try {
      const res = await fetch(`${API_BASE}/speech/transcribe`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ timeout_seconds: 5 }),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(String(err.detail || `Speech failed (HTTP ${res.status})`))
      }
      const data = await res.json()
      const transcript = String(data.text || '').trim()
      if (transcript) {
        setInput((prev) => (prev ? `${prev} ${transcript}` : transcript))
      }
    } catch (err) {
      setSpeechError(getErrorMessage(err))
    } finally {
      setListening(false)
    }
  }

  async function captureScreen() {
    setCapturing(true)
    setSpeechError(null)
    try {
      const res = await fetch(`${API_BASE}/desktop/capture`)
      if (!res.ok) throw new Error(`Capture failed (HTTP ${res.status})`)
      const data = await res.json()
      setScreenPreview({
        image: `data:image/png;base64,${String(data.image_base64 || '')}`,
        windowTitle: String(data.active_window || 'Desktop'),
      })
      setStrokes([])
      setMarkHint('')
    } catch (err) {
      setSpeechError(getErrorMessage(err))
    } finally {
      setCapturing(false)
    }
  }

  function handleFormSubmit(e: FormEvent) {
    e.preventDefault()
    const clean = input.trim()
    if (!clean || sending) return
    const prompt = markHint ? `${clean}\n\n${markHint}` : clean
    onSubmitPrompt(prompt)
    setInput('')
    setMarkHint('')
    setStrokes([])
  }

  function pointerCoords(e: React.PointerEvent<HTMLCanvasElement>): [number, number] {
    const rect = e.currentTarget.getBoundingClientRect()
    const sx = e.currentTarget.width / Math.max(1, rect.width)
    const sy = e.currentTarget.height / Math.max(1, rect.height)
    return [Math.round((e.clientX - rect.left) * sx), Math.round((e.clientY - rect.top) * sy)]
  }

  function redrawCanvas(nextStrokes: Array<Array<[number, number]>>, active?: Array<[number, number]>) {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    ctx.strokeStyle = '#14b8a6'
    ctx.lineWidth = 2.5
    ctx.lineCap = 'round'
    ctx.lineJoin = 'round'
    const all = active ? [...nextStrokes, active] : nextStrokes
    for (const s of all) {
      if (s.length < 2) continue
      ctx.beginPath()
      ctx.moveTo(s[0][0], s[0][1])
      for (let i = 1; i < s.length; i++) ctx.lineTo(s[i][0], s[i][1])
      ctx.stroke()
    }
  }

  function onCanvasDown(e: React.PointerEvent<HTMLCanvasElement>) {
    if (!drawMode) return
    const pt = pointerCoords(e)
    drawingRef.current = [pt]
    redrawCanvas(strokes, drawingRef.current)
  }

  function onCanvasMove(e: React.PointerEvent<HTMLCanvasElement>) {
    if (!drawMode || !drawingRef.current) return
    drawingRef.current.push(pointerCoords(e))
    redrawCanvas(strokes, drawingRef.current)
  }

  async function onCanvasUp(e: React.PointerEvent<HTMLCanvasElement>) {
    if (!drawMode || !drawingRef.current) return
    const completed = drawingRef.current
    drawingRef.current = null
    const next = [...strokes, completed]
    setStrokes(next)
    redrawCanvas(next)
    try {
      const res = await fetch(`${API_BASE}/desktop/describe-marks`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ strokes: next, rect: [0, 0, e.currentTarget.width, e.currentTarget.height] }),
      })
      if (res.ok) {
        const data = await res.json()
        setMarkHint(String(data.description || ''))
      }
    } catch {
      // Keep drawn strokes even if description endpoint is unavailable.
    }
  }

  return (
    <aside className="skydive-float" aria-label="Arani Skydive floating assistant">
      <div className="skydive-header">
        <div className="skydive-title">
          <Sparkles size={14} className="skydive-accent-icon" />
          <strong>Arani Skydive</strong>
          <span className="micro-label">ARANI SPEECH & CHAT</span>
        </div>
        <div className="skydive-header-actions">
          <button
            type="button"
            className="icon-button"
            onClick={() => setVoiceOutput((v) => !v)}
            title={voiceOutput ? 'Mute Arani voice output' : 'Enable Arani voice output'}
            aria-label={voiceOutput ? 'Mute Arani voice output' : 'Enable Arani voice output'}
          >
            {voiceOutput ? <Volume2 size={14} /> : <VolumeX size={14} />}
          </button>
          <button
            type="button"
            className="icon-button"
            onClick={() => void captureScreen()}
            disabled={capturing}
            title="Capture screen context"
            aria-label="Capture screen context"
          >
            <Camera size={14} />
          </button>
          <button type="button" className="icon-button" onClick={onClose} aria-label="Close Skydive">
            <X size={14} />
          </button>
        </div>
      </div>

      {screenPreview && (
        <div className="skydive-preview">
          <div className="skydive-preview-meta">
            <span className="micro-label">ACTIVE: {screenPreview.windowTitle}</span>
            <div style={{ display: 'flex', gap: 6 }}>
              <button
                type="button"
                className="skydive-clear-btn"
                onClick={() => setDrawMode((m) => !m)}
              >
                {drawMode ? 'Done marking' : 'Circle / mark'}
              </button>
              {strokes.length > 0 && (
                <button
                  type="button"
                  className="skydive-clear-btn"
                  onClick={() => {
                    setStrokes([])
                    setMarkHint('')
                    redrawCanvas([])
                  }}
                >
                  Clear
                </button>
              )}
              <button type="button" className="skydive-clear-btn" onClick={() => setScreenPreview(null)}>Hide</button>
            </div>
          </div>
          <div style={{ position: 'relative' }}>
            <img src={screenPreview.image} alt={`Screen capture of ${screenPreview.windowTitle}`} />
            <canvas
              ref={canvasRef}
              width={360}
              height={220}
              onPointerDown={onCanvasDown}
              onPointerMove={onCanvasMove}
              onPointerUp={(e) => void onCanvasUp(e)}
              style={{
                position: 'absolute',
                inset: 0,
                width: '100%',
                height: '100%',
                cursor: drawMode ? 'crosshair' : 'default',
                pointerEvents: drawMode ? 'auto' : 'none',
              }}
            />
          </div>
          {markHint && <div className="micro-label" style={{ marginTop: 4 }}>{markHint}</div>}
        </div>
      )}
      {speechError && <p className="skydive-error" role="alert">{speechError}</p>}
      {!speechError && requestError && <p className="skydive-error" role="alert">{requestError}</p>}

      {approvals.length > 0 && (
        <div className="skydive-approval" role="region" aria-label="Pending desktop approval">
          <span className="status-pill is-pending">Approval needed: {approvals[0].kind}</span>
          <div className="skydive-approval-btns">
            <button type="button" className="hero-primary" onClick={() => onResolveApproval(approvals[0].id, true)}>
              <Check size={13} /> Approve
            </button>
            <button type="button" className="retry-button" onClick={() => onResolveApproval(approvals[0].id, false)}>
              Deny
            </button>
          </div>
        </div>
      )}

      {(executionStatus || lastAssistantReply) && (
        <div className="skydive-reply" aria-live="polite">
          {executionStatus && <div className="micro-label skydive-status">{executionStatus}</div>}
          {lastAssistantReply && <p>{lastAssistantReply}</p>}
        </div>
      )}

      <form className="skydive-form" onSubmit={handleFormSubmit}>
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={listening ? 'Arani is listening…' : 'Ask or steer desktop…'}
          aria-label="Skydive prompt"
          disabled={sending}
        />
        <button
          type="button"
          className={`icon-button skydive-mic${listening ? ' is-listening' : ''}`}
          onClick={() => void listenWithArani()}
          disabled={listening || sending}
          aria-label={listening ? 'Listening' : 'Speak to Arani'}
          title="Speak to Arani (local STT)"
        >
          {listening ? <MicOff size={15} /> : <Mic size={15} />}
        </button>
        <button type="submit" className="send-button skydive-send" disabled={sending || !input.trim()} aria-label="Send">
          <Send size={14} />
        </button>
      </form>
    </aside>
  )
}
