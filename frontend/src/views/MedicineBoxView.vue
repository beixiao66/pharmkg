<script setup>
import { ref, onMounted, computed, watch } from 'vue'
import { ElMessage } from 'element-plus'
import api, { humanizeError } from '../api'
import { levelLabel } from '../labels'
import RiskCard from '../components/RiskCard.vue'
import EvidenceGraph from '../components/EvidenceGraph.vue'

const box = ref([])
const risk = ref(null)
const riskError = ref('')
const vocab = ref([])
const tags = ref([])
//: 决策 #42：人群与过敏史是**两个字段**（过敏史不是「人群」，原来混在一起
//: 逼得界面只能叫「人群 / 过敏史」来打补丁）。
const allergyTags = ref([])
const q = ref('')
const hits = ref([])
//: 检索的三态。**必须都记下来**，否则页面无法区分
//: 「没点」「没找到」「报错了」——而用户看到的都是"没反应"。
const searching = ref(false)
const searched = ref(false)
const lastQ = ref('')
//: 检索的总数与被截断标记（后端返回）。**截断必须显示出来**，见 search() 里的说明。
const meta = ref({ total: 0, truncated: false, matchedBy: null, aliasMatch: null })
const MATCH_HINT = {
  pinyin: '同音字也能查到',
  'pinyin-prefix': '按读音前缀找到',
  'name-variant': '已按常见盐型写法匹配',
}

//: 药箱里已有的 id 集合。
//: 候选列表里已加入的那条要标出来并禁用——不然用户会重复点，
//: 后端返回 409，界面上看起来像"加不进去"。
const boxIds = computed(() => new Set((box.value || []).map((b) => b.drug_id)))

//: 把输入框清空 = 回到初始态。
//: 不然上一次的"共 N 条"或"没找到"会一直挂在页面上，看起来像在说当前输入。
watch(q, (v) => {
  if (v.trim()) return
  hits.value = []
  searched.value = false
  meta.value = { total: 0, truncated: false, matchedBy: null, aliasMatch: null }
})


//: 右侧顶部的汇总条。为什么需要：原来的层级是"先看 ① 的逐对列表"，
//: 用户要滚到底才知道一共几对、几对是高风险。**结论应该在最上面。**
const summary = computed(() => {
  const r = risk.value || {}
  const pairs = r.pairs || []
  const byLevel = (lv) => pairs.filter((p) => p.level === lv).length
  return {
    drugs: (box.value || []).length,
    checked: (r.coverage && r.coverage.pairs_checked) ?? pairs.length,
    major: byLevel("Major"),
    moderate: byLevel("Moderate"),
    none: pairs.filter((p) => !p.level).length,
  }
})

//: 词表按 group 拆开；**每个选项都显示图谱里有几条边**（0 就说"暂无数据"），
//: 否则用户会以为「标了就一定查得到」。
const popVocab = computed(() => vocab.value.filter((v) => v.group === 'population'))
const allergyVocab = computed(() => vocab.value.filter((v) => v.group === 'allergy'))
function tagLabel(v) {
  return v.mapped ? `${v.tag}（图谱 ${v.edges} 条）` : `${v.tag}（暂无数据）`
}

async function load() {
  risk.value = null
  riskError.value = ''
  try {
    const [medicines, vocabulary] = await Promise.all([
      api.get('/medicine-box'), api.get('/medicine-box/population-vocabulary'),
    ])
    box.value = medicines.data
    vocab.value = vocabulary.data
    risk.value = (await api.get('/medicine-box/risk')).data
    tags.value = [...(risk.value.population_tags || [])]
    allergyTags.value = [...(risk.value.allergy_history || [])]
  } catch (error) { riskError.value = '无法完成药箱检查：' + humanizeError(error) }
}

async function search() {
  const qv = q.value.trim()
  if (!qv) return
  // ⚠️ 原来这里是**没有 try/catch 的**：一旦请求失败（后端没开、401、代理不通…），
  //    异常直接冒到控制台，页面上**什么都不显示** —— 用户的体验就是"点了没反应"。
  //    **静默失败比报错更难排查**，所以这里必须把结果和错误都摆到页面上。
  searching.value = true
  lastQ.value = qv
  try {
    // ⚠️ 后端现在返回 {items, total, limit, truncated}，**不是裸数组**——
    //    因为「被截断」必须能告诉用户（实测：以「卡」开头 29 个药，
    //    LIMIT 10 把卡维地洛片切掉了，页面却毫无提示）。
    const { data } = await api.get('/drugs/search', { params: { q: qv } })
    hits.value = data.items
    meta.value = { total: data.total, truncated: data.truncated,
                  matchedBy: data.matched_by || null, aliasMatch: data.alias_match || null }
    searched.value = true
  } catch (e) {
    hits.value = []
    meta.value = { total: 0, truncated: false, matchedBy: null, aliasMatch: null }
    searched.value = false
    ElMessage.error('检索失败：' + humanizeError(e))
  } finally {
    searching.value = false
  }
}

