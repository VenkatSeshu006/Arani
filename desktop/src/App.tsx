import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import {
  Activity,
  ArrowUpRight,
  BookOpen,
  Bot,
  BrainCircuit,
  Check,
  ChevronRight,
  CircleAlert,
  Clock3,
  Command,
  Cpu,
  Database,
  FolderKanban,
  HardDrive,
  House,
  ListTodo,
  LockKeyhole,
  MessageSquare,
  Mic,
  Moon,
  PanelRightClose,
  PanelRightOpen,
  Plug,
  Plus,
  RefreshCw,
  Search,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Users,
  Workflow,
  X,
  Zap,
  type LucideIcon,
} from 'lucide-react'
import {
  API_BASE,
  getAdminItems,
  getErrorMessage,
  getHealth,
  getPendingApprovals,
  getTask,
  getTasks,
  markAdminItemDone,
  resolveApproval,
  sendChat,
  subscribeTaskEvents,
  type AraniAdminItem,
  type AraniApproval,
  type AraniTask,
} from './api'
import './App.css'

type SectionId =
  | 'home'
  | 'chat'
  | 'tasks'
  | 'agents'
  | 'projects'
  | 'crm'
  | 'knowledge'
  | 'automations'
  | 'integrations'
  | 'activity'
  | 'settings'

type ThemeMode = 'light' | 'dark'

type NavigationItem = {
  id: SectionId
  label: string
  icon: LucideIcon
  tint: 'blue' | 'green' | 'peach' | 'purple'
}

type ApiConnection =
  | { status: 'checking' }
  | { status: 'connected'; modelName: string | null }
  | { status: 'offline'; message: string }

type ConversationMessage = {
  id: string
  role: 'user' | 'assistant'
  content: string
  pending?: boolean
  files?: Array<{ id: string; path: string }>
}

const allNavigationItems: NavigationItem[] = [
  { id: 'home', label: 'Overview', icon: House, tint: 'green' },
  { id: 'chat', label: 'Conversation', icon: MessageSquare, tint: 'blue' },
  { id: 'tasks', label: 'Tasks', icon: ListTodo, tint: 'green' },
  { id: 'crm', label: 'Leads & CRM', icon: Users, tint: 'purple' },
  { id: 'agents', label: 'Agents', icon: Bot, tint: 'purple' },
  { id: 'projects', label: 'Projects', icon: FolderKanban, tint: 'blue' },
  { id: 'knowledge', label: 'Knowledge', icon: BrainCircuit, tint: 'purple' },
  { id: 'automations', label: 'Automations', icon: Workflow, tint: 'peach' },
  { id: 'integrations', label: 'Plugins', icon: Plug, tint: 'blue' },
  { id: 'activity', label: 'Activity', icon: Activity, tint: 'green' },
  { id: 'settings', label: 'Settings', icon: Settings2, tint: 'purple' },
]

const sectionContent: Record<
  Exclude<SectionId, 'home' | 'chat'>,
  { eyebrow: string; title: string; description: string; icon: LucideIcon; tint: 'blue' | 'green' | 'peach' | 'purple'; emptyTitle: string; emptyDescription: string }
> = {
  tasks: {
    eyebrow: 'EXECUTION',
    title: 'Tasks',
    description: 'Track queued work, active execution, verification, and completed outcomes.',
    icon: ListTodo,
    tint: 'green',
    emptyTitle: 'Your task queue will live here',
    emptyDescription: 'Connect the Arani API to load real task records and execution progress.',
  },
  agents: {
    eyebrow: 'ORCHESTRATION',
    title: 'Agents',
    description: 'See which specialists Arani can coordinate and what each one is doing.',
    icon: Bot,
    tint: 'purple',
    emptyTitle: 'Agent status is not connected',
    emptyDescription: 'Agent capabilities and assignments will be discovered from the local API.',
  },
  projects: {
    eyebrow: 'WORKSPACES',
    title: 'Projects',
    description: 'Keep project context, files, tasks, and history together.',
    icon: FolderKanban,
    tint: 'blue',
    emptyTitle: 'No project data loaded',
    emptyDescription: 'Connect the Arani API to browse configured workspaces. Arani will not assume a project.',
  },
  crm: {
    eyebrow: 'PIPELINE & CONTACTS',
    title: 'Leads & CRM',
    description: 'Track leads, contacts, deal stages, and outreach activities.',
    icon: Users,
    tint: 'purple',
    emptyTitle: 'No CRM data loaded',
    emptyDescription: 'Connect the Arani API to manage leads and pipeline deals.',
  },
  knowledge: {
    eyebrow: 'MEMORY & RESEARCH',
    title: 'Knowledge',
    description: 'Search indexed files, project memory, and research with their sources in view.',
    icon: BrainCircuit,
    tint: 'purple',
    emptyTitle: 'Knowledge index is not connected',
    emptyDescription: 'Local documents and memory will appear only after the backend reports them.',
  },
  automations: {
    eyebrow: 'BACKGROUND WORK',
    title: 'Automations',
    description: 'Review scheduled and event-driven work before it runs.',
    icon: Workflow,
    tint: 'peach',
    emptyTitle: 'No schedule data loaded',
    emptyDescription: 'Connect the Arani API to inspect or manage persisted automations.',
  },
  integrations: {
    eyebrow: 'CONNECTED SERVICES',
    title: 'Plugins & Integrations',
    description: 'Manage explicitly configured tools, MCP servers, and external services.',
    icon: Plug,
    tint: 'blue',
    emptyTitle: 'No integration data loaded',
    emptyDescription: 'Arani will only show and use integrations that are explicitly configured.',
  },
  activity: {
    eyebrow: 'AUDIT TRAIL',
    title: 'Activity',
    description: 'Follow task events, approvals, tool calls, and recovery checkpoints.',
    icon: Activity,
    tint: 'green',
    emptyTitle: 'Activity stream is not connected',
    emptyDescription: 'The event timeline will populate from the backend; this view does not fabricate history.',
  },
  settings: {
    eyebrow: 'PREFERENCES',
    title: 'Settings',
    description: 'Review the local API connection and configure the desktop experience.',
    icon: Settings2,
    tint: 'purple',
    emptyTitle: 'Waiting for the local API',
    emptyDescription: 'Model, permission, and workspace settings will be read from Arani rather than guessed here.',
  },
}

const quickPrompts = [
  { icon: Zap, title: 'Build & verify', summary: 'Implement a feature or script with tests and checks.', prompt: 'Help me build and verify ' },
  { icon: BookOpen, title: 'Research with sources', summary: 'Search the web or local docs and cite every claim.', prompt: 'Research this topic and cite the sources: ' },
  { icon: Database, title: 'Analyze a workspace file', summary: 'Inspect CSV, JSON, logs, or code in your workspace.', prompt: 'Analyze this workspace file and summarize the findings: ' },
]

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

