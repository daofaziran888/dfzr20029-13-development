<template>
  <section class="revisit-panel" data-testid="revisit-panel" aria-label="离线回看与返访清单">
    <div class="revisit-head">
      <div class="revisit-title">
        <h3>离线回看 · 返访清单</h3>
        <p>
          历史读取按<b>原筛选</b>与<b>读取时点</b>留存；从预警事件回到来源清单时，
          可据此判断哪些内容已经核实。缓存只供回看，<b>不作为重新签收或批准的凭据</b>。
        </p>
      </div>
      <div class="revisit-controls">
        <span
          class="conn-badge"
          :data-state="linkOk ? 'online' : 'offline'"
          data-testid="connection-state"
        >
          {{ linkOk ? '● 已联网' : '○ 离线回看' }}
        </span>
        <label class="officer-pick" data-testid="officer-field">
          <span>当前值班员</span>
          <select v-model="officerModel" data-testid="officer-switch" aria-label="切换当前值班员">
            <option
              v-for="officer in officerOptions"
              :key="officer.id"
              :value="officer.id"
              :label="officer.name"
              :data-testid="`officer-option-${officer.id}`"
            >
              {{ officer.name }}
            </option>
          </select>
          <em class="officer-role" data-testid="current-officer-role">{{ currentOfficer.role || '' }}</em>
        </label>
        <button
          type="button"
          class="btn primary"
          data-testid="panel-reconnect"
          @click="requestReconnect"
        >
          重新联网核对
        </button>
      </div>
    </div>

    <div class="revisit-grid">
      <!-- 左列：历史读取同步来的返访列表 + 离线队列 -->
      <div class="revisit-col">
        <h4>返访列表 · 历史读取同步 <span class="count-pill" data-testid="read-session-count">{{ sessions.length }}</span></h4>
        <p class="hint">打开某次历史快照只是回看，不会产生提交或签收。</p>
        <ul class="session-list" data-testid="revisit-read-list">
          <li
            v-for="session in sessions"
            :key="session.sid"
            class="session-item"
            :class="{ active: previewSid === session.sid }"
            :data-testid="`read-session-${session.sid}`"
          >
            <button
              type="button"
              class="session-main"
              :data-testid="`view-session-${session.sid}`"
              @click="viewSession(session.sid)"
            >
              <span class="session-label">{{ session.label }}</span>
              <span class="session-time" data-testid="session-read-at">{{ session.readAtText }}</span>
              <span class="session-meta">{{ session.total }} 条 · 原编号 {{ session.items.map((r) => r.id).join('、') }}</span>
            </button>
            <span v-if="previewSid === session.sid" class="previewing" data-testid="previewing-tag">正在回看</span>
          </li>
          <li v-if="!sessions.length" class="empty-mini" data-testid="read-list-empty">
            还没有成功读取过的历史快照；联网打开来源列表后会自动同步到这里。
          </li>
        </ul>
        <button
          v-if="previewSid"
          type="button"
          class="btn ghost small"
          data-testid="exit-preview"
          @click="exitPreview"
        >
          返回当前查询结果
        </button>

        <div v-if="queue.length" class="queue-box" data-testid="offline-queue">
          <h4>离线待提交动作（{{ queue.filter((q) => q.status === 'queued').length }} 待联网）</h4>
          <ul class="queue-list">
            <li
              v-for="item in queue"
              :key="item.qid"
              class="queue-item"
              :data-testid="`queue-item-${item.qid}`"
              :data-status="item.status"
            >
              <span class="queue-head">{{ item.operator }} · {{ kindLabel(item.kind) }} · 来源 #{{ item.sourceId }}</span>
              <span class="queue-time">{{ item.at }} · {{ queueStatusText(item.status) }}</span>
              <span v-if="item.message" class="queue-msg">{{ item.message }}</span>
            </li>
          </ul>
          <button type="button" class="btn ghost small" data-testid="clear-queue" @click="clearFinishedQueue">
            清空已处理记录
          </button>
        </div>
      </div>

      <!-- 右列：待核对来源、签收入口、新来源入口、回执 -->
      <div class="revisit-col wide">
        <h4>待确认来源 · 签收入口与最新回执</h4>
        <div class="entry-list" data-testid="revisit-entries">
          <article
            v-for="entry in entrySources"
            :key="`entry-${entry.id}`"
            class="source-entry"
            :data-testid="`source-entry-${entry.id}`"
            :data-status="String(entry.status)"
          >
            <header class="entry-head">
              <strong class="entry-name">#{{ entry.id }} {{ String(entry['源名称'] ?? '') }}</strong>
              <span class="status-pill" :data-testid="`entry-status-${entry.id}`">{{ entry.status }}</span>
              <span class="check-state" :data-testid="`check-state-${entry.id}`">
                {{ entry.check_state || localCheckState(entry) }}
              </span>
            </header>

            <p
              v-for="warning in entry.warnings ?? []"
              :key="warning"
              class="warn-line"
              data-testid="entry-warning"
            >
              ⚠ {{ warning }}
            </p>

            <!-- 原签收入口：有效领取 -->
            <div
              v-if="entry.active_claim && entry.active_claim.status === '已领取'"
              class="claim-box"
              data-testid="original-claim-entry"
              :data-source-id="entry.id"
            >
              <div class="box-title">原签收入口（领取时的旧材料 v{{ entry.active_claim.base_revision }}）</div>
              <div class="claim-line">
                {{ entry.active_claim.operator }} 于 {{ entry.active_claim.claimed_at }} 领取；
                旧材料：{{ entry.active_claim.base_material || '—' }}
              </div>
              <div class="entry-actions">
                <button
                  type="button"
                  class="btn primary small"
                  :data-testid="`entry-complete-${entry.id}`"
                  :disabled="busyId === entry.id"
                  @click="act(entry, 'complete')"
                >
                  凭旧材料完成一次原核对
                </button>
                <button
                  type="button"
                  class="btn small"
                  :data-testid="`entry-release-${entry.id}`"
                  :disabled="busyId === entry.id"
                  @click="act(entry, 'release')"
                >
                  退回原领取，等待更正后接手
                </button>
              </div>
            </div>

            <!-- 原签收入口：最近一次已终结领取 -->
            <div
              v-else-if="lastClaim(entry)"
              class="claim-box finished"
              data-testid="original-claim-entry-finished"
              :data-source-id="entry.id"
            >
              <div class="box-title">原签收入口 · 最近领取记录</div>
              <div class="claim-line">
                {{ lastClaim(entry)!.operator }} · {{ lastClaim(entry)!.status }}
                <template v-if="lastClaim(entry)!.result">（{{ lastClaim(entry)!.result }}）</template>
              </div>
            </div>

            <!-- 新来源入口：更正材料版本 -->
            <div
              v-if="latestRevision(entry)"
              class="revision-box"
              data-testid="new-source-entry"
              :data-source-id="entry.id"
              :data-revision="latestRevision(entry)!.revision"
            >
              <div class="box-title">新来源入口 · 可核新材料 v{{ latestRevision(entry)!.revision }}</div>
              <div class="revision-material" data-testid="new-material-text">
                {{ latestRevision(entry)!.material }}
                <a
                  v-if="latestRevision(entry)!.material_url"
                  :href="latestRevision(entry)!.material_url"
                  target="_blank"
                  rel="noreferrer"
                  class="material-link"
                >
                  核验链接
                </a>
              </div>
              <div class="entry-actions">
                <button
                  type="button"
                  class="btn primary small"
                  :data-testid="`entry-claim-new-${entry.id}`"
                  :disabled="busyId === entry.id"
                  @click="act(entry, 'claim', latestRevision(entry)!.revision)"
                >
                  从新来源入口领取新材料
                </button>
                <button
                  type="button"
                  class="btn small"
                  :data-testid="`entry-history-${entry.id}`"
                  @click="openHistory(Number(entry.id))"
                >
                  查看回执
                </button>
              </div>
            </div>

            <!-- 无更正材料时的常规领取/回执 -->
            <div v-else class="entry-actions">
              <button
                v-if="entry.status !== '已撤回'"
                type="button"
                class="btn primary small"
                :data-testid="`entry-claim-${entry.id}`"
                :disabled="busyId === entry.id"
                @click="act(entry, 'claim')"
              >
                领取该来源
              </button>
              <span v-else class="withdrawn-hint">旧行已撤回，不能再次签收</span>
              <button
                type="button"
                class="btn small"
                :data-testid="`entry-history-plain-${entry.id}`"
                @click="openHistory(Number(entry.id))"
              >
                历史回执
              </button>
            </div>
          </article>
          <p v-if="!entrySources.length" class="empty-mini" data-testid="entries-empty">暂无来源记录。</p>
        </div>

        <h4 class="receipt-title">最新回执（哪个动作仍有效以回执为准）</h4>
        <ul class="receipt-list" data-testid="receipt-list">
          <li
            v-for="receipt in receipts"
            :key="receipt.receipt_id"
            class="receipt-item"
            :data-testid="`receipt-item-${receipt.receipt_id}`"
            :data-ok="String(receipt.ok)"
          >
            <span class="receipt-at">{{ receipt.at }}</span>
            <span class="receipt-action">{{ receipt.action }}</span>
            <span class="receipt-operator">{{ receipt.operator }}</span>
            <span class="receipt-msg">{{ receipt.message }}</span>
            <span class="receipt-valid" :class="receipt.ok ? 'valid' : 'invalid'">
              {{ receipt.ok ? '回执有效' : '被拒绝/已失效' }}
            </span>
          </li>
          <li v-if="!receipts.length" class="empty-mini" data-testid="receipt-empty">
            还没有签收、核对、更正或撤回回执。
          </li>
        </ul>
      </div>
    </div>

    <!-- 单条来源的历史 / 回执抽屉 -->
    <div
      v-if="drawerSourceId !== null"
      class="modal-backdrop"
      data-testid="history-drawer"
      @click.self="closeHistory"
    >
      <div class="modal drawer" role="dialog" aria-modal="true" aria-label="来源历史与回执">
        <header class="drawer-head">
          <h3>来源 #{{ drawerSourceId }} 历史与回执</h3>
          <button type="button" class="btn ghost" data-testid="drawer-close" @click="closeHistory">
            关闭
          </button>
        </header>
        <div v-if="historyData" class="drawer-body" data-testid="drawer-body">
          <p class="drawer-name">
            {{ String(historyData.source['源名称'] ?? '') }}
            · 当前状态 <b>{{ historyData.source.status }}</b>
            · 材料版本 v{{ historyData.source.revision ?? 1 }}
          </p>
          <p v-if="drawerFromCache" class="drawer-cache-note" data-testid="drawer-cache-note">
            当前离线：以下为本地快照读取时点的领取与回执副本，仅供回看；联网后以服务端最新回执为准。
          </p>

          <section class="drawer-section">
            <h4>领取 / 签收记录</h4>
            <ul v-if="historyData.claims.length" class="drawer-list" data-testid="drawer-claims">
              <li v-for="claim in historyData.claims" :key="claim.claim_id" :data-testid="`drawer-claim-${claim.claim_id}`">
                <span>{{ claim.claim_id }} · {{ claim.operator }}（{{ claim.operator_id }}）· {{ claim.status }}</span>
                <span>{{ claim.claimed_at }} 领取，依据材料 v{{ claim.base_revision }}</span>
                <span v-if="claim.result">{{ claim.result }}</span>
              </li>
            </ul>
            <p v-else class="empty-mini">无领取记录；浏览不产生领取资格。</p>
          </section>

          <section class="drawer-section">
            <h4>更正与可核新材料</h4>
            <ul v-if="historyData.revisions.length" class="drawer-list" data-testid="drawer-revisions">
              <li v-for="rev in historyData.revisions" :key="rev.revision" :data-testid="`drawer-revision-v${rev.revision}`">
                <span>v{{ rev.revision }} · {{ rev.corrected_at || '' }} · {{ rev.note || '' }}</span>
                <span class="drawer-material">{{ rev.material }}</span>
                <a v-if="rev.material_url" :href="rev.material_url" target="_blank" rel="noreferrer">核验链接</a>
              </li>
            </ul>
            <p v-else class="empty-mini">暂无更正材料。</p>
          </section>

          <section class="drawer-section">
            <h4>回执流水</h4>
            <ul class="drawer-list" data-testid="drawer-receipts">
              <li
                v-for="receipt in historyData.receipts"
                :key="receipt.receipt_id"
                :data-testid="`drawer-receipt-${receipt.receipt_id}`"
              >
                <span>{{ receipt.at }} · {{ receipt.action }} · {{ receipt.operator }}</span>
                <span :class="receipt.ok ? 'receipt-ok' : 'receipt-bad'">{{ receipt.message }}</span>
              </li>
            </ul>
            <p v-if="!historyData.receipts.length" class="empty-mini">暂无回执。</p>
          </section>

          <div class="drawer-actions">
            <button
              v-if="historyData.active_claim && historyData.active_claim.status === '已领取'
                && (historyData.active_claim.operator_id === currentOfficer.id
                  || historyData.active_claim.operator === currentOfficer.name)"
              type="button"
              class="btn primary"
              data-testid="drawer-complete"
              @click="act(historyData.source, 'complete')"
            >
              完成原核对
            </button>
            <button
              v-if="historyData.active_claim && historyData.active_claim.status === '已领取'
                && (historyData.active_claim.operator_id === currentOfficer.id
                  || historyData.active_claim.operator === currentOfficer.name)"
              type="button"
              class="btn"
              data-testid="drawer-release"
              @click="act(historyData.source, 'release')"
            >
              退回领取
            </button>
            <button
              v-if="!historyData.active_claim && historyData.source.status !== '已撤回'"
              type="button"
              class="btn primary"
              data-testid="drawer-claim"
              @click="act(historyData.source, 'claim', Number(historyData.source.revision ?? 1))"
            >
              以当前值班员身份领取
            </button>
          </div>
        </div>
        <p v-else class="drawer-loading" data-testid="drawer-loading">正在读取历史与回执…</p>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import {
  fetchRevisitSummary,
  fetchSourceHistory,
  type Receipt,
  type RevisitSummary,
  type SourceHistory,
  type SourceRow,
} from '@/api/source-revisit'
import {
  clearFinishedQueue,
  closeHistory,
  currentOfficer,
  drawerSourceId,
  linkOk,
  officerId,
  officers,
  openHistory,
  previewSid,
  queue,
  setOfficer,
  setOfficers,
  setPreviewSid,
  sourceTick,
  type SourceActionKind,
} from '@/offline/session'
import { sessionsFor, type ReadSession } from '@/offline/read-cache'
import { runSourceAction } from '@/offline/actions'