//: 每次"加入"只让被点的那一个按钮转圈。
//: 原来共用一个 busy，点一个药所有候选按钮一起 loading，看起来像整页卡住。
const addingId = ref('')

async function add(id) {
  addingId.value = id
  try {
    await api.post('/medicine-box', { drug_id: id })
    ElMessage.success('已加入药箱')
    // ⚠️ **不要再清空 hits / q**。
    //    原来这里清空搜索结果，却没清 `searched` 标记 ——
    //    于是页面同时显示两条互相打架的信息：
    //      药箱里有「卡维地洛片」＋「图谱里没有以「卡维」开头的药物」。
    //    用户报的正是这个：明明加进去了，提示却说查不到。
    //    现在保留结果列表，把已加入的那条标成"已在药箱"并禁用——
    //    药箱本来就要连加好几个药，逐条加比每次重搜顺手。
    await load()
  } catch (e) {
    // 同样**不要**把 detail 直接甩给用户：422 的 detail 是数组（见 src/api.js 的说明）
    ElMessage.error(humanizeError(e))
  } finally {
    addingId.value = ''
  }
}

async function remove(id) {
  await api.delete('/medicine-box/' + encodeURIComponent(id))
  await load()
}

async function saveTags() {
  try {
    await api.patch('/auth/me/population-tags',
                    { tags: tags.value, allergy_history: allergyTags.value })
    ElMessage.success('人群标签已保存')
    await load()
  } catch (e) {
    // ⚠️ 这里的 422 尤其重要：人群标签非法时后端返回的是**数组型** detail，
    //    里面写着"不支持的人群标签 [...]；可用的是 [...]"。第一版把它
    //    JSON.stringify 成一坨，用户完全看不懂。humanizeError 会把
    //    这类数组逐条翻成人话。
    ElMessage.error(humanizeError(e))
  }
}

onMounted(load)

// 由 risk 结果**在客户端拼出子图**：节点＝药箱里的药 + 命中的禁忌对象，
// 边＝有记录的相互作用 + 人群禁忌。这样不用为画图再开后端接口。
const graph = computed(() => {
  if (!risk.value) return { nodes: [], edges: [] }
  const nodes = new Map()
  const edges = []
  const links = new Set()
  for (const b of box.value) nodes.set(b.drug_id, { id: b.drug_id, label: b.drug_name, type: 'Drug' })
  const drugs = new Map([...nodes.values()].map((drug) => [drug.label, drug]))
  for (const p of risk.value.pairs) {
    if (p.match_method === 'ingredient' && p.ingredients?.length === 2) {
      const [left, right] = p.ingredients
      for (const [name, ingredient] of [[p.drug_a, left], [p.drug_b, right]]) {
        const drug = drugs.get(name)
        if (!drug || links.has(drug.id)) continue
        nodes.set(ingredient.id, { id: ingredient.id, label: ingredient.name, type: 'Ingredient' })
        edges.push({ source: drug.id, target: ingredient.id, label: '含有成分', directed: true })
        links.add(drug.id)
      }
      const key = [left.id, right.id].sort().join(':')
      if (p.level && nodes.has(left.id) && nodes.has(right.id) && !links.has(key)) {
        edges.push({ source: left.id, target: right.id, label: levelLabel(p.level), directed: false })
        links.add(key)
      }
      continue
    }
    if (!p.level) continue
    const first = drugs.get(p.drug_a)
    const second = drugs.get(p.drug_b)
    if (first && second)
        // 直接画出来会让界面上同时出现「高风险」和「Major」两种说法。
        edges.push({ source: first.id, target: second.id, label: levelLabel(p.level) || '相互作用',
                     directed: false })
  }
  for (const h of risk.value.population) {
    const d = [...nodes.values()].find((n) => n.label === h.drug)
    if (!d) continue
    const tid = 'pop:' + h.tag
    if (!nodes.has(tid)) nodes.set(tid, { id: tid, label: h.tag, type: 'Population' })
    edges.push({ source: d.id, target: tid, label: '禁忌', directed: true })
  }
  return { nodes: [...nodes.values()], edges }
})
</script>

