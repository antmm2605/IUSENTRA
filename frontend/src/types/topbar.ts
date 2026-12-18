export type TopbarEntityType =
  | 'case'
  | 'client'
  | 'matter'
  | 'deadline'
  | 'hearing'
  | 'document'
  | 'activity'
  | 'communication'
  | 'invoice'

export type TopbarPriority = 'normal' | 'important' | 'urgent'

export type GlobalSearchResult = {
  id: string
  type: TopbarEntityType
  title: string
  subtitle: string | null
  description: string | null
  href: string
  priority: TopbarPriority
  metadata: {
    clientName: string | null
    caseNumber: string | null
    date: string | null
    status: string | null
  }
}

export type GlobalSearchPayload = {
  ok: boolean
  query: string
  total: number
  results: GlobalSearchResult[]
  groups?: Array<{ type: TopbarEntityType; items: GlobalSearchResult[] }>
  indexing_required?: boolean
}

export type TopbarTodayItem = {
  id: string
  type: 'hearing' | 'deadline' | 'task' | 'appointment' | 'communication'
  title: string
  time: string | null
  date: string
  priority: TopbarPriority
  href: string
  caseId: string | null
  clientName: string | null
  status: string | null
}

export type TopbarTodayPayload = {
  ok: boolean
  date: string
  summary: {
    hearingsToday: number
    deadlinesToday: number
    tasksToday: number
    urgentItems: number
    unreadCommunications: number
  }
  items: TopbarTodayItem[]
}

export type TopbarNotification = {
  id: string
  type: 'deadline' | 'hearing' | 'task' | 'communication' | 'filing' | 'invoice' | 'document' | 'test' | 'operational'
  title: string
  message: string
  createdAt: string
  priority: TopbarPriority
  read: boolean
  href: string | null
  actionLabel: string | null
  secondaryHref: string | null
  secondaryLabel: string | null
}

export type TopbarNotificationsPayload = {
  ok: boolean
  unreadCount: number
  totalCount: number
  filteredCount: number
  page: number
  pageSize: number
  pageCount: number
  items: TopbarNotification[]
}

export type TopbarDeadline = {
  letta?: boolean
  revisione?: string
  id: string
  title: string
  dueDate: string
  priority: TopbarPriority
  status: 'open' | 'completed' | 'overdue'
  caseId: string | null
  caseTitle: string | null
  clientName: string | null
  href: string
}

export type TopbarDeadlinesPayload = {
  ok: boolean
  summary: {
    today: number
    tomorrow: number
    nextSevenDays: number
    urgent: number
    unreadOverdue?: number
    unreadUrgent?: number
    overdue: number
    drafts: number
  }
  deadlines: TopbarDeadline[]
}

export type TopbarRecentItem = {
  id: string
  type: 'case' | 'client' | 'document' | 'matter'
  title: string
  subtitle: string | null
  href: string
  lastAccessedAt: string | null
}

export type TopbarRecentSearch = {
  id: string
  query: string
  title: string
  subtitle: string | null
  href: string
  searchedAt: string | null
  total: number
}

export type TopbarRecentPayload = {
  ok: boolean
  items: TopbarRecentItem[]
  searches?: TopbarRecentSearch[]
  totalCount?: number
}

export type TimeTrackingActivityType =
  | 'call'
  | 'drafting'
  | 'research'
  | 'hearing'
  | 'meeting'
  | 'email'
  | 'filing'
  | 'other'

export type TimeTrackingTimer = {
  id: string
  caseId: string | null
  clientId: string | null
  activityType: TimeTrackingActivityType
  description: string | null
  startedAt: string
  pausedAt: string | null
  endedAt: string | null
  elapsedSeconds: number
  status: 'running' | 'paused' | 'stopped'
  caseLabel?: string | null
  caseHref?: string | null
  clientLabel?: string | null
}

export type TimeTrackingLink = { kind?: 'case' | 'client'; caseId: string | null; clientId: string | null; label: string; detail: string }

export type TimeTrackingToday = {
  minuti: number
  voci: number
  href: string
  ultime: Array<{ descrizione: string; minuti: number; fascicolo: string | null; cliente: string | null }>
}

export type TimeTrackingSaved = { minutes: number; description: string; caseLabel: string | null; href: string }

export type TimeTrackingPayload = {
  ok: boolean
  timer: TimeTrackingTimer | null
  timeEntry?: { id: string; href: string } | null
  today?: TimeTrackingToday
  recent?: TimeTrackingLink[]
  saved?: TimeTrackingSaved | null
  message?: string
}

export type TopbarCreateContext = {
  contextType: 'global' | 'case' | 'client' | 'matter'
  contextId: string | null
}

export type TopbarCreateAction = {
  id: string
  label: string
  description: string
  icon: string
  href: string
  requiresPermission: string | null
}
