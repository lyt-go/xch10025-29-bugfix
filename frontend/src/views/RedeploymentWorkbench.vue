<template>
  <section class="page redeem-page">
    <header class="page-head">
      <div>
        <h2>重部署信号核验工作台</h2>
        <p class="page-desc">
          回收再部署后，标记信号正常只认本轮部署期内、归属核实为本轮且带证据的定位；
          上一轮留存报文不再让新一轮提前变正常。
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="btn" to="/tracking_device">返回追踪设备列表</RouterLink>
        <RouterLink class="btn ghost" to="/signal_receipt">查看全部信号回执</RouterLink>
      </div>
    </header>

    <div v-if="errorMessage" class="error-banner" data-testid="redeploy-error">{{ errorMessage }}</div>
    <div v-if="successMessage" class="success-banner" data-testid="redeploy-success">{{ successMessage }}</div>

    <!-- 设备选择与状态 -->
    <form class="filter-bar" @submit.prevent="loadWorkbench">
      <label class="filter-item">
        <span>追踪设备</span>
        <select v-model.number="selectedDeviceId" data-testid="device-select" @change="loadWorkbench">
          <option v-for="d in devices" :key="d.id" :value="Number(d.id)">
            {{ d.设备编号 }}（{{ d.status }}）
          </option>
        </select>
      </label>
      <button class="btn primary" type="submit">刷新处理进度</button>
    </form>

    <template v-if="workbench">
      <!-- 部署期时间线 -->
      <article class="panel">
        <h3>部署期时间线（历史轨迹按原部署期可查）</h3>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>部署期编号</th><th>轮次</th><th>开始时间</th><th>结束时间</th><th>状态</th><th>负责人</th></tr>
            </thead>
            <tbody>
              <tr v-for="d in workbench.deployments" :key="d.id"
                  :class="{ 'row-active': d.id === workbench.active_deployment?.id }">
                <td>{{ d.部署期编号 }}</td>
                <td>第{{ d.部署轮次 }}轮</td>
                <td>{{ d.部署开始时间 }}</td>
                <td>{{ d.部署结束时间 || '—' }}</td>
                <td><span class="status-badge">{{ d.status }}</span></td>
                <td>{{ d.负责人 }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="hint">
          当前部署期：<strong>{{ workbench.active_deployment?.部署期编号 || '无进行中部署期' }}</strong>
          ｜设备状态：<strong>{{ workbench.device.status }}</strong>
        </p>
      </article>

      <!-- 补传报文（中断可重试，按原始报文编号幂等去重） -->
      <article class="panel">
        <h3>现场补传定位报文</h3>
        <p class="hint">同一设备同一原始报文编号重复递交只保留一条；同分钟不同报文（如 L17、L18）各自独立。</p>
        <div class="form-grid">
          <label><span>原始报文编号</span><input v-model="retransmit.原始报文编号" data-testid="rt-msg" placeholder="如 MSG-L17" /></label>
          <label><span>经纬度</span><input v-model="retransmit.经纬度" data-testid="rt-coord" placeholder="如 34.55°N,92.40°E" /></label>
          <label><span>记录时间</span><input v-model="retransmit.记录时间" placeholder="2026-11-20 09:12:00" /></label>
          <label><span>海拔高度</span><input v-model="retransmit.海拔高度" placeholder="4880m" /></label>
          <label><span>移动速度</span><input v-model="retransmit.移动速度" placeholder="1.2km/h" /></label>
          <label><span>定位精度</span>
            <select v-model="retransmit.定位精度" data-testid="rt-precision">
              <option>分区级</option>
              <option>点位级</option>
            </select>
          </label>
          <label class="span-2"><span>备注说明</span><input v-model="retransmit.备注说明" /></label>
        </div>
        <button class="btn primary" data-testid="rt-submit" type="button" @click="submitRetransmit">递交补传报文</button>
      </article>

      <!-- 本轮定位处理进度 -->
      <article class="panel">
        <h3>本轮定位处理进度（值班员回查 L17、L18 的入口）</h3>
        <div v-if="!workbench.current_round_locations.length" class="empty-state">
          本轮部署期尚未收到定位；上一轮留存定位不能用于本轮标记正常。
        </div>
        <div v-else class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>位置记录</th><th>原始报文</th><th>记录时间</th><th>精度</th>
                <th>归属核实</th><th>数据状态</th><th>补传次数</th><th>采集凭据</th><th>证据份数</th><th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="p in workbench.current_round_locations" :key="p.位置记录ID"
                  :class="{ 'row-pending': p.归属核实状态 === '待核实归属' }">
                <td>L{{ p.位置记录ID }}</td>
                <td>{{ p.原始报文编号 }}</td>
                <td>{{ p.记录时间 }}</td>
                <td><span class="precision-tag" :class="String(p.定位精度)">{{ p.定位精度 }}</span></td>
                <td><span class="attrib-tag" :class="attribClass(p.归属核实状态)">{{ p.归属核实状态 }}</span></td>
                <td>{{ p.数据状态 }}</td>
                <td>{{ p.补传次数 }}</td>
                <td>{{ p.采集凭据编号 || '未补交' }}</td>
                <td>{{ p.证据份数 }}</td>
                <td class="row-actions">
                  <button class="link" type="button" @click="openLocation(p.位置记录ID)">打开详情/补证</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-if="workbench.pending_attribution_ids.length" class="warn-text">
          有待核实归属的交界定位：{{ workbench.pending_attribution_ids.map((i) => `L${i}`).join('、') }}，
          归属核清前不能标记信号正常。
        </p>
      </article>

      <!-- 标记正常（选择本轮实际采用的定位） -->
      <article class="panel">
        <h3>标记信号正常（一次只能取一条定位作为回执依据）</h3>
        <p class="hint">{{ workbench.mark_normal_hint }}</p>
        <div class="mark-row">
          <label class="filter-item">
            <span>本次采用的位置记录</span>
            <select v-model="markLocationId" data-testid="mark-location">
              <option :value="null" disabled>请选择本轮合格定位</option>
              <option v-for="p in eligibleForMark" :key="p.位置记录ID" :value="p.位置记录ID">
                L{{ p.位置记录ID }}｜{{ p.原始报文编号 }}｜{{ p.定位精度 }}
              </option>
            </select>
          </label>
          <button class="btn primary" data-testid="mark-normal" type="button"
                  :disabled="!workbench.can_mark_normal || markLocationId == null"
                  @click="markNormal">
            标记正常并生成回执
          </button>
        </div>
      </article>

      <!-- 信号回执 -->
      <article class="panel">
        <h3>本轮信号回执（核对实际采用的定位与部署期）</h3>
        <div v-if="!workbench.receipts.length" class="empty-state">暂无回执。</div>
        <div v-else class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>回执编号</th><th>采用定位</th><th>原始报文</th><th>部署期</th><th>精度</th><th>采用坐标</th><th>复核状态</th><th>操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="rc in workbench.receipts" :key="rc.id">
                <td>{{ rc.回执编号 }}</td>
                <td>L{{ rc.位置记录ID }}</td>
                <td>{{ rc.原始报文编号 }}</td>
                <td>{{ rc.部署期编号 }}</td>
                <td><span class="precision-tag" :class="String(rc.定位精度)">{{ rc.定位精度 }}</span></td>
                <td>{{ rc.采用坐标 }}</td>
                <td>{{ rc.复核状态 }}</td>
                <td class="row-actions">
                  <button class="link" type="button" @click="openReceipt(rc.id)">打开回执</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </article>
    </template>

    <!-- 位置记录详情弹窗 -->
    <div v-if="locationDetail" class="modal-backdrop" data-testid="location-modal" @click.self="locationDetail = null">
      <div class="modal wide">
        <h3>位置记录 L{{ locationDetail.location.id }} 详情</h3>
        <dl class="detail-grid">
          <dt>设备编号</dt><dd>{{ locationDetail.location.设备编号 }}</dd>
          <dt>原始报文编号</dt><dd>{{ locationDetail.location.原始报文编号 }}</dd>
          <dt>经纬度</dt><dd>{{ locationDetail.location.经纬度 }}</dd>
          <dt>记录时间</dt><dd>{{ locationDetail.location.记录时间 }}</dd>
          <dt>定位精度</dt><dd>{{ locationDetail.location.定位精度 }}</dd>
          <dt>归属核实</dt><dd>{{ locationDetail.location.归属核实状态 }}</dd>
          <dt>关联部署期</dt><dd>{{ locationDetail.deployment?.部署期编号 || '未关联' }}</dd>
          <dt>补传次数</dt><dd>{{ locationDetail.location.补传次数 ?? 0 }}</dd>
        </dl>

        <h4>有效证据（报文与采集凭据各自留存）</h4>
        <ul class="evidence-list">
          <li v-for="(e, i) in (locationDetail.location.证据列表 || [])" :key="i">{{ e }}</li>
        </ul>

        <div class="action-cluster">
          <button class="btn" type="button" :disabled="locationDetail.location.归属核实状态 === '已核实-本轮'"
                  @click="attribution(locationDetail.location.id, '核实为本轮')">核实为本轮</button>
          <button class="btn" type="button" :disabled="locationDetail.location.归属核实状态 === '已核实-上一轮'"
                  @click="attribution(locationDetail.location.id, '核实为上一轮')">核实为上一轮</button>
        </div>

        <h4>补交现场采集凭据（中断后可继续补交，重试幂等）</h4>
        <div class="form-grid">
          <label><span>采集凭据编号</span><input v-model="credential.采集凭据编号" data-testid="cred-no" /></label>
          <label><span>凭据内容</span><input v-model="credential.采集凭据" data-testid="cred-content" /></label>
          <label><span>定位精度</span>
            <select v-model="credential.定位精度">
              <option>分区级</option>
              <option>点位级</option>
            </select>
          </label>
          <label class="span-2"><span>备注说明</span><input v-model="credential.备注说明" /></label>
        </div>
        <button class="btn primary" data-testid="cred-submit" type="button" @click="submitCred">补交采集凭据</button>

        <h4>纠正坐标（历史回执保留采用时快照）</h4>
        <div class="form-grid">
          <label class="span-2"><span>新经纬度</span><input v-model="correction.新经纬度" data-testid="correct-coord" /></label>
          <label class="span-2"><span>纠正说明</span><input v-model="correction.纠正说明" /></label>
        </div>
        <button class="btn" type="button" @click="submitCorrection">纠正坐标</button>

        <ul v-if="(locationDetail.location.坐标更正记录 || []).length" class="correction-list">
          <li v-for="(c, i) in locationDetail.location.坐标更正记录" :key="i">
            {{ c.原坐标 }} → {{ c.新坐标 }}（{{ c.纠正说明 }}，{{ c.纠正时间 }}）
          </li>
        </ul>

        <div class="modal-foot">
          <button class="btn" type="button" @click="locationDetail = null">关闭</button>
        </div>
      </div>
    </div>

    <!-- 回执详情弹窗 -->
    <div v-if="receiptDetail" class="modal-backdrop" data-testid="receipt-modal" @click.self="receiptDetail = null">
      <div class="modal wide">
        <h3>信号回执 {{ receiptDetail.receipt.回执编号 }}</h3>
        <dl class="detail-grid">
          <dt>设备编号</dt><dd>{{ receiptDetail.receipt.设备编号 }}</dd>
          <dt>部署期</dt><dd>{{ receiptDetail.receipt.部署期编号 }}（第{{ receiptDetail.receipt.部署轮次 }}轮）</dd>
          <dt>采用定位</dt><dd>L{{ receiptDetail.receipt.位置记录ID }}（报文 {{ receiptDetail.receipt.原始报文编号 }}）</dd>
          <dt>定位精度</dt><dd><span class="precision-tag" :class="String(receiptDetail.receipt.定位精度)">{{ receiptDetail.receipt.定位精度 }}</span></dd>
          <dt>采用坐标快照</dt><dd>{{ receiptDetail.receipt.坐标快照_经纬度 }}</dd>
          <dt>当前位置坐标</dt><dd>{{ receiptDetail.location?.经纬度 }}</dd>
          <dt>确认人/时间</dt><dd>{{ receiptDetail.receipt.确认人 }} / {{ receiptDetail.receipt.确认时间 }}</dd>
          <dt>复核状态</dt><dd>{{ receiptDetail.receipt.复核状态 }}</dd>
        </dl>
        <p v-if="receiptDetail.snapshot_differs" class="warn-text">
          该定位坐标事后已纠正，本回执保留的是采用当时的坐标快照。
        </p>
        <p class="hint">
          分区级回执可办分区复核、不能办逐点确认；逐点确认必须采用记录了点位精度的有效回执。
        </p>
        <div class="action-cluster">
          <button class="btn" type="button" @click="openLocationFromReceipt">打开本次采用的位置记录</button>
          <button class="btn" type="button" @click="receiptAction(receiptDetail.receipt.id, '分区复核')">办理分区复核</button>
          <button class="btn primary" type="button" @click="receiptAction(receiptDetail.receipt.id, '逐点确认')">办理逐点确认</button>
        </div>
        <div class="modal-foot">
          <button class="btn" type="button" @click="receiptDetail = null">关闭</button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  correctCoordinate,
  fetchDeviceWorkbench,
  fetchLocationDetail,
  fetchReceiptDetail,
  listEntries,
  runAction,
  submitCredential,
} from '@/api/backend-service'
import { request } from '@/api/client'
import type { ActionResult, DeviceWorkbench, EntryRow, LocationDetail, ReceiptDetail } from '@/data/types'

