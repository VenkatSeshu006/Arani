import { useEffect, useState } from 'react'
import { RefreshCw, Wifi, WifiOff } from 'lucide-react'
import { API_BASE, getErrorMessage } from './api'

interface WifiInfo {
  available: boolean
  state: 'on' | 'off' | 'unknown'
  raw_state?: string
  interface?: string
  ssid?: string
  signal?: string
  error?: string
}

export default function WifiControlCard() {
  const [info, setInfo] = useState<WifiInfo | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function refresh() {
    setError(null)
    void fetch(`${API_BASE}/system/wifi`)
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((data) => setInfo(data as WifiInfo))
      .catch((err) => setError(getErrorMessage(err)))
  }

  useEffect(() => {
    let cancelled = false
    void fetch(`${API_BASE}/system/wifi`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!cancelled && data) setInfo(data as WifiInfo)
      })
      .catch((err) => {
        if (!cancelled) setError(getErrorMessage(err))
      })
    return () => {
      cancelled = true
    }
  }, [])

  async function toggle(next: 'on' | 'off') {
    if (next === 'off' && !window.confirm('Turn off Wi-Fi? This will disconnect network access.')) {
      return
    }
    setBusy(true)
    setError(null)
    try {
      const res = await fetch(`${API_BASE}/system/wifi`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ state: next }),
      })
      const body = (await res.json().catch(() => ({}))) as { state?: 'on' | 'off'; detail?: string }
      if (!res.ok) throw new Error(body.detail || `Wi-Fi change failed (HTTP ${res.status})`)
      setInfo((prev) => (prev ? { ...prev, state: body.state ?? next } : prev))
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const isOn = info?.state === 'on'

  return (
    <section className="group-card" aria-label="Wi-Fi Settings Control">
      <div className="group-head">
        <div className="group-head-left">
          <span className="area-icon tint-blue">{isOn ? <Wifi size={16} /> : <WifiOff size={16} />}</span>
          <div>
            <h2 style={{ margin: 0, fontSize: 15 }}>Wi-Fi Control</h2>
            <span className="micro-label">
              {info?.available
                ? `${info.interface || 'Wi-Fi'} · ${isOn ? info.ssid || 'Enabled' : 'Disabled'}${info.signal ? ` (${info.signal})` : ''}`
                : info?.error || 'Adapter unavailable'}
            </span>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button type="button" className="btn" onClick={refresh} disabled={busy}>
            <RefreshCw size={14} /> Refresh
          </button>
          <button
            type="button"
            className={isOn ? 'btn' : 'btn primary'}
            disabled={busy || !info?.available}
            onClick={() => void toggle(isOn ? 'off' : 'on')}
          >
            {isOn ? <WifiOff size={14} /> : <Wifi size={14} />}
            {busy ? 'Applying…' : isOn ? 'Turn Off' : 'Turn On'}
          </button>
        </div>
      </div>
      {error && (
        <div className="group-body" style={{ paddingTop: 10 }}>
          <div className="composer-feedback" role="alert">{error}</div>
        </div>
      )}
    </section>
  )
}
