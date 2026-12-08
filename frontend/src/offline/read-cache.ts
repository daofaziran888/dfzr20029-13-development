/**
 * 离线回看的本地读取快照。
 *
 * 每一次成功的来源列表读取都会按“模块 + 归一化筛选”留存一条 ReadSession，
 * 其中包含读取时点、原筛选描述和当时的行数据。断网后：
 * - 已读过的筛选可以命中最近一条快照，按原筛选与读取时点回看；
 * - 从未读过的筛选没有任何快照可借用；
 * - 这些快照同时就是“返访列表”的数据源。
 *
 * 注意：这里只存读取结果，不存任何批准/签收凭据；签收状态以服务端
 * 持久记录与回执为准，缓存里的 claim 字段只是读取时点的副本。
 */
import type { EntryRow } from '@/data/types'

export type FilterMap = Record<string, string>

export type ReadSession = {
  sid: string
  module: string
  /** 归一化筛选的稳定 key，空筛选为 '' */
  key: string
  filters: FilterMap
  /** 给值班员看的原筛选描述 */
  label: string
  readAtMs: number
  readAtText: string
  total: number
  items: EntryRow[]
}

const STORAGE_KEY = 'wb.read-sessions.v1'
const MAX_SESSIONS_PER_MODULE = 40

/** localStorage 不可用时退化为内存存储，保证页面功能不崩。 */
const memoryStore: Record<string, ReadSession[]> = {}

function safeParse(raw: string | null): Record<string, ReadSession[]> {
  if (!raw) return {}
  try {
    const parsed = JSON.parse(raw) as Record<string, ReadSession[]>
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

function readAll(): Record<string, ReadSession[]> {
  try {
    return safeParse(localStorage.getItem(STORAGE_KEY))
  } catch {
    return memoryStore
  }
}

function writeAll(data: Record<string, ReadSession[]>): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(data))
  } catch {
    // 配额已满或隐私模式：至少保留本次会话内存副本。
    for (const [key, value] of Object.entries(data)) memoryStore[key] = value
  }
}

/** 去掉空白与空值，并按字段名排序，保证同一筛选只有一个 key。 */
export function normalizeFilters(filters: FilterMap | undefined | null): FilterMap {
  const out: FilterMap = {}
  for (const [rawKey, rawValue] of Object.entries(filters ?? {})) {
    const key = rawKey.trim()
    const value = String(rawValue ?? '').trim()
    if (key && value) out[key] = value
  }
  return out
}

export function filterKey(filters: FilterMap | undefined | null): string {
  return Object.entries(normalizeFilters(filters))
    .sort(([a], [b]) => a.localeCompare(b, 'zh-Hans-CN'))
    .map(([key, value]) => `${key}=${value}`)
    .join('&')
}

export function filterLabel(filters: FilterMap | undefined | null): string {
  const entries = Object.entries(normalizeFilters(filters))
  if (!entries.length) return '全部来源（无筛选）'
  return entries.map(([key, value]) => `${key}=${value}`).join('，')
}

export function formatReadTime(ms: number): string {
  const d = new Date(ms)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} `
    + `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

let sessionSeq = 0
export function createSessionId(): string {
  sessionSeq += 1
  return `read-${Date.now().toString(36)}-${sessionSeq}-${Math.random().toString(36).slice(2, 6)}`
}

/** 记录一次成功读取；返回写入的会话。 */
export function recordRead(
  module: string,
  filters: FilterMap,
  payload: { items: EntryRow[]; total: number },
  readAtMs: number = Date.now(),
): ReadSession {
  const normalized = normalizeFilters(filters)
  const session: ReadSession = {
    sid: createSessionId(),
    module,
    key: filterKey(normalized),
    filters: normalized,
    label: filterLabel(normalized),
    readAtMs,
    readAtText: formatReadTime(readAtMs),
    total: payload.total,
    items: payload.items,
  }
  const all = readAll()
  const list = all[module] ?? []
  list.unshift(session)
  all[module] = list.slice(0, MAX_SESSIONS_PER_MODULE)
  writeAll(all)
  return session
}

/** 某模块的全部历史读取会话，最新在前。 */
export function sessionsFor(module: string): ReadSession[] {
  const list = readAll()[module] ?? []
  return [...list].sort((a, b) => b.readAtMs - a.readAtMs)
}

/** 命中某筛选的最近一条快照；从未读过该筛选时返回 null（不得借用其他筛选）。 */
export function latestFor(module: string, key: string): ReadSession | null {
  return sessionsFor(module).find((session) => session.key === key) ?? null
}

export function getSession(sid: string): ReadSession | null {
  for (const list of Object.values(readAll())) {
    const found = list.find((session) => session.sid === sid)
    if (found) return found
  }
  return null
}

/** 读取每个模块最近使用的筛选（用于跨导航返回原筛选）。 */
const LAST_FILTERS_PREFIX = 'wb.last-filters.v1.'
export function saveLastFilters(module: string, filters: FilterMap): void {
  try {
    localStorage.setItem(LAST_FILTERS_PREFIX + module, JSON.stringify(normalizeFilters(filters)))
  } catch {
    /* 忽略持久化失败 */
  }
}

export function loadLastFilters(module: string): FilterMap {
  try {
    const raw = localStorage.getItem(LAST_FILTERS_PREFIX + module)
    return raw ? normalizeFilters(JSON.parse(raw) as FilterMap) : {}
  } catch {
    return {}
  }
}