const devices = ref<EntryRow[]>([])
const selectedDeviceId = ref<number>(1)
const workbench = ref<DeviceWorkbench | null>(null)
const locationDetail = ref<LocationDetail | null>(null)
const receiptDetail = ref<ReceiptDetail | null>(null)
const errorMessage = ref('')
const successMessage = ref('')
const markLocationId = ref<number | null>(null)

const retransmit = ref({
  设备编号: '',
  原始报文编号: '',
  经纬度: '',
  海拔高度: '4880m',
  移动速度: '1.2km/h',
  温度读数: '-6°C',
  记录时间: '2026-11-20 09:12:00',
  数据来源: '现场补传',
  定位精度: '分区级',
  备注说明: '',
})

const credential = ref({ 采集凭据编号: '', 采集凭据: '', 定位精度: '分区级', 备注说明: '' })
const correction = ref({ 新经纬度: '', 纠正说明: '' })

const eligibleForMark = computed(() =>
  (workbench.value?.current_round_locations || []).filter(
    (p) => p.归属核实状态 === '已核实-本轮' && p.证据份数 > 0 && p.数据状态 !== '异常数据',
  ),
)

function flash(ok: boolean, message: string) {
  if (ok) {
    successMessage.value = message
    errorMessage.value = ''
  } else {
    errorMessage.value = message
    successMessage.value = ''
  }
}

