import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  DeviceWorkbench,
  EntryRow,
  LocationDetail,
  OverviewResult,
  PageResult,
  ReceiptDetail,
} from '@/data/types'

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
  context?: Record<string, string | number>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify(context ? { action, context } : { action }),
  })
  return await response.json()
}

// ── 重部署信号核验专项接口 ──

export async function fetchDeviceWorkbench(deviceId: number): Promise<DeviceWorkbench> {
  const response = await request(`/api/redeployment/devices/${deviceId}/workbench`)
  if (!response.ok) throw new Error('设备工作台读取失败')
  return await response.json()
}

export async function fetchLocationDetail(locationId: number): Promise<LocationDetail> {
  const response = await request(`/api/redeployment/locations/${locationId}`)
  if (!response.ok) throw new Error('位置记录详情读取失败')
  return await response.json()
}

export async function fetchReceiptDetail(receiptId: number): Promise<ReceiptDetail> {
  const response = await request(`/api/redeployment/receipts/${receiptId}`)
  if (!response.ok) throw new Error('信号回执详情读取失败')
  return await response.json()
}

export async function submitCredential(
  locationId: number,
  payload: { 采集凭据编号: string; 采集凭据: string; 定位精度?: string; 备注说明?: string },
): Promise<ActionResult> {
  const response = await request(`/api/redeployment/locations/${locationId}/credential`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export async function correctCoordinate(
  locationId: number,
  payload: { 新经纬度: string; 纠正说明?: string },
): Promise<ActionResult> {
  const response = await request(`/api/redeployment/locations/${locationId}/correct-coordinate`, {
    method: 'POST',
    body: JSON.stringify(payload),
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
