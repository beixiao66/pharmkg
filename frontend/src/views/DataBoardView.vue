<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import api, { humanizeError } from '../api'
import { levelLabel } from '../labels'

const box = ref([])
const risk = ref(null)
const busy = ref(false)

const summary = computed(() => {
  const pairs = risk.value?.pairs || []
  return {
    drugs: box.value.length,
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
        detail: pair.risk_hint || pair.note || pair.level_label,
        level: pair.level,
      })
    }
  }
  for (const item of risk.value?.population || []) {
    entries.push({
      title: `${item.drug} · ${item.tag}`,
      detail: item.evidence || '说明书记录了相关禁忌，请咨询医生或药师。',
      level: 'Major',
    })
  }
  return entries
})

async function load() {
  busy.value = true
  try {
    const [boxResponse, riskResponse] = await Promise.all([
      api.get('/medicine-box'), api.get('/medicine-box/risk'),
    ])
    box.value = boxResponse.data
    risk.value = riskResponse.data
  } catch (error) {
    ElMessage.error('加载个人用药摘要失败：' + humanizeError(error))
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="busy">
    <header class="ph-page">
      <h1>我的用药看板</h1>
      <p>查看个人药箱中的药物组合与知识图谱提醒。</p>
    </header>

    <el-row :gutter="14" class="board-kpis">
      <el-col :xs="12" :sm="6"><el-card shadow="never">
        <b>{{ summary.drugs }}</b><span>药箱药物</span>
      </el-card></el-col>
      <el-col :xs="12" :sm="6"><el-card shadow="never">
        <b>{{ summary.major }}</b><span>高风险组合</span>
      </el-card></el-col>
      <el-col :xs="12" :sm="6"><el-card shadow="never">
        <b>{{ summary.moderate }}</b><span>中等风险组合</span>
      </el-card></el-col>
      <el-col :xs="12" :sm="6"><el-card shadow="never">
        <b>{{ summary.unrecorded }}</b><span>图谱未收录组合</span>
      </el-card></el-col>
    </el-row>

    <el-card shadow="never" class="board-section">
      <template #header>我的药箱</template>
      <el-empty v-if="!box.length" description="药箱还是空的，添加正在使用的药物后会显示个人摘要。" />
      <div v-else class="board-drugs">
        <span v-for="item in box" :key="item.drug_id" class="ph-pouch">
          {{ item.drug_name }}
        </span>
      </div>
    </el-card>

    <el-card shadow="never" class="board-section">
      <template #header>需要留意</template>
      <el-empty v-if="!reminders.length" description="当前没有高风险、中等风险、未知程度或未收录组合提醒；没有提醒不代表安全。" />
      <el-table v-else :data="reminders" size="small">
        <el-table-column prop="title" label="药物组合 / 提醒" min-width="190" />
        <el-table-column label="图谱结果" width="130">
          <template #default="{ row }">
            {{ row.level ? levelLabel(row.level) : '未收录' }}
          </template>
        </el-table-column>
        <el-table-column prop="detail" label="说明" min-width="260" />
      </el-table>
    </el-card>

    <p class="ph-muted board-disclaimer">
      {{ risk?.disclaimer || '图谱未收录不代表安全；本摘要不能替代医生或药师判断。' }}
    </p>
  </div>
</template>

<style scoped>
.board-kpis { margin-bottom: 14px; }
.board-kpis .el-card { height: 100%; }
.board-kpis b { display: block; font-size: 26px; color: var(--ph-ink); }
.board-kpis span { display: block; margin-top: 5px; color: var(--ph-muted); font-size: 13px; }
.board-section { margin-bottom: 14px; }
.board-drugs { display: flex; flex-wrap: wrap; gap: 8px; }
.board-disclaimer { margin: 8px 2px; }
</style>