function attribClass(state: string): string {
  if (state === '已核实-本轮') return 'attrib-current'
  if (state === '已核实-上一轮') return 'attrib-previous'
  return 'attrib-pending'
}

async function loadDevices() {
  const payload = await listEntries('tracking_device', {})
  devices.value = payload.items
  const target = devices.value.find((d) => d.设备编号 === 'GPS-CLA-001') ?? devices.value[0]
  if (target) selectedDeviceId.value = Number(target.id)
}

async function loadWorkbench() {
  try {
    workbench.value = await fetchDeviceWorkbench(selectedDeviceId.value)
    retransmit.value.设备编号 = String(workbench.value.device.设备编号 || '')
    if (markLocationId.value == null && eligibleForMark.value.length) {
      markLocationId.value = eligibleForMark.value[0].位置记录ID
    }
  } catch (error) {
    flash(false, error instanceof Error ? error.message : '工作台加载失败')
  }
}

async function submitRetransmit() {
  try {
    const response = await request('/api/redeployment/locations/retransmit', {
      method: 'POST',
      body: JSON.stringify({ ...retransmit.value, 设备编号: workbench.value?.device.设备编号 }),
    })
    const result: ActionResult = await response.json()
    flash(result.ok, result.message)
    if (result.ok) await loadWorkbench()
  } catch (error) {
    flash(false, error instanceof Error ? error.message : '补传失败')
  }
}

