<template>
  <tr :data-testid="`row-${row.id}`" :data-status="String(row.status)">
    <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
    <td>{{ row.status }}</td>
    <td class="row-actions">
      <button
        v-for="action in meta.actions"
        :key="action"
        class="link"
        type="button"
        :data-testid="`action-${row.id}-${action}`"
        @click="emit('action', action)"
      >
        {{ action }}
      </button>
      <button
        v-if="editable"
        class="link"
        type="button"
        :data-testid="`amend-${row.id}`"
        @click="openAmend"
      >
        更正读数
      </button>
    </td>
  </tr>
  <tr v-if="showAmend" class="amend-row" :data-testid="`amend-form-${row.id}`">
    <td :colspan="meta.fields.length + 2">
      <form class="amend-form" @submit.prevent="submit">
        <span class="amend-title">更正通信检查 #{{ row.id }}，更正后仍需重新确认；撤回请用「撤回记录」。</span>
        <label v-for="field in amendFields" :key="field" class="amend-item">
          <span>{{ field }}</span>
          <input v-model="values[field]" :data-testid="`amend-${row.id}-${field}`" />
        </label>
        <label class="amend-item">
          <span>更正原因</span>
          <input v-model="reason" :data-testid="`amend-${row.id}-reason`" placeholder="例如：实际测量的是 C21" />
        </label>
        <div class="amend-actions">
          <button class="btn" type="button" @click="showAmend = false">取消</button>
          <button class="btn primary" type="submit" :data-testid="`amend-submit-${row.id}`">提交更正</button>
        </div>
        <span v-if="message" class="error-text" :data-testid="`amend-message-${row.id}`">{{ message }}</span>
      </form>
    </td>
  </tr>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'

import { amendCommcheck } from '@/api/backend-service'
import type { EntryRow, ModuleMeta } from '@/data/types'

const props = defineProps<{ row: EntryRow; meta: ModuleMeta; editable: boolean }>()
const emit = defineEmits<{ action: [action: string]; amended: [] }>()

const amendFields = ['通信设备', '信号质量', '数据传输率', '关联故障', '复测轮次']
const showAmend = ref(false)
const reason = ref('')
const message = ref('')
const values = reactive<Record<string, string>>({})

function openAmend() {
  for (const field of amendFields) {
    values[field] = String(props.row[field] ?? '')
  }
  message.value = ''
  showAmend.value = true
}

async function submit() {
  message.value = ''
  try {
    const result = await amendCommcheck(Number(props.row.id), { ...values }, reason.value)
    if (!result.ok) throw new Error(result.message)
    showAmend.value = false
    emit('amended')
  } catch (error) {
    message.value = error instanceof Error ? error.message : '更正失败'
  }
}
</script>

<style scoped>
.amend-row td { background: #f7faf4; }
.amend-form { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; }
.amend-title { flex-basis: 100%; font-size: 12px; color: var(--muted); }
.amend-item { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.amend-item input { border: 1px solid #9eafa4; border-radius: 6px; padding: 7px 9px; font: inherit; }
.amend-actions { display: flex; gap: 6px; }
</style>
