<script setup>
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import api, { humanizeError } from '../api'

// ── 按病查药 ──────────────────────────────────────────────────
const diseaseQ = ref('')
const diseaseHits = ref([])
const picked = ref('')
const drugs = ref(null)          // DiseaseDrugs 响应
const busyD = ref(false)

async function searchDisease() {
  const q = diseaseQ.value.trim()
  if (!q) return
  busyD.value = true
  diseaseHits.value = []
  drugs.value = null
  try {
    diseaseHits.value = (await api.get('/query/diseases', { params: { q } })).data
    if (!diseaseHits.value.length) ElMessage.info('图谱里没有以这个前缀开头的疾病')
  } catch (e) {
    ElMessage.error('疾病检索失败：' + humanizeError(e))
  } finally {
    busyD.value = false
  }
}

async function loadDrugs(name) {
  picked.value = name
  drugs.value = null
  try {
    drugs.value = (await api.get('/query/disease-drugs',
                                 { params: { name } })).data
  } catch (e) {
    ElMessage.error('关联药物查询失败：' + humanizeError(e))
  }
}

// ── 两两相互作用 ──────────────────────────────────────────────
const drugA = ref('')
const drugB = ref('')
const optionsA = ref([])
const optionsB = ref([])
const inter = ref(null)
const busyI = ref(false)
const interactionError = ref('')
watch([drugA, drugB], () => {
  inter.value = null
  interactionError.value = ''
}, { flush: 'sync' })

//: 示例入口。点一下就走完整查询——比让用户自己编一个名字容易，
//: 也顺带演示"这一页能查什么"。
const DISEASE_EXAMPLES = ['类风湿关节炎', '高血压', '2型糖尿病']
const PAIR_EXAMPLES = [['卡维地洛片', '依度沙班'], ['阿司匹林肠溶胶囊', '华法林钠片']]

async function useDisease(name) {
  diseaseQ.value = name
  await searchDisease()
}

async function usePair(a, b) {
  // 必须先把选项灌进去，否则 el-select 显示的是空标签（v-model 只有值）
  await Promise.all([remoteSearch(a, optionsA), remoteSearch(b, optionsB)])
  drugA.value = a
  drugB.value = b
  await checkInteraction()
}

async function remoteSearch(q, target) {
  if (!q || q.length < 1) { target.value = []; return }
  try {
    const { data } = await api.get('/drugs/search', { params: { q } })
    const items = data.items.map((x) => ({ value: x.name, label: x.name }))
    target.value = items
  } catch (error) {
    target.value = []
    ElMessage.error('药品检索失败：' + humanizeError(error))
  }
}

async function checkInteraction() {
  if (!drugA.value || !drugB.value) return
  busyI.value = true
  inter.value = null
  interactionError.value = ''
  const first = drugA.value
  const second = drugB.value
  try {
    const { data } = await api.get('/query/interaction', { params: { drug_a: first, drug_b: second } })
    if (drugA.value === first && drugB.value === second) inter.value = data
  } catch (e) {
    if (drugA.value === first && drugB.value === second) interactionError.value = '查询未完成：' + humanizeError(e)
  } finally {
    busyI.value = false
  }
}

//: 严重程度 → 印章的形制。
//: **未收录不用绿色**（绿色＝安全，而我们并不知道安全），用中性虚线章。
function stampCls(lv) {
  if (lv === 'Major') return 'ph-stamp--danger'
  if (lv === 'Moderate') return 'ph-stamp--warn'
  return 'ph-stamp--muted'
}
</script>