async function openLocation(locationId: number) {
  locationDetail.value = await fetchLocationDetail(locationId)
  credential.value = {
    采集凭据编号: String(locationDetail.value.location.采集凭据编号 || ''),
    采集凭据: String(locationDetail.value.location.采集凭据 || ''),
    定位精度: String(locationDetail.value.location.定位精度 || '分区级'),
    备注说明: '',
  }
  correction.value = { 新经纬度: '', 纠正说明: '' }
}

async function attribution(locationId: number, action: string) {
  const result = await runAction('location_record', locationId, action)
  flash(result.ok, result.message)
  if (result.ok) {
    await loadWorkbench()
    await openLocation(locationId)
  }
}

async function submitCred() {
  if (!locationDetail.value) return
  const result = await submitCredential(Number(locationDetail.value.location.id), { ...credential.value })
  flash(result.ok, result.message)
  if (result.ok) {
    await loadWorkbench()
    await openLocation(Number(locationDetail.value.location.id))
  }
}

async function submitCorrection() {
  if (!locationDetail.value) return
  const result = await correctCoordinate(Number(locationDetail.value.location.id), { ...correction.value })
  flash(result.ok, result.message)
  if (result.ok) await openLocation(Number(locationDetail.value.location.id))
}

async function markNormal() {
  if (markLocationId.value == null) return
  const result = await runAction(
    'tracking_device',
    selectedDeviceId.value,
    '标记正常',
    { location_id: markLocationId.value },
  )
  flash(result.ok, result.message)
  if (result.ok) await loadWorkbench()
}

