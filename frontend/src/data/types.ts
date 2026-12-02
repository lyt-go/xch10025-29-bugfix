/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
}

export type DeviceWorkbench = {
  device: EntryRow
  active_deployment: EntryRow | null
  deployments: EntryRow[]
  current_round_locations: Array<{
    位置记录ID: number
    原始报文编号: string
    记录时间: string
    定位精度: string
    归属核实状态: string
    数据状态: string
    补传次数: number
    采集凭据编号: string
    证据份数: number
    可补交凭据: boolean
    详情入口: string
  }>
  pending_attribution_ids: number[]
  receipts: EntryRow[]
  can_mark_normal: boolean
  mark_normal_hint: string
}

export type CoordinateCorrection = {
  原坐标: string
  新坐标: string
  纠正说明: string
  纠正时间: string
}

export type LocationDetail = {
  location: EntryRow & { 证据列表?: string[]; 坐标更正记录?: CoordinateCorrection[]; 采集凭据?: string }
  deployment: EntryRow | null
  receipts: EntryRow[]
  attribution_options: string[]
  precision_options: string[]
}

export type ReceiptDetail = {
  receipt: EntryRow
  location: EntryRow | null
  deployment: EntryRow | null
  snapshot_differs: boolean
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
