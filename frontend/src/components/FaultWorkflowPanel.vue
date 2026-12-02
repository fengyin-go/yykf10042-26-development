<template>
  <section class="wf" data-testid="fault-workflow">
    <header class="wf-head">
      <div>
        <h3>故障待办与缺测待核回执</h3>
        <p class="wf-desc">
          故障上报按缺测待核故障回执申请复测；结案须核验维保班签收的本轮实测与端口已交回记录。
        </p>
      </div>
      <button class="btn" type="button" data-testid="wf-refresh" @click="reloadAll">刷新</button>
    </header>

    <p v-if="errorMessage" class="error-text" data-testid="wf-error">{{ errorMessage }}</p>

    <div class="table-scroll">
      <table class="data-table">
        <thead>
          <tr>
            <th>故障</th><th>关联设备</th><th>回执</th><th>工作状态</th>
            <th>当前轮次</th><th>端口</th><th>结案结论</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in workflows"
            :key="row.故障ID"
            :data-testid="`wf-row-${row.故障ID}`"
            :class="{ selected: row.故障ID === selectedId }"
          >
            <td>{{ row.登记编号 }}</td>
            <td>{{ row.关联设备 || '—' }}</td>
            <td>{{ row.回执编号 }}<br /><small>{{ row.回执状态 }}</small></td>
            <td>{{ row.工作状态 }}</td>
            <td>{{ row.当前轮次 || '—' }}</td>
            <td :data-testid="`wf-port-${row.故障ID}`">{{ row.端口状态 }}</td>
            <td>{{ row.结案结论 || '—' }}</td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`wf-open-${row.故障ID}`" @click="open(row.故障ID)">
                查看待办
              </button>
            </td>
          </tr>
          <tr v-if="!workflows.length">
            <td colspan="8" class="empty-state">暂无已确认故障</td>
          </tr>
        </tbody>
      </table>
    </div>

    <article v-if="detail" class="wf-card" data-testid="wf-detail">
      <header class="wf-card-head">
        <div>
          <strong>{{ detail.receipt?.回执编号 }}</strong>
          <span class="badge">{{ detail.receipt?.回执状态 }}</span>
          <span class="badge" data-testid="wf-port-state">{{ detail.receipt?.端口.状态 }}</span>
        </div>
        <div class="wf-actions">
          <input
            v-model="retestRemark"
            class="wf-input"
            data-testid="wf-retest-remark"
            placeholder="复测申请说明"
          />
          <button class="btn" type="button" data-testid="wf-retest" @click="applyRetest">
            按回执申请复测
          </button>
          <button class="btn primary" type="button" data-testid="wf-close" @click="applyClose">
            提交结案
          </button>
        </div>
      </header>

      <section class="wf-grid">
        <div>
          <h4>故障待办回写</h4>
          <dl class="wf-dl">
            <dt>工作状态</dt><dd data-testid="wf-todo-status">{{ detail.fault?.工作状态 ?? '—' }}</dd>
            <dt>端口状态</dt><dd>{{ detail.fault?.端口状态 ?? '—' }}</dd>
            <dt>结案结论</dt><dd data-testid="wf-todo-conclusion">{{ detail.fault?.结案结论 ?? '—' }}</dd>
            <dt>采用测量</dt><dd>{{ detail.fault?.采用测量 ?? '—' }}</dd>
          </dl>
        </div>
        <div>
          <h4>结案分项</h4>
          <dl class="wf-dl">
            <dt>未测</dt><dd data-testid="wf-item-未测">{{ names(detail.receipt?.结案分项?.未测) }}</dd>
            <dt>缺测</dt><dd data-testid="wf-item-缺测">{{ names(detail.receipt?.结案分项?.缺测) }}</dd>
            <dt>未通过</dt><dd data-testid="wf-item-未通过">{{ names(detail.receipt?.结案分项?.未通过) }}</dd>
            <dt>作废</dt><dd data-testid="wf-item-作废">{{ names(detail.receipt?.结案分项?.作废) }}</dd>
            <dt>回写说明</dt><dd>{{ todoBreakdown }}</dd>
            <dt>采用测量</dt><dd data-testid="wf-adopted">{{ adoptedText }}</dd>
            <dt>实际继续轮次</dt><dd>{{ detail.receipt?.实际继续轮次 ?? '—' }}</dd>
          </dl>
          <p class="wf-note">{{ detail.receipt?.结案说明 }}</p>
        </div>
        <div>
          <h4>端口与联单</h4>
          <p data-testid="wf-port-detail">
            {{ detail.receipt?.端口.端口 }}：{{ detail.receipt?.端口.状态 }}
          </p>
          <ul class="wf-rounds">
            <li v-for="round in detail.receipt?.轮次" :key="round.轮次" :data-testid="`wf-round-${round.轮次}`">
              第{{ round.轮次 }}轮 · {{ round.状态 }}
              · 开工联 {{ round.开工联?.联单编号 || '未收到' }}
              · 交回联 {{ round.交回联?.联单编号 || '未收到' }}
            </li>
            <li v-if="!detail.receipt?.轮次.length" class="wf-muted">尚未申请复测</li>
          </ul>
          <form class="wf-slip" @submit.prevent="applyStartSlip">
            <h4>补录维保班开工联</h4>
            <input v-model.number="startSlip.round" class="wf-input" data-testid="wf-start-round" placeholder="轮次" required />
            <input v-model="startSlip.slip_no" class="wf-input" data-testid="wf-start-slip" placeholder="开工联编号" required />
            <input v-model="startSlip.signer" class="wf-input" data-testid="wf-start-signer" placeholder="签收人" />
            <button class="btn" type="submit" data-testid="wf-start-submit">登记开工联</button>
          </form>
          <form class="wf-slip" @submit.prevent="applyReturnSlip">
            <h4>补录维保班交回联</h4>
            <input v-model.number="returnSlip.round" class="wf-input" data-testid="wf-return-round" placeholder="轮次" required />
            <input v-model="returnSlip.slip_no" class="wf-input" data-testid="wf-return-slip" placeholder="交回联编号" required />
            <input v-model="returnSlip.measurement" class="wf-input" data-testid="wf-return-measurement" placeholder="签收测量编号，如 M8" />
            <input v-model="returnSlip.signer" class="wf-input" data-testid="wf-return-signer" placeholder="签收人" />
            <button class="btn" type="submit" data-testid="wf-return-submit">登记交回联</button>
          </form>
        </div>
      </section>

      <section>
        <h4>通信检查测量（只采用本次故障关联设备的有效测量）</h4>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>测量</th><th>原始设备</th><th>当前设备</th><th>轮次</th><th>信号质量</th><th>传输率</th><th>结论</th><th>状态</th><th>有效性</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in detail.receipt?.测量" :key="String(item.测量编号)" :data-testid="`wf-measure-${item.测量编号}`">
                <td>{{ item.测量编号 }}</td>
                <td>{{ item.原始设备 }}</td>
                <td>{{ item.当前设备 }}</td>
                <td>{{ item.轮次 }}</td>
                <td>{{ item.信号质量 }}</td>
                <td>{{ item.数据传输率 }}</td>
                <td>{{ item.测量结论 }}</td>
                <td>{{ item.状态 }}</td>
                <td>
                  <span v-if="item.有效" class="ok-text">有效</span>
                  <span v-else class="bad-text">{{ item.作废 ? `作废：${item.作废原因}` : '不采用' }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-if="detail.receipt?.原误填记录.length" class="wf-note" data-testid="wf-mis-entry">
          原误填记录：
          <span v-for="item in detail.receipt?.原误填记录" :key="String(item.测量编号)">
            {{ item.测量编号 }}（原{{ item.原始设备 }}→现{{ item.当前设备 }}，{{ item.状态 }}）
          </span>
        </p>
      </section>

      <section>
        <h4>办理结论记录</h4>
        <ul class="wf-log">
          <li v-for="(item, index) in detail.receipt?.结论记录" :key="index">
            {{ item.时间 }} · {{ item.动作 }} · {{ item.结论 }} · {{ item.说明 }}
          </li>
          <li v-if="!detail.receipt?.结论记录.length" class="wf-muted">暂无办理记录</li>
        </ul>
      </section>
    </article>

    <p v-if="lastMessage" class="wf-result" data-testid="wf-result">{{ lastMessage }}</p>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  closeFault,
  listFaultWorkflows,
  loadFaultWorkflow,
  requestRetest,
  uploadReturnSlip,
  uploadStartSlip,
  type FaultReceipt,
  type FaultWorkflowResult,
  type FaultWorkflowRow,
} from '@/api/backend-service'