const sessions = ref<ReadSession[]>([])
const summary = ref<RevisitSummary | null>(null)
const historyData = ref<SourceHistory | null>(null)
const drawerFromCache = ref(false)
const busyId = ref<number | null>(null)

const officerOptions = computed(() => officers.value)
const officerModel = computed<string>({
  get: () => officerId.value,
  set: (value) => setOfficer(value),
})

function refreshSessions() {
  sessions.value = sessionsFor('source')
}

async function loadSummary() {
  try {
    const data = await fetchRevisitSummary()
    summary.value = data
    setOfficers(data.officers)
  } catch {
    // 离线时保留 null，入口与回执改由本地快照派生。
    summary.value = null
  }
}

async function loadDrawer(sourceId: number) {
  historyData.value = null
  drawerFromCache.value = false
  try {
    historyData.value = await fetchSourceHistory(sourceId)
  } catch {
    // 离线时服务端历史读不到：用最近本地快照里内嵌的领取/回执副本兜底，
    // 并明确这是读取时点的缓存，不是新的服务端结论。
    const cached = sessions.value
      .flatMap((session) => session.items)
      .find((item) => Number(item.id) === sourceId) as SourceRow | undefined
    if (cached) {
      drawerFromCache.value = true
      historyData.value = {
        source: cached,
        claims: cached.claims ?? (cached.active_claim ? [cached.active_claim] : []),
        revisions: cached.revisions ?? [],
        receipts: cached.receipts ?? [],
        active_claim: cached.active_claim ?? null,
      }
    }
  }
}

