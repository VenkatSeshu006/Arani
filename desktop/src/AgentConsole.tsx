import { useEffect, useMemo, useState } from 'react'
import { Activity, Bot, Maximize2, Search, ShieldAlert, X, Zap } from 'lucide-react'
import { getRegisteredAgents, type AraniAgentInfo, type AraniApproval, type AraniTask } from './api'

type ConsoleConnection = { status: 'checking' | 'connected' | 'offline'; modelName?: string | null }

export type SkinId = 'default' | 'naruto' | 'ben10' | 'blackclover' | 'onepiece'

const SKIN_HUD_LABEL: Record<SkinId, string> = {
  default: 'COMMAND HUD',
  naruto: 'CHAKRA DECK',
  ben10: 'OMNITRIX CORE',
  blackclover: 'GRIMOIRE LINK',
  onepiece: 'LOG POSE HUD',
}

interface AgentSlot {
  id: string
  name: string
  role: string
  supervisor: string
  description: string
  state: 'active' | 'waiting' | 'ready' | 'offline'
  readiness: number
  energy: number
  activity: string
  capabilities: string[]
  tools: string[]
}

const FALLBACK_AGENTS: AraniAgentInfo[] = [
  { name: 'OrchestratorAgent', description: 'Plans and delegates multi-step work.', capabilities: ['orchestration', 'delegation'], supervisor: 'Core', domain: 'core' },
  { name: 'DeepEngineeringAgent', description: 'Supervises 15 engineering, security, and Decepticon defense specialists.', capabilities: ['engineering', 'spec_workflow'], supervisor: 'DeepAgent', domain: 'engineering' },
  { name: 'DeepResearchAgent', description: 'Supervises 15 research, prospecting, and fact-check specialists.', capabilities: ['research', 'verification'], supervisor: 'DeepAgent', domain: 'research' },
  { name: 'GovernanceDeepAgent', description: 'Supervises 15 CRM, compliance, memory, and sign-off specialists.', capabilities: ['governance', 'policy'], supervisor: 'DeepAgent', domain: 'governance' },
  { name: 'DecepticonAgent', description: 'Authorized defensive red-team specialist for prompt-injection checks and hardening review.', capabilities: ['red_team_defense', 'prompt_injection', 'hardening'], supervisor: 'DeepEngineeringAgent', domain: 'red_team_defense' },
]