<template>
  <div>
    <header class="ph-page">
      <h1>用药查询</h1>
      <p>按疾病查询关联药物，或查询两种药物之间的相互作用。</p>
    </header>
    <el-card shadow="never" style="margin-bottom:14px">
      <template #header>① 按疾病查询关联药物</template>
      <el-input v-model="diseaseQ" placeholder="疾病名前缀，如 类风湿"
                data-test="disease-q" @keyup.enter="searchDisease">
        <template #append>
          <el-button :loading="busyD" data-test="disease-search"
                     @click="searchDisease">检索</el-button>
        </template>
      </el-input>

      <div class="ph-examples">
        <span>试试：</span>
        <button v-for="ex in DISEASE_EXAMPLES" :key="ex" type="button"
                class="ph-chip" @click="useDisease(ex)">{{ ex }}</button>
      </div>

      <div v-if="diseaseHits.length" style="margin-top:10px" data-test="disease-hits">
        <div style="font-size:12px;color:#909399;margin-bottom:6px">
          找到 {{ diseaseHits.length }} 种疾病（括号内为关联药物数量）
        </div>
        <el-button v-for="d in diseaseHits" :key="d.name" size="small"
                   style="margin:4px" :type="picked === d.name ? 'primary' : ''"
                   @click="loadDrugs(d.name)">
          {{ d.name }}（{{ d.drug_count }}）
        </el-button>
      </div>

      <div v-if="drugs" style="margin-top:14px" data-test="disease-result">
        <div style="font-size:13px;margin-bottom:6px">
          与 <b>{{ drugs.disease }}</b> 相关的药物共 <b>{{ drugs.total }}</b> 种
          <span v-if="drugs.truncated" style="color:#b88230">
            （结果被截断，只显示 {{ drugs.drugs.length }} 条）
          </span>
        </div>
        <el-table :data="drugs.drugs" size="small" max-height="320">
          <el-table-column prop="name" label="药物" />
          <el-table-column prop="source" label="来源" width="120" />
        </el-table>
        <el-alert type="warning" :closable="false" style="margin-top:8px"
                  :title="drugs.disclaimer" />
      </div>
    </el-card>

    <el-card shadow="never">
      <template #header>② 两味药之间有相互作用吗</template>
      <el-row :gutter="8">
        <el-col :span="10">
          <el-select v-model="drugA" filterable remote clearable
                     placeholder="第一味药（输入前缀搜索）" style="width:100%"
                     :remote-method="(q) => remoteSearch(q, optionsA)"
                     data-test="drug-a">
            <el-option v-for="o in optionsA" :key="o.value" :label="o.label"
                       :value="o.value" />
          </el-select>
        </el-col>
        <el-col :span="10">
          <el-select v-model="drugB" filterable remote clearable
                     placeholder="第二味药" style="width:100%"
                     :remote-method="(q) => remoteSearch(q, optionsB)"
                     data-test="drug-b">
            <el-option v-for="o in optionsB" :key="o.value" :label="o.label"
                       :value="o.value" />
          </el-select>
        </el-col>
        <el-col :span="4">
          <el-button type="primary" :loading="busyI" style="width:100%"
                     data-test="check-interaction"
                     @click="checkInteraction">查询</el-button>
          <el-alert v-if="interactionError" type="warning" :closable="false" :title="interactionError" />
        </el-col>
      </el-row>

      <div class="ph-examples">
        <span>试试：</span>
        <button v-for="p in PAIR_EXAMPLES" :key="p[0] + p[1]" type="button"
                class="ph-chip" @click="usePair(p[0], p[1])">{{ p[0] }} + {{ p[1] }}</button>
      </div>

      <div v-if="inter" style="margin-top:14px" data-test="interaction-result">
        <div class="qv__head">
          <b>{{ inter.drug_a }}</b> <i>↔</i> <b>{{ inter.drug_b }}</b>
          <span v-if="inter.found" class="ph-stamp" :class="stampCls(inter.level)"
                data-test="level-tag">
            {{ inter.level_label }}<template v-if="inter.level"> · {{ inter.level }}</template>
          </span>
          <!-- ⚠️ 未收录用**灰色虚线章**。绿色在中文 UI 里＝安全＝可以同服，
               而"图谱没收录"和"没有相互作用"在这里根本分不开。 -->
          <span v-else class="ph-stamp ph-stamp--muted" data-test="level-tag">
            {{ inter.level_label }}
          </span>
        </div>
        <div v-if="inter.match_method === 'direct'" class="ph-muted">匹配依据：药品节点直接记录</div>
        <div v-if="inter.note" class="ph-hint">
          {{ inter.note }}
        </div>
        <el-alert v-if="inter.risk_hint" type="warning" :closable="false"
                  style="margin-top:8px" data-test="risk-hint"
                  :title="inter.risk_hint" />
        <div style="color:#606266;font-size:12px;margin-top:8px">
          {{ inter.attribution }}<br>
          {{ inter.coverage_note }}
        </div>
        <el-alert type="info" :closable="false" style="margin-top:8px"
                  :title="inter.disclaimer" />
      </div>
    </el-card>
  </div>
</template>

<style scoped>
/* 示例入口（.ph-examples / .ph-chip）已收到 theme.css：
   查询页与图谱页原来各写一份，改一处总忘另一处。这里只留本页特有的样式。 */

/* 结果标题行：药名 + 印章 + 来源，一行读下来 */
.qv__head {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  margin-bottom: var(--ph-s2);
  font-size: 14px;
}
.qv__head b { font-weight: 650; }
.qv__head i { font-style: normal; color: var(--ph-ink-3); }
</style>