const fallbackSession = computed<ReadSession | null>(() => sessions.value[0] ?? null)

const entrySources = computed<SourceRow[]>(() => {
  if (summary.value?.sources?.length) return summary.value.sources
  return (fallbackSession.value?.items ?? []) as unknown as SourceRow[]
})

const receipts = computed<Receipt[]>(() => {
  if (summary.value?.receipts?.length) return summary.value.receipts
  const collected: Receipt[] = []
  for (const row of entrySources.value) {
    if (Array.isArray(row.receipts)) collected.push(...row.receipts)
  }
  return collected.sort((a, b) => String(b.at).localeCompare(String(a.at)))
})

function localCheckState(row: SourceRow): string {
  const claim = row.active_claim
  if (row.status === '已撤回') return '已撤回（缓存快照）'
  if (claim && claim.status === '已领取') {
    return `缓存副本：已被${claim.operator}领取（v${claim.base_revision}，读取时点状态）`
  }
  if (Array.isArray(row.claims) && row.claims.length) {
    const last = row.claims[row.claims.length - 1]
    return `缓存副本：最近领取${last.operator}·${last.status}`
  }
  return '缓存副本：未领取/未核对'
}

function lastClaim(row: SourceRow) {
  const list = row.claims ?? []
  return list.length ? list[list.length - 1] : null
}