async function readApiConnection(): Promise<ApiConnection> {
  try {
    const health = await getHealth()
    return { status: 'connected', modelName: health.modelName }
  } catch (error) {
    return { status: 'offline', message: getErrorMessage(error) }
  }
}

import { AgentConsole, type SkinId } from './AgentConsole'
import { PreviewRail } from './PreviewRail'
import { ChatComposer, ChatDock, type ChatDockMode } from './ChatDock'

const PluginManager = lazy(() => import('./PluginManager'))
const CRMWorkspace = lazy(() => import('./CRMWorkspace'))
const FloatingSkydive = lazy(() => import('./FloatingSkydive'))
const LiveVoicePanel = lazy(() => import('./LiveVoicePanel'))
const KnowledgePanel = lazy(() => import('./KnowledgePanel'))
const WifiControlCard = lazy(() => import('./WifiControlCard'))
const RemotePairingCard = lazy(() => import('./RemotePairingCard'))

function isConversationRecord(task: AraniTask): boolean {
  if (task.status === 'answered') return true
  const routed = [...task.events].reverse().find((event) => typeof event.data?.intent === 'string')
  const intent = typeof routed?.data?.intent === 'string' ? routed.data.intent.toUpperCase() : ''
  return intent === 'CHAT' || intent === 'QUESTION' || intent === 'CLARIFY'
}

