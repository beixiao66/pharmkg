<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import api, { humanizeError } from '../api'
import { typeLabel } from '../labels'

const q = ref(null)
const busy = ref(false)

async function load() {
  busy.value = true
  try {
    q.value = (await api.get('/quality/graph')).data
  } catch (e) {
    ElMessage.error('加载质量数据失败：' + humanizeError(e))
  } finally {
    busy.value = false
  }
}
onMounted(load)

const scale = computed(() => q.value?.scale || {})
const labels = computed(() =>
  Object.entries(scale.value.nodes_by_label || {})
    .filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]))
//: 按标签取节点数（四宫格里要用药物 / 疾病的绝对值）。
const countOfLabel = (name) => scale.value.nodes_by_label?.[name] || 0

//: 大数字统一格式化：规模数字上千分位比裸数字好读。
const fmt = (n) => (typeof n === "number" ? n.toLocaleString("en-US") : "—")

const rels = computed(() =>
  Object.entries(scale.value.edges_by_type || {})
    .sort((a, b) => b[1] - a[1]).slice(0, 10))

//: ⚠️ 「判定」与「能否清洗」这两列是**人工判断**，来自 docs/图谱质量报告.md，
//: 不是脚本算出来的。脚本只给数字——**数字不会告诉你该不该删**。
//: 把判断和数字并排放在一起，是为了让看的人分清哪部分是事实、哪部分是结论。
//:
//: 颜色只标"结论的三种状态"，不用 ✅/❌ 表情：
//:   ok=可以清洗、no=不该动、fix=要改的是判据或槽位。
//: 表情在表格里大小不齐、还带自己的配色，会破坏这一页"克制"的基调。
const VERDICTS = [
  { key: 'self_loop', name: '自环', verdict: '确定的图论错误', can: '可以清洗', tone: 'ok',
    why: '一个疾病不可能是自己的伴随疾病（上游 OpenCMKG 的缺陷）' },
  { key: 'dosage_split', name: '剂型分裂', verdict: '数据固有形状，不该合并',
    can: '不该清洗', tone: 'no',
    why: '每个剂型都是独立注册药品；要的是实体链接归一化，不是合并节点' },
  { key: 'junk_concat', name: '拼接垃圾 · 截断碎片', verdict: '真垃圾',
    can: '可以清洗', tone: 'ok', why: '18AA-Ⅰ / Ⅰ / SP 这类碎片被当成了药' },
  { key: 'junk_concat', name: '拼接垃圾 · 超长 ≥12 字', verdict: '精度低',
    can: '判据要重写', tone: 'fix',
    why: '多数是合法疫苗株名（甲型流感病毒A/越南/1194/2004(H5N1)株抗原…）；' +
         '少数是「整理者的注释混进了名字」' },
  { key: 'person_noise', name: '人名噪声', verdict: '实测为 0，该靶点不成立',
    can: '—', tone: 'none', why: '带 医生/教授/氏 标记的一个都没有（是 0，不是"未发现"）' },
  { key: 'oov', name: 'OOV 实体', verdict: 'schema 与抽取目标未对齐',
    can: '要改槽位定义', tone: 'fix',
    why: '样本里有 基因型/检查指标/过敏史 —— 既不是疾病也不是人群' },
]

function num(key, field) {
  const v = q.value?.[key]
  return v && typeof v === 'object' ? (v[field] ?? 0) : 0
}
const junkFragment = computed(() => num('junk_concat', 'fragment_count'))
const junkLong = computed(() => num('junk_concat', 'too_long_count'))
</script>

