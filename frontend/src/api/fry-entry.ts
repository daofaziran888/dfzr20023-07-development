/** 鱼苗入场按区核销工作流 API（/api/fry-entry）。 */
import { request } from './client'

export type ReceiptStatus = '待检' | '获准接收' | '已入场' | '待改配'

export interface FryArtifact {
  id: number
  kind: string
  记录类型?: string
  status?: string
  [key: string]: string | number | boolean | null | undefined
}

export interface BatchSnapshot {
  ok: boolean
  message?: string
  检疫编号: string
  case: FryArtifact
  batch: {
    检疫编号: string
    鱼苗品种: string
    来源苗场: string
    原始尾数: number
    撤销中尾数: number
    仍有效尾数: number
    原始申请合计: number
    两区分配合计: number
    已入场尾数: number
    配额超配尾数: number
    撤销拦截归属: Record<string, number>
  }
  applications: FryArtifact[]
  receipts: FryArtifact[]
  tally_slips: FryArtifact[]
  revocations: FryArtifact[]
  reallocations: FryArtifact[]
  ledger: FryArtifact[]
  receiving_list: ReceivingRow[]
}

export interface ReceivingRow {
  养殖区: string
  养殖区编号: string
  检疫编号: string
  申请编号: string
  回执编号: string
  申请尾数: number
  已点收尾数: number
  待核销尾数?: number
  已核销入场尾数: number
  已改配转出尾数: number
  待接收尾数: number
  回执结论: ReceiptStatus | string
  改配通知: Array<{ 改配编号: string; 接收养殖区: string; 改配尾数: number; 状态: string; 接收员?: string }>
  入场记录: Array<{ 台账编号: string; 尾数: number; 点收时间: string; 地点: string; 登记员: string; 回执编号: string }>
  改配接手?: boolean
}

export interface ZoneStatus {
  ok: boolean
  message?: string
  检疫编号: string
  养殖区: string
  原始尾数?: number
  仍有效尾数?: number
  撤销中尾数?: number
  申请尾数: number
  已点收尾数: number
  已入场尾数: number
  已改配转出尾数: number
  '船上/未点收尾数': number
  资格受阻尾数: number
  还可接收尾数: number
  份额可继续: boolean
  回执: FryArtifact[]
  点收单: FryArtifact[]
  改配通知: FryArtifact[]
  检疫撤销: FryArtifact[]
  短缺: null | {
    短缺尾数: number
    处理方式: string
    改配通知编号?: string
    接手养殖区?: string
    接收员?: string
    通知状态?: string
    撤销编号?: string
    撤销尾数?: number
    撤销时间?: string
    处理人?: string
    说明: string
  }
  查询说明: string
}

export interface ActionResp {
  ok: boolean
  message: string
  entry?: FryArtifact | null
  snapshot?: BatchSnapshot
}

async function post<T = ActionResp>(path: string, body: Record<string, unknown>): Promise<T> {
  const response = await request(`/api/fry-entry${path}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  return (await response.json()) as T
}

async function getJson<T>(path: string, params: Record<string, string> = {}): Promise<T> {
  const query = new URLSearchParams(params).toString()
  const response = await request(`/api/fry-entry${path}${query ? `?${query}` : ''}`)
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

export const fryEntryApi = {
  snapshot: (cert: string) => getJson<BatchSnapshot>(`/batches/${encodeURIComponent(cert)}`),
  zoneStatus: (cert: string, zone: string) =>
    getJson<ZoneStatus>('/zone-status', { cert, zone }),
  receivingList: (cert: string) =>
    getJson<{ ok: boolean; items: ReceivingRow[] }>('/receiving-list', { cert }),
  availability: (cert: string) =>
    getJson<Record<string, number | string>>('/availability', { cert }),
  apply: (body: Record<string, unknown>) => post<ActionResp>('/applications', body),
  submitTally: (body: Record<string, unknown>) => post<ActionResp>('/tally-slips', body),
  writeOff: (body: Record<string, unknown>) => post<ActionResp>('/write-offs', body),
  createRevocation: (body: Record<string, unknown>) => post<ActionResp>('/revocations', body),
  resumeRevocation: (code: string, body: Record<string, unknown> = {}) =>
    post<ActionResp>(`/revocations/${encodeURIComponent(code)}/resume`, body),
  createReallocation: (body: Record<string, unknown>) => post<ActionResp>('/reallocations', body),
  acceptReallocation: (code: string, body: Record<string, unknown> = {}) =>
    post<ActionResp>(`/reallocations/${encodeURIComponent(code)}/accept`, body),
}