<template>
  <div>
    <header class="ph-page">
      <h1>我的药箱</h1>
      <p>把正在吃的药加进来，逐对检查相互作用与人群禁忌。</p>
    </header>
    <el-row :gutter="16">
    <el-col :span="9">
      <el-card>
        <template #header>我的药箱（{{ box.length }}）</template>
        <el-input v-model="q" placeholder="输入药名前缀，如 卡维地洛" data-test="drug-q"
                  @keyup.enter="search">
          <template #append><el-button @click="search" :loading="searching"
                                       data-test="drug-search">检索</el-button></template>
        </el-input>
        <!-- ⚠️ 三种结果都必须有反馈。原来只在"有结果"时渲染，
             于是"点了没反应""没找到""请求报错"三种情况**在页面上长得一模一样**——
             用户没法判断，只能来问我。 -->
        <div v-if="hits.length" style="margin-top:8px" data-test="search-hits">
          <!-- ⚠️ 「被截断」必须说出来。实测：以「卡」开头 29 个药，
               原来 LIMIT 10 把「卡维地洛片」（第 17 位）切掉了，
               页面毫无提示 → 用户以为图谱里没有这个药。 -->
          <!-- 按读音兜底：字面没查到、但同音找到时，必须说清楚是"按读音"，
             否则用户会以为系统认得这个错别字 -->
        <el-alert v-if="meta.matchedBy" type="info" :closable="false"
          style="margin-bottom:6px" data-test="search-pinyin"
          :title="meta.matchedBy === 'alias'
            ? `没有字面匹配，已按别名「${meta.aliasMatch.alias}」匹配到 ${meta.total} 条具体药品，请核对后选择`
            : `没有字面匹配，${MATCH_HINT[meta.matchedBy] || '已找到匹配'} ${meta.total} 个`"
          :description="meta.matchedBy === 'alias'
            ? `标准药名：${meta.aliasMatch.target_prefixes.join('、')} · 来源：${meta.aliasMatch.source}`
            : ''" />
        <el-alert v-if="meta.truncated" type="warning" :closable="false"
                    style="margin-bottom:6px" data-test="search-truncated"
                    :title="`共 ${meta.total} 条，只显示了前 ${hits.length} 条 —— 请多输几个字缩小范围`" />
          <span v-else class="ph-muted">
            共 {{ meta.total }} 条
          </span>
          <div style="margin-top:6px">
            <el-button v-for="h in hits" :key="h.id" size="small" style="margin:4px"
                       :loading="addingId === h.id"
                       :disabled="boxIds.has(h.id)"
                       @click="add(h.id)">
              {{ boxIds.has(h.id) ? h.name + '（已加入）' : '+ ' + h.name }}
            </el-button>
          </div>
        </div>
        <el-alert v-else-if="searched" type="info" :closable="false"
                  style="margin-top:8px" data-test="search-empty"
                  :title="`图谱里没有以「${lastQ}」开头的药物。换个前缀试试（如只输前两个字）。`" />
        <el-divider />
        <el-empty v-if="!box.length" description="药箱是空的" />
        <!-- 药名用"药袋标签"而不是可关闭的 el-tag：
             el-tag 的 × 太小、颜色又跟着主题走，一排药名看起来像"筛选条件"。
             这里是**一位用户在吃的药**，形状该像药袋上贴的那张纸。 -->
        <div v-if="box.length" class="mb-drugs">
          <span v-for="b in box" :key="b.drug_id"
                class="ph-pouch ph-pouch--tilt" :data-test="'box-' + b.drug_name">
            {{ b.drug_name }}
            <button type="button" class="ph-pouch__x"
                    :aria-label="`从药箱移除 ${b.drug_name}`"
                    @click="remove(b.drug_id)">×</button>
          </span>
        </div>
        <el-divider />
        <!-- 决策 #42：人群与过敏史**分开两个选择器**，且每个选项自带**图谱覆盖度**。
             覆盖度必须显示：`儿童`/`老年`/… 在图里一条边都没有，
             只说「标了就会查」会让用户得到"没查到风险"＝假的安全感。 -->
        <div class="mb-label">
          我的人群（括号内为相关禁忌记录数）
        </div>
        <el-select v-model="tags" multiple size="small" style="width:100%"
                   placeholder="如 妊娠期 / 哺乳期 / 儿童" data-test="tag-select">
          <el-option v-for="v in popVocab" :key="v.tag" :label="tagLabel(v)"
                     :value="v.tag" />
        </el-select>
        <div class="mb-label">
          我的过敏史
        </div>
        <el-select v-model="allergyTags" multiple size="small" style="width:100%"
                   placeholder="如 大环内酯类药物过敏" data-test="allergy-select">
          <el-option v-for="v in allergyVocab" :key="v.tag" :label="tagLabel(v)"
                     :value="v.tag" />
        </el-select>
        <el-button size="small" type="primary" style="margin-top:8px"
                   @click="saveTags" data-test="save-tags">保存</el-button>
      </el-card>
    </el-col>
    <el-col :span="15">
      <el-card v-if="risk">
        <template #header>药箱联用风险与禁忌提示</template>

          <!-- 汇总条：先给结论，再给逐对明细 -->
          <div class="mb-sum">
            <div class="mb-sum__i">
              <b>{{ summary.drugs }}</b><span>药箱药物</span>
            </div>
            <div class="mb-sum__i">
              <b>{{ summary.checked }}</b><span>已查询组合</span>
            </div>
            <div class="mb-sum__i" :class="{ 'mb-sum__i--bad': summary.major }">
              <b>{{ summary.major }}</b><span>高风险</span>
            </div>
            <div class="mb-sum__i" :class="{ 'mb-sum__i--warn': summary.moderate }">
              <b>{{ summary.moderate }}</b><span>中等风险</span>
            </div>
            <div class="mb-sum__i">
              <b>{{ summary.none }}</b><span>未分级或成分重复</span>
            </div>
          </div>
        <RiskCard :risk="risk" />
        <h3 class="mb-h">④ 证据子图</h3>
        <EvidenceGraph :graph="graph" />
        <el-alert type="error" :closable="false" style="margin-top:12px"
                  :title="risk.disclaimer" />
        <p class="ph-muted">{{ risk.attribution }}</p>
      </el-card>
      <el-card v-else-if="riskError">
        <el-alert type="warning" :closable="false" :title="riskError" />
        <el-button @click="load">重试</el-button>
      </el-card>
      <el-card v-else><el-skeleton :rows="6" animated /></el-card>
    </el-col>
    </el-row>
  </div>