<template>
  <div v-loading="busy">
    <header class="ph-page">
      <h1>数据看板</h1>
      <p>图谱规模、质量诊断与评测指标；每个数字都标出处与口径。</p>
    </header>
    <el-card v-if="q" shadow="never" style="margin-bottom:14px">
      <template #header>图谱规模</template>
        <!-- 四宫格 KPI：规模本身就是这套系统的可信度来源，值得给大字号。
             原来用 el-statistic 排成一行，数字和正文一样大，等于没说。 -->
        <div class="kpi">
          <div class="kpi__item">
            <b>{{ fmt(scale.nodes_total) }}</b><span>节点总数</span>
          </div>
          <div class="kpi__item">
            <b>{{ fmt(scale.edges_total) }}</b><span>关系总数</span>
          </div>
          <div class="kpi__item">
            <b>{{ fmt(countOfLabel("Drug")) }}</b><span>药物</span>
          </div>
          <div class="kpi__item">
            <b>{{ fmt(countOfLabel("Disease")) }}</b><span>疾病</span>
          </div>
        </div>
        <p class="ph-muted" style="margin-top:var(--ph-s3)">
          快照生成于 <b>{{ (q._meta && q._meta.generated_at) || "未知" }}</b>
          {{ (q._meta && q._meta.note) ? "｜" + q._meta.note : "" }}
        </p>
    </el-card>

    <el-row v-if="q" :gutter="14">
      <el-col :span="11">
        <el-card shadow="never"><template #header>实体分布（按标签）</template>
          <el-table :data="labels" size="small" data-test="label-table">
            <el-table-column label="标签">
              <template #default="{ row }">{{ typeLabel(row[0]) }}</template>
            </el-table-column>
            <el-table-column prop="1" label="数量" align="right" />
          </el-table>
        </el-card>
      </el-col>
      <el-col :span="13">
        <el-card shadow="never"><template #header>关系分布（前 10 类）</template>
          <el-table :data="rels" size="small">
            <el-table-column label="关系类型">
              <template #default="{ row }">{{ typeLabel(row[0]) }}</template>
            </el-table-column>
            <el-table-column prop="1" label="数量" align="right" />
          </el-table>
        </el-card>
      </el-col>
    </el-row>

    <el-card v-if="q" shadow="never" style="margin-top:14px">
      <template #header>
        五个靶点（<span class="db-warn">数字是脚本算的，判定是人下的</span>）
      </template>
      <el-table :data="VERDICTS" size="small" data-test="verdict-table">
        <el-table-column prop="name" label="靶点" width="150" />
        <el-table-column label="实测" width="150">
          <template #default="{ row }">
            <span v-if="row.name === '自环'">{{ num('self_loop', 'count') }}</span>
            <span v-else-if="row.name === '剂型分裂'">
              {{ num('dosage_split', 'split_bases') }} 主成分 /
              {{ num('dosage_split', 'split_drugs') }} 药
            </span>
            <span v-else-if="row.name.includes('截断')">{{ junkFragment }}</span>
            <span v-else-if="row.name.includes('超长')">{{ junkLong }}</span>
            <span v-else-if="row.name === '人名噪声'">
              {{ num('person_noise', 'drug_marked_count') }} /
              {{ num('person_noise', 'disease_marked_count') }}
            </span>
            <span v-else-if="row.name === 'OOV 实体'">{{ num('oov', 'oov_count') }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="verdict" label="判定" width="200" />
        <el-table-column label="能否直接用于清洗" width="150">
          <template #default="{ row }">
            <span class="db-can" :class="`db-can--${row.tone}`">{{ row.can }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="why" label="依据" />
      </el-table>
      <p class="ph-muted" style="margin:8px 0 0">
        详见 <code>docs/图谱质量报告.md</code>。完整清单（含每个靶点的样例）在下面。
      </p>
    </el-card>

    <el-card v-if="q" shadow="never" style="margin-top:14px">
      <template #header>样例（判断"脏成什么样"靠这个，不靠数字）</template>
      <el-collapse data-test="samples">
        <el-collapse-item title="自环" name="a">
          <pre class="samp">{{ JSON.stringify(q.self_loop && q.self_loop.samples, null, 1) }}</pre>
        </el-collapse-item>
        <el-collapse-item title="剂型分裂" name="b">
          <pre class="samp">{{ JSON.stringify(q.dosage_split && q.dosage_split.samples, null, 1) }}</pre>
        </el-collapse-item>
        <el-collapse-item title="拼接垃圾（截断碎片 / 超长）" name="c">
          <pre class="samp">{{ JSON.stringify(q.junk_concat, null, 1) }}</pre>
        </el-collapse-item>
        <el-collapse-item title="人名噪声 + 2–3 字短名抽样" name="d">
          <pre class="samp">{{ JSON.stringify(q.person_noise, null, 1) }}</pre>
        </el-collapse-item>
        <el-collapse-item title="OOV 实体（schema 与抽取目标未对齐的证据）" name="e">
          <pre class="samp">{{ JSON.stringify(q.oov, null, 1) }}</pre>
        </el-collapse-item>
      </el-collapse>
    </el-card>
  </div>
</template>

<style scoped>
.samp {
  background: #f5f5f2;
  padding: 8px;
  border-radius: 4px;
  font-family: var(--ph-mono);
  font-size: 11.5px;
  max-height: 260px;
  overflow: auto;
  margin: 0;
}
/* "判定是人下的"这句用警示色，但只用一次——
   整块都染色就等于没强调 */
.db-warn { color: var(--ph-warn); }

/* 清洗结论的三种状态：可以 / 不该动 / 要改判据。
   颜色只区分语义，不加底色——表格里再铺浅色块就花了。 */
.db-can { font-size: 12.5px; }
.db-can--ok { color: var(--ph-accent); font-weight: 600; }
.db-can--no { color: var(--ph-ink-3); }
.db-can--fix { color: var(--ph-warn); }
.db-can--none { color: var(--ph-ink-3); }
</style>

<style scoped>
/* 四宫格 KPI：大数字 + 小标签，等宽数字让四列对齐。
   与药箱的汇总条同一套形制（无底色 + 2px 竖线）——两个页面都在"报数"，
   形制一致，用户不用重新学怎么读。 */
.kpi {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--ph-s4);
}
.kpi__item {
  padding: 2px 0 2px 12px;
  border-left: 2px solid var(--ph-line-strong);
  border-radius: 0;
  background: transparent;
}
.kpi__item b {
  display: block;
  font-size: 26px;
  line-height: 1.2;
  font-weight: 700;
  letter-spacing: -.02em;
  color: var(--ph-ink);
  font-variant-numeric: tabular-nums;
}
.kpi__item span {
  display: block;
  margin-top: 2px;
  font-size: 12px;
  color: var(--ph-ink-3);
}
@media (max-width: 900px) {
  .kpi { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .kpi__item b { font-size: 20px; }
}
</style>