function App() {
  const [activeSection, setActiveSection] = useState<SectionId>('home')
  const [theme, setTheme] = useState<ThemeMode>(() =>
    window.localStorage.getItem('arani-theme') === 'dark' ? 'dark' : 'light',
  )
  const [skin, setSkin] = useState<SkinId>(() => {
    const saved = window.localStorage.getItem('arani-skin')
    return saved === 'naruto' || saved === 'ben10' || saved === 'blackclover' || saved === 'onepiece'
      ? saved
      : 'default'
  })
  const [compact, setCompact] = useState<boolean>(() =>
    window.localStorage.getItem('arani-compact') === 'true',
  )
  const [railVisible, setRailVisible] = useState(true)
  const [chatMode, setChatMode] = useState<ChatDockMode>(() => {
    const saved = window.localStorage.getItem('arani-chat-mode')
    return saved === 'popup' || saved === 'dock' ? saved : 'bubble'
  })
  const [inlineSearchOpen, setInlineSearchOpen] = useState(false)
  const [inlineFilter, setInlineFilter] = useState('')
  const [skydiveOpen, setSkydiveOpen] = useState(false)
  const [liveVoiceOpen, setLiveVoiceOpen] = useState(false)
  const [connection, setConnection] = useState<ApiConnection>({ status: 'checking' })
  const [searchOpen, setSearchOpen] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const [prompt, setPrompt] = useState('')
  const [sending, setSending] = useState(false)
  const [requestError, setRequestError] = useState<string | null>(null)
  const [executionStatus, setExecutionStatus] = useState<string | null>(null)
  const [taskRecords, setTaskRecords] = useState<AraniTask[]>([])
  const [taskRecordsError, setTaskRecordsError] = useState<string | null>(null)
  const realTasks = useMemo(() => taskRecords.filter((task) => !isConversationRecord(task)), [taskRecords])
  const [messages, setMessages] = useState<ConversationMessage[]>([])
  const [conversationId] = useState(() => crypto.randomUUID())
  const [approvals, setApprovals] = useState<AraniApproval[]>([])
  const [adminItems, setAdminItems] = useState<AraniAdminItem[]>([])
  const [approvalError, setApprovalError] = useState<string | null>(null)
  const [resolvingApproval, setResolvingApproval] = useState<string | null>(null)
  const searchInputRef = useRef<HTMLInputElement>(null)
  const composerRef = useRef<HTMLTextAreaElement>(null)
  const taskStreamsRef = useRef(new Map<string, () => void>())

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    window.localStorage.setItem('arani-theme', theme)
  }, [theme])

  useEffect(() => {
    document.documentElement.setAttribute('data-skin', skin)
    window.localStorage.setItem('arani-skin', skin)
  }, [skin])

  useEffect(() => {
    window.localStorage.setItem('arani-chat-mode', chatMode)
  }, [chatMode])

  useEffect(() => {
    document.body.classList.toggle('compact', compact)
    window.localStorage.setItem('arani-compact', String(compact))
  }, [compact])

  useEffect(() => () => {
    for (const close of taskStreamsRef.current.values()) close()
    taskStreamsRef.current.clear()
  }, [])

  const refreshConnection = useCallback(() => {
    setConnection({ status: 'checking' })
    void readApiConnection().then(setConnection)
  }, [])

  const openSearch = useCallback(() => {
    setSearchQuery('')
    setSearchOpen(true)
  }, [])

  useEffect(() => {
    let active = true
    void readApiConnection().then((nextConnection) => {
      if (active) setConnection(nextConnection)
    })
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (connection.status !== 'connected') return
    let active = true
    const refreshApprovals = async () => {
      if (document.hidden) return
      try {
        const pending = await getPendingApprovals()
        if (active) {
          setApprovals(pending)
          setApprovalError(null)
        }
      } catch (error) {
        if (active) setApprovalError(getErrorMessage(error))
      }
    }
    void refreshApprovals()
    const interval = window.setInterval(() => void refreshApprovals(), 1500)
    return () => {
      active = false
      window.clearInterval(interval)
    }
  }, [connection.status])

  useEffect(() => {
    if (connection.status !== 'connected' || !['home', 'tasks', 'activity'].includes(activeSection)) return
    let active = true
    const refreshTasks = async () => {
      if (document.hidden) return
      try {
        const response = await getTasks(50)
        if (active) {
          setTaskRecords(response.tasks)
          setTaskRecordsError(null)
        }
      } catch (error) {
        if (active) setTaskRecordsError(getErrorMessage(error))
      }
    }
    void refreshTasks()
    if (activeSection === 'home') {
      void getAdminItems(20).then((items) => {
        if (active) setAdminItems(items)
      }).catch(() => undefined)
    }
    const interval = window.setInterval(() => void refreshTasks(), 5000)
    return () => {
      active = false
      window.clearInterval(interval)
    }
  }, [activeSection, connection.status])

  useEffect(() => {
    const handleShortcut = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        openSearch()
      } else if (event.key === 'Escape') {
        setSearchOpen(false)
      }
    }
    window.addEventListener('keydown', handleShortcut)
    return () => window.removeEventListener('keydown', handleShortcut)
  }, [openSearch])

  useEffect(() => {
    if (searchOpen) searchInputRef.current?.focus()
  }, [searchOpen])

  const filteredNavigation = useMemo(() => {
    const normalizedQuery = searchQuery.trim().toLowerCase()
    if (!normalizedQuery) return allNavigationItems
    return allNavigationItems.filter((item) => item.label.toLowerCase().includes(normalizedQuery))
  }, [searchQuery])

  const visibleTabs = useMemo(() => {
    const q = inlineFilter.trim().toLowerCase()
    if (!q) return allNavigationItems
    return allNavigationItems.filter((item) => item.label.toLowerCase().includes(q))
  }, [inlineFilter])

  const activeItem = allNavigationItems.find((item) => item.id === activeSection) ?? allNavigationItems[0]
  const activeLabel = activeItem.label
  const isConnected = connection.status === 'connected'
  const canSubmit = isConnected && prompt.trim().length > 0 && !sending
  const [todayLabel] = useState(() =>
    new Date().toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' }),
  )

  const selectSection = (section: SectionId) => {
    setActiveSection(section)
    if (section === 'chat') {
      setChatMode((prev) => (prev === 'bubble' ? 'popup' : prev))
    }
    setSearchOpen(false)
    setRequestError(null)
    setExecutionStatus(null)
  }

  const fillPrompt = (text: string) => {
    setPrompt(text)
    setActiveSection('chat')
    window.setTimeout(() => composerRef.current?.focus(), 0)
  }

  const handleApproval = async (approvalId: string, approved: boolean) => {
    setResolvingApproval(approvalId)
    setApprovalError(null)
    try {
      await resolveApproval(approvalId, approved)
      setApprovals((current) => current.filter((approval) => approval.id !== approvalId))
    } catch (error) {
      setApprovalError(getErrorMessage(error))
    } finally {
      setResolvingApproval(null)
    }
  }

  const submitPromptText = async (rawText: string) => {
    const submittedPrompt = rawText.trim()
    if (!submittedPrompt || sending) return
    setSending(true)
    setRequestError(null)
    setExecutionStatus('Submitting task to Arani…')
    try {
      setMessages((current) => [
        ...current,
        { id: `user-${Date.now()}`, role: 'user', content: submittedPrompt },
      ])
      const taskId = await sendChat(submittedPrompt, conversationId)
      setPrompt('')
      if (taskId) {
        setExecutionStatus('Arani is planning the task…')
        const stopStream = subscribeTaskEvents(
          taskId,
          (event) => {
            const knownProgress: Record<string, string> = {
              task_state: `Task ${event.status ?? 'queued'}`,
              task_started: 'Arani started execution',
              supervisor_approval_requested: 'Waiting for your approval',
              supervisor_approval_resolved: 'Approval received; continuing',
              task_completed: 'Verifying the completed task…',
              task_failed: 'Arani reported a task failure',
              task_cancelled: 'Task cancelled',
            }
            setExecutionStatus(knownProgress[event.type] ?? 'Arani is working through the task…')
          },
          () => setExecutionStatus('Live progress is unavailable; checking the task state…'),
        )
        taskStreamsRef.current.set(taskId, stopStream)
        const pollForResult = async () => {
          let settled = false
          const stopWatching = () => {
            if (settled) return
            settled = true
            taskStreamsRef.current.get(taskId)?.()
            taskStreamsRef.current.delete(taskId)
          }
          for (let attempt = 0; attempt < 300; attempt += 1) {
            await new Promise((resolve) => window.setTimeout(resolve, 1000))
            try {
              const task = await getTask(taskId)
              if (task.status === 'completed') {
                const assistantMessage = [...task.messages].reverse().find((message) => message.role === 'assistant')
                const answer = assistantMessage?.content || 'Arani completed the task.'
                const files = task.events.flatMap(({ data }) =>
                  typeof data.artifact_id === 'string' && typeof data.artifact_path === 'string'
                    ? [{ id: data.artifact_id, path: data.artifact_path }]
                    : [],
                )
                setMessages((current) => {
                  if (current.some((message) => message.id === `answer-${taskId}`)) return current
                  return [...current, { id: `answer-${taskId}`, role: 'assistant', content: answer, files }]
                })
                setExecutionStatus(null)
                stopWatching()
                return
              }
              if (task.status === 'failed') {
                setRequestError(task.error || 'Arani reported that the task failed.')
                setExecutionStatus(null)
                stopWatching()
                return
              }
              if (['partial', 'partially_completed', 'needs_review', 'unsupported', 'planning_failed', 'interrupted', 'paused', 'needs_input', 'awaiting_signoff', 'escalated', 'answered'].includes(task.status)) {
                const assistantMessage = [...task.messages].reverse().find((message) => message.role === 'assistant')
                const answer = assistantMessage?.content || `Arani finished with status: ${task.status.replace(/_/g, ' ')}.`
                setMessages((current) => current.some((message) => message.id === `answer-${taskId}`)
                  ? current
                  : [...current, { id: `answer-${taskId}`, role: 'assistant', content: answer }])
                setExecutionStatus(null)
                stopWatching()
                return
              }
              if (task.status === 'cancelled') {
                setMessages((current) => current.some((message) => message.id === `answer-${taskId}`)
                  ? current
                  : [...current, { id: `answer-${taskId}`, role: 'assistant', content: 'Task cancelled.' }])
                setExecutionStatus(null)
                stopWatching()
                return
              }
              setExecutionStatus(`Arani task status: ${task.status.replaceAll('_', ' ')}`)
            } catch (error) {
              if (attempt === 299) {
                setRequestError(getErrorMessage(error))
                setExecutionStatus(null)
                stopWatching()
              }
            }
          }
          if (!settled) {
            setRequestError('Arani did not return a final task state within the monitoring window.')
            setExecutionStatus(null)
            stopWatching()
          }
        }
        void pollForResult()
      } else {
        setRequestError('Arani accepted the request without returning a task ID.')
        setExecutionStatus(null)
      }
    } catch (error) {
      setRequestError(getErrorMessage(error))
    } finally {
      setSending(false)
    }
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!canSubmit) return
    await submitPromptText(prompt)
  }

  const refreshTaskList = () => {
    void getTasks(50)
      .then((response) => {
        setTaskRecords(response.tasks)
        setTaskRecordsError(null)
      })
      .catch((error: unknown) => setTaskRecordsError(getErrorMessage(error)))
  }

  return (
    <div className={`shell${chatMode === 'dock' ? ' has-docked-chat' : ''}`}>
      <header className="topbar">
        <div className="topbar-brand">
          <span className="brand-mark" aria-hidden="true"><Sparkles size={18} strokeWidth={2.2} /></span>
          <span className="topbar-kicker">ARANI</span>
          <ChevronRight size={14} className="topbar-sep" />
          <span className="topbar-current">{activeLabel}</span>
        </div>

        <div className="topbar-actions">
          <button type="button" className="btn" onClick={openSearch} aria-label="Search Arani">
            <Search size={15} />
            <span>Search</span>
            <kbd><Command size={11} /> K</kbd>
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => setCompact((v) => !v)}
            title="Toggle comfortable or compact spacing"
          >
            <SlidersHorizontal size={15} />
            <span>{compact ? 'Comfy' : 'Compact'}</span>
          </button>
          <select
            className="btn skin-select"
            value={skin}
            onChange={(e) => setSkin(e.target.value as SkinId)}
            aria-label="Choose UI theme skin"
            title="Choose animated theme skin"
          >
            <option value="default">Classic</option>
            <option value="naruto">Naruto</option>
            <option value="ben10">Ben 10</option>
            <option value="blackclover">Black Clover</option>
            <option value="onepiece">One Piece</option>
          </select>
          <button
            type="button"
            className="btn"
            onClick={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
            aria-label={`Switch to ${theme === 'light' ? 'dark Obsidian' : 'light Muse'} theme`}
            title="Toggle Light (Muse) / Dark (Obsidian Terminal)"
          >
            {theme === 'light' ? <Moon size={15} /> : <Sun size={15} />}
            <span>{theme === 'light' ? 'Dark' : 'Light'}</span>
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => setRailVisible((v) => !v)}
            title={railVisible ? 'Hide runtime rail' : 'Show runtime rail'}
          >
            {railVisible ? <PanelRightClose size={15} /> : <PanelRightOpen size={15} />}
            <span>{railVisible ? 'Hide rail' : 'Rail'}</span>
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => setLiveVoiceOpen((v) => !v)}
            title="Toggle Gemini Live full-duplex voice"
          >
            <Mic size={15} />
            <span>Live</span>
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => setSkydiveOpen((v) => !v)}
            title="Toggle floating Skydive"
          >
            <Sparkles size={15} />
            <span>Skydive</span>
          </button>
          <ConnectionBadge connection={connection} onRetry={() => void refreshConnection()} />
          <button type="button" className="btn primary" onClick={() => selectSection('chat')}>
            <Plus size={15} />
            <span>New task</span>
          </button>
        </div>
      </header>

      <section className="intro intro-strip">
        <div className="intro-strip-main">
          <h1>{activeSection === 'home' ? 'Arani Dash' : activeLabel}</h1>
          <span className="intro-line">
            {activeSection === 'home'
              ? 'Local-first AI workspace — plan, steer, and verify.'
              : activeSection === 'chat'
                ? 'Skills, approvals, and execution in one place.'
                : sectionContent[activeSection].description}
          </span>
        </div>
        <div className="intro-strip-meta">
          <span className="intro-chip">{todayLabel}</span>
          <span className={`intro-chip ${isConnected ? 'is-live' : ''}`}>
            <LockKeyhole size={12} className="icon" />
            {isConnected ? (connection.modelName ?? 'API ready') : connection.status === 'checking' ? 'Checking…' : 'Offline'}
          </span>
        </div>
      </section>

      <div className={`content has-sidebar${railVisible ? '' : ' no-rail'}`}>
        <aside className="sidebar" aria-label="Arani workspaces">
          <div className="sidebar-search">
            <Search size={14} className="icon" />
            <input
              value={inlineFilter}
              onChange={(e) => setInlineFilter(e.target.value)}
              placeholder="Filter menu…"
              aria-label="Filter workspaces"
            />
            {inlineFilter && (
              <button
                type="button"
                className="search-close"
                onClick={() => { setInlineFilter(''); setInlineSearchOpen(false) }}
                aria-label="Clear workspace filter"
              >
                <X size={13} className="icon" />
              </button>
            )}
          </div>
          <nav className="sidebar-nav">
            {visibleTabs.map((item) => {
              const isActive = activeSection === item.id
              const NavIcon = item.icon
              const count =
                item.id === 'tasks' && realTasks.length > 0
                  ? realTasks.length
                  : item.id === 'chat' && messages.length > 0
                    ? messages.length
                    : null
              return (
                <button
                  type="button"
                  key={item.id}
                  className={`sidebar-item${isActive ? ' active' : ''}`}
                  onClick={() => selectSection(item.id)}
                  aria-current={isActive ? 'page' : undefined}
                >
                  <NavIcon size={15} className="icon" />
                  <span className="sidebar-label">{item.label}</span>
                  {count !== null && <span className="count">{count}</span>}
                </button>
              )
            })}
          </nav>
        </aside>

        <section className="main-col" aria-label={`${activeLabel} workspace`}>
          {approvals.length > 0 ? (
            <div className="banner" role="status">
              <div className="banner-icon"><ShieldCheck size={22} /></div>
              <div className="banner-text">
                <p className="banner-headline">{approvals.length} action{approvals.length > 1 ? 's' : ''} need your approval</p>
                <p className="banner-sub">{approvals[0].kind.replaceAll('_', ' ')} is paused until you approve or deny it below.</p>
              </div>
              <button type="button" className="btn ink" onClick={() => selectSection('chat')}>Review</button>
            </div>
          ) : (
            <div className={`banner${isConnected ? ' calm' : ''}`} role="status">
              <div className="banner-icon">{isConnected ? <Sparkles size={22} /> : <CircleAlert size={22} />}</div>
              <div className="banner-text">
                <p className="banner-headline">
                  {isConnected ? 'All clear — local engine ready' : connection.status === 'checking' ? 'Connecting to local Arani API…' : 'Local API offline'}
                </p>
                <p className="banner-sub">
                  {isConnected
                    ? `Active model: ${connection.modelName ?? 'Foundry Local'} · No pending approvals.`
                    : 'Start the Arani API or click Check again to submit tasks and load live state.'}
                </p>
              </div>
              {isConnected ? (
                <button type="button" className="btn ink" onClick={() => selectSection('chat')}>Start task</button>
              ) : (
                <button type="button" className="btn ink" onClick={refreshConnection}>Check again</button>
              )}
            </div>
          )}

          {connection.status === 'connected' && approvals.length > 0 && (
            <div className="approval-stack" aria-live="assertive">
              {approvals.map((approval) => (
                <ApprovalCard
                  key={approval.id}
                  approval={approval}
                  disabled={resolvingApproval === approval.id}
                  onResolve={(approved) => void handleApproval(approval.id, approved)}
                />
              ))}
            </div>
          )}
          {approvalError && (
            <div className="composer-feedback approval-error" role="alert">
              <CircleAlert size={15} />
              <span>{approvalError}</span>
              <button type="button" onClick={() => setApprovalError(null)} aria-label="Dismiss approval error"><X size={14} /></button>
            </div>
          )}

          {inlineSearchOpen ? <div className="filter-row" /> : null}

          <div className="view-stack">
            {activeSection === 'home' ? (
              <HomeView
                connection={connection}
                tasks={realTasks}
                adminItems={adminItems}
                approvalsCount={approvals.length}
                onQuickPrompt={fillPrompt}
                onNavigate={selectSection}
                onMarkAdminDone={(id) => {
                  void markAdminItemDone(id).then(() => getAdminItems(20).then(setAdminItems)).catch(() => undefined)
                }}
              />
            ) : activeSection === 'chat' ? (
              <ChatView
                connection={connection}
                messages={messages}
                executionStatus={executionStatus}
                composer={(
                  <ChatComposer
                    isConnected={isConnected}
                    prompt={prompt}
                    setPrompt={setPrompt}
                    sending={sending}
                    canSubmit={canSubmit}
                    requestError={requestError}
                    onClearError={() => setRequestError(null)}
                    onSubmit={handleSubmit}
                  />
                )}
              />
            ) : activeSection === 'integrations' ? (
              <Suspense fallback={<p role="status">Loading plugins...</p>}><PluginManager /></Suspense>
            ) : activeSection === 'crm' ? (
              <Suspense fallback={<p role="status">Loading Leads & CRM...</p>}><CRMWorkspace /></Suspense>
            ) : activeSection === 'knowledge' ? (
              <Suspense fallback={<p role="status">Loading Memory & Knowledge...</p>}><KnowledgePanel /></Suspense>
            ) : activeSection === 'settings' ? (
              <div style={{ display: 'grid', gap: 16 }}>
                <Suspense fallback={<p role="status">Loading Wi-Fi control...</p>}><WifiControlCard /></Suspense>
                <Suspense fallback={<p role="status">Loading Remote HUD pairing...</p>}><RemotePairingCard /></Suspense>
                <SectionView section={activeSection} connection={connection} onRetry={refreshConnection} />
              </div>
            ) : activeSection === 'tasks' || activeSection === 'activity' ? (
              <TaskRecordsView
                section={activeSection}
                connection={connection}
                tasks={activeSection === 'tasks' ? realTasks : taskRecords}
                error={taskRecordsError}
                onRetry={refreshTaskList}
              />
            ) : (
              <SectionView section={activeSection} connection={connection} onRetry={refreshConnection} />
            )}
          </div>

          {railVisible && chatMode === 'dock' && (
            <div className="rail-docked-area">
              <ContextRail
                connection={connection}
                approvalsCount={approvals.length}
                tasksCount={realTasks.length}
                tasks={realTasks}
                approvals={approvals}
                skin={skin}
                onRetry={refreshConnection}
                onOpenSkydive={() => setSkydiveOpen(true)}
              />
            </div>
          )}
        </section>

        {chatMode !== 'dock' && railVisible ? (
          <ContextRail
            connection={connection}
            approvalsCount={approvals.length}
            tasksCount={realTasks.length}
            tasks={realTasks}
            approvals={approvals}
            skin={skin}
            onRetry={refreshConnection}
            onOpenSkydive={() => setSkydiveOpen(true)}
          />
        ) : null}
      </div>

      <ChatDock
        mode={chatMode}
        setMode={setChatMode}
        isConnected={isConnected}
        prompt={prompt}
        setPrompt={setPrompt}
        sending={sending}
        canSubmit={canSubmit}
        requestError={requestError}
        onClearError={() => setRequestError(null)}
        onSubmit={handleSubmit}
        unreadCount={messages.length}
      >
        <ChatView connection={connection} messages={messages} executionStatus={executionStatus} />
      </ChatDock>

      {searchOpen && (
        <div className="command-overlay" role="presentation" onMouseDown={(event) => {
          if (event.target === event.currentTarget) setSearchOpen(false)
        }}>
          <section className="command-dialog" role="dialog" aria-modal="true" aria-labelledby="command-title">
            <div className="command-search-row">
              <Search size={18} />
              <input
                ref={searchInputRef}
                id="command-title"
                value={searchQuery}
                onChange={(event) => setSearchQuery(event.target.value)}
                placeholder="Jump to an Arani workspace…"
                aria-label="Search Arani sections"
              />
              <button type="button" className="icon-button" onClick={() => setSearchOpen(false)} aria-label="Close search"><X size={16} /></button>
            </div>
            <div className="command-results">
              <span className="micro-label">NAVIGATION</span>
              {filteredNavigation.length ? filteredNavigation.map((item) => {
                const Icon = item.icon
                return (
                  <button type="button" className="command-result" key={item.id} onClick={() => selectSection(item.id)}>
                    <span className={`command-result-icon tint-${item.tint}`}><Icon size={16} /></span>
                    <span>{item.label}</span>
                    <ArrowUpRight size={14} className="command-result-arrow" />
                  </button>
                )
              }) : <p className="crm-muted">No Arani sections match that search.</p>}
            </div>
            <div className="command-footer"><span>↑↓ to navigate</span><span>esc to close</span></div>
          </section>
        </div>
      )}

      <Suspense fallback={null}>
        <LiveVoicePanel open={liveVoiceOpen} onClose={() => setLiveVoiceOpen(false)} />
      </Suspense>

      <Suspense fallback={null}>
        <FloatingSkydive
          open={skydiveOpen}
          onClose={() => setSkydiveOpen(false)}
          onSubmitPrompt={(text) => void submitPromptText(text)}
          sending={sending}
          lastAssistantReply={[...messages].reverse().find((m) => m.role === 'assistant')?.content ?? null}
          executionStatus={executionStatus}
          requestError={requestError}
          approvals={approvals}
          onResolveApproval={(id, approved) => void handleApproval(id, approved)}
        />
      </Suspense>
    </div>
  )
}