function latestRevision(row: SourceRow) {
  const list = row.revisions ?? []
  if (!list.length) return null
  return [...list].sort((a, b) => b.revision - a.revision)[0]
}

function kindLabel(kind: SourceActionKind): string {
  if (kind === 'claim') return '领取'
  if (kind === 'complete') return '完成原核对'
  return '退回领取'
}

function queueStatusText(status: string): string {
  if (status === 'queued') return '待联网提交'
  if (status === 'done') return '已提交并生成回执'
  return '被服务端拒绝/失效，见消息'
}

function viewSession(sid: string) {
  setPreviewSid(sid)
}

function exitPreview() {
  setPreviewSid(null)
}

function requestReconnect() {
  window.dispatchEvent(new CustomEvent('wb:reconnect-request'))
}

async function act(entry: SourceRow, kind: SourceActionKind, revision?: number) {
  if (busyId.value !== null) return
  busyId.value = Number(entry.id)
  try {
    await runSourceAction(
      kind,
      Number(entry.id),
      { operator_id: currentOfficer.value.id, operator: currentOfficer.value.name },
      kind === 'claim' ? { base_revision: revision ?? Number(entry.revision ?? 1) } : {},
    )
    if (drawerSourceId.value === Number(entry.id)) await loadDrawer(Number(entry.id))
  } finally {
    busyId.value = null
  }
}

