import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { Camera, Check, Mic, MicOff, Send, Sparkles, Video, VideoOff, Volume2, VolumeX, X } from 'lucide-react'
import { API_BASE, getErrorMessage, type AraniApproval } from './api'

function floatToPcm16Base64(input: Float32Array): string {
  const buffer = new ArrayBuffer(input.length * 2)
  const view = new DataView(buffer)
  for (let i = 0; i < input.length; i++) {
    const s = Math.max(-1, Math.min(1, input[i]))
    view.setInt16(i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true)
  }
  const bytes = new Uint8Array(buffer)
  let bin = ''
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i])
  return btoa(bin)
}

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
  const [streamState, setStreamState] = useState<'idle' | 'listening' | 'speech' | 'transcribing'>('idle')
  const [requireWake, setRequireWake] = useState(false)
  const wsRef = useRef<WebSocket | null>(null)
  const micStreamRef = useRef<MediaStream | null>(null)
  const audioCtxRef = useRef<AudioContext | null>(null)
  const procRef = useRef<ScriptProcessorNode | null>(null)
  const [webcamOn, setWebcamOn] = useState(false)
  const webcamStreamRef = useRef<MediaStream | null>(null)
  const videoRef = useRef<HTMLVideoElement | null>(null)

  const stopWebcam = useCallback(() => {
    webcamStreamRef.current?.getTracks().forEach((t) => t.stop())
    webcamStreamRef.current = null
    if (videoRef.current) videoRef.current.srcObject = null
    setWebcamOn(false)
  }, [])

  useEffect(() => stopWebcam, [stopWebcam])

  // Global Push-to-Talk toggle (Alt+M) while Skydive is open.
  const listenRef = useRef<() => void>(() => undefined)
  useEffect(() => {
    if (!open) return
    const onKey = (ev: KeyboardEvent) => {
      if (ev.altKey && ev.key.toLowerCase() === 'm' && !ev.repeat) {
        ev.preventDefault()
        listenRef.current()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])

  const stopStream = useCallback(() => {
    try {
      wsRef.current?.send(JSON.stringify({ type: 'stop' }))
    } catch {
      // socket may already be closed
    }
    wsRef.current?.close()
    wsRef.current = null
    procRef.current?.disconnect()
    procRef.current = null
    micStreamRef.current?.getTracks().forEach((t) => t.stop())
    micStreamRef.current = null
    void audioCtxRef.current?.close().catch(() => undefined)
    audioCtxRef.current = null
    setListening(false)
    setStreamState('idle')
  }, [])

  useEffect(() => stopStream, [stopStream])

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

  useEffect(() => {
    listenRef.current = () => {
      if (!sending) void listenWithArani()
    }
  })

  if (!open) return null

  async function listenWithArani() {
    if (listening) {
      stopStream()
      return
    }
    setSpeechError(null)
    if (typeof navigator !== 'undefined' && navigator.mediaDevices?.getUserMedia && typeof WebSocket !== 'undefined') {
      setListening(true)
      setStreamState('listening')
      try {
        const mic = await navigator.mediaDevices.getUserMedia({
          audio: { sampleRate: 16000, channelCount: 1, echoCancellation: true, noiseSuppression: true },
        })
        micStreamRef.current = mic
        const ctx = new AudioContext({ sampleRate: 16000 })
        audioCtxRef.current = ctx
        const wsBase = API_BASE.replace(/^http/, 'ws').replace(/\/api\/v1$/, '')
        const ws = new WebSocket(`${wsBase}/api/v1/speech/stream?require_wake=${requireWake ? '1' : '0'}`)
        wsRef.current = ws

        ws.onmessage = (event) => {
          try {
            const msg = JSON.parse(String(event.data)) as {
              type?: string
              state?: 'listening' | 'speech' | 'transcribing' | 'speaking'
              text?: string
              message?: string
            }
            if (msg.type === 'state' && msg.state && msg.state !== 'speaking') {
              setStreamState(msg.state)
            } else if (msg.type === 'transcript' && msg.text) {
              const t = msg.text.trim()
              if (t) setInput((prev) => (prev ? `${prev} ${t}` : t))
            } else if (msg.type === 'interrupted' || msg.type === 'stop_command') {
              audioRef.current?.pause()
            } else if (msg.type === 'error' && msg.message) {
              setSpeechError(msg.message)
            }
          } catch {
            // ignore malformed frame
          }
        }
        ws.onerror = () => {
          setSpeechError('Speech stream connection failed.')
          stopStream()
        }
        ws.onclose = () => {
          if (wsRef.current === ws) stopStream()
        }

        const source = ctx.createMediaStreamSource(mic)
        const processor = ctx.createScriptProcessor(2048, 1, 1)
        procRef.current = processor
        processor.onaudioprocess = (ev) => {
          if (ws.readyState !== WebSocket.OPEN) return
          const chunk = ev.inputBuffer.getChannelData(0)
          ws.send(JSON.stringify({ type: 'audio', data: floatToPcm16Base64(chunk) }))
        }
        source.connect(processor)
        processor.connect(ctx.destination)
        return
      } catch {
        stopStream()
      }
    }

    setListening(true)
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

  async function toggleWebcam() {
    if (webcamOn) {
      stopWebcam()
      return
    }
    setSpeechError(null)
    if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
      setSpeechError('Webcam API unavailable in this browser.')
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user' }, audio: false })
      webcamStreamRef.current = stream
      setWebcamOn(true)
      requestAnimationFrame(() => {
        if (videoRef.current) {
          videoRef.current.srcObject = stream
          void videoRef.current.play().catch(() => undefined)
        }
      })
    } catch (err) {
      setSpeechError(getErrorMessage(err))
    }
  }

  function snapWebcamFrame() {
    const video = videoRef.current
    if (!video || !video.videoWidth || !video.videoHeight) return
    const c = document.createElement('canvas')
    c.width = video.videoWidth
    c.height = video.videoHeight
    const ctx = c.getContext('2d')
    if (!ctx) return
    ctx.drawImage(video, 0, 0, c.width, c.height)
    setScreenPreview({ image: c.toDataURL('image/png'), windowTitle: 'Webcam snapshot' })
    setStrokes([])
    setMarkHint('')
    stopWebcam()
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
            className="skydive-clear-btn"
            onClick={() => {
              const next = !requireWake
              setRequireWake(next)
              if (wsRef.current?.readyState === WebSocket.OPEN) {
                wsRef.current.send(JSON.stringify({ type: 'config', require_wake: next }))
              }
            }}
            title={requireWake ? 'Wake word required (Hey Arani)' : 'Always listen while mic is on'}
          >
            {requireWake ? 'Wake: On' : 'Wake: Off'}
          </button>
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
            onClick={() => void toggleWebcam()}
            title={webcamOn ? 'Stop webcam preview' : 'Open webcam snapshot preview'}
            aria-label={webcamOn ? 'Stop webcam' : 'Open webcam'}
          >
            {webcamOn ? <VideoOff size={14} /> : <Video size={14} />}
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
          <button
            type="button"
            className="icon-button"
            onClick={() => {
              stopStream()
              stopWebcam()
              onClose()
            }}
            aria-label="Close Skydive"
          >
            <X size={14} />
          </button>
        </div>
      </div>

      {webcamOn && (
        <div className="skydive-preview">
          <div className="skydive-preview-meta">
            <span className="micro-label">WEBCAM LIVE</span>
            <div style={{ display: 'flex', gap: 6 }}>
              <button type="button" className="skydive-clear-btn" onClick={snapWebcamFrame}>Snap</button>
              <button type="button" className="skydive-clear-btn" onClick={stopWebcam}>Stop</button>
            </div>
          </div>
          <video ref={videoRef} muted playsInline style={{ width: '100%', borderRadius: 6 }} />
        </div>
      )}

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
          placeholder={
            streamState === 'speech'
              ? 'Hearing speech…'
              : streamState === 'transcribing'
                ? 'Transcribing…'
                : listening
                  ? requireWake
                    ? 'Say "Hey Arani"…'
                    : 'Arani is listening…'
                  : 'Ask or steer desktop…'
          }
          aria-label="Skydive prompt"
          disabled={sending}
        />
        <button
          type="button"
          className={`icon-button skydive-mic${listening ? ' is-listening' : ''}`}
          onClick={() => void listenWithArani()}
          disabled={sending}
          aria-label={listening ? 'Stop listening' : 'Speak to Arani'}
          title={listening ? 'Stop continuous listening (Alt+M)' : 'Start continuous local speech stream (Alt+M)'}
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