function toSlots(
  connection: ConsoleConnection,
  registryAgents: AraniAgentInfo[],
  tasks: AraniTask[],
  approvals: AraniApproval[],
): AgentSlot[] {
  const connected = connection.status === 'connected'
  const running = tasks.filter((t) => ['running', 'planning', 'verifying', 'queued'].includes(t.status))
  const waitingApproval = approvals.length > 0
  const source = registryAgents.length > 0 ? registryAgents : FALLBACK_AGENTS

  return source.map((a) => {
    const terms = [a.domain, ...a.capabilities.slice(0, 3)].filter(Boolean).map((s) => String(s).replaceAll('_', ' '))
    const rx = terms.length ? new RegExp(terms.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|'), 'i') : null
    const active = a.name === 'OrchestratorAgent' ? running[0] : (rx ? running.find((t) => rx.test(t.prompt || '')) : undefined)
    const latest = a.name === 'OrchestratorAgent' ? tasks[0] : (rx ? tasks.find((t) => rx.test(t.prompt || '')) : undefined)
    let state: AgentSlot['state'] = 'offline'
    const readiness = connected ? 100 : 0
    let energy = 0
    let activity = 'API offline — awaiting link'
    if (connected) {
      if (waitingApproval && (a.name === 'OrchestratorAgent' || a.name === 'GovernanceDeepAgent')) {
        state = 'waiting'
        energy = 35
        activity = `Awaiting approval: ${approvals[0].kind.replaceAll('_', ' ')}`
      } else if (active) {
        state = 'active'
        energy = 60
        activity = active.prompt.slice(0, 80)
      } else if (latest) {
        state = 'ready'
        energy = 85
        activity = `Last: ${latest.prompt.slice(0, 64)} (${latest.status.replaceAll('_', ' ')})`
      } else {
        state = 'ready'
        energy = 100
        activity = 'Standby — ready for dispatch'
      }
    }
    return {
      id: a.name,
      name: a.name,
      role: (a.domain || 'core').replaceAll('_', ' '),
      supervisor: a.supervisor || 'Core',
      description: a.description,
      state,
      readiness,
      energy,
      activity,
      capabilities: a.capabilities,
      tools: a.allowed_tools || [],
    }
  })
}

const SUPERVISOR_FILTERS = ['All', 'DeepEngineeringAgent', 'DeepResearchAgent', 'GovernanceDeepAgent', 'Core']

export function AgentConsole({
  connection,
  tasks,
  approvals,
  skin,
}: {
  connection: ConsoleConnection
  tasks: AraniTask[]
  approvals: AraniApproval[]
  skin: SkinId
}) {
  const [open, setOpen] = useState(false)
  const [registryAgents, setRegistryAgents] = useState<AraniAgentInfo[]>([])
  const [selectedId, setSelectedId] = useState('OrchestratorAgent')
  const [query, setQuery] = useState('')
  const [supervisorFilter, setSupervisorFilter] = useState('All')

  useEffect(() => {
    if (connection.status !== 'connected') return
    let active = true
    void getRegisteredAgents().then((rows) => {
      if (active && rows.length > 0) setRegistryAgents(rows)
    }).catch(() => undefined)
    return () => { active = false }
  }, [connection.status])

  const squad = useMemo(
    () => toSlots(connection, registryAgents, tasks, approvals),
    [connection, registryAgents, tasks, approvals],
  )
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return squad.filter((a) => {
      if (supervisorFilter !== 'All') {
        if (supervisorFilter === 'Core') {
          if (a.supervisor !== 'Core' && a.supervisor !== 'DeepAgent') return false
        } else if (a.supervisor !== supervisorFilter) {
          return false
        }
      }
      if (!q) return true
      return (
        a.name.toLowerCase().includes(q)
        || a.role.toLowerCase().includes(q)
        || a.description.toLowerCase().includes(q)
        || a.capabilities.some((c) => c.toLowerCase().includes(q))
      )
    })
  }, [squad, query, supervisorFilter])

  const selected = squad.find((a) => a.id === selectedId) ?? filtered[0] ?? squad[0]
  const previewUnits = useMemo(() => {
    const priority = ['OrchestratorAgent', 'DeepEngineeringAgent', 'DeepResearchAgent', 'GovernanceDeepAgent', 'DecepticonAgent']
    const picked = priority.map((n) => squad.find((a) => a.name === n)).filter(Boolean) as AgentSlot[]
    return picked.length > 0 ? picked : squad.slice(0, 5)
  }, [squad])
  const activeCount = squad.filter((a) => a.state === 'active').length
  const recentTasks = tasks.slice(0, 6)

  return (
    <>
      <section className="rail-card game-console" aria-label="Agent Console">
        <div className="console-head">
          <div className="console-title-wrap">
            <span className="console-ring" aria-hidden="true"><Zap size={13} /></span>
            <div>
              <h3>Agent Console</h3>
              <span className="console-hud-tag">{SKIN_HUD_LABEL[skin]}</span>
            </div>
          </div>
          <button type="button" className="icon-button console-expand" onClick={() => setOpen(true)} title="Open detailed Agent Console" aria-label="Open detailed Agent Console">
            <Maximize2 size={14} />
          </button>
        </div>

        <div className="console-telemetry">
          <span><Activity size={12} /> {activeCount} active</span>
          <span><Bot size={12} /> {squad.length} units</span>
          {approvals.length > 0 && <span className="console-warn"><ShieldAlert size={12} /> {approvals.length} gate</span>}
        </div>

        <div className="console-roster">
          {previewUnits.map((agent) => (
            <button
              type="button"
              key={agent.id}
              className={`console-slot state-${agent.state}`}
              onClick={() => { setSelectedId(agent.id); setOpen(true) }}
            >
              <div className="console-slot-top">
                <span className={`console-led state-${agent.state}`} aria-hidden="true" />
                <strong>{agent.name.replace(/Agent$/, '')}</strong>
                <span className="console-state-label">{agent.state}</span>
              </div>
              <div className="console-bar" aria-hidden="true"><span style={{ width: `${agent.readiness}%` }} /></div>
              <span className="console-activity">{agent.activity}</span>
            </button>
          ))}
        </div>

        <button type="button" className="btn console-open-btn" onClick={() => setOpen(true)}>
          Explore All {squad.length} Agents
        </button>
      </section>

      {open && (
        <div className="console-overlay" role="presentation" onMouseDown={(e) => { if (e.target === e.currentTarget) setOpen(false) }}>
          <section className="console-modal" role="dialog" aria-modal="true" aria-labelledby="console-modal-title">
            <header className="console-modal-head">
              <div className="console-title-wrap">
                <span className="console-ring lg" aria-hidden="true"><Zap size={18} /></span>
                <div>
                  <span className="console-hud-tag">{SKIN_HUD_LABEL[skin]} · {squad.length} REGISTERED UNITS</span>
                  <h2 id="console-modal-title">Arani Agent Console</h2>
                </div>
              </div>
              <button type="button" className="icon-button" onClick={() => setOpen(false)} aria-label="Close Agent Console"><X size={18} /></button>
            </header>

            <div className="console-filter-bar">
              <div className="sidebar-search" style={{ flex: 1, maxWidth: 280 }}>
                <Search size={14} className="icon" />
                <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search agents, roles, capabilities…" aria-label="Search agents" />
              </div>
              <div className="console-filter-pills">
                {SUPERVISOR_FILTERS.map((f) => (
                  <button
                    type="button"
                    key={f}
                    className={`console-pill-btn${supervisorFilter === f ? ' active' : ''}`}
                    onClick={() => setSupervisorFilter(f)}
                  >
                    {f.replace(/DeepAgent$/, '').replace(/Agent$/, '')}
                  </button>
                ))}
              </div>
            </div>

            <div className="console-modal-grid">
              <div className="console-modal-list" role="tablist" aria-label="Agent units">
                {filtered.map((agent) => (
                  <button
                    type="button"
                    role="tab"
                    aria-selected={selected?.id === agent.id}
                    key={agent.id}
                    className={`console-slot state-${agent.state}${selected?.id === agent.id ? ' is-selected' : ''}`}
                    onClick={() => setSelectedId(agent.id)}
                  >
                    <div className="console-slot-top">
                      <span className={`console-led state-${agent.state}`} aria-hidden="true" />
                      <strong>{agent.name}</strong>
                      <span className="console-state-label">{agent.state}</span>
                    </div>
                    <span className="console-role">{agent.supervisor} · {agent.role}</span>
                  </button>
                ))}
              </div>

              {selected && (
                <div className="console-modal-detail">
                  <div className="console-detail-card">
                    <div className="console-detail-top">
                      <div>
                        <span className="console-hud-tag">{selected.supervisor.toUpperCase()} · {selected.role.toUpperCase()}</span>
                        <h3>{selected.name}</h3>
                      </div>
                      <span className={`status-pill console-pill-${selected.state}`}>{selected.state}</span>
                    </div>
                    <p className="console-detail-activity">{selected.description}</p>
                    <p className="crm-muted" style={{ margin: '0 0 10px' }}>Live status: {selected.activity}</p>
                    <div className="console-meter-row">
                      <span>Readiness</span>
                      <strong>{selected.readiness}%</strong>
                    </div>
                    <div className="console-bar lg" aria-hidden="true"><span style={{ width: `${selected.readiness}%` }} /></div>
                    <div className="console-meter-row" style={{ marginTop: 10 }}>
                      <span>Energy Reserve</span>
                      <strong>{selected.energy}%</strong>
                    </div>
                    <div className="console-bar lg energy" aria-hidden="true"><span style={{ width: `${selected.energy}%` }} /></div>
                    <div className="console-caps">
                      {selected.capabilities.map((cap) => <span key={cap} className="console-cap">{cap}</span>)}
                    </div>
                    {selected.tools.length > 0 && (
                      <div className="console-tools-row">
                        <span className="console-hud-tag" style={{ marginTop: 12 }}>SCOPED TOOLS ({selected.tools.length})</span>
                        <div className="console-caps">
                          {selected.tools.map((t) => <code key={t} className="console-tool-chip">{t}</code>)}
                        </div>
                      </div>
                    )}
                  </div>

                  <div className="console-detail-card">
                    <h4>Recent Backend Tasks</h4>
                    {recentTasks.length === 0 ? (
                      <p className="crm-muted" style={{ margin: 0 }}>No tasks recorded yet.</p>
                    ) : (
                      <ul className="console-log">
                        {recentTasks.map((t) => (
                          <li key={t.id}>
                            <span className={`console-led state-${['running', 'planning', 'verifying'].includes(t.status) ? 'active' : t.status === 'failed' ? 'waiting' : 'ready'}`} />
                            <span className="console-log-text">{t.prompt}</span>
                            <code>{t.status}</code>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              )}
            </div>
          </section>
        </div>
      )}
    </>
  )
}

export default AgentConsole
