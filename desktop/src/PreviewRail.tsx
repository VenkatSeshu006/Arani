import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { ExternalLink, Eye, FileCode2, Globe, RefreshCw, X } from 'lucide-react'
import { getWorkspaceFiles, openWorkspaceTarget, type WorkspacePreviewFile } from './api'

export function PreviewRail({
  connected,
  refreshKey,
}: {
  connected: boolean
  refreshKey: number
}) {
  const [files, setFiles] = useState<WorkspacePreviewFile[]>([])
  const [loading, setLoading] = useState(false)
  const [active, setActive] = useState<{ title: string; url: string } | null>(null)
  const [target, setTarget] = useState('')
  const [err, setErr] = useState('')

  const load = useCallback(async () => {
    if (!connected) {
      setFiles([])
      return
    }
    setLoading(true)
    try {
      setFiles(await getWorkspaceFiles(12))
    } catch {
      setFiles([])
    } finally {
      setLoading(false)
    }
  }, [connected])

  useEffect(() => {
    Promise.resolve().then(() => void load())
  }, [load, refreshKey])

  async function handleQuickOpen(event: FormEvent) {
    event.preventDefault()
    const clean = target.trim()
    if (!clean) return
    setErr('')
    try {
      if (/^https?:\/\//i.test(clean)) {
        setActive({ title: clean, url: clean })
        setTarget('')
        return
      }
      const res = await openWorkspaceTarget(clean, false)
      if (res.url) {
        setActive({ title: clean, url: res.url })
        setTarget('')
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Unable to open target.')
    }
  }

  function openNewTab(url: string) {
    window.open(url, '_blank', 'noopener,noreferrer')
  }

  return (
    <>
      <section className="rail-card preview-rail" aria-label="Workspace previews">
        <div className="rail-card-head">
          <h3>Builds &amp; Preview</h3>
          <button
            type="button"
            className="icon-button"
            onClick={() => void load()}
            title="Refresh created pages and scripts"
            aria-label="Refresh workspace files"
          >
            <RefreshCw size={14} className={loading ? 'spin' : undefined} />
          </button>
        </div>

        <form className="preview-open-form" onSubmit={(e) => void handleQuickOpen(e)}>
          <input
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            placeholder="page.html or https://…"
            aria-label="Preview file or URL"
          />
          <button type="submit" className="icon-button" title="Preview in UI" aria-label="Open preview">
            <Globe size={14} />
          </button>
        </form>
        {err && <p className="preview-err">{err}</p>}

        {files.length === 0 ? (
          <p className="crm-muted" style={{ margin: '8px 0 0' }}>
            {connected ? 'Created HTML pages, reports, and scripts appear here for instant preview.' : 'Connect local API to preview workspace builds.'}
          </p>
        ) : (
          <ul className="preview-list">
            {files.slice(0, 6).map((f) => (
              <li key={f.path} className="preview-item">
                <FileCode2 size={13} className="icon" />
                <button
                  type="button"
                  className="preview-name"
                  onClick={() => setActive({ title: f.path, url: f.preview_url })}
                  title={`Preview ${f.path}`}
                >
                  {f.name}
                </button>
                <button
                  type="button"
                  className="icon-button"
                  onClick={() => setActive({ title: f.path, url: f.preview_url })}
                  title="Preview in panel"
                  aria-label={`Preview ${f.name}`}
                >
                  <Eye size={13} />
                </button>
                <button
                  type="button"
                  className="icon-button"
                  onClick={() => openNewTab(f.preview_url)}
                  title="Open in new tab"
                  aria-label={`Open ${f.name} in new tab`}
                >
                  <ExternalLink size={13} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {active && (
        <div
          className="console-overlay"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setActive(null)
          }}
        >
          <section className="console-modal preview-modal" role="dialog" aria-modal="true" aria-label={`Preview ${active.title}`}>
            <header className="console-modal-head">
              <div className="preview-modal-title">
                <span className="console-hud-tag">LIVE PREVIEW</span>
                <h2>{active.title}</h2>
              </div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                <button type="button" className="btn" onClick={() => openNewTab(active.url)}>
                  <ExternalLink size={14} /> New tab
                </button>
                <button type="button" className="icon-button" onClick={() => setActive(null)} aria-label="Close preview">
                  <X size={18} />
                </button>
              </div>
            </header>
            <iframe
              className="preview-iframe"
              title={active.title}
              src={active.url}
              sandbox="allow-scripts allow-forms"
            />
          </section>
        </div>
      )}
    </>
  )
}

export default PreviewRail
