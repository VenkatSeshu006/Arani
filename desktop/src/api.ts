export function getErrorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'An unexpected connection error occurred.'
}

export const API_BASE = (import.meta.env.VITE_ARANI_API_BASE || '/api/v1').replace(/\/$/, '')

export interface AraniHealth {
  modelName: string | null
}

export interface AraniTask {
  id: string
  prompt: string
  status: string
  result: unknown
  error: string | null
  messages: Array<{ role: string; content: string; at?: string | null }>
  events: AraniTaskEvent[]
  created_at?: string
  updated_at?: string
}

export interface AraniTaskEvent {
  type: string
  timestamp: string
  data: Record<string, unknown>
}

export interface AraniApproval {
  id: string
  kind: string
  details: Record<string, unknown>
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isAraniTaskMessage(
  value: unknown,
): value is AraniTask['messages'][number] {
  return isRecord(value)
    && typeof value.role === 'string'
    && typeof value.content === 'string'
    && (
      !('at' in value)
      || value.at === null
      || typeof value.at === 'string'
    )
}

function isAraniTaskMessages(value: unknown): value is AraniTask['messages'] {
  return Array.isArray(value) && value.every(isAraniTaskMessage)
}

function parseAraniTask(payload: unknown): AraniTask {
  if (
    !isRecord(payload)
    || typeof payload.id !== 'string'
    || typeof payload.prompt !== 'string'
    || typeof payload.status !== 'string'
    || (payload.error !== null && typeof payload.error !== 'string')
    || !isAraniTaskMessages(payload.messages)
    || ('events' in payload && !Array.isArray(payload.events))
  ) {
    throw new Error('Arani returned an invalid task state.')
  }

  const events = (Array.isArray(payload.events) ? payload.events : []).map((item): AraniTaskEvent => {
    if (
      !isRecord(item)
      || typeof item.type !== 'string'
      || (typeof item.timestamp !== 'string' && typeof item.at !== 'string')
    ) {
      throw new Error('Arani returned an invalid task event.')
    }
    const data = isRecord(item.data)
      ? item.data
      : isRecord(item.payload)
        ? item.payload
        : Object.fromEntries(
          Object.entries(item).filter(([key]) => ![
            'event_id', 'timestamp', 'at', 'session_id', 'task_id', 'source',
            'type', 'sequence', 'payload',
          ].includes(key)),
        )
    return {
      type: item.type,
      timestamp: typeof item.timestamp === 'string' ? item.timestamp : String(item.at),
      data,
    }
  })

  return {
    id: payload.id,
    prompt: payload.prompt,
    status: payload.status,
    result: payload.result,
    error: payload.error,
    messages: payload.messages,
    events,
    created_at: typeof payload.created_at === 'string' ? payload.created_at : undefined,
    updated_at: typeof payload.updated_at === 'string' ? payload.updated_at : undefined,
  }
}

export async function getHealth(): Promise<AraniHealth> {
  const response = await fetch(`${API_BASE}/health`, {
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(4500),
  })
  if (!response.ok) {
    throw new Error(`Arani API returned HTTP ${response.status} for /health.`)
  }

  const payload: unknown = await response.json()
  if (!isRecord(payload)) {
    throw new Error('Arani API returned an invalid health response.')
  }

  const model = payload.model
  const modelName = typeof model === 'string'
    ? model
    : isRecord(model) && typeof model.name === 'string'
      ? model.name
      : typeof payload.model_name === 'string'
        ? payload.model_name
        : null

  return { modelName }
}

export async function sendChat(prompt: string, conversationId?: string): Promise<string | null> {
  const response = await fetch(`${API_BASE}/chat`, {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify({ prompt, conversation_id: conversationId }),
    signal: AbortSignal.timeout(30000),
  })
  if (!response.ok) {
    throw new Error(`Arani could not accept this task (HTTP ${response.status}).`)
  }

  const payload: unknown = await response.json()
  if (!isRecord(payload)) {
    throw new Error('Arani accepted the request but returned an invalid task response.')
  }
  const taskId = typeof payload.task_id === 'string'
    ? payload.task_id
    : typeof payload.id === 'string'
      ? payload.id
      : null
  return taskId
}

export async function getTask(taskId: string): Promise<AraniTask> {
  const response = await fetch(`${API_BASE}/tasks/${encodeURIComponent(taskId)}`, {
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(4500),
  })
  if (!response.ok) {
    throw new Error(`Arani could not read task ${taskId} (HTTP ${response.status}).`)
  }
  const payload: unknown = await response.json()
  return parseAraniTask(payload)
}

export async function getTasks(limit = 50, offset = 0): Promise<{ tasks: AraniTask[]; total: number }> {
  const response = await fetch(`${API_BASE}/tasks?limit=${limit}&offset=${offset}`, {
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(4500),
  })
  if (!response.ok) {
    throw new Error(`Arani could not list tasks (HTTP ${response.status}).`)
  }
  const payload: unknown = await response.json()
  if (!isRecord(payload) || !Array.isArray(payload.tasks)) {
    throw new Error('Arani returned an invalid task list.')
  }
  return {
    tasks: payload.tasks.map(parseAraniTask),
    total: typeof payload.total === 'number' ? payload.total : payload.tasks.length,
  }
}

export function subscribeTaskEvents(
  taskId: string,
  onEvent: (event: AraniTaskEvent & { status?: string }) => void,
  onError: () => void,
): () => void {
  let active = true
  let cursor = 0
  let timer: number | undefined
  let reportedError = false

  const consume = (payload: unknown) => {
    if (!isRecord(payload) || !Array.isArray(payload.events)) {
      throw new Error('Arani returned an invalid task-event page.')
    }
    if (typeof payload.next_cursor !== 'number' || !Number.isSafeInteger(payload.next_cursor)) {
      throw new Error('Arani returned an invalid task-event cursor.')
    }
    if (!active) return
    for (const item of payload.events) {
      if (!isRecord(item) || typeof item.type !== 'string') {
        throw new Error('Arani returned an invalid task event.')
      }
      const data = isRecord(item.data)
        ? item.data
        : isRecord(item.payload)
          ? item.payload
          : {}
      onEvent({
        type: item.type,
        timestamp: typeof item.timestamp === 'string'
          ? item.timestamp
          : typeof item.at === 'string'
            ? item.at
            : '',
        data,
        status: typeof item.status === 'string'
          ? item.status
          : typeof data.status === 'string'
            ? data.status
            : undefined,
      })
    }
    cursor = payload.next_cursor
    reportedError = false
  }

  const poll = async () => {
    try {
      const response = await fetch(
        `${API_BASE}/tasks/${encodeURIComponent(taskId)}/events?after=${cursor}&limit=100`,
        { headers: { Accept: 'application/json' }, signal: AbortSignal.timeout(4500) },
      )
      if (!response.ok) {
        throw new Error(`Arani event API returned HTTP ${response.status}.`)
      }
      const payload: unknown = await response.json()
      consume(payload)
      if (active) timer = window.setTimeout(() => void poll(), 750)
    } catch {
      if (!reportedError) {
        reportedError = true
        onError()
      }
      if (active) timer = window.setTimeout(() => void poll(), 2500)
    }
  }
  const url = new URL(API_BASE + '/ws', window.location.href)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  url.searchParams.set('task_id', taskId)
  const socket = new WebSocket(url)
  socket.onmessage = ({ data }) => {
    try { consume(JSON.parse(data)) } catch { socket.close() }
  }
  socket.onclose = () => { if (active) void poll() }
  return () => {
    active = false
    socket.close()
    if (timer !== undefined) window.clearTimeout(timer)
  }
}

export async function getPendingApprovals(): Promise<AraniApproval[]> {
  const response = await fetch(`${API_BASE}/approvals`, {
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(4500),
  })
  if (!response.ok) {
    throw new Error(`Arani could not read pending approvals (HTTP ${response.status}).`)
  }
  const payload: unknown = await response.json()
  if (!isRecord(payload) || !Array.isArray(payload.approvals)) {
    throw new Error('Arani returned an invalid approval response.')
  }
  return payload.approvals.map((item): AraniApproval => {
    if (
      !isRecord(item)
      || typeof item.id !== 'string'
      || typeof item.kind !== 'string'
      || !isRecord(item.details)
    ) {
      throw new Error('Arani returned an invalid pending approval.')
    }
    return { id: item.id, kind: item.kind, details: item.details }
  })
}

export async function resolveApproval(approvalId: string, approved: boolean): Promise<void> {
  const response = await fetch(`${API_BASE}/approvals/${encodeURIComponent(approvalId)}/resolve`, {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify({ approved }),
    signal: AbortSignal.timeout(10000),
  })
  if (!response.ok) {
    throw new Error(`Arani could not resolve approval (HTTP ${response.status}).`)
  }
}

export type AraniAdminItem = {
  item_id: string
  kind: string
  title: string
  details: string
  due_at: string
  check_interval: string
  status: string
  progress: string
}

export async function getAdminItems(limit = 30): Promise<AraniAdminItem[]> {
  const response = await fetch(`${API_BASE}/admin/items?limit=${encodeURIComponent(String(limit))}`, {
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(4500),
  })
  if (!response.ok) {
    throw new Error(`Arani could not load admin items (HTTP ${response.status}).`)
  }
  const payload: unknown = await response.json()
  if (!isRecord(payload) || !Array.isArray(payload.items)) return []
  return payload.items as AraniAdminItem[]
}

export async function markAdminItemDone(itemId: string): Promise<void> {
  const response = await fetch(`${API_BASE}/admin/items/${encodeURIComponent(itemId)}/done`, {
    method: 'POST',
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(4500),
  })
  if (!response.ok) {
    throw new Error(`Arani could not mark item done (HTTP ${response.status}).`)
  }
}

export type WorkspacePreviewFile = {
  path: string
  name: string
  ext: string
  size: number
  modified_at: string
  preview_url: string
}

export async function getWorkspaceFiles(limit = 20): Promise<WorkspacePreviewFile[]> {
  const response = await fetch(`${API_BASE}/workspace/files?limit=${encodeURIComponent(String(limit))}`, {
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(4500),
  })
  if (!response.ok) return []
  const payload: unknown = await response.json()
  if (!isRecord(payload) || !Array.isArray(payload.files)) return []
  return payload.files as WorkspacePreviewFile[]
}

export async function openWorkspaceTarget(target: string, openBrowser = true): Promise<{ ok: boolean; url?: string; opened?: boolean }> {
  const response = await fetch(`${API_BASE}/workspace/open`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ target, open_browser: openBrowser }),
    signal: AbortSignal.timeout(4500),
  })
  if (!response.ok) {
    throw new Error(`Could not open target (HTTP ${response.status}).`)
  }
  return (await response.json()) as { ok: boolean; url?: string; opened?: boolean }
}

export type AraniAgentInfo = {
  name: string
  description: string
  capabilities: string[]
  supervisor?: string
  domain?: string
  allowed_tools?: string[]
}

export async function getRegisteredAgents(): Promise<AraniAgentInfo[]> {
  const response = await fetch(`${API_BASE}/agents`, {
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(4500),
  })
  if (!response.ok) return []
  const payload: unknown = await response.json()
  if (!isRecord(payload) || !Array.isArray(payload.agents)) return []
  return payload.agents as AraniAgentInfo[]
}
