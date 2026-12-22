import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Briefcase, Plus, RefreshCw, Search, Users } from 'lucide-react'
import { API_BASE, getErrorMessage } from './api'

type Contact = {
  contact_id: string
  name: string
  company?: string
  email?: string
  phone?: string
  role?: string
  tags?: string[]
}

type Deal = {
  deal_id: string
  title: string
  contact_id: string
  stage: string
  value: number
  currency: string
}

type ActivityItem = {
  activity_id: string
  contact_id: string
  deal_id?: string
  kind: string
  direction: string
  summary: string
  created_at?: string
}

type PipelineSummary = {
  open_value: number
  total_deals: number
  by_stage: Record<string, { count: number; value: number }>
}

const STAGES = ['lead', 'qualified', 'proposal', 'negotiation', 'won', 'lost'] as const

const stageBadgeClass = (stage: string) => {
  if (stage === 'won') return 'status-pill is-completed'
  if (stage === 'lost') return 'status-pill is-failed'
  if (stage === 'proposal' || stage === 'negotiation') return 'status-pill is-pending'
  return 'status-pill is-info'
}

export default function CRMWorkspace() {
  const [contacts, setContacts] = useState<Contact[]>([])
  const [deals, setDeals] = useState<Deal[]>([])
  const [activities, setActivities] = useState<ActivityItem[]>([])
  const [pipeline, setPipeline] = useState<PipelineSummary | null>(null)
  const [stageFilter, setStageFilter] = useState<string>('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [searchResults, setSearchResults] = useState<Array<Record<string, unknown>> | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [syncMessage, setSyncMessage] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const [leadName, setLeadName] = useState('')
  const [leadCompany, setLeadCompany] = useState('')
  const [leadEmail, setLeadEmail] = useState('')
  const [dealTitle, setDealTitle] = useState('')
  const [dealContactId, setDealContactId] = useState('')
  const [dealValue, setDealValue] = useState('')
  const [noteSummary, setNoteSummary] = useState('')

  const fetchCRMData = useCallback(async () => {
    const [cRes, dRes, aRes, pRes] = await Promise.all([
      fetch(`${API_BASE}/crm/contacts`),
      fetch(`${API_BASE}/crm/deals`),
      fetch(`${API_BASE}/crm/activities`),
      fetch(`${API_BASE}/crm/pipeline`),
    ])
    if (!cRes.ok || !dRes.ok || !aRes.ok || !pRes.ok) {
      throw new Error('Could not load CRM data from Arani API.')
    }
    const [cData, dData, aData, pData] = await Promise.all([
      cRes.json(),
      dRes.json(),
      aRes.json(),
      pRes.json(),
    ])
    const loadedContacts: Contact[] = Array.isArray(cData.contacts) ? cData.contacts : []
    setContacts(loadedContacts)
    setDealContactId((prev) => prev || loadedContacts[0]?.contact_id || '')
    setDeals(Array.isArray(dData.deals) ? dData.deals : [])
    setActivities(Array.isArray(aData.activities) ? aData.activities : [])
    setPipeline(pData)
  }, [])

  const loadCRM = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      await fetchCRMData()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [fetchCRMData])

  useEffect(() => {
    let active = true
    void Promise.resolve()
      .then(() => fetchCRMData())
      .catch((err: unknown) => {
        if (active) setError(getErrorMessage(err))
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [fetchCRMData])

  async function handleSearch(e: FormEvent) {
    e.preventDefault()
    if (!searchQuery.trim()) {
      setSearchResults(null)
      return
    }
    setBusy(true)
    try {
      const res = await fetch(`${API_BASE}/crm/search?q=${encodeURIComponent(searchQuery.trim())}`)
      const data = await res.json()
      setSearchResults(Array.isArray(data.results) ? data.results : [])
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function handleAddLead(e: FormEvent) {
    e.preventDefault()
    if (!leadName.trim()) return
    setBusy(true)
    setError(null)
    try {
      const res = await fetch(`${API_BASE}/crm/contacts`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: leadName.trim(),
          company: leadCompany.trim() || undefined,
          email: leadEmail.trim() || undefined,
        }),
      })
      if (!res.ok) throw new Error('Failed to save lead.')
      setLeadName('')
      setLeadCompany('')
      setLeadEmail('')
      await loadCRM()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function handleAddDeal(e: FormEvent) {
    e.preventDefault()
    if (!dealTitle.trim() || !dealContactId) return
    setBusy(true)
    setError(null)
    try {
      const res = await fetch(`${API_BASE}/crm/deals`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: dealTitle.trim(),
          contact_id: dealContactId,
          value: Number(dealValue) || 0,
          currency: 'INR',
          stage: 'lead',
        }),
      })
      if (!res.ok) throw new Error('Failed to create deal.')
      setDealTitle('')
      setDealValue('')
      await loadCRM()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function handleNotionSync() {
    setBusy(true)
    setError(null)
    setSyncMessage(null)
    try {
      const res = await fetch(`${API_BASE}/crm/notion/sync`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ direction: 'both' }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(String(data.detail || 'Notion sync failed.'))
      setSyncMessage(`Notion synced: pulled ${data.pulled ?? 0}, pushed ${data.pushed ?? 0}.`)
      await loadCRM()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function handleStageChange(deal: Deal, nextStage: string) {
    setBusy(true)
    try {
      const res = await fetch(`${API_BASE}/crm/deals`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          deal_id: deal.deal_id,
          title: deal.title,
          contact_id: deal.contact_id,
          stage: nextStage,
          value: deal.value,
          currency: deal.currency,
        }),
      })
      if (!res.ok) throw new Error('Failed to update deal stage.')
      await loadCRM()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function handleLogActivity(e: FormEvent) {
    e.preventDefault()
    if (!noteSummary.trim() || !dealContactId) return
    setBusy(true)
    try {
      const res = await fetch(`${API_BASE}/crm/activities`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          contact_id: dealContactId,
          summary: noteSummary.trim(),
          kind: 'note',
          direction: 'outbound',
        }),
      })
      if (!res.ok) throw new Error('Failed to log activity.')
      setNoteSummary('')
      await loadCRM()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const visibleDeals = stageFilter === 'all' ? deals : deals.filter((d) => d.stage === stageFilter)
  const contactNameById = Object.fromEntries(contacts.map((c) => [c.contact_id, c.name]))

  return (
    <div className="section-view crm-workspace">
      <div className="section-view-heading">
        <div className="section-view-icon accent-bg-violet"><Users size={20} /></div>
        <div>
          <span className="micro-label">PIPELINE & CONTACTS</span>
          <h1>Leads & CRM</h1>
        </div>
        <button type="button" className="retry-button" onClick={() => void handleNotionSync()} disabled={loading || busy}>
          <RefreshCw size={14} className={busy ? 'spin' : ''} />
          <span>Sync Notion</span>
        </button>
        <button type="button" className="retry-button" onClick={() => void loadCRM()} disabled={loading || busy}>
          <RefreshCw size={14} className={loading ? 'spin' : ''} />
          <span>Refresh</span>
        </button>
      </div>

      {syncMessage && <div className="crm-muted" role="status" style={{ marginBottom: 8 }}>{syncMessage}</div>}
      {error && <div className="task-list-error" role="alert">{error}</div>}

      <div className="metric-grid crm-metrics">
        <div className="metric-card">
          <span className="micro-label">OPEN PIPELINE</span>
          <strong className="metric-value">₹{(pipeline?.open_value ?? 0).toLocaleString('en-IN')}</strong>
          <span className="metric-sub">Active deal value</span>
        </div>
        <div className="metric-card">
          <span className="micro-label">DEALS</span>
          <strong className="metric-value">{pipeline?.total_deals ?? deals.length}</strong>
          <span className="metric-sub">Tracked opportunities</span>
        </div>
        <div className="metric-card">
          <span className="micro-label">LEADS / CONTACTS</span>
          <strong className="metric-value">{contacts.length}</strong>
          <span className="metric-sub">Saved in local CRM DB</span>
        </div>
        <div className="metric-card">
          <span className="micro-label">WON DEALS</span>
          <strong className="metric-value">{pipeline?.by_stage?.won?.count ?? 0}</strong>
          <span className="metric-sub">₹{(pipeline?.by_stage?.won?.value ?? 0).toLocaleString('en-IN')} closed</span>
        </div>
      </div>

      <form className="crm-search-bar panel-card" onSubmit={(e) => void handleSearch(e)}>
        <Search size={15} />
        <input
          type="search"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Search leads, companies, deals, or activity notes…"
          aria-label="Search CRM"
        />
        <button type="submit" className="retry-button" disabled={busy}>Search</button>
        {searchResults !== null && (
          <button type="button" className="retry-button" onClick={() => { setSearchQuery(''); setSearchResults(null) }}>
            Clear
          </button>
        )}
      </form>

      {searchResults !== null && (
        <section className="panel-card crm-card">
          <div className="panel-header">
            <span className="micro-label">SEARCH RESULTS ({searchResults.length})</span>
          </div>
          {searchResults.length === 0 ? (
            <p className="crm-muted">No matching CRM records.</p>
          ) : (
            <ul className="crm-list">
              {searchResults.map((item, idx) => (
                <li key={idx} className="crm-list-row">
                  <span className="status-pill is-info">{String(item.kind || 'record')}</span>
                  <span>{String(item.name || item.title || item.summary || JSON.stringify(item))}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <div className="crm-grid">
        <section className="panel-card crm-card">
          <div className="panel-header">
            <div>
              <span className="micro-label">LEADS & CONTACTS</span>
              <h2>{contacts.length} Contacts</h2>
            </div>
          </div>

          <form className="crm-inline-form" onSubmit={(e) => void handleAddLead(e)}>
            <input
              type="text"
              placeholder="Lead / contact name *"
              value={leadName}
              onChange={(e) => setLeadName(e.target.value)}
              required
            />
            <input
              type="text"
              placeholder="Company"
              value={leadCompany}
              onChange={(e) => setLeadCompany(e.target.value)}
            />
            <input
              type="email"
              placeholder="Email"
              value={leadEmail}
              onChange={(e) => setLeadEmail(e.target.value)}
            />
            <button type="submit" className="hero-primary crm-submit-btn" disabled={busy}>
              <Plus size={14} /> Add Lead
            </button>
          </form>

          <ul className="crm-list">
            {contacts.length === 0 ? (
              <li className="crm-muted">No leads saved yet. Add your first lead above.</li>
            ) : (
              contacts.map((c) => (
                <li key={c.contact_id} className="crm-list-row">
                  <div>
                    <strong>{c.name}</strong>
                    <div className="crm-muted">
                      {[c.company, c.email, c.role].filter(Boolean).join(' · ') || 'No details'}
                    </div>
                  </div>
                </li>
              ))
            )}
          </ul>
        </section>

        <section className="panel-card crm-card">
          <div className="panel-header">
            <div>
              <span className="micro-label">PIPELINE</span>
              <h2>Deals ({visibleDeals.length})</h2>
            </div>
            <div className="crm-stage-pills">
              <button
                type="button"
                className={`crm-stage-pill${stageFilter === 'all' ? ' is-active' : ''}`}
                onClick={() => setStageFilter('all')}
              >
                All
              </button>
              {STAGES.map((st) => (
                <button
                  key={st}
                  type="button"
                  className={`crm-stage-pill${stageFilter === st ? ' is-active' : ''}`}
                  onClick={() => setStageFilter(st)}
                >
                  {st}
                </button>
              ))}
            </div>
          </div>

          <form className="crm-inline-form" onSubmit={(e) => void handleAddDeal(e)}>
            <input
              type="text"
              placeholder="Deal title *"
              value={dealTitle}
              onChange={(e) => setDealTitle(e.target.value)}
              required
            />
            <select
              value={dealContactId}
              onChange={(e) => setDealContactId(e.target.value)}
              aria-label="Select contact for deal"
            >
              {contacts.length === 0 && <option value="">Add a lead first</option>}
              {contacts.map((c) => (
                <option key={c.contact_id} value={c.contact_id}>{c.name}</option>
              ))}
            </select>
            <input
              type="number"
              min="0"
              step="100"
              placeholder="Value (₹)"
              value={dealValue}
              onChange={(e) => setDealValue(e.target.value)}
            />
            <button type="submit" className="hero-primary crm-submit-btn" disabled={busy || contacts.length === 0}>
              <Briefcase size={14} /> Add Deal
            </button>
          </form>

          <ul className="crm-list">
            {visibleDeals.length === 0 ? (
              <li className="crm-muted">No deals in this stage.</li>
            ) : (
              visibleDeals.map((d) => (
                <li key={d.deal_id} className="crm-list-row">
                  <div>
                    <strong>{d.title}</strong>
                    <div className="crm-muted">
                      {contactNameById[d.contact_id] || d.contact_id} · {d.currency === 'INR' ? '₹' : `${d.currency} `}{d.value.toLocaleString('en-IN')}
                    </div>
                  </div>
                  <div className="crm-deal-actions">
                    <span className={stageBadgeClass(d.stage)}>{d.stage}</span>
                    <select
                      aria-label={`Stage for ${d.title}`}
                      value={d.stage}
                      onChange={(e) => void handleStageChange(d, e.target.value)}
                      disabled={busy}
                    >
                      {STAGES.map((st) => (
                        <option key={st} value={st}>{st}</option>
                      ))}
                    </select>
                  </div>
                </li>
              ))
            )}
          </ul>
        </section>
      </div>

      <section className="panel-card crm-card">
        <div className="panel-header">
          <div>
            <span className="micro-label">OUTREACH & NOTES</span>
            <h2>Recent Activities ({activities.length})</h2>
          </div>
        </div>
        <form className="crm-inline-form" onSubmit={(e) => void handleLogActivity(e)}>
          <select
            value={dealContactId}
            onChange={(e) => setDealContactId(e.target.value)}
            aria-label="Select contact for activity"
          >
            {contacts.length === 0 && <option value="">No leads</option>}
            {contacts.map((c) => (
              <option key={c.contact_id} value={c.contact_id}>{c.name}</option>
            ))}
          </select>
          <input
            type="text"
            placeholder="Log call, follow-up, or outreach note…"
            value={noteSummary}
            onChange={(e) => setNoteSummary(e.target.value)}
            required
          />
          <button type="submit" className="hero-primary crm-submit-btn" disabled={busy || contacts.length === 0}>
            Log Activity
          </button>
        </form>
        <ul className="crm-list">
          {activities.slice(0, 12).map((act) => (
            <li key={act.activity_id} className="crm-list-row log-line">
              <span className="log-level-info">[{act.kind}]</span>{' '}
              <span className="log-key">{contactNameById[act.contact_id] || act.contact_id}</span>{' '}
              <span>{act.summary}</span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  )
}