</template>

<style scoped>
/* 汇总条：结论先行的五格。
   不做五个"小卡片"——底色一填，五格就和下面的清单抢注意力；
   这里只用一条 2px 竖线做分隔，数字本身够大就够醒目。 */
.mb-sum {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: var(--ph-s3);
  margin-bottom: var(--ph-s4);
  padding-bottom: var(--ph-s4);
  border-bottom: 1px solid var(--ph-line);
}
.mb-sum__i {
  padding: 2px 0 2px 12px;
  border-radius: 0;
  background: transparent;
  border-left: 2px solid var(--ph-line-strong);
}
.mb-sum__i b {
  display: block;
  font-size: 24px;
  line-height: 1.2;
  font-weight: 700;
  color: var(--ph-ink);
  font-variant-numeric: tabular-nums;
  letter-spacing: -.02em;
}
.mb-sum__i span {
  display: block;
  margin-top: 3px;
  font-size: 11px;
  color: var(--ph-ink-3);
}
/* 有风险时那一格才染色——**颜色只在有问题时出现**，平时是灰线 */
.mb-sum__i--bad { border-left-color: var(--ph-danger); }
.mb-sum__i--bad b { color: var(--ph-danger); }
.mb-sum__i--warn { border-left-color: var(--ph-warn); }
.mb-sum__i--warn b { color: var(--ph-warn); }

/* 药袋标签排成一行一行的，像药盒上贴的标签 */
.mb-drugs {
  display: flex; flex-wrap: wrap; gap: 6px;
  margin-bottom: var(--ph-s2);
}
.mb-h {
  margin: var(--ph-s5) 0 var(--ph-s2);
  font-size: 13px; font-weight: 650;
  color: var(--ph-ink);
}
.mb-label {
  font-size: 12px; color: var(--ph-ink-2);
  margin: var(--ph-s4) 0 5px;
}

@media (max-width: 900px) {
  .mb-sum { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .mb-sum__i b { font-size: 20px; }
}
</style>
