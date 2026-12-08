<template>
  <span class="source-claim-actions" :data-testid="`claim-cluster-${row.id}`">
    <button
      v-if="activeClaim && iAmClaimant"
      type="button"
      class="link claim-link"
      :data-testid="`action-${row.id}-完成原核对`"
      :disabled="busy"
      @click="onAction('complete')"
    >
      完成原核对
    </button>
    <button
      v-if="activeClaim && iAmClaimant"
      type="button"
      class="link claim-link"
      :data-testid="`action-${row.id}-退回领取`"
      :disabled="busy"
      @click="onAction('release')"
    >
      退回领取
    </button>
    <span
      v-else-if="activeClaim"
      class="claim-by-other"
      :data-testid="`claimed-by-${row.id}`"
      :title="`${activeClaim.operator} 于 ${activeClaim.claimed_at} 领取（材料 v${activeClaim.base_revision}）`"
    >
      已被{{ activeClaim.operator }}领取
    </span>
    <button
      v-else-if="!withdrawn"
      type="button"
      class="link claim-link primary-claim"
      :data-testid="`action-${row.id}-领取`"
      :disabled="busy"
      @click="onAction('claim')"
    >
      领取
    </button>
    <span v-else class="claim-withdrawn" data-testid="row-withdrawn-note">已撤回</span>
    <button
      type="button"
      class="link history-link"
      :data-testid="`action-${row.id}-历史回执`"
      @click="openHistory(Number(row.id))"
    >
      历史回执
    </button>
  </span>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'

import type { EntryRow } from '@/data/types'
import { runSourceAction } from '@/offline/actions'
import { currentOfficer, openHistory, type SourceActionKind } from '@/offline/session'
import type { SourceRow } from '@/api/source-revisit'

const props = defineProps<{ row: EntryRow }>()
const busy = ref(false)

const source = computed<SourceRow>(() => props.row as unknown as SourceRow)

const activeClaim = computed(() => {
  const claim = source.value.active_claim
  return claim && claim.status === '已领取' ? claim : null
})

const iAmClaimant = computed(() => {
  const claim = activeClaim.value
  if (!claim) return false
  return claim.operator_id === currentOfficer.value.id
    || claim.operator === currentOfficer.value.name
})

const withdrawn = computed(() => source.value.status === '已撤回')

const latestRevision = computed(() => Number(source.value.revision ?? 1))

async function onAction(kind: SourceActionKind) {
  if (busy.value) return
  busy.value = true
  try {
    await runSourceAction(
      kind,
      Number(props.row.id),
      { operator_id: currentOfficer.value.id, operator: currentOfficer.value.name },
      kind === 'claim' ? { base_revision: latestRevision.value } : {},
    )
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.source-claim-actions {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  align-items: center;
}
.claim-link {
  font-weight: 600;
}
.primary-claim {
  color: #175849;
}
.claim-by-other,
.claim-withdrawn {
  font-size: 12px;
  color: #8a6d1f;
  background: #fdf3d8;
  border-radius: 4px;
  padding: 1px 6px;
  white-space: nowrap;
}
.claim-withdrawn {
  color: #b42318;
  background: #fdecea;
}
.history-link {
  color: #50665e;
  font-size: 12px;
}
</style>