async function openReceipt(receiptId: number) {
  receiptDetail.value = await fetchReceiptDetail(receiptId)
}

async function openLocationFromReceipt() {
  if (!receiptDetail.value) return
  const locationId = Number(receiptDetail.value.receipt.关联位置记录)
  receiptDetail.value = null
  await openLocation(locationId)
}

async function receiptAction(receiptId: number, action: string) {
  const result = await runAction('signal_receipt', receiptId, action)
  flash(result.ok, result.message)
  if (result.ok) {
    await loadWorkbench()
    receiptDetail.value = await fetchReceiptDetail(receiptId)
  }
}

onMounted(async () => {
  await loadDevices()
  await loadWorkbench()
})
</script>

<style scoped>
.rede-page .panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
  margin-bottom: 16px;
}
.rede-page h3 { margin: 0 0 10px; font-size: 16px; }
.rede-page h4 { margin: 14px 0 8px; font-size: 14px; color: #344e40; }
.hint { color: var(--muted); font-size: 12px; margin: 6px 0; }
.warn-text { color: #b45309; font-size: 13px; font-weight: 600; }
.error-banner { background: #fee2e2; color: #991b1b; padding: 10px 14px; border-radius: 8px; margin-bottom: 12px; }
.success-banner { background: #dcfce7; color: #166534; padding: 10px 14px; border-radius: 8px; margin-bottom: 12px; }
.row-active { background: #eef6ec; }
.row-pending { background: #fffbeb; }
.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 14px;
  margin-bottom: 10px;
}
.form-grid label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.form-grid .span-2 { grid-column: span 2; }
.form-grid input, .form-grid select {
  padding: 8px; border: 1px solid #9eafa4; border-radius: 6px; font: inherit;
}
.mark-row { display: flex; gap: 14px; align-items: flex-end; flex-wrap: wrap; }
.action-cluster { display: flex; gap: 10px; margin: 10px 0; flex-wrap: wrap; }
.evidence-list, .correction-list {
  margin: 6px 0 10px; padding-left: 18px; font-size: 13px; color: #344e40;
}
.evidence-list li, .correction-list li { margin-bottom: 4px; }
.precision-tag {
  display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 12px; font-weight: 600;
}
.precision-tag.点位级 { background: #dbeafe; color: #1e40af; }
.precision-tag.分区级 { background: #f1f5f9; color: #475569; }
.attrib-tag { display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 12px; }
.attrib-current { background: #dcfce7; color: #166534; }
.attrib-previous { background: #e2e8f0; color: #475569; }
.attrib-pending { background: #fef3c7; color: #92400e; }
.detail-grid {
  display: grid; grid-template-columns: 130px 1fr 130px 1fr; gap: 6px 12px;
  margin: 8px 0 12px; font-size: 13px;
}
.detail-grid dt { color: var(--muted); }
.detail-grid dd { margin: 0; }
.modal.wide { width: min(860px, 100%); }
.modal-foot { display: flex; justify-content: flex-end; margin-top: 14px; }
@media (max-width: 720px) {
  .form-grid, .detail-grid { grid-template-columns: 1fr; }
  .form-grid .span-2 { grid-column: span 1; }
}
</style>
