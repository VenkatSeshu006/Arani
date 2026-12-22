import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { Check, ExternalLink, Plug, RefreshCw, Search } from 'lucide-react'
import { API_BASE, getErrorMessage } from './api'

type PluginCatalog = {
  plugins: Array<{
    id: string; name: string; description: string; version?: string
    installed: boolean; enabled: boolean; valid: boolean; error?: string; tools?: string[]
  }>
  lesson_count: number
  outcomes?: Array<{ domain: string; tool: string; runs: number; failures: number; repairs: number }>
  lessons: Array<{ task_id: string; domain: string; confidence: string; lesson: string; evidence: string }>
}

type ConnectorItem = {
  id: string
  name: string
  category: string
  description: string
  connect_url: string
  service: string
  env_keys: string[]
  configured: boolean
  guide: string
}

type ManagerTab = 'connectors' | 'plugins' | 'lessons'

export default function PluginManager() {
  const [tab, setTab] = useState<ManagerTab>('connectors')
  const [catalog, setCatalog] = useState<PluginCatalog>()
  const [connectors, setConnectors] = useState<ConnectorItem[]>([])
  const [category, setCategory] = useState('All')
  const [activeConnectorId, setActiveConnectorId] = useState<string | null>(null)
  const [envDraft, setEnvDraft] = useState<Record<string, string>>({})
  const [saveNotice, setSaveNotice] = useState('')
  const [query, setQuery] = useState('')
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')

  const loadCatalog = useCallback((id?: string, enabled?: boolean, initial?: AbortSignal) => {
    const timeout = AbortSignal.timeout(15000)
    const sig = initial ? AbortSignal.any([initial, timeout]) : timeout
    const pReq = fetch(API_BASE + '/plugins' + (id ? '/' + encodeURIComponent(id) : ''), {
      method: id ? 'POST' : 'GET',
      headers: { 'Content-Type': 'application/json' },
      body: id ? JSON.stringify({ enabled }) : undefined,
      signal: sig,
    }).then(async (response) => {
      if (!response.ok) throw new Error((await response.json()).detail || 'Plugin request failed')
      const data = await response.json()
      if (!initial?.aborted) setCatalog(data)
    })

    const cReq = id
      ? Promise.resolve()
      : fetch(API_BASE + '/integrations/catalog', { signal: sig }).then(async (response) => {
          if (!response.ok) return
          const data = await response.json()
          if (!initial?.aborted && Array.isArray(data.connectors)) setConnectors(data.connectors)
        })

    return Promise.all([pReq, cReq])
      .catch((err) => {
        if (!initial?.aborted) setError(getErrorMessage(err))
      })
      .finally(() => {
        if (!initial?.aborted) setBusy(false)
      })
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void loadCatalog(undefined, undefined, controller.signal)
    return () => controller.abort()
  }, [loadCatalog])

  function update(id?: string, enabled?: boolean) {
    setBusy(true)
    setError('')
    return loadCatalog(id, enabled)
  }

  async function authorize(service: string) {
    setBusy(true)
    setError('')
    setSaveNotice('')
    try {
      const response = await fetch(API_BASE + '/integrations/oauth/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ service }),
      })
      const result = await response.json()
      if (!response.ok || !result.ok) {
        if (result.needs_client_id && service !== 'gmail') setActiveConnectorId(service)
        throw new Error(result.needs_client_id && service === 'gmail'
          ? 'Gmail API access requires a registered desktop app. Add ~/.arani/google-client.json once, then reconnect.'
          : result.error || result.guide || 'Authorization was not completed.')
      }
      setConnectors(items => items.map(item => item.id === service ? { ...item, configured: true } : item))
      setSaveNotice(result.provider + ' authorized.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authorization failed.')
    } finally {
      setBusy(false)
    }
  }

  async function saveConnectorEnv(event: FormEvent, connector: ConnectorItem) {
    event.preventDefault()
    const keys = connector.env_keys.length ? connector.env_keys : ['ARANI_ZAPIER_MCP_TOKEN']
    const envVars: Record<string, string> = {}
    for (const k of keys) {
      const val = (envDraft[k] || '').trim()
      if (val) envVars[k] = val
    }
    if (!Object.keys(envVars).length) {
      setError('Enter at least one credential value before saving.')
      return
    }
    setBusy(true)
    setError('')
    setSaveNotice('')
    try {
      const res = await fetch(API_BASE + '/integrations/connect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ env_vars: envVars }),
      })
      if (!res.ok) throw new Error((await res.json()).detail || 'Failed to save connector credentials')
      const data = await res.json()
      if (Array.isArray(data.connectors)) setConnectors(data.connectors)
      setEnvDraft({})
      setActiveConnectorId(null)
      setSaveNotice(`Connected ${connector.name}.`)
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const categories = useMemo(
    () => ['All', ...Array.from(new Set(connectors.map((c) => c.category)))],
    [connectors],
  )
  const filteredConnectors = useMemo(() => {
    const q = query.trim().toLowerCase()
    return connectors.filter((c) => {
      if (category !== 'All' && c.category !== category) return false
      if (!q) return true
      return [c.name, c.category, c.description, c.service].join(' ').toLowerCase().includes(q)
    })
  }, [connectors, category, query])

  const groupedConnectors = useMemo(() => {
    const groups = new Map<string, ConnectorItem[]>()
    for (const item of filteredConnectors) {
      const list = groups.get(item.category) ?? []
      list.push(item)
      groups.set(item.category, list)
    }
    return Array.from(groups.entries())
  }, [filteredConnectors])

  const plugins = catalog?.plugins ?? []
  const visible = plugins.filter((p) =>
    [p.name, p.id, p.description, ...(p.tools ?? [])].join(' ').toLowerCase().includes(query.toLowerCase()),
  )

  return (
    <section className="section-view plugin-panel">
      <div className="section-view-heading">
        <div className="section-view-icon tint-blue"><Plug size={20} /></div>
        <div>
          <span className="micro-label">CONNECTED SERVICES</span>
          <h1>Connectors & Plugins</h1>
        </div>
        <button type="button" className="retry-button" disabled={busy} onClick={() => void update()}>
          <RefreshCw size={13} className={busy ? 'spin' : ''} /> Refresh
        </button>
      </div>

      <div className="plugin-tabs">
        <button type="button" className={tab === 'connectors' ? 'is-active' : ''} onClick={() => setTab('connectors')}>
          Connectors ({connectors.length})
        </button>
        <button type="button" className={tab === 'plugins' ? 'is-active' : ''} onClick={() => setTab('plugins')}>
          Plugins ({plugins.length})
        </button>
        <button type="button" className={tab === 'lessons' ? 'is-active' : ''} onClick={() => setTab('lessons')}>
          Harness2 lessons ({catalog?.lesson_count ?? 0})
        </button>
      </div>

      {error && <div className="task-list-error" role="alert">{error}</div>}
      {saveNotice && (
        <div className="status-pill status-watching" role="status">
          <Check size={13} /> {saveNotice}
        </div>
      )}

      {tab === 'connectors' && (
        <>
          <div className="filters" aria-label="Connector categories">
            {categories.map((cat) => (
              <button
                type="button"
                key={cat}
                className={`filter-pill${category === cat ? ' active' : ''}`}
                onClick={() => setCategory(cat)}
              >
                {cat}
              </button>
            ))}
          </div>

          <div className="panel-card crm-search-bar">
            <Search size={15} />
            <input
              aria-label="Search connectors"
              placeholder="Search Gmail, Zomato, Swiggy, Google Drive, Eight Sleep, Uber…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>

          <div className="groups">
            {groupedConnectors.map(([catName, items]) => (
              <article className="group-card" key={catName}>
                <div className="group-head">
                  <div className="group-head-left">
                    <span className="area-icon tint-blue"><Plug size={20} /></span>
                    <h2 className="area-name">{catName}</h2>
                  </div>
                  <span className="count-pill tint-blue">{items.length}</span>
                </div>
                <div className="group-body">
                  {items.map((c) => {
                    const isOpen = activeConnectorId === c.id
                    const targetKeys = c.env_keys.length ? c.env_keys : ['ARANI_ZAPIER_MCP_TOKEN']
                    return (
                      <div className="item-row" key={c.id} style={{ paddingRight: 12 }}>
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
                          <div style={{ minWidth: 0, flex: 1 }}>
                            <span className="item-title">{c.name}</span>
                            <span className="item-summary">{c.description}</span>
                          </div>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
                            <a
                              href={c.connect_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="btn"
                              style={{ height: 32, padding: '0 12px', fontSize: 12.5, textDecoration: 'none' }}
                            >
                              {c.id === 'gmail' ? 'Open Gmail' : 'Portal'} <ExternalLink size={12} />
                            </a>
                            <button
                              type="button"
                              className={`btn${c.configured ? '' : ' primary'}`}
                              style={{ height: 32, padding: '0 12px', fontSize: 12.5 }}
                              disabled={busy}
                              onClick={() => !c.configured && ['gmail', 'github', 'notion', 'gcal'].includes(c.id)
                                ? void authorize(c.id)
                                : setActiveConnectorId(isOpen ? null : c.id)}
                            >
                              {c.configured ? 'Connected' : 'Connect'}
                            </button>
                          </div>
                        </div>

                        {isOpen && (
                          <form onSubmit={(e) => void saveConnectorEnv(e, c)} style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--border-subtle)', display: 'flex', flexDirection: 'column', gap: 8 }}>
                            <p className="crm-muted" style={{ margin: 0, whiteSpace: 'pre-wrap' }}>{c.guide}</p>
                            {targetKeys.map((keyName) => (
                              <input
                                key={keyName}
                                type={/token|pass|secret|key/i.test(keyName) ? 'password' : 'text'}
                                placeholder={keyName}
                                aria-label={keyName}
                                value={envDraft[keyName] ?? ''}
                                onChange={(e) => setEnvDraft((prev) => ({ ...prev, [keyName]: e.target.value }))}
                              />
                            ))}
                            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
                              <button type="button" className="btn" style={{ height: 32 }} onClick={() => setActiveConnectorId(null)}>Cancel</button>
                              <button type="submit" className="btn primary" style={{ height: 32 }} disabled={busy}>Save & Connect</button>
                            </div>
                          </form>
                        )}
                      </div>
                    )
                  })}
                </div>
              </article>
            ))}
          </div>
        </>
      )}

      {tab === 'plugins' && (
        <>
          <div className="panel-card crm-search-bar">
            <Search size={15} />
            <input aria-label="Filter plugins" placeholder="Search plugins or tools" value={query} onChange={(e) => setQuery(e.target.value)} />
            <small>{plugins.filter((p) => p.enabled).length} enabled</small>
          </div>
          <div className="group-card">
            <div className="group-body" style={{ borderTop: 0, marginTop: 0 }}>
              {visible.map((p) => (
                <div className="item-row" key={p.id} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, paddingRight: 12 }}>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <span className="item-title">{p.name} <small className="crm-muted">{p.version}</small></span>
                    <span className="item-summary">{p.description}</span>
                    <small className="crm-muted">{p.error || (p.tools?.length ? p.tools.join(' / ') : p.installed ? 'Skills' : 'Not installed')}</small>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    className={`btn${p.enabled ? ' primary' : ''}`}
                    style={{ height: 34, padding: '0 14px', fontSize: 13 }}
                    aria-label={p.name}
                    aria-checked={p.enabled}
                    disabled={busy || !p.installed || (!p.valid && !p.enabled)}
                    onClick={() => void update(p.id, !p.enabled)}
                  >
                    {p.enabled ? 'Enabled' : 'Disabled'}
                  </button>
                </div>
              ))}
              {catalog && visible.length === 0 && <p className="crm-muted">No plugins match this search.</p>}
            </div>
          </div>
          <p className="crm-muted">Install a trusted project in the Arani terminal with <code>/plugins install owner/project</code>.</p>
        </>
      )}

      {tab === 'lessons' && (
        <div className="group-card">
          <p className="crm-muted">Recent lessons from task outcomes. Arani retrieves guidance for related requests.</p>
          {catalog?.outcomes?.map((row) => (
            <div className="item-row" key={row.domain + ':' + row.tool}>
              <span className="item-title">{row.tool} · {row.domain}</span>
              <span className="item-summary">{row.failures} of {row.runs} tasks encountered a failure. {row.repairs} recovered with a successful retry.</span>
            </div>
          ))}
          {catalog?.lessons.map((l) => (
            <div className="item-row" key={l.domain + '/' + l.task_id}>
              <span className="micro-label">{l.domain} / {l.confidence} confidence</span>
              <span className="item-title">{l.lesson}</span>
              <span className="item-summary">{l.evidence}</span>
            </div>
          ))}
          {catalog?.lesson_count === 0 && <p className="crm-muted">No lessons recorded yet.</p>}
        </div>
      )}
    </section>
  )
}
