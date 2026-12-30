import { useCallback, useEffect, useRef, useState } from 'react'
import { Mic, MicOff, PhoneOff, X } from 'lucide-react'
import { API_BASE } from './api'

type LiveState = 'idle' | 'connecting' | 'listening' | 'speaking' | 'error'

function bytesToBase64(bytes: Uint8Array): string {
  let bin = ''
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i])
  return btoa(bin)
}

function base64ToBytes(b64: string): Uint8Array {
  const bin = atob(b64)
  const out = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i)
  return out
}

function floatToPcm16Base64(input: Float32Array): string {
  const buffer = new ArrayBuffer(input.length * 2)
  const view = new DataView(buffer)
  for (let i = 0; i < input.length; i++) {
    const s = Math.max(-1, Math.min(1, input[i]))
    view.setInt16(i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true)
  }
  return bytesToBase64(new Uint8Array(buffer))
}

function pcm16Base64ToFloat(b64: string): Float32Array {
  const bin = atob(b64)
  const len = bin.length >> 1
  const out = new Float32Array(len)
  for (let i = 0; i < len; i++) {
    const lo = bin.charCodeAt(i * 2)
    const hi = bin.charCodeAt(i * 2 + 1)
    let val = (hi << 8) | lo
    if (val & 0x8000) val -= 0x10000
    out[i] = val / 0x8000
  }
  return out
}

