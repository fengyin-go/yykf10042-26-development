import { fetchJson, request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ---------- 故障闭环 ----------

export type FaultWorkflowResult = {
  ok: boolean
  message: string
  closed?: boolean
  accepted?: boolean
  missing?: string[]
  conclusion?: Record<string, unknown>
  fault?: Record<string, unknown>
  receipt?: FaultReceipt
  port?: Record<string, unknown>
  round?: number
  idempotent?: boolean
  released_port?: boolean
}

export type FaultReceipt = {
  回执编号: string
  关联设备: string
  回执状态: string
  工作状态: string
  当前轮次: number
  结案结论: string
  结案说明: string
  已结案: boolean
  采用测量: Record<string, unknown> | null
  实际继续轮次: number | null
  端口: { 端口: string; 占用: boolean; 占用轮次: number | null; 状态: string }
  轮次: Array<{
    轮次: number
    状态: string
    派单时间?: string
    开工联?: Record<string, string> | null
    交回联?: Record<string, string> | null
    备注?: string
  }>
  测量: Array<Record<string, unknown>>
  结案分项?: {
    未测: Array<Record<string, unknown>>
    缺测: Array<Record<string, unknown>>
    未通过: Array<Record<string, unknown>>
    作废: Array<Record<string, unknown>>
  }
  原误填记录: Array<Record<string, unknown>>
  结论记录: Array<Record<string, unknown>>
}

export type FaultWorkflowRow = {
  故障ID: number
  登记编号: string
  关联设备: string
  回执编号: string
  回执状态: string
  工作状态: string
  当前轮次: number
  端口状态: string
  结案结论: string
  采用测量: Record<string, unknown> | null
  待核: boolean
  已结案: boolean
}

async function postJson<T>(path: string, body: Record<string, unknown> = {}): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  const payload = await response.json()
  if (!response.ok) throw new Error(payload?.detail ?? `接口返回 ${response.status}`)
  return payload as T
}

export async function listFaultWorkflows(): Promise<FaultWorkflowRow[]> {
  return await fetchJson<FaultWorkflowRow[]>('/api/fault-workflow')
}

export async function loadFaultWorkflow(faultId: number): Promise<FaultWorkflowResult> {
  return await fetchJson<FaultWorkflowResult>(`/api/fault-workflow/${faultId}`)
}

export async function loadFaultPort(faultId: number): Promise<FaultWorkflowResult> {
  return await fetchJson<FaultWorkflowResult>(`/api/fault-workflow/${faultId}/port`)
}

export async function requestRetest(
  faultId: number,
  remark: string,
): Promise<FaultWorkflowResult> {
  return await postJson<FaultWorkflowResult>(`/api/fault-workflow/${faultId}/retest`, { remark })
}

export async function uploadStartSlip(
  faultId: number,
  payload: { round: number; slip_no: string; signer?: string },
): Promise<FaultWorkflowResult> {
  return await postJson<FaultWorkflowResult>(`/api/fault-workflow/${faultId}/rounds/start-slip`, payload)
}

export async function uploadReturnSlip(
  faultId: number,
  payload: { round: number; slip_no: string; signer?: string; measurement?: string },
): Promise<FaultWorkflowResult> {
  return await postJson<FaultWorkflowResult>(`/api/fault-workflow/${faultId}/rounds/return-slip`, payload)
}

export async function closeFault(
  faultId: number,
  operator: string,
): Promise<FaultWorkflowResult> {
  return await postJson<FaultWorkflowResult>(`/api/fault-workflow/${faultId}/close`, { operator })
}

export async function amendCommcheck(
  entryId: number,
  values: Record<string, string>,
  reason: string,
): Promise<{ ok: boolean; message: string }> {
  return await postJson<{ ok: boolean; message: string }>(
    `/api/fault-workflow/commcheck/${entryId}/amend`,
    { values, reason, operator: '检查员' },
  )
}
