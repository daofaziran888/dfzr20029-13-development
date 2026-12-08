/**
 * 信息源离线回看的共享会话状态：当前值班员、链路状态、全局提示、
 * 历史抽屉目标、快照预览、以及离线动作队列。
 *
 * 身份只是“以谁的名义发请求”，不是权限凭据：服务端按持久化领取记录
 * 校验领取人/冲突/撤回；离线缓存不会为任何人补发办理资格。
 */
import { computed, reactive, ref } from 'vue'

import {
  claimSourceApi,
  completeOriginalApi,
  releaseClaimApi,
  type Officer,
} from '@/api/source-revisit'

export const DEFAULT_OFFICERS: Officer[] = [
  { id: 'jia', name: '甲', role: '值班员 · 来源甲原领取人' },
  { id: 'yi', name: '乙', role: '值班员 · 浏览后接手' },
  { id: 'zhangming', name: '张明', role: '信息源负责人' },
  { id: 'lihua', name: '李华', role: '信息源负责人' },
  { id: 'wangfang', name: '王芳', role: '信息源负责人' },
  { id: 'zhaolei', name: '赵磊', role: '信息源负责人' },
  { id: 'chenjing', name: '陈静', role: '信息源负责人' },
]

const OFFICER_KEY = 'wb.source.officer.v1'
const QUEUE_KEY = 'wb.source.queue.v1'

function loadOfficerId(): string {
  try {
    return localStorage.getItem(OFFICER_KEY) || 'jia'
  } catch {
    return 'jia'
  }
}

export const officerId = ref<string>(loadOfficerId())
export const officers = ref<Officer[]>(DEFAULT_OFFICERS)

export const currentOfficer = computed<Officer>(
  () => officers.value.find((item) => item.id === officerId.value)
    ?? DEFAULT_OFFICERS.find((item) => item.id === officerId.value)
    ?? DEFAULT_OFFICERS[0],
)

export function setOfficer(id: string): void {
  officerId.value = id
  try {
    localStorage.setItem(OFFICER_KEY, id)
  } catch {
    /* 隐私模式下仅本次会话生效 */
  }
}

export function setOfficers(list: Officer[]): void {
  if (Array.isArray(list) && list.length) officers.value = list
}

/** 最近一次列表/请求是否可达；用于徽标，不用于决定是否信任缓存。 */
export const linkOk = ref<boolean>(typeof navigator === 'undefined' ? true : navigator.onLine)

export function setLinkOk(ok: boolean): void {
  linkOk.value = ok
}

/** 信息源领域数据刷新节拍：面板 watch 它重新拉取汇总。 */
export const sourceTick = ref(0)

export function notifySourceChanged(): void {
  sourceTick.value += 1
  try {
    window.dispatchEvent(new CustomEvent('wb:source-mutated'))
  } catch {
    /* 非浏览器环境忽略 */
  }
}

/** 历史/回执抽屉当前查看的来源 id。 */
export const drawerSourceId = ref<number | null>(null)
export function openHistory(sourceId: number): void {
  drawerSourceId.value = sourceId
}
export function closeHistory(): void {
  drawerSourceId.value = null
}

/** 返访列表中正在回看的历史会话 sid；null 表示跟随当前查询结果。 */
export const previewSid = ref<string | null>(null)
export function setPreviewSid(sid: string | null): void {
  previewSid.value = sid
}

// ---------------------------------------------------------------- 全局提示
export type NoticeKind = 'info' | 'success' | 'error'
export const notice = ref<{ id: number; text: string; kind: NoticeKind } | null>(null)
let noticeTimer: ReturnType<typeof setTimeout> | null = null
let noticeSeq = 0

export function notify(text: string, kind: NoticeKind = 'info'): void {
  noticeSeq += 1
  notice.value = { id: noticeSeq, text, kind }
  if (noticeTimer) clearTimeout(noticeTimer)
  noticeTimer = setTimeout(() => {
    notice.value = null
  }, 8000)
}

// ---------------------------------------------------------------- 离线队列
export type SourceActionKind = 'claim' | 'complete' | 'release'

export type QueuedIntent = {
  qid: string
  kind: SourceActionKind
  sourceId: number
  operator_id: string
  operator: string
  note?: string
  base_revision?: number
  at: string
  status: 'queued' | 'done' | 'failed'
  message?: string
}

function loadQueue(): QueuedIntent[] {
  try {
    const raw = localStorage.getItem(QUEUE_KEY)
    const parsed = raw ? (JSON.parse(raw) as QueuedIntent[]) : []
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

export const queue = reactive<QueuedIntent[]>(loadQueue())

function persistQueue(): void {
  try {
    localStorage.setItem(QUEUE_KEY, JSON.stringify(queue))
  } catch {
    /* 忽略配额错误 */
  }
}

function nowText(): string {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} `
    + `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

export function enqueueIntent(
  intent: Omit<QueuedIntent, 'qid' | 'at' | 'status'>,
): QueuedIntent {
  const item: QueuedIntent = {
    ...intent,
    qid: `Q-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`,
    at: nowText(),
    status: 'queued',
  }
  queue.unshift(item)
  persistQueue()
  return item
}

export function clearFinishedQueue(): void {
  for (let i = queue.length - 1; i >= 0; i -= 1) {
    if (queue[i].status !== 'queued') queue.splice(i, 1)
  }
  persistQueue()
}

async function dispatchIntent(item: QueuedIntent): Promise<{ ok: boolean; message?: string; code?: string }> {
  const actor = { operator_id: item.operator_id, operator: item.operator }
  if (item.kind === 'claim') {
    return claimSourceApi(item.sourceId, { ...actor, note: item.note, base_revision: item.base_revision })
  }
  if (item.kind === 'complete') {
    return completeOriginalApi(item.sourceId, actor)
  }
  return releaseClaimApi(item.sourceId, { ...actor, reason: item.note })
}

/**
 * 重联网后按入队顺序提交离线动作。网络仍不可达时立即停止，
 * 保留剩余 queued 项；业务拒绝（冲突/撤回/非领取人）标记 failed 并保留
 * 服务端回执消息，绝不把本地队列或缓存当成已批准。
 * 并发调用复用同一次刷新，避免同一意图被重复提交。
 */
let flushInFlight: Promise<{ processed: number; failed: number }> | null = null

export function flushQueue(): Promise<{ processed: number; failed: number }> {
  if (flushInFlight) return flushInFlight
  flushInFlight = flushQueueOnce().finally(() => {
    flushInFlight = null
  })
  return flushInFlight
}

async function flushQueueOnce(): Promise<{ processed: number; failed: number }> {
  if (typeof navigator !== 'undefined' && !navigator.onLine) return { processed: 0, failed: 0 }
  let processed = 0
  let failed = 0
  let changed = false
  // 复制顺序，避免提交过程中数组变动。
  const pending = queue.filter((item) => item.status === 'queued')
  for (const item of pending) {
    try {
      const result = await dispatchIntent(item)
      if (!result.ok) {
        item.status = 'failed'
        item.message = result.message
        failed += 1
      } else {
        item.status = 'done'
        item.message = result.message
        processed += 1
      }
      changed = true
      persistQueue()
    } catch {
      // 仍是网络层失败：后面的动作也没有必要继续，等下次联网再试。
      break
    }
  }
  if (changed) notifySourceChanged()
  return { processed, failed }
}