export default function LiveVoicePanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [provider, setProvider] = useState<'gemini' | 'personaplex'>('gemini')
  const [voicePrompt, setVoicePrompt] = useState('NATF2.pt')
  const [personaPrompt, setPersonaPrompt] = useState(
    'You are Arani, a concise multilingual AI assistant.',
  )
  const [state, setState] = useState<LiveState>('idle')
  const [error, setError] = useState<string | null>(null)
  const [muted, setMuted] = useState(false)
  const [userText, setUserText] = useState('')
  const [aiText, setAiText] = useState('')
  const wsRef = useRef<WebSocket | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const inCtxRef = useRef<AudioContext | null>(null)
  const outCtxRef = useRef<AudioContext | null>(null)
  const procRef = useRef<ScriptProcessorNode | null>(null)
  const nextTimeRef = useRef(0)
  const activeSourcesRef = useRef<AudioBufferSourceNode[]>([])
  const mutedRef = useRef(false)
  const encoderRef = useRef<AudioEncoder | null>(null)
  const decoderRef = useRef<AudioDecoder | null>(null)
  const encTsRef = useRef(0)
  const decTsRef = useRef(0)

  useEffect(() => {
    mutedRef.current = muted
  }, [muted])

  const clearPlayback = useCallback(() => {
    for (const src of activeSourcesRef.current) {
      try {
        src.stop()
      } catch {
        // already stopped
      }
    }
    activeSourcesRef.current = []
    nextTimeRef.current = outCtxRef.current?.currentTime ?? 0
  }, [])

  const stopSession = useCallback(() => {
    clearPlayback()
    try {
      wsRef.current?.send(JSON.stringify({ type: 'stop' }))
    } catch {
      // socket may already be closed
    }
    wsRef.current?.close()
    wsRef.current = null
    procRef.current?.disconnect()
    procRef.current = null
    if (encoderRef.current && encoderRef.current.state !== 'closed') {
      try { encoderRef.current.close() } catch { /* already closed */ }
    }
    encoderRef.current = null
    if (decoderRef.current && decoderRef.current.state !== 'closed') {
      try { decoderRef.current.close() } catch { /* already closed */ }
    }
    decoderRef.current = null
    streamRef.current?.getTracks().forEach((t) => t.stop())
    streamRef.current = null
    void inCtxRef.current?.close().catch(() => undefined)
    inCtxRef.current = null
    void outCtxRef.current?.close().catch(() => undefined)
    outCtxRef.current = null
    setState('idle')
  }, [clearPlayback])

  const startSession = useCallback(async () => {
    setError(null)
    setUserText('')
    setAiText('')
    setState('connecting')
    const useOpus = provider === 'personaplex'
    if (useOpus && (typeof AudioEncoder === 'undefined' || typeof AudioDecoder === 'undefined')) {
      setError('This browser does not support WebCodecs Opus audio encoding/decoding.')
      setState('error')
      return
    }
    try {
      const inRate = useOpus ? 24000 : 16000
      const mic = await navigator.mediaDevices.getUserMedia({
        audio: { sampleRate: inRate, channelCount: 1, echoCancellation: true, noiseSuppression: true },
      })
      streamRef.current = mic

      const inCtx = new AudioContext({ sampleRate: inRate })
      const outCtx = new AudioContext({ sampleRate: 24000 })
      inCtxRef.current = inCtx
      outCtxRef.current = outCtx
      nextTimeRef.current = outCtx.currentTime
      encTsRef.current = 0
      decTsRef.current = 0

      const queueFloatPlayback = (samples: Float32Array, rate: number) => {
        const ctx = outCtxRef.current
        if (!ctx || !samples.length) return
        const buf = ctx.createBuffer(1, samples.length, rate)
        buf.getChannelData(0).set(samples)
        const src = ctx.createBufferSource()
        src.buffer = buf
        src.connect(ctx.destination)
        const startAt = Math.max(ctx.currentTime + 0.02, nextTimeRef.current)
        src.start(startAt)
        nextTimeRef.current = startAt + buf.duration
        activeSourcesRef.current.push(src)
        src.onended = () => {
          activeSourcesRef.current = activeSourcesRef.current.filter((s) => s !== src)
        }
      }

      const wsBase = API_BASE.replace(/^http/, 'ws').replace(/\/api\/v1$/, '')
      const wsUrl = useOpus
        ? `${wsBase}/api/v1/personaplex/ws?${new URLSearchParams({
            voice_prompt: voicePrompt,
            text_prompt: personaPrompt,
          }).toString()}`
        : `${wsBase}/api/v1/live/ws`
      const ws = new WebSocket(wsUrl)
      wsRef.current = ws

      if (useOpus) {
        const encoder = new AudioEncoder({
          output: (chunk) => {
            if (ws.readyState !== WebSocket.OPEN) return
            const bytes = new Uint8Array(chunk.byteLength)
            chunk.copyTo(bytes)
            ws.send(JSON.stringify({ type: 'audio', codec: 'opus', data: bytesToBase64(bytes) }))
          },
          error: () => {
            setError('Opus encoder error.')
            setState('error')
          },
        })
        encoder.configure({
          codec: 'opus',
          sampleRate: 24000,
          numberOfChannels: 1,
          bitrate: 32000,
        })
        encoderRef.current = encoder

        const decoder = new AudioDecoder({
          output: (audioData) => {
            const samples = new Float32Array(audioData.numberOfFrames)
            audioData.copyTo(samples, { planeIndex: 0, format: 'f32-planar' })
            const rate = audioData.sampleRate || 24000
            audioData.close()
            queueFloatPlayback(samples, rate)
          },
          error: () => {
            setError('Opus decoder error.')
            setState('error')
          },
        })
        decoder.configure({
          codec: 'opus',
          sampleRate: 24000,
          numberOfChannels: 1,
        })
        decoderRef.current = decoder
      }

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(String(event.data)) as {
            type?: string
            codec?: string
            state?: LiveState | 'closed'
            data?: string
            rate?: number
            role?: string
            text?: string
            message?: string
          }
          if (msg.type === 'state' && msg.state) {
            setState(msg.state === 'closed' ? 'idle' : msg.state)
          } else if (msg.type === 'interrupted') {
            clearPlayback()
            setState('listening')
          } else if (msg.type === 'transcript' && msg.text) {
            if (msg.role === 'user') setUserText(msg.text)
            else setAiText((prev) => (prev + ' ' + msg.text).trim().slice(-400))
          } else if (msg.type === 'audio' && msg.data && outCtxRef.current) {
            if (msg.codec === 'opus' && decoderRef.current && decoderRef.current.state === 'configured') {
              const bytes = base64ToBytes(msg.data)
              const encChunk = new EncodedAudioChunk({
                type: 'key',
                timestamp: decTsRef.current,
                data: bytes,
              })
              decTsRef.current += 80_000
              decoderRef.current.decode(encChunk)
            } else {
              queueFloatPlayback(pcm16Base64ToFloat(msg.data), msg.rate ?? 24000)
            }
          } else if (msg.type === 'error') {
            setError(msg.message ?? 'Live voice error.')
            setState('error')
          }
        } catch {
          // ignore malformed frame
        }
      }

      ws.onerror = () => {
        setError(
          useOpus
            ? 'Could not connect to /api/v1/personaplex/ws.'
            : 'Could not connect to /api/v1/live/ws.',
        )
        setState('error')
      }

      ws.onclose = () => {
        if (wsRef.current === ws) {
          stopSession()
        }
      }

      const source = inCtx.createMediaStreamSource(mic)
      const processor = inCtx.createScriptProcessor(2048, 1, 1)
      procRef.current = processor
      processor.onaudioprocess = (ev) => {
        if (mutedRef.current || ws.readyState !== WebSocket.OPEN) return
        const chunk = ev.inputBuffer.getChannelData(0)
        if (useOpus && encoderRef.current && encoderRef.current.state === 'configured') {
          const copy = new Float32Array(chunk)
          const audioData = new AudioData({
            format: 'f32',
            sampleRate: 24000,
            numberOfFrames: copy.length,
            numberOfChannels: 1,
            timestamp: encTsRef.current,
            data: copy,
          })
          encTsRef.current += Math.round((copy.length / 24000) * 1_000_000)
          encoderRef.current.encode(audioData)
          audioData.close()
        } else {
          ws.send(JSON.stringify({ type: 'audio', data: floatToPcm16Base64(chunk) }))
        }
      }
      source.connect(processor)
      processor.connect(inCtx.destination)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Microphone access denied.')
      stopSession()
      setState('error')
    }
  }, [clearPlayback, personaPrompt, provider, stopSession, voicePrompt])

  useEffect(() => stopSession, [stopSession])

  const handleClose = useCallback(() => {
    stopSession()
    onClose()
  }, [stopSession, onClose])

  if (!open) return null

  return (
    <aside
      className="group-card"
      aria-label="Gemini Live Voice"
      style={{
        position: 'fixed',
        right: 20,
        bottom: 20,
        width: 320,
        zIndex: 60,
        boxShadow: '0 14px 36px rgba(0, 0, 0, 0.28)',
      }}
    >
      <div className="group-head">
        <div className="group-head-left">
          <span className="area-icon tint-blue"><Mic size={16} /></span>
          <strong style={{ fontSize: 13 }}>
            {provider === 'personaplex' ? 'PersonaPlex Live' : 'Gemini Live Voice'}
          </strong>
        </div>
        <button type="button" className="icon-button" onClick={handleClose} aria-label="Close live voice">
          <X size={15} />
        </button>
      </div>
      <div className="group-body" style={{ display: 'flex', flexDirection: 'column', gap: 10, paddingTop: 12 }}>
        <div style={{ display: 'flex', gap: 6 }}>
          <button
            type="button"
            className={provider === 'gemini' ? 'btn primary' : 'btn'}
            style={{ flex: 1, fontSize: 12, padding: '4px 8px' }}
            disabled={state !== 'idle' && state !== 'error'}
            onClick={() => setProvider('gemini')}
          >
            Gemini Live
          </button>
          <button
            type="button"
            className={provider === 'personaplex' ? 'btn primary' : 'btn'}
            style={{ flex: 1, fontSize: 12, padding: '4px 8px' }}
            disabled={state !== 'idle' && state !== 'error'}
            onClick={() => setProvider('personaplex')}
          >
            PersonaPlex
          </button>
        </div>
        {provider === 'personaplex' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <select
              aria-label="PersonaPlex voice prompt"
              value={voicePrompt}
              onChange={(e) => setVoicePrompt(e.target.value)}
              disabled={state !== 'idle' && state !== 'error'}
              style={{ fontSize: 12, padding: '4px 6px', borderRadius: 6 }}
            >
              {['NATF0.pt', 'NATF1.pt', 'NATF2.pt', 'NATF3.pt', 'NATM0.pt', 'NATM1.pt', 'NATM2.pt', 'NATM3.pt', 'VARF0.pt', 'VARF1.pt', 'VARF2.pt', 'VARF3.pt', 'VARF4.pt', 'VARM0.pt', 'VARM1.pt', 'VARM2.pt', 'VARM3.pt', 'VARM4.pt'].map((v) => (
                <option key={v} value={v}>{v}</option>
              ))}
            </select>
            <input
              type="text"
              aria-label="PersonaPlex persona prompt"
              value={personaPrompt}
              onChange={(e) => setPersonaPrompt(e.target.value)}
              disabled={state !== 'idle' && state !== 'error'}
              placeholder="Persona & language instruction…"
              style={{ fontSize: 12, padding: '4px 6px', borderRadius: 6 }}
            />
          </div>
        )}
        <div style={{ fontSize: 12, opacity: 0.85 }}>
          State: <strong>{state.toUpperCase()}</strong>
        </div>
        {error && (
          <div className="composer-feedback" role="alert" style={{ fontSize: 12 }}>
            {error}
          </div>
        )}
        {userText && (
          <div style={{ fontSize: 12 }}><strong>You:</strong> {userText}</div>
        )}
        {aiText && (
          <div style={{ fontSize: 12 }}><strong>Arani:</strong> {aiText}</div>
        )}
        <div style={{ display: 'flex', gap: 8 }}>
          {state === 'idle' || state === 'error' ? (
            <button type="button" className="btn primary" onClick={() => void startSession()}>
              <Mic size={14} /> Start Live
            </button>
          ) : (
            <>
              <button type="button" className="btn" onClick={() => setMuted((m) => !m)}>
                {muted ? <MicOff size={14} /> : <Mic size={14} />}
                {muted ? 'Unmute' : 'Mute'}
              </button>
              <button type="button" className="btn" onClick={stopSession}>
                <PhoneOff size={14} /> Stop
              </button>
            </>
          )}
        </div>
      </div>
    </aside>
  )
}
