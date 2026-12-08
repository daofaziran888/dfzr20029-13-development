<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <SourceRevisitPanel v-if="meta.key === 'source'" />

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div
      v-if="bannerMode"
      class="offline-banner"
      :data-mode="bannerMode"
      data-testid="offline-banner"
      aria-live="polite"
    >
      <template v-if="bannerMode === 'miss'">
        <strong class="banner-title">离线 · 该筛选没有本地快照</strong>
        <span class="banner-text">
          筛选「<b data-testid="cache-filter-label">{{ bannerFilterLabel }}</b>」从未成功读取过，
          没有旧结果可借用，也不会复用其他筛选的缓存。
        </span>
        <button class="btn primary" data-testid="reconnect-button" type="button" @click="reload">
          重新读取
        </button>
      </template>
      <template v-else>
        <strong class="banner-title">离线回看</strong>
        <span v-if="bannerMode === 'preview'" class="banner-text">正在回看返访列表中的历史会话：</span>
        <span class="banner-text">
          原筛选「<b data-testid="cache-filter-label">{{ bannerFilterLabel }}</b>」
        </span>
        <span class="banner-text">
          读取时点 <b data-testid="cache-read-at">{{ displaySession?.readAtText ?? '—' }}</b>
        </span>
        <span class="banner-text">
          <b data-testid="cache-count">{{ displayRows.length }}</b> 条本地记录（保留原编号）
        </span>
        <span class="banner-warn">缓存仅供核对，不能作为重新签收或批准的凭据。</span>
        <button class="btn primary" data-testid="reconnect-button" type="button" @click="reload">
          重新联网核对
        </button>
      </template>
    </div>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in displayRows"
          :key="String(row.id)"
          :data-testid="`row-${row.id}`"
          :data-status="String(row.status)"
          :data-offline-cache="bannerMode ? '1' : '0'"
          :data-cached-at="displaySession?.readAtText ?? ''"
        >
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <SourceRowActions v-if="meta.key === 'source'" :row="row" />
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!displayRows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            <template v-if="bannerMode === 'miss'">
              离线状态下该筛选暂无本地快照；联网查询成功后会自动留存，供断网回看。
            </template>
            <template v-else>
              暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
            </template>
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ displayTotal }} 条{{ meta.name }}记录<template v-if="bannerMode">（本地快照）</template></span>
      <span v-if="errorMessage" class="error-text" data-testid="list-error">{{ errorMessage }}</span>
    </footer>

    <div
      v-if="meta.key === 'source' && notice"
      class="global-notice"
      :class="`notice-${notice.kind}`"
      data-testid="global-notice"
      :data-kind="notice.kind"
      role="status"
    >
      {{ notice.text }}
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'
import SourceRevisitPanel from '@/components/SourceRevisitPanel.vue'
import SourceRowActions from '@/components/SourceRowActions.vue'
import {
  filterKey,
  filterLabel,
  getSession,
  latestFor,
  loadLastFilters,
  normalizeFilters,
  recordRead,
  saveLastFilters,
  type ReadSession,
} from '@/offline/read-cache'
import {
  currentOfficer,
  flushQueue,
  notice,
  previewSid,
  setLinkOk,
  sourceTick,
} from '@/offline/session'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
// 跨导航返回时恢复该模块上次查询的原筛选（App 用 route path 作 key，组件会重挂载）。
const filters = ref<Record<string, string>>(loadLastFilters(meta.key))
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

// 离线读取状态：live=刚成功；cached=命中当前筛选快照；miss=该筛选从无成功读取。
const readState = ref<'live' | 'cached' | 'miss'>('live')
const activeSession = ref<ReadSession | null>(null)

const previewSession = computed<ReadSession | null>(() =>
  previewSid.value ? getSession(previewSid.value) : null,
)
const displaySession = computed<ReadSession | null>(() =>
  previewSession.value ?? (readState.value === 'cached' ? activeSession.value : null),
)
const displayRows = computed<EntryRow[]>(() => displaySession.value?.items ?? rows.value)
const displayTotal = computed<number>(() => displaySession.value?.total ?? total.value)

