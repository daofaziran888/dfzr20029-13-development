/** 信息源离线回看 / 领取签收 / 更正回执的专用接口封装。 */
import { fetchJson, request } from './client'
import type { EntryRow } from '@/data/types'

export type Officer = { id: string; name: string; role?: string }

export type Receipt = {
  receipt_id: string
  at: string
  action: string
  operator: string
  source_id: number
  source_name: string
  revision: number
  claim_id?: string | null
  ok: boolean
  code?: string
  message: string
  scope?: string
  [key: string]: unknown
}

export type ClaimRecord = {
  claim_id: string
  operator_id: string
  operator: string
  note?: string
  claimed_at: string
  status: '已领取' | '已完成原核对' | '已退回' | '已失效' | string
  base_revision: number
  base_material?: string
  finished_at?: string | null
  result?: string
}

export type RevisionRecord = {
  revision: number
  corrected_at?: string
  note?: string
  material: string
  material_url?: string
  changes?: string[]
  operator?: string
  operator_id?: string
  based_on?: number
}

export type SourceRow = EntryRow & {
  revision?: number
  corrected?: boolean
  correction_of?: number
  correction_revision?: number
  active_claim?: ClaimRecord | null
  claims?: ClaimRecord[]
  revisions?: RevisionRecord[]
  receipts?: Receipt[]
  check_state?: string
  valid_actions?: string[]
  warnings?: string[]
  latest_receipt?: Receipt | null
}

export type RevisitSummary = {
  ok: boolean
  generated_at: string
  officers: Officer[]
  sources: SourceRow[]
  receipts: Receipt[]
}

export type SourceHistory = {
  source: SourceRow
  claims: ClaimRecord[]
  revisions: RevisionRecord[]
  receipts: Receipt[]
  active_claim: ClaimRecord | null
}

export type SourceActionResult = {
  ok: boolean
  code?: string
  message: string
  entry?: SourceRow | null
  claim?: ClaimRecord | null
  receipt?: Receipt | null
  revision?: RevisionRecord | null
  successor?: SourceRow | null
}

async function postJson<T>(path: string, body: Record<string, unknown>): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  if (!response.ok) {
    let detail = `接口返回 ${response.status}，操作未完成`
    try {
      const data = (await response.json()) as { detail?: string }
      if (typeof data.detail === 'string' && data.detail) detail = data.detail
    } catch {
      /* 非 JSON 错误体 */
    }
    throw new Error(detail)
  }
  return (await response.json()) as T
}

export function fetchOfficers(): Promise<{ items: Officer[] }> {
  return fetchJson<{ items: Officer[] }>('/api/source/officers')
}

export function fetchRevisitSummary(): Promise<RevisitSummary> {
  return fetchJson<RevisitSummary>('/api/source/revisit')
}

export function fetchSourceHistory(sourceId: number): Promise<SourceHistory> {
  return fetchJson<SourceHistory>(`/api/source/${sourceId}/history`)
}

export type Actor = { operator_id?: string; operator?: string }

export function claimSourceApi(
  sourceId: number,
  payload: Actor & { note?: string; base_revision?: number },
): Promise<SourceActionResult> {
  return postJson<SourceActionResult>(`/api/source/${sourceId}/claim`, payload)
}

export function completeOriginalApi(
  sourceId: number,
  payload: Actor & { claim_id?: string },
): Promise<SourceActionResult> {
  return postJson<SourceActionResult>(`/api/source/${sourceId}/claim/complete`, payload)
}

export function releaseClaimApi(
  sourceId: number,
  payload: Actor & { claim_id?: string; reason?: string },
): Promise<SourceActionResult> {
  return postJson<SourceActionResult>(`/api/source/${sourceId}/claim/release`, payload)
}

export function correctSourceApi(
  sourceId: number,
  payload: {
    material: string
    revision_note?: string
    material_url?: string
    changes?: string[]
    as_new_entry?: boolean
    new_name?: string
  } & Actor,
): Promise<SourceActionResult> {
  return postJson<SourceActionResult>(`/api/source/${sourceId}/correct`, payload)
}