const workflows = ref<FaultWorkflowRow[]>([])
const selectedId = ref<number | null>(null)
const detail = ref<FaultWorkflowResult | null>(null)
const errorMessage = ref('')
const lastMessage = ref('')
const retestRemark = ref('')
const startSlip = reactive({ round: 1, slip_no: '', signer: '' })
const returnSlip = reactive({ round: 1, slip_no: '', signer: '', measurement: '' })

const todoBreakdown = computed(() => {
  const fault = detail.value?.fault ?? {}
  return `缺测：${fault.缺测说明 ?? '—'}；未通过：${fault.未通过说明 ?? '—'}；作废：${fault.作废说明 ?? '—'}`
})

const adoptedText = computed(() => {
  const adopted = detail.value?.receipt?.采用测量 as Record<string, unknown> | null | undefined
  if (!adopted) return '—'
  return `${adopted.测量编号}（${adopted.设备}，第${adopted.轮次}轮，${adopted.信号质量}/${adopted.数据传输率}）`
})

function names(items: Array<Record<string, unknown>> | undefined): string {
  if (!items?.length) return '无'
  return items
    .map((item) => `${item.测量编号 ?? item.类别 ?? ''}${item.说明 ? `（${item.说明}）` : ''}`)
    .join('、')
}

async function reloadAll() {
  errorMessage.value = ''
  try {
    workflows.value = await listFaultWorkflows()
    if (selectedId.value !== null) {
      detail.value = await loadFaultWorkflow(selectedId.value)
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '故障待办读取失败'
  }
}

async function open(faultId: number) {
  selectedId.value = faultId
  errorMessage.value = ''
  lastMessage.value = ''
  try {
    detail.value = await loadFaultWorkflow(faultId)
    const receipt = detail.value.receipt as FaultReceipt
    const latest = receipt?.轮次?.reduce((max, item) => Math.max(max, item.轮次), 0) ?? 0
    startSlip.round = latest || 1
    returnSlip.round = Math.max(latest, 1)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '回执读取失败'
  }
}

async function run(action: () => Promise<FaultWorkflowResult>) {
  errorMessage.value = ''
  try {
    const result = await action()
    lastMessage.value = result.message
    if (!result.ok) errorMessage.value = result.message
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

function applyRetest() {
  if (selectedId.value === null) return
  void run(() => requestRetest(selectedId.value as number, retestRemark.value))
}

function applyClose() {
  if (selectedId.value === null) return
  void run(() => closeFault(selectedId.value as number, '故障值班员'))
}

function applyStartSlip() {
  if (selectedId.value === null) return
  void run(() => uploadStartSlip(selectedId.value as number, { ...startSlip }))
}

function applyReturnSlip() {
  if (selectedId.value === null) return
  void run(() => uploadReturnSlip(selectedId.value as number, { ...returnSlip }))
}

onMounted(reloadAll)
</script>

<style scoped>
.wf { margin-top: 22px; border-top: 2px solid var(--border); padding-top: 18px; }
.wf-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.wf-head h3 { margin: 0 0 4px; }
.wf-desc { margin: 0; color: var(--muted); font-size: 13px; max-width: 74ch; }
.wf-card { margin-top: 16px; background: #fff; border: 1px solid var(--border); border-radius: 12px; padding: 16px; }
.wf-card-head { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
.wf-actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.wf-input { border: 1px solid #9eafa4; border-radius: 6px; padding: 7px 9px; font: inherit; }
.wf-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 18px; }
.wf-dl { display: grid; grid-template-columns: 96px 1fr; gap: 4px 8px; margin: 8px 0; }
.wf-dl dt { color: var(--muted); font-size: 12px; }
.wf-dl dd { margin: 0; font-size: 13px; }
.wf-note { font-size: 12px; color: var(--muted); line-height: 1.6; }
.wf-rounds { padding-left: 18px; font-size: 13px; }
.wf-slip { display: flex; flex-wrap: wrap; gap: 6px; align-items: flex-end; margin-top: 10px; }
.wf-slip h4 { width: 100%; margin: 0; }
.wf-log { padding-left: 18px; font-size: 12px; color: var(--muted); }
.wf-muted { color: var(--muted); }
.wf-result { margin-top: 12px; font-size: 13px; color: #173c32; }
.badge { display: inline-block; margin-left: 8px; padding: 2px 8px; border-radius: 999px; background: #e6ede7; font-size: 12px; }
tr.selected td { background: #f4f8ef; }
.ok-text { color: #166534; }
.bad-text { color: #b42318; font-size: 12px; }
</style>
