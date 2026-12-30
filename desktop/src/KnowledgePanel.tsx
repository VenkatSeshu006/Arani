import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { BrainCircuit, RefreshCw, Save, Search } from 'lucide-react'
import { API_BASE, getErrorMessage } from './api'

type CodexKind = 'memory' | 'soul' | 'user'

interface BrainStatus {
  enabled: boolean
  configured: boolean
  rules_file: string | null
  skill_count: number
  locations?: { root?: string } | null
}

interface SearchHit {
  path?: string
  file?: string
  title?: string
  snippet?: string
  content?: string
}

const CODEX_FILES: Array<{ kind: CodexKind; key: string; label: string }> = [
  { kind: 'memory', key: 'MEMORY.md', label: 'MEMORY.md' },
  { kind: 'soul', key: 'SOUL.md', label: 'SOUL.md' },
  { kind: 'user', key: 'USER.md', label: 'USER.md' },
]

export default function KnowledgePanel() {
  const [codex, setCodex] = useState<Record<string, string>>({})
  const [activeKind, setActiveKind] = useState<CodexKind>('memory')
  const [draft, setDraft] = useState('')
  const [saving, setSaving] = useState(false)
  const [brainStatus, setBrainStatus] = useState<BrainStatus | null>(null)
  const [syncing, setSyncing] = useState(false)
  const [query, setQuery] = useState('')
  const [hits, setHits] = useState<SearchHit[]>([])
  const [recallHits, setRecallHits] = useState<SearchHit[]>([])
  const [feedback, setFeedback] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const loadAll = useCallback(async () => {
    setError(null)
    try {
      const [codexRes, brainRes] = await Promise.all([
        fetch(`${API_BASE}/codex`),
        fetch(`${API_BASE}/second-brain/status`),
      ])
      if (codexRes.ok) {
        const data = (await codexRes.json()) as { codex?: Record<string, string> }
        const files = data.codex ?? {}
        setCodex(files)
        const activeKey = CODEX_FILES.find((f) => f.kind === activeKind)?.key ?? 'MEMORY.md'
        setDraft(files[activeKey] ?? '')
      }
      if (brainRes.ok) {
        setBrainStatus((await brainRes.json()) as BrainStatus)
      }
    } catch (err) {
      setError(getErrorMessage(err))
    }
  }, [activeKind])

  useEffect(() => {
    let cancelled = false
    void Promise.all([
      fetch(`${API_BASE}/codex`).then((r) => (r.ok ? r.json() : null)),
      fetch(`${API_BASE}/second-brain/status`).then((r) => (r.ok ? r.json() : null)),
    ])
      .then(([codexData, brainData]) => {
        if (cancelled) return
        if (codexData?.codex) {
          const files = codexData.codex as Record<string, string>
          setCodex(files)
          setDraft(files['MEMORY.md'] ?? '')
        }
        if (brainData) setBrainStatus(brainData as BrainStatus)
      })
      .catch((err) => {
        if (!cancelled) setError(getErrorMessage(err))
      })
    return () => {
      cancelled = true
    }
  }, [])

  function selectKind(kind: CodexKind) {
    setActiveKind(kind)
    const key = CODEX_FILES.find((f) => f.kind === kind)?.key ?? 'MEMORY.md'
    setDraft(codex[key] ?? '')
    setFeedback(null)
  }

  async function saveCodex() {
    setSaving(true)
    setError(null)
    setFeedback(null)
    try {
      const res = await fetch(`${API_BASE}/codex`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ kind: activeKind, content: draft }),
      })
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string }
        throw new Error(body.detail || `Save failed (HTTP ${res.status})`)
      }
      const key = CODEX_FILES.find((f) => f.kind === activeKind)?.key ?? 'MEMORY.md'
      setCodex((prev) => ({ ...prev, [key]: draft }))
      setFeedback(`Saved ${key}.`)
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setSaving(false)
    }
  }

  async function syncBrain() {
    setSyncing(true)
    setError(null)
    setFeedback(null)
    try {
      const res = await fetch(`${API_BASE}/second-brain/sync`, { method: 'POST' })
      const body = (await res.json().catch(() => ({}))) as { indexed?: number; detail?: string }
      if (!res.ok) throw new Error(body.detail || `Sync failed (HTTP ${res.status})`)
      setFeedback(`Second Brain indexed ${body.indexed ?? 0} note(s).`)
      await loadAll()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setSyncing(false)
    }
  }

  async function runSearch(e: FormEvent) {
    e.preventDefault()
    const q = query.trim()
    if (!q) return
    setError(null)
    try {
      const [brainRes, recallRes] = await Promise.all([
        fetch(`${API_BASE}/second-brain/search?q=${encodeURIComponent(q)}&limit=8`),
        fetch(`${API_BASE}/recall?q=${encodeURIComponent(q)}&limit=8`),
      ])
      if (brainRes.ok) {
        const b = (await brainRes.json()) as { hits?: SearchHit[] }
        setHits(Array.isArray(b.hits) ? b.hits : [])
      }
      if (recallRes.ok) {
        const r = (await recallRes.json()) as {
          results?: SearchHit[]
          memories?: SearchHit[]
          codex?: SearchHit[]
          sessions?: SearchHit[]
        }
        const list = [
          ...(Array.isArray(r.results) ? r.results : []),
          ...(Array.isArray(r.memories) ? r.memories : []),
          ...(Array.isArray(r.codex) ? r.codex : []),
          ...(Array.isArray(r.sessions) ? r.sessions : []),
        ]
        setRecallHits(list)
      }
    } catch (err) {
      setError(getErrorMessage(err))
    }
  }

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <section className="group-card" aria-label="Arani Codex Memory Editor">
        <div className="group-head">
          <div className="group-head-left">
            <span className="area-icon tint-purple"><BrainCircuit size={16} /></span>
            <div>
              <h2 style={{ margin: 0, fontSize: 15 }}>Memory &amp; Codex Editor</h2>
              <span className="micro-label">SOUL.md · USER.md · MEMORY.md</span>
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="button" className="btn" onClick={() => void loadAll()}>
              <RefreshCw size={14} /> Refresh
            </button>
            <button type="button" className="btn primary" disabled={saving} onClick={() => void saveCodex()}>
              <Save size={14} /> {saving ? 'Saving…' : 'Save'}
            </button>
          </div>
        </div>
        <div className="group-body" style={{ display: 'grid', gap: 10, paddingTop: 12 }}>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            {CODEX_FILES.map((file) => (
              <button
                key={file.kind}
                type="button"
                className={activeKind === file.kind ? 'btn primary' : 'btn'}
                onClick={() => selectKind(file.kind)}
              >
                {file.label}
              </button>
            ))}
          </div>
          <textarea
            aria-label={`Edit ${activeKind} codex file`}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            rows={10}
            style={{
              width: '100%',
              fontFamily: 'var(--font-mono, monospace)',
              fontSize: 12,
              lineHeight: 1.5,
              padding: 10,
              borderRadius: 8,
              border: '1px solid var(--border-subtle, #334155)',
              background: 'var(--surface-input, transparent)',
              color: 'inherit',
              resize: 'vertical',
            }}
          />
          {feedback && <div className="micro-label" role="status">{feedback}</div>}
          {error && <div className="composer-feedback" role="alert">{error}</div>}
        </div>
      </section>

      <section className="group-card" aria-label="Second Brain & Hybrid Recall">
        <div className="group-head">
          <div className="group-head-left">
            <span className="area-icon tint-blue"><Search size={16} /></span>
            <div>
              <h2 style={{ margin: 0, fontSize: 15 }}>Second Brain &amp; Recall</h2>
              <span className="micro-label">
                {brainStatus?.configured
                  ? `${brainStatus.locations?.root ?? 'Vault'} · ${brainStatus.skill_count} skill(s)`
                  : 'Vault not configured'}
              </span>
            </div>
          </div>
          <button
            type="button"
            className="btn"
            disabled={syncing || !brainStatus?.enabled}
            onClick={() => void syncBrain()}
          >
            <RefreshCw size={14} /> {syncing ? 'Syncing…' : 'Sync Vault'}
          </button>
        </div>
        <div className="group-body" style={{ display: 'grid', gap: 10, paddingTop: 12 }}>
          <form onSubmit={(e) => void runSearch(e)} style={{ display: 'flex', gap: 8 }}>
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search Second Brain notes and hybrid memory…"
              aria-label="Search memory and second brain"
              style={{
                flex: 1,
                padding: '7px 10px',
                borderRadius: 8,
                border: '1px solid var(--border-subtle, #334155)',
                background: 'var(--surface-input, transparent)',
                color: 'inherit',
                fontSize: 13,
              }}
            />
            <button type="submit" className="btn primary" disabled={!query.trim()}>
              <Search size={14} /> Search
            </button>
          </form>

          {hits.length > 0 && (
            <div style={{ display: 'grid', gap: 6 }}>
              <span className="micro-label">SECOND BRAIN HITS ({hits.length})</span>
              {hits.map((hit, idx) => (
                <div key={`sb-${idx}`} style={{ padding: 8, borderRadius: 6, border: '1px solid var(--border-subtle, #334155)', fontSize: 12 }}>
                  <strong>{hit.title || hit.path || hit.file || `Note ${idx + 1}`}</strong>
                  {(hit.snippet || hit.content) && <p style={{ margin: '4px 0 0', opacity: 0.85 }}>{hit.snippet || hit.content}</p>}
                </div>
              ))}
            </div>
          )}

          {recallHits.length > 0 && (
            <div style={{ display: 'grid', gap: 6 }}>
              <span className="micro-label">HYBRID RECALL ({recallHits.length})</span>
              {recallHits.map((hit, idx) => (
                <div key={`rc-${idx}`} style={{ padding: 8, borderRadius: 6, border: '1px solid var(--border-subtle, #334155)', fontSize: 12 }}>
                  <strong>{hit.title || hit.path || `Memory ${idx + 1}`}</strong>
                  {(hit.snippet || hit.content) && <p style={{ margin: '4px 0 0', opacity: 0.85 }}>{hit.snippet || hit.content}</p>}
                </div>
              ))}
            </div>
          )}
        </div>
      </section>
    </div>
  )
}
