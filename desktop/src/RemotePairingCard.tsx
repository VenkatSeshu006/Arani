import { useEffect, useState } from 'react'
import { Copy, QrCode, RefreshCw, Smartphone, Trash2 } from 'lucide-react'
import { API_BASE, getErrorMessage } from './api'

interface RemoteSession {
  id: string
  label: string
  expires_in_seconds: number
}

interface PairingResult {
  id: string
  label: string
  pairing_url: string
  expires_in_seconds: number
  qr_svg: string | null
}

export default function RemotePairingCard() {
  const [sessions, setSessions] = useState<RemoteSession[]>([])
  const [pairing, setPairing] = useState<PairingResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function refresh() {
    setError(null)
    void fetch(`${API_BASE}/remote/sessions`)
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((data: { sessions?: RemoteSession[] }) => setSessions(data.sessions ?? []))
      .catch((err) => setError(getErrorMessage(err)))
  }

  useEffect(() => {
    let cancelled = false
    void fetch(`${API_BASE}/remote/sessions`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data: { sessions?: RemoteSession[] } | null) => {
        if (!cancelled && data?.sessions) setSessions(data.sessions)
      })
      .catch((err) => {
        if (!cancelled) setError(getErrorMessage(err))
      })
    return () => {
      cancelled = true
    }
  }, [])

  async function createPairing() {
    setBusy(true)
    setError(null)
    setCopied(false)
    try {
      const res = await fetch(`${API_BASE}/remote/pair`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ label: 'Phone HUD', ttl_seconds: 3600 }),
      })
      const body = (await res.json().catch(() => ({}))) as PairingResult & { detail?: string }
      if (!res.ok) throw new Error(body.detail || `Pairing failed (HTTP ${res.status})`)
      setPairing(body)
      refresh()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function revoke(id: string) {
    setError(null)
    try {
      const res = await fetch(`${API_BASE}/remote/sessions/${encodeURIComponent(id)}`, { method: 'DELETE' })
      if (!res.ok) throw new Error(`Revoke failed (HTTP ${res.status})`)
      if (pairing?.id === id) setPairing(null)
      refresh()
    } catch (err) {
      setError(getErrorMessage(err))
    }
  }

  async function copyUrl() {
    if (!pairing) return
    await navigator.clipboard.writeText(pairing.pairing_url)
    setCopied(true)
  }

  return (
    <section className="group-card" aria-label="Remote Mobile HUD Pairing">
      <div className="group-head">
        <div className="group-head-left">
          <span className="area-icon tint-purple"><Smartphone size={16} /></span>
          <div>
            <h2 style={{ margin: 0, fontSize: 15 }}>Remote Mobile HUD</h2>
            <span className="micro-label">HTTPS pairing · {sessions.length} active session(s)</span>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button type="button" className="btn" onClick={refresh} disabled={busy}>
            <RefreshCw size={14} /> Refresh
          </button>
          <button type="button" className="btn primary" onClick={() => void createPairing()} disabled={busy}>
            <QrCode size={14} /> {busy ? 'Generating…' : 'Pair Device'}
          </button>
        </div>
      </div>

      <div className="group-body" style={{ display: 'grid', gap: 10, paddingTop: 12 }}>
        {pairing && (
          <div style={{ display: 'grid', gap: 8, padding: 10, borderRadius: 8, border: '1px solid var(--border-subtle, #334155)' }}>
            <span className="micro-label">
              PAIRING LINK (expires in {Math.round(pairing.expires_in_seconds / 60)} min)
            </span>
            {pairing.qr_svg && (
              <div
                aria-label="Pairing QR code"
                style={{ background: '#fff', padding: 8, borderRadius: 8, width: 'fit-content' }}
                dangerouslySetInnerHTML={{ __html: pairing.qr_svg }}
              />
            )}
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <input
                type="text"
                readOnly
                value={pairing.pairing_url}
                aria-label="Remote pairing URL"
                style={{ flex: 1, fontSize: 12, padding: '6px 8px', borderRadius: 6 }}
              />
              <button type="button" className="btn" onClick={() => void copyUrl()}>
                <Copy size={13} /> {copied ? 'Copied' : 'Copy'}
              </button>
            </div>
            <span className="micro-label">
              Run <code>python -m integrations.phone_sync --host &lt;LAN-IP&gt; --cert cert.pem --key key.pem</code> for HTTPS mobile HUD.
            </span>
          </div>
        )}

        {sessions.map((s) => (
          <div key={s.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 13 }}>
            <span>{s.label} <span className="micro-label">· {Math.round(s.expires_in_seconds / 60)}m left</span></span>
            <button type="button" className="btn" onClick={() => void revoke(s.id)} aria-label={`Revoke ${s.label}`}>
              <Trash2 size={13} /> Revoke
            </button>
          </div>
        ))}

        {error && <div className="composer-feedback" role="alert">{error}</div>}
      </div>
    </section>
  )
}