function HomeView({
  connection,
  tasks,
  adminItems,
  approvalsCount,
  onQuickPrompt,
  onNavigate,
  onMarkAdminDone,
}: {
  connection: ApiConnection
  tasks: AraniTask[]
  adminItems: AraniAdminItem[]
  approvalsCount: number
  onQuickPrompt: (prompt: string) => void
  onNavigate: (section: SectionId) => void
  onMarkAdminDone: (itemId: string) => void
}) {
  const connected = connection.status === 'connected'
  const openAdminItems = adminItems.filter((item) => item.status !== 'done')
  return (
    <>
      <div className="glance">
        <h3>At a glance</h3>
        <span className="chip"><Cpu size={15} /> {connected ? connection.modelName ?? 'Foundry Local' : 'Model offline'}</span>
        <span className="chip"><ListTodo size={15} /> {tasks.length} tasks</span>
        <span className="chip"><ShieldCheck size={15} /> {approvalsCount} approvals</span>
        <span className="chip"><LockKeyhole size={15} /> Local-first</span>
      </div>

      <div className="groups">
        <article className="group-card">
          <div className="group-head">
            <div className="group-head-left">
              <span className="area-icon tint-blue"><Sparkles size={22} /></span>
              <h2 className="area-name">Quick Start</h2>
            </div>
            <span className="count-pill tint-blue">{quickPrompts.length}</span>
          </div>
          <div className="group-body">
            {quickPrompts.map((item) => {
              const Icon = item.icon
              return (
                <button type="button" className="item-row" key={item.title} onClick={() => onQuickPrompt(item.prompt)}>
                  <span className="item-title">{item.title}</span>
                  <span className="item-summary">{item.summary}</span>
                  <span className="item-meta">
                    <span className="status-pill status-progress"><Icon size={13} /> Prompt</span>
                    <span className="item-date">Opens Conversation</span>
                  </span>
                  <ChevronRight size={17} className="item-chevron" />
                </button>
              )
            })}
          </div>
        </article>

        <article className="group-card">
          <div className="group-head">
            <div className="group-head-left">
              <span className="area-icon tint-green"><ListTodo size={22} /></span>
              <h2 className="area-name">Recent Tasks</h2>
            </div>
            <span className="count-pill tint-green">{tasks.length}</span>
          </div>
          <div className="group-body">
            {tasks.length === 0 ? (
              <div className="group-empty">
                <p>{connected ? 'No tasks recorded yet.' : 'Connect the local API to view recent tasks.'}</p>
                <button type="button" className="btn" onClick={() => onNavigate('tasks')}>Open Tasks</button>
              </div>
            ) : (
              tasks.slice(0, 3).map((task) => (
                <button type="button" className="item-row" key={task.id} onClick={() => onNavigate('tasks')}>
                  <span className="item-title">{task.prompt}</span>
                  <span className="item-summary">{task.messages.at(-1)?.content?.slice(0, 90) || 'Inspect task details and events'}</span>
                  <span className="item-meta">
                    <span className={`status-pill ${task.status === 'completed' ? 'status-watching' : task.status === 'failed' ? 'is-danger' : 'status-progress'}`}>
                      {task.status.replaceAll('_', ' ')}
                    </span>
                    <span className="item-date">{task.updated_at ? new Date(task.updated_at).toLocaleTimeString() : task.id.slice(0, 8)}</span>
                  </span>
                  <ChevronRight size={17} className="item-chevron" />
                </button>
              ))
            )}
          </div>
        </article>

        <article className="group-card">
          <div className="group-head">
            <div className="group-head-left">
              <span className="area-icon tint-purple"><Users size={22} /></span>
              <h2 className="area-name">Workspaces & CRM</h2>
            </div>
            <span className="count-pill tint-purple">3</span>
          </div>
          <div className="group-body">
            <button type="button" className="item-row" onClick={() => onNavigate('crm')}>
              <span className="item-title">Leads & CRM Pipeline</span>
              <span className="item-summary">Manage contacts, deal stages, outreach logs, and follow-ups.</span>
              <span className="item-meta"><span className="status-pill status-waiting">Workspace</span><span className="item-date">Open CRM</span></span>
              <ChevronRight size={17} className="item-chevron" />
            </button>
            <button type="button" className="item-row" onClick={() => onNavigate('integrations')}>
              <span className="item-title">Plugins & Integrations</span>
              <span className="item-summary">Enable plugins, inspect repositories, and connect Gmail, Notion, or SMTP.</span>
              <span className="item-meta"><span className="status-pill status-progress">Plugins</span><span className="item-date">Manage</span></span>
              <ChevronRight size={17} className="item-chevron" />
            </button>
            <button type="button" className="item-row" onClick={() => onNavigate('activity')}>
              <span className="item-title">Activity & Audit Trail</span>
              <span className="item-summary">Review ordered task events, tool runs, and checkpoints.</span>
              <span className="item-meta"><span className="status-pill status-watching">Audit</span><span className="item-date">Timeline</span></span>
              <ChevronRight size={17} className="item-chevron" />
            </button>
          </div>
        </article>

        <article className="group-card">
          <div className="group-head">
            <div className="group-head-left">
              <span className="area-icon tint-peach"><Clock3 size={22} /></span>
              <h2 className="area-name">Everyday Admin & Goals</h2>
            </div>
            <span className="count-pill tint-peach">{openAdminItems.length}</span>
          </div>
          <div className="group-body">
            {openAdminItems.length === 0 ? (
              <div className="group-empty">
                <p>No bills, renewals, watchlists, or goals tracked yet. Ask Arani in chat to add one.</p>
                <button type="button" className="btn" onClick={() => onQuickPrompt('Plan my week and track ')}>Plan week</button>
              </div>
            ) : (
              openAdminItems.slice(0, 4).map((item) => (
                <div className="item-row" key={item.item_id} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, paddingRight: 12 }}>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <span className="item-title">{item.title}</span>
                    <span className="item-summary">{item.details || item.progress || item.kind}</span>
                    <span className="item-meta">
                      <span className="status-pill status-needs">{item.kind}</span>
                      <span className="item-date">{item.due_at || (item.check_interval ? `every ${item.check_interval}` : item.status.replaceAll('_', ' '))}</span>
                    </span>
                  </div>
                  <button type="button" className="btn" onClick={() => onMarkAdminDone(item.item_id)}>
                    <Check size={14} /> Done
                  </button>
                </div>
              ))
            )}
          </div>
        </article>

        <article className="group-card">
          <div className="group-head">
            <div className="group-head-left">
              <span className="area-icon tint-peach"><ShieldCheck size={22} /></span>
              <h2 className="area-name">Work You Can Trust</h2>
            </div>
            <span className="count-pill tint-peach">3</span>
          </div>
          <div className="group-body">
            <div className="item-row">
              <span className="item-title">Local-first by default</span>
              <span className="item-summary">Inference, memory, CRM, and logs stay on your Windows machine.</span>
            </div>
            <div className="item-row">
              <span className="item-title">Visible execution</span>
              <span className="item-summary">Every plan, tool action, and verification result is streamed and recorded.</span>
            </div>
            <div className="item-row">
              <span className="item-title">Permission-aware</span>
              <span className="item-summary">High-impact desktop, shell, and outbound actions require explicit approval.</span>
            </div>
          </div>
        </article>
      </div>
    </>
  )
}