const bannerMode = computed<'preview' | 'cached' | 'miss' | null>(() => {
  if (meta.key !== 'source') return null
  if (previewSession.value) return 'preview'
  if (readState.value === 'cached') return 'cached'
  if (readState.value === 'miss') return 'miss'
  return null
})
const bannerFilterLabel = computed(() => displaySession.value?.label ?? filterLabel(filters.value))

const stats = computed(() => [
  { label: meta.metrics[0], value: displayTotal.value },
  { label: meta.metrics[1], value: displayRows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: displayRows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: displayRows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, normalizeFilters(filters.value))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const actor = meta.key === 'source'
      ? { operator_id: currentOfficer.value.id, operator: currentOfficer.value.name }
      : undefined
    const result = await applyAction(meta.key, Number(row.id), action, actor)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  // 任何一次正式查询/刷新都退出“历史会话回看”，回到当前筛选的结果态。
  previewSid.value = null
  const normalized = normalizeFilters(filters.value)
  saveLastFilters(meta.key, normalized)
  try {
    const payload = await listEntries(meta.key, normalized)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
    readState.value = 'live'
    activeSession.value = null
    setLinkOk(true)
    // 历史读取结果同步到返访列表（只读快照，不产生任何提交）。
    recordRead(meta.key, normalized, payload)
    sourceTick.value += 1
    window.dispatchEvent(new CustomEvent('wb:read-recorded'))
    // 联网恢复后顺带提交离线队列；队列处理完会通过 wb:source-mutated 触发本页刷新。
    void flushQueue()
  } catch (error) {
    if (current !== requestNumber) return
    setLinkOk(false)
    const snap = latestFor(meta.key, filterKey(normalized))
    if (snap) {
      // 已读筛选：显示该筛选最近一次成功读取的快照，原编号与读取时点保留。
      rows.value = snap.items
      total.value = snap.total
      activeSession.value = snap
      readState.value = 'cached'
    } else {
      // 未读筛选：没有旧结果可借用，清空表格并给出明确的离线空态。
      rows.value = []
      total.value = 0
      activeSession.value = null
      readState.value = 'miss'
      errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
    }
  }
}

function handleOnline() {
  setLinkOk(true)
  void reload()
  void flushQueue()
}

function handleOffline() {
  setLinkOk(false)
}

function handleReconnectRequest() {
  void reload()
  void flushQueue()
}

function handleSourceMutated() {
  void reload()
}

onMounted(() => {
  window.addEventListener('online', handleOnline)
  window.addEventListener('offline', handleOffline)
  window.addEventListener('wb:reconnect-request', handleReconnectRequest)
  window.addEventListener('wb:source-mutated', handleSourceMutated)
  void reload()
})

onBeforeUnmount(() => {
  window.removeEventListener('online', handleOnline)
  window.removeEventListener('offline', handleOffline)
  window.removeEventListener('wb:reconnect-request', handleReconnectRequest)
  window.removeEventListener('wb:source-mutated', handleSourceMutated)
})
</script>

<style scoped>
.offline-banner {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
  background: #fff8e6;
  border: 1px solid #e3c97a;
  color: #6b5310;
  border-radius: 10px;
  padding: 10px 14px;
  margin: 12px 0;
  font-size: 13px;
  line-height: 1.6;
}
.offline-banner[data-mode='miss'] {
  background: #fdf0ee;
  border-color: #e0a79f;
  color: #8a2b20;
}
.banner-title {
  font-size: 14px;
}
.banner-text b,
.banner-warn {
  font-weight: 700;
}
.banner-warn {
  color: #9a3412;
}
.offline-banner .btn {
  margin-left: auto;
}
.global-notice {
  position: fixed;
  right: 20px;
  bottom: 20px;
  max-width: min(460px, calc(100vw - 40px));
  background: #1e293b;
  color: #f8fafc;
  border-radius: 10px;
  padding: 12px 16px;
  font-size: 13px;
  line-height: 1.7;
  box-shadow: 0 12px 32px rgb(15 23 42 / 28%);
  z-index: 60;
  border-left: 4px solid #38bdf8;
}
.global-notice.notice-success {
  border-left-color: #22c55e;
}
.global-notice.notice-error {
  border-left-color: #ef4444;
}
</style>
