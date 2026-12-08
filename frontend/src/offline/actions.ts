/**
 * 信息源动作的统一入口：在线时直接请求服务端并展示回执消息；
 * 遇到网络层失败时把意图写入离线队列，联网后由 flushQueue 提交。
 *
 * 关键安全边界：离线点击只会“排队”，不会在本地把行改成已领取/已核对；
 * 队列提交时服务端仍会做冲突、撤回、领取人校验。
 */
import {
  claimSourceApi,
  completeOriginalApi,
  releaseClaimApi,
  type Actor,
} from '@/api/source-revisit'
import {
  enqueueIntent,
  notify,
  notifySourceChanged,
  type SourceActionKind,
} from './session'

export function isNetworkError(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error ?? '')
  return /接口请求失败|Failed to fetch|NetworkError|network error|Load failed|ERR_INTERNET|ERR_NETWORK|fetch failed/i.test(
    message,
  )
}

export async function runSourceAction(
  kind: SourceActionKind,
  sourceId: number,
  actor: Actor,
  extra: { base_revision?: number; note?: string } = {},
): Promise<void> {
  try {
    let result
    if (kind === 'claim') {
      result = await claimSourceApi(sourceId, {
        ...actor,
        base_revision: extra.base_revision,
        note: extra.note,
      })
    } else if (kind === 'complete') {
      result = await completeOriginalApi(sourceId, { ...actor })
    } else {
      result = await releaseClaimApi(sourceId, { ...actor, reason: extra.note })
    }

    if (!result.ok) {
      // 服务端业务拒绝（冲突/撤回/非领取人/已完成）：消息本身就是最新回执结论。
      notify(result.message || '操作未被服务端接受，请查看回执', 'error')
      notifySourceChanged()
      return
    }
    notify(result.message || '操作已完成，回执已生成', 'success')
    notifySourceChanged()
  } catch (error) {
    if (isNetworkError(error)) {
      enqueueIntent({
        kind,
        sourceId,
        operator_id: actor.operator_id ?? 'duty',
        operator: actor.operator ?? '值班员',
        note: extra.note,
        base_revision: extra.base_revision,
      })
      notify(
        '当前无法连接来源服务：该动作已记入离线待办，重新联网核对后自动提交；'
        + '本地缓存只用于回看，不会作为签收或批准凭据。',
        'info',
      )
    } else {
      notify(error instanceof Error ? error.message : '操作失败', 'error')
    }
  }
}