function ApprovalCard({
  approval,
  disabled,
  onResolve,
}: {
  approval: AraniApproval
  disabled: boolean
  onResolve: (approved: boolean) => void
}) {
  const task = typeof approval.details.task === 'string' ? approval.details.task : 'A supervised action needs your decision.'
  const items = Array.isArray(approval.details.items) ? approval.details.items : []
  const diff = typeof approval.details.diff === 'string' ? approval.details.diff : null
  return (
    <section className="approval-card" aria-labelledby={`approval-${approval.id}`}>
      <div className="approval-card-heading">
        <span className="approval-icon"><ShieldCheck size={17} /></span>
        <div>
          <span className="micro-label">DIRECT APPROVAL REQUIRED</span>
          <h2 id={`approval-${approval.id}`}>{approval.kind.replaceAll('_', ' ')}</h2>
        </div>
      </div>
      <p className="approval-task">{task}</p>
      {items.length > 0 && (
        <ul className="approval-items">
          {items.map((item, index) => {
            const detail = isRecord(item) ? item : {}
            const description = typeof detail.description === 'string'
              ? detail.description
              : typeof detail.category === 'string'
                ? detail.category.replaceAll('_', ' ')
                : 'High-impact action'
            return <li key={`${approval.id}-${index}`}>{description}</li>
          })}
        </ul>
      )}
      {diff && <pre className="approval-diff">{diff}</pre>}
      <div className="approval-actions">
        <button type="button" className="approval-deny" disabled={disabled} onClick={() => onResolve(false)}>
          <X size={14} /> Deny
        </button>
        <button type="button" className="approval-allow" disabled={disabled} onClick={() => onResolve(true)}>
          <Check size={14} /> Approve
        </button>
      </div>
    </section>
  )
}

