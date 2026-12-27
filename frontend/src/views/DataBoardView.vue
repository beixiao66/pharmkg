<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api, { humanizeError } from '../api'

const box = ref([])
const risk = ref(null)
const busy = ref(false)
const boxReady = ref(false)
const recordsError = ref(false)
const records = ref([])
const recordsTotal = ref(0)
const todayCount = ref(null)
const loadingRecords = ref(false)
const savingRecord = ref(false)
const recordForm = ref({
  drug_id: '', date: localDateValue(), time: localTimeValue(), dosage: '', note: '',
})
let recordsRequest = 0

function pad(value) {
  return String(value).padStart(2, '0')
}

function localDateValue(date = new Date()) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

function localTimeValue(date = new Date()) {
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function localDayBounds() {
  const now = new Date()
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const end = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1)
  return { start: start.toISOString(), end: end.toISOString() }
}

function disableFutureDate(date) {
  const endOfToday = new Date()
  endOfToday.setHours(23, 59, 59, 999)
  return date.getTime() > endOfToday.getTime()
}

function formatTakenAt(value) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value || '—'
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
    + ` ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function syncSelectedDrug() {
  if (box.value.some((item) => item.drug_id === recordForm.value.drug_id)) return
  recordForm.value.drug_id = box.value[0]?.drug_id || ''
}

const summary = computed(() => {
  const pairs = risk.value?.pairs || []
  return {
    drugs: boxReady.value ? box.value.length : '—',
    major: pairs.filter((pair) => pair.level === 'Major').length,
    moderate: pairs.filter((pair) => pair.level === 'Moderate').length,
    unrecorded: pairs.filter((pair) => !pair.level).length,
  }
})

const reminders = computed(() => {
  const entries = []
  for (const pair of risk.value?.pairs || []) {
    if (pair.level === 'Major' || pair.level === 'Moderate'
        || pair.level === 'Unknown' || !pair.level) {
      entries.push({
        title: `${pair.drug_a} + ${pair.drug_b}`,
        detail: `${pair.note || ''}${pair.risk_hint || ''}`,
        label: pair.level_label,
      })
    }
  }
  for (const item of risk.value?.population || []) {
    entries.push({
      title: `${item.drug} · ${item.tag}`,
      detail: item.evidence || '说明书记录了相关禁忌，请咨询医生或药师。',
      label: '人群或过敏禁忌',
    })
  }
  return entries
})

async function load() {
  busy.value = true
  try {
    const [boxResponse, riskResponse] = await Promise.allSettled([
      api.get('/medicine-box'), api.get('/medicine-box/risk'),
    ])
    boxReady.value = boxResponse.status === 'fulfilled'
    box.value = boxReady.value ? boxResponse.value.data : []
    risk.value = riskResponse.status === 'fulfilled' ? riskResponse.value.data : null
    syncSelectedDrug()
  } finally {
    busy.value = false
  }
}

async function loadRecords() {
  const request = ++recordsRequest
  loadingRecords.value = true
  try {
    const { start, end } = localDayBounds()
    const [todayResponse, recentResponse] = await Promise.all([
      api.get('/medication-records', { params: { start, end, limit: 1 } }),
      api.get('/medication-records', { params: { limit: 20 } }),
    ])
    if (request !== recordsRequest) return
    recordsError.value = false
    todayCount.value = todayResponse.data.total || 0
    records.value = recentResponse.data.items || []
    recordsTotal.value = recentResponse.data.total || 0
  } catch (error) {
    if (request === recordsRequest) {
      recordsError.value = true
      todayCount.value = null
      recordsTotal.value = 0
      records.value = []
      ElMessage.error('加载服药记录失败：' + humanizeError(error))
    }
  } finally {
    if (request === recordsRequest) loadingRecords.value = false
  }
}

async function addRecord() {
  if (savingRecord.value) return
  if (!recordForm.value.drug_id) {
    ElMessage.warning('请先到“我的药箱”添加药物')
    return
  }
  if (!recordForm.value.date || !recordForm.value.time) {
    ElMessage.warning('请选择服药日期和时间')
    return
  }
  const takenAt = new Date(`${recordForm.value.date}T${recordForm.value.time}:00`)
  if (Number.isNaN(takenAt.getTime())) {
    ElMessage.warning('服药日期或时间格式不正确')
    return
  }
  if (takenAt.getTime() > Date.now()) {
    ElMessage.warning('服药时间不能晚于当前时间')
    return
  }
  savingRecord.value = true
  try {
    await api.post('/medication-records', {
      drug_id: recordForm.value.drug_id,
      taken_at: takenAt.toISOString(),
      dosage: recordForm.value.dosage.trim() || null,
      note: recordForm.value.note.trim() || null,
    })
    recordForm.value.dosage = ''
    recordForm.value.note = ''
    ElMessage.success('已记录服药信息')
    await loadRecords()
  } catch (error) {
    ElMessage.error('登记服药记录失败：' + humanizeError(error))
  } finally {
    savingRecord.value = false
  }
}

async function removeRecord(item) {
  try {
    await ElMessageBox.confirm(
      `确定删除 ${item.drug_name} 在 ${formatTakenAt(item.taken_at)} 的记录吗？`,
      '删除服药记录',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await api.delete(`/medication-records/${item.id}`)
    ElMessage.success('记录已删除')
    await loadRecords()
  } catch (error) {
    ElMessage.error('删除服药记录失败：' + humanizeError(error))
  }
}

onMounted(() => {
  load()
  loadRecords()
})
</script>

<template>
  <div>
    <header class="ph-page">
      <h1>我的用药看板</h1>
      <p>查看个人药箱中的药物组合与知识图谱提醒，并记录已服用的药物。</p>
    </header>

    <div class="board-kpis" v-loading="busy">
      <el-card shadow="never">
        <b>{{ summary.drugs }}</b><span>药箱药物</span>
      </el-card>
      <el-card shadow="never">
        <b>{{ risk ? summary.major : '—' }}</b><span>高风险联用组合</span>
      </el-card>
      <el-card shadow="never">
        <b>{{ risk ? summary.moderate : '—' }}</b><span>中等风险联用组合</span>
      </el-card>
      <el-card shadow="never">
        <b>{{ risk ? summary.unrecorded : '—' }}</b><span>暂无组合记录或数据不足</span>
      </el-card>
      <el-card shadow="never">
        <b>{{ todayCount ?? '—' }}</b><span>今日已记录服药</span>
        <small>仅统计主动登记</small>
      </el-card>
    </div>

    <el-card shadow="never" class="board-section">
      <template #header>我的药箱</template>
      <el-button v-if="!boxReady && !busy" @click="load">药箱加载失败，点击重试</el-button>
      <el-empty v-else-if="boxReady && !box.length" description="药箱还是空的，添加正在使用的药物后会显示个人摘要。" />
      <div v-else class="board-drugs">
        <span v-for="item in box" :key="item.drug_id" class="ph-pouch">
          {{ item.drug_name }}
        </span>
      </div>
    </el-card>

    <el-card shadow="never" class="board-section">
      <template #header>
        <div class="board-card-head">
          <span>个人服药记录</span>
          <small v-if="recordsTotal" class="ph-muted">共 {{ recordsTotal }} 条</small>
        </div>
      </template>
      <form v-if="boxReady" class="record-form" @submit.prevent="addRecord">
        <div class="record-grid">
          <div class="record-field">
            <span>药物（来自药箱）</span>
            <el-select v-model="recordForm.drug_id" filterable :disabled="!box.length"
                       placeholder="请先添加药箱药物">
              <el-option v-for="item in box" :key="item.drug_id"
                         :label="item.drug_name" :value="item.drug_id" />
            </el-select>
          </div>
          <div class="record-field">
            <span>服药日期</span>
            <el-date-picker v-model="recordForm.date" type="date" value-format="YYYY-MM-DD"
                            format="YYYY-MM-DD" :clearable="false"
                            :disabled-date="disableFutureDate" placeholder="选择日期" />
          </div>
          <div class="record-field">
            <span>服药时间</span>
            <el-time-picker v-model="recordForm.time" value-format="HH:mm"
                            format="HH:mm" :clearable="false" placeholder="选择时间" />
          </div>
          <div class="record-field">
            <span>剂量（选填）</span>
            <el-input v-model="recordForm.dosage" maxlength="120"
                      placeholder="如：1 片 / 5 mg" />
          </div>
          <div class="record-field record-field--wide">
            <span>备注（选填）</span>
            <el-input v-model="recordForm.note" maxlength="500"
                      placeholder="如：饭后服用、漏服补记" />
          </div>
        </div>
        <div class="record-actions">
          <span v-if="!box.length" class="ph-muted">药箱为空，请先到“我的药箱”添加药物后再记录。</span>
          <el-button type="primary" native-type="submit" :loading="savingRecord"
                     :disabled="!box.length">记录服药</el-button>
        </div>
      </form>
      <el-button v-if="recordsError" :loading="loadingRecords" @click="loadRecords">服药记录加载失败，点击重试</el-button>
      <el-table v-else v-loading="loadingRecords" :data="records" size="small"
                empty-text="还没有服药记录">
        <el-table-column label="服药时间" min-width="145">
          <template #default="{ row }">{{ formatTakenAt(row.taken_at) }}</template>
        </el-table-column>
        <el-table-column prop="drug_name" label="药物" min-width="130" />
        <el-table-column label="剂量" min-width="100">
          <template #default="{ row }">{{ row.dosage || '未填写' }}</template>
        </el-table-column>
        <el-table-column label="备注" min-width="170">
          <template #default="{ row }">{{ row.note || '—' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="76" align="right">
          <template #default="{ row }">
            <el-button link type="danger" @click="removeRecord(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <p v-if="recordsTotal > records.length" class="ph-muted record-more">
        仅显示最近 {{ records.length }} 条，共 {{ recordsTotal }} 条记录。
      </p>
      <p class="ph-hint record-note">
        这里只保存你主动填写的服药登记，用于个人回顾；不能证明实际服药，也不构成依从性评估或医疗建议。
      </p>
    </el-card>

    <el-card shadow="never" class="board-section">
      <template #header>当前药箱提醒（不根据服药记录推断）</template>
      <el-button v-if="!risk" :loading="busy" @click="load">暂时无法获取风险数据，点击重试</el-button>
      <el-empty v-else-if="!reminders.length" description="暂无重点提醒，不代表可以安全用药。请到我的药箱核对全部组合及人群标签。" />
      <el-table v-else :data="reminders" size="small">
        <el-table-column prop="title" label="药物组合 / 提醒" min-width="190" />
        <el-table-column prop="label" label="提示类型" width="140" />
        <el-table-column prop="detail" label="说明" min-width="260" />
      </el-table>
    </el-card>

    <p class="ph-muted board-disclaimer">
      {{ risk?.disclaimer }}
    </p>
  </div>
</template>

<style scoped>
.board-kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 14px;
  margin-bottom: 14px;
}
.board-kpis .el-card { height: 100%; }
.board-kpis b { display: block; font-size: 26px; color: var(--ph-ink); }
.board-kpis span { display: block; margin-top: 5px; color: var(--ph-muted); font-size: 13px; }
.board-kpis small { display: block; margin-top: 2px; color: var(--ph-ink-3); font-size: 11px; }
.board-section { margin-bottom: 14px; }
.board-drugs { display: flex; flex-wrap: wrap; gap: 8px; }
.board-card-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.record-form { margin-bottom: 16px; }
.record-grid {
  display: grid;
  grid-template-columns: minmax(180px, 1.4fr) minmax(130px, 1fr) minmax(110px, .8fr) minmax(150px, 1.2fr);
  gap: 12px;
}
.record-field { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
.record-field > span { color: var(--ph-ink-2); font-size: 12px; }
.record-field--wide { grid-column: 1 / -1; }
.record-field :deep(.el-select),
.record-field :deep(.el-date-editor),
.record-field :deep(.el-input) { width: 100%; }
.record-actions {
  display: flex; align-items: center; justify-content: flex-end; gap: 12px;
  margin-top: 12px; min-height: 32px;
}
.record-actions .ph-muted { margin-right: auto; }
.record-more { margin: 8px 0 0; }
.record-note { margin-top: 12px; }
.board-disclaimer { margin: 8px 2px; }
@media (max-width: 900px) {
  .record-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 560px) {
  .record-grid { grid-template-columns: 1fr; }
  .record-actions { flex-wrap: wrap; }
}
</style>