function onMutated() {
  void loadSummary()
  refreshSessions()
  if (drawerSourceId.value !== null) void loadDrawer(drawerSourceId.value)
}

function onReadRecorded() {
  refreshSessions()
}

watch(sourceTick, () => {
  void loadSummary()
})

watch(drawerSourceId, (id) => {
  if (id !== null) void loadDrawer(id)
  else historyData.value = null
})

onMounted(() => {
  refreshSessions()
  void loadSummary()
  window.addEventListener('wb:source-mutated', onMutated)
  window.addEventListener('wb:read-recorded', onReadRecorded)
})

onBeforeUnmount(() => {
  window.removeEventListener('wb:source-mutated', onMutated)
  window.removeEventListener('wb:read-recorded', onReadRecorded)
})
</script>

<style scoped>
.revisit-panel {
  background: #fff;
  border: 1px solid var(--border, #cfdbd5);
  border-radius: 12px;
  padding: 16px 18px;
  margin: 18px 0;
  box-shadow: 0 1px 2px rgb(25 46 39 / 4%);
}
.revisit-head {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: flex-start;
  flex-wrap: wrap;
  border-bottom: 1px solid #e6ede7;
  padding-bottom: 12px;
}
.revisit-title h3 {
  margin: 0 0 6px;
  font-size: 18px;
  color: #163e32;
}
.revisit-title p {
  margin: 0;
  font-size: 12.5px;
  color: #50665e;
  max-width: 760px;
  line-height: 1.7;
}
.revisit-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.conn-badge {
  font-size: 12.5px;
  font-weight: 700;
  border-radius: 999px;
  padding: 5px 12px;
  white-space: nowrap;
}
.conn-badge[data-state='online'] {
  background: #e3f2e8;
  color: #175849;
}
.conn-badge[data-state='offline'] {
  background: #fdf3d8;
  color: #8a6d1f;
}
.officer-pick {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 12px;
  color: #50665e;
}
.officer-pick select {
  font: inherit;
  padding: 6px 8px;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  background: #fff;
  min-width: 132px;
}
.officer-role {
  font-style: normal;
  font-size: 11px;
  color: #7a8d84;
  max-width: 200px;
}
.revisit-grid {
  display: grid;
  grid-template-columns: minmax(280px, 380px) 1fr;
  gap: 18px;
  margin-top: 14px;
}
@media (max-width: 1100px) {
  .revisit-grid {
    grid-template-columns: 1fr;
  }
}
.revisit-col h4 {
  margin: 6px 0 8px;
  font-size: 14px;
  color: #344e40;
  display: flex;
  align-items: center;
  gap: 8px;
}
.count-pill {
  background: #e6ede7;
  color: #163e32;
  border-radius: 999px;
  font-size: 11px;
  padding: 1px 8px;
}
.hint {
  font-size: 12px;
  color: #7a8d84;
  margin: 0 0 8px;
}
.session-list,
.receipt-list,
.queue-list,
.drawer-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.session-item {
  border: 1px solid #dce5df;
  border-radius: 8px;
  margin-bottom: 8px;
  overflow: hidden;
  background: #fbfcfb;
}
.session-item.active {
  border-color: #175849;
  box-shadow: 0 0 0 2px rgb(23 88 73 / 12%);
}
.session-main {
  display: flex;
  flex-direction: column;
  gap: 3px;
  width: 100%;
  text-align: left;
  background: none;
  border: 0;
  padding: 9px 12px;
  cursor: pointer;
  font: inherit;
}
.session-label {
  font-weight: 700;
  font-size: 13px;
  color: #192e27;
}
.session-time {
  font-family: 'IBM Plex Mono', monospace;
  font-size: 12px;
  color: #8a6d1f;
}
.session-meta {
  font-size: 12px;
  color: #50665e;
}
.previewing {
  display: inline-block;
  font-size: 11px;
  background: #175849;
  color: #fff;
  padding: 1px 8px;
  border-radius: 999px;
  margin: 0 12px 8px;
}
.empty-mini {
  font-size: 12.5px;
  color: #7a8d84;
  padding: 8px 2px;
  line-height: 1.7;
}
.btn.small {
  min-height: 32px;
  padding: 4px 10px;
  font-size: 12.5px;
}
.queue-box {
  margin-top: 14px;
  border-top: 1px dashed #cfdbd5;
  padding-top: 10px;
}
.queue-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  border-left: 3px solid #c9a227;
  background: #fdf9ec;
  border-radius: 0 6px 6px 0;
  padding: 6px 10px;
  margin-bottom: 6px;
  font-size: 12px;
}
.queue-item[data-status='done'] {
  border-left-color: #22c55e;
  background: #f0f9f2;
}
.queue-item[data-status='failed'] {
  border-left-color: #b42318;
  background: #fdecea;
}
.queue-head {
  font-weight: 700;
  color: #192e27;
}
.queue-time {
  color: #7a8d84;
  font-family: 'IBM Plex Mono', monospace;
  font-size: 11px;
}
.queue-msg {
  color: #50665e;
  line-height: 1.6;
}
.entry-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.source-entry {
  border: 1px solid #dce5df;
  border-radius: 10px;
  padding: 10px 12px;
  background: #fbfcfb;
}
.source-entry[data-status='已撤回'] {
  background: #faf3f2;
  border-color: #e6c9c5;
}
.entry-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.entry-name {
  font-size: 14px;
  color: #192e27;
}
.status-pill {
  font-size: 11.5px;
  border-radius: 999px;
  padding: 1px 9px;
  background: #e6ede7;
  color: #344e40;
  white-space: nowrap;
}
.source-entry[data-status='待确认'] .status-pill {
  background: #fdf3d8;
  color: #8a6d1f;
}
.source-entry[data-status='已撤回'] .status-pill {
  background: #fdecea;
  color: #b42318;
}
.source-entry[data-status='已确认'] .status-pill {
  background: #e3f2e8;
  color: #175849;
}
.check-state {
  font-size: 12px;
  color: #50665e;
}
.warn-line {
  margin: 6px 0 0;
  font-size: 12px;
  color: #8a6d1f;
  line-height: 1.6;
}
.claim-box,
.revision-box {
  margin-top: 8px;
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 12.5px;
  line-height: 1.7;
}
.claim-box {
  background: #eef5f0;
  border: 1px solid #cfe0d6;
}
.claim-box.finished {
  background: #f4f6f4;
  border-color: #dde5df;
}
.revision-box {
  background: #f3f7fb;
  border: 1px solid #cfdde8;
}
.box-title {
  font-weight: 700;
  color: #163e32;
  margin-bottom: 2px;
}
.revision-material {
  color: #1f3a4d;
  word-break: break-word;
}
.material-link {
  margin-left: 8px;
  color: #1f6feb;
}
.entry-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 8px;
  align-items: center;
}
.withdrawn-hint {
  font-size: 12.5px;
  color: #b42318;
  font-weight: 700;
}
.receipt-title {
  margin-top: 18px;
}
.receipt-item {
  display: grid;
  grid-template-columns: 140px 96px 64px 1fr auto;
  gap: 8px;
  align-items: baseline;
  border-bottom: 1px solid #eef2ef;
  padding: 7px 2px;
  font-size: 12px;
}
@media (max-width: 900px) {
  .receipt-item {
    grid-template-columns: 1fr;
    gap: 2px;
  }
}
.receipt-at {
  font-family: 'IBM Plex Mono', monospace;
  color: #7a8d84;
  font-size: 11.5px;
}
.receipt-action {
  font-weight: 700;
  color: #344e40;
}
.receipt-operator {
  color: #50665e;
}
.receipt-msg {
  color: #41564d;
  line-height: 1.6;
}
.receipt-valid {
  font-size: 11px;
  white-space: nowrap;
  border-radius: 999px;
  padding: 1px 8px;
}
.receipt-valid.valid {
  background: #e3f2e8;
  color: #175849;
}
.receipt-valid.invalid {
  background: #fdecea;
  color: #b42318;
}
.drawer {
  width: min(720px, 100%);
  max-height: 88vh;
  overflow: auto;
}
.drawer-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
}
.drawer-head h3 {
  margin: 0;
  font-size: 18px;
}
.drawer-name {
  font-size: 13px;
  color: #50665e;
  margin: 0 0 12px;
}
.drawer-cache-note {
  font-size: 12px;
  color: #8a6d1f;
  background: #fdf3d8;
  border: 1px solid #e3c97a;
  border-radius: 8px;
  padding: 7px 10px;
  margin: 0 0 12px;
  line-height: 1.6;
}
.drawer-section {
  margin-bottom: 14px;
}
.drawer-section h4 {
  margin: 0 0 6px;
  font-size: 13.5px;
  color: #344e40;
  border-left: 3px solid #175849;
  padding-left: 8px;
}
.drawer-list li {
  border: 1px solid #e2e9e4;
  border-radius: 8px;
  padding: 7px 10px;
  margin-bottom: 6px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 12.5px;
  line-height: 1.6;
}
.drawer-material {
  color: #1f3a4d;
}
.receipt-ok {
  color: #175849;
}
.receipt-bad {
  color: #b42318;
}
.drawer-actions {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  border-top: 1px solid #e6ede7;
  padding-top: 12px;
  margin-top: 6px;
}
.drawer-loading {
  color: #7a8d84;
  font-size: 13px;
}
</style>