function ConnectionBadge({ connection, onRetry }: { connection: ApiConnection; onRetry: () => void }) {
  const label = connection.status === 'connected'
    ? 'API connected'
    : connection.status === 'checking'
      ? 'Checking API'
      : 'API offline'
  return (
    <button
      type="button"
      className={`connection-badge ${connection.status}`}
      onClick={onRetry}
      title={connection.status === 'offline' ? connection.message : 'Check local Arani API'}
      aria-live="polite"
    >
      <span className="connection-indicator" />
      <span>{label}</span>
      {connection.status !== 'connected' && <RefreshCw size={13} className={connection.status === 'checking' ? 'spin' : ''} />}
    </button>
  )
}

function ChatView({ connection, messages, executionStatus, composer }: {
  connection: ApiConnection
  messages: ConversationMessage[]
  executionStatus: string | null
  composer?: ReactNode
}) {
  return (
    <div className="group-card">
      <div className="group-head">
        <div className="group-head-left">
          <span className="area-icon tint-blue"><MessageSquare size={22} /></span>
          <h2 className="area-name">Conversation</h2>
        </div>
        <span className="count-pill tint-blue">{messages.length}</span>
      </div>
      <div className="group-body" style={{ paddingTop: 16 }}>
        {messages.length === 0 ? (
          <div className="group-empty">
            <p>Describe the outcome you need below. Arani will plan, execute, and verify the result.</p>
          </div>
        ) : (
          <div className="conversation-messages" aria-live="polite">
            {messages.map((message) => (
              <div className={`conversation-message ${message.role}`} key={message.id}>
                <div className="conversation-message-label">{message.role === 'user' ? 'YOU' : 'ARANI'}</div>
                <div className="conversation-message-body">
                  {message.content}
                  {message.files?.map((file) => (
                    <div key={file.id}>
                      <a href={API_BASE + '/artifacts/' + encodeURIComponent(file.id)} download>
                        Download {file.path}
                      </a>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
        {executionStatus && (
          <div className="conversation-execution-status" role="status" aria-live="polite">
            <span className="execution-status-indicator" />
            <span>{executionStatus}</span>
          </div>
        )}
        {connection.status !== 'connected' && (
          <div className="composer-feedback" style={{ marginTop: 12 }}>
            <CircleAlert size={15} />
            <span>The local API is offline. Your message will not be sent.</span>
          </div>
        )}
        {composer && <div style={{ marginTop: 16 }}>{composer}</div>}
      </div>
    </div>
  )
}

function WorkflowControls({ task, refresh }: { task: AraniTask; refresh: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const plan = task.events.find((e) => e.type === 'plan_opened')
  if (!plan) return null
  const checkpoints = task.events.filter((e) => e.type === 'plan_step_completed')
  const latest = task.events.filter((e) => ['plan_step_started', 'plan_step_completed'].includes(e.type)).at(-1)
  const retry = latest?.type === 'plan_step_started' ? latest.data.step : undefined
  const stopped = ['interrupted', 'cancelled', 'needs_review', 'failed', 'paused', 'needs_input', 'awaiting_signoff', 'escalated'].includes(task.status)
  async function act() {
    if (stopped && retry && !window.confirm('Step ' + retry + ' may already have changed files. Review the effects before retrying. Retry this step?')) return
    setBusy(true)
    setError('')
    try {
      const response = await fetch(API_BASE + '/tasks/' + encodeURIComponent(task.id) + (stopped ? '/resume' : '/cancel'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(stopped ? { approved: true, retry_step: retry } : {}),
      })
      if (!response.ok) throw new Error((await response.json()).detail || 'Workflow update failed')
      refresh()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div>
      <p>{checkpoints.length} of {String(plan.data.total)} steps completed</p>
      {Array.isArray(plan.data.steps) && (
        <ol>
          {plan.data.steps.map((instruction, i) => (
            <li key={i}>
              <strong>{i < checkpoints.length ? 'Done' : i === checkpoints.length ? (stopped ? 'Review' : 'Current') : 'Pending'}</strong>
              {' · '}{String(instruction)}
            </li>
          ))}
        </ol>
      )}
      {stopped && <p role="status">{String(task.events.filter((e) => e.type === 'plan_step_stopped').at(-1)?.data.reason ?? '')}</p>}
      {checkpoints.map((e) => (
        <details key={String(e.data.step)}>
          <summary>Step {String(e.data.step)} result</summary>
          <p style={{ whiteSpace: 'pre-wrap' }}>{String(e.data.answer)}</p>
        </details>
      ))}
      {task.status !== 'completed' && checkpoints.length < Number(plan.data.total) && (
        <button className="retry-button" disabled={busy} onClick={() => void act()}>
          {stopped ? 'Resume workflow' : 'Stop workflow'}
        </button>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  )
}

function TaskRecordsView({ section, connection, tasks, error, onRetry }: {
  section: 'tasks' | 'activity'
  connection: ApiConnection
  tasks: AraniTask[]
  error: string | null
  onRetry: () => void
}) {
  const isActivity = section === 'activity'
  const Icon = isActivity ? Activity : ListTodo
  const timeline = tasks
    .flatMap((task) => task.events.map((event) => ({ task, event })))
    .sort((left, right) => right.event.timestamp.localeCompare(left.event.timestamp))
    .slice(0, 100)

  return (
    <div className="section-view">
      {error && <div className="task-list-error" role="alert"><CircleAlert size={15} />{error}</div>}
      {connection.status !== 'connected' ? (
        <section className="section-empty-state">
          <div className="section-empty-icon tint-green"><Icon size={21} /></div>
          <span className="micro-label">API CONNECTION REQUIRED</span>
          <h2>Task records are unavailable</h2>
          <p>Reconnect to the local Arani API to load persisted task data.</p>
          <button type="button" className="retry-button" onClick={onRetry}>
            <RefreshCw size={14} /> Retry task history
          </button>
        </section>
      ) : isActivity ? (
        timeline.length === 0 ? (
          <section className="section-empty-state">
            <div className="section-empty-icon tint-green"><Icon size={21} /></div>
            <span className="micro-label">NO RECORDED EVENTS</span>
            <h2>Activity will appear here</h2>
            <p>Arani will show task progress and outcomes as it records them.</p>
          </section>
        ) : (
          <div className="task-record-list">
            {timeline.map(({ task, event }, index) => (
              <article className="task-record" key={`${task.id}-${event.timestamp}-${event.type}-${index}`}>
                <div className="task-record-content">
                  <strong>{event.type.replaceAll('_', ' ')}</strong>
                  <span>{task.prompt}</span>
                  <small>{new Date(event.timestamp).toLocaleString()}</small>
                </div>
              </article>
            ))}
          </div>
        )
      ) : tasks.length === 0 ? (
        <section className="section-empty-state">
          <div className="section-empty-icon tint-green"><Icon size={21} /></div>
          <span className="micro-label">NO TASKS YET</span>
          <h2>Your task history will appear here</h2>
          <p>Submit work in Conversation and follow its status from this list.</p>
        </section>
      ) : (
        <div className="task-record-list">
          {tasks.map((task) => (
            <details className="task-record" key={task.id}>
              <summary>
                <span className="task-record-dot" />
                <span className="task-record-content">
                  <strong>{task.prompt}</strong>
                  <small>{task.status.replaceAll('_', ' ')} · {task.updated_at ? new Date(task.updated_at).toLocaleString() : task.id.slice(0, 8)}</small>
                </span>
                <ChevronRight size={15} />
              </summary>
              <div className="task-record-detail">
                {task.error && <p className="task-list-error"><CircleAlert size={14} />{task.error}</p>}
                <span>{task.messages.at(-1)?.content || 'No final response recorded.'}</span>
                <small>{task.events.length} recorded events · Task ID {task.id}</small>
                <WorkflowControls task={task} refresh={onRetry} />
              </div>
            </details>
          ))}
        </div>
      )}
      <div className="section-footnote"><LockKeyhole size={13} /> Arani displays persisted backend records; it does not fabricate task history.</div>
    </div>
  )
}

function SectionView({ section, connection, onRetry }: {
  section: Exclude<SectionId, 'home' | 'chat'>
  connection: ApiConnection
  onRetry: () => void
}) {
  const details = sectionContent[section]
  const Icon = details.icon
  return (
    <div className="section-view">
      <section className="section-empty-state">
        <div className={`section-empty-icon tint-${details.tint}`}><Icon size={21} /></div>
        <span className="micro-label">{connection.status === 'connected' ? 'NO DATA REQUESTED' : 'API CONNECTION REQUIRED'}</span>
        <h2>{details.emptyTitle}</h2>
        <p>{details.emptyDescription}</p>
        {connection.status !== 'connected' && (
          <button type="button" className="retry-button" onClick={onRetry}>
            <RefreshCw size={14} /> Retry local connection
          </button>
        )}
      </section>
      <div className="section-footnote"><LockKeyhole size={13} /> Arani displays backend state; it does not execute work from this screen alone.</div>
    </div>
  )
}

function ContextRail({
  connection,
  approvalsCount,
  tasksCount,
  tasks,
  approvals,
  skin,
  onRetry,
  onOpenSkydive,
}: {
  connection: ApiConnection
  approvalsCount: number
  tasksCount: number
  tasks: AraniTask[]
  approvals: AraniApproval[]
  skin: SkinId
  onRetry: () => void
  onOpenSkydive: () => void
}) {
  return (
    <aside className="rail" aria-label="Arani runtime status">
      <section className="rail-card">
        <div className="rail-card-head">
          <h3>Runtime</h3>
          <button type="button" className="icon-button" onClick={onRetry} title="Refresh API status" aria-label="Refresh API status">
            <RefreshCw size={14} />
          </button>
        </div>
        <span className={`status-pill ${connection.status === 'connected' ? 'status-watching' : connection.status === 'checking' ? 'status-needs' : 'is-danger'}`}>
          {connection.status === 'connected' ? 'Connected' : connection.status === 'checking' ? 'Checking…' : 'Offline'}
        </span>
        <div style={{ marginTop: 12 }}>
          <div className="rail-data-row"><span>Model</span><strong>{connection.status === 'connected' ? connection.modelName ?? 'Ready' : '—'}</strong></div>
          <div className="rail-data-row"><span>Tasks</span><strong>{tasksCount}</strong></div>
          <div className="rail-data-row"><span>Approvals</span><strong>{approvalsCount}</strong></div>
          <div className="rail-data-row"><span>API</span><code>{API_BASE}</code></div>
        </div>
      </section>

      <AgentConsole connection={connection} tasks={tasks} approvals={approvals} skin={skin} />

      <PreviewRail connected={connection.status === 'connected'} refreshKey={tasksCount} />

      <section className="rail-card">
        <div className="rail-card-head">
          <h3>Skydive & Speech</h3>
          <Clock3 size={16} />
        </div>
        <p className="crm-muted" style={{ margin: '0 0 12px' }}>
          Steer Windows apps, capture screen targets, or talk hands-free using Arani&apos;s local speech engine.
        </p>
        <button type="button" className="btn" style={{ width: '100%' }} onClick={onOpenSkydive}>
          <Sparkles size={15} /> Open Skydive
        </button>
      </section>

      <section className="rail-card">
        <div className="rail-card-head">
          <h3>Local-first</h3>
          <HardDrive size={16} />
        </div>
        <p className="crm-muted" style={{ margin: 0 }}>
          Built for your machine. No cloud fallback in this interface.
        </p>
      </section>
    </aside>
  )
}

export default App
