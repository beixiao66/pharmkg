<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import api, { ASK_TIMEOUT_MS, humanizeError } from '../api'
import { isDirected, levelLabel, typeLabel } from '../labels'
import EvidenceGraph from '../components/EvidenceGraph.vue'
import DrugChoices from '../components/DrugChoices.vue'
import { buildHistory } from '../askContext'

//: 一轮一个对象：{question, answer, meta}
//: meta 里存接口返回的全部字段（意图、实体、Cypher、证据、忠实度…）。
const turns = ref([])
const q = ref('')
const busy = ref(false)
const candidatePick = ref({ turn: -1, names: [] })

//: 空态里给的三个示例。点一下就发出去——比让用户自己编一个问题容易得多，
//: 也顺带把"这个系统能问什么"演示了。
const EXAMPLES = [
  '卡维地洛和依度沙班能一起吃吗？',
  '类风湿关节炎可以用哪些药？',
  '骨肽片是治什么的？',
]
/** 消息区容器：新消息要自动滚到底部，否则用户以为没反应。 */
const scroller = ref(null)

function useExample(text) {
  q.value = text
  send()
}

// 轮次变化（发送成功 / 载入历史）后自动滚到底部
watch(turns, async () => {
  await nextTick()
  const el = scroller.value
  if (el) el.scrollTop = el.scrollHeight
}, { deep: true })

// ── 会话持久化（L7 的验收就是「刷新/重登不丢历史」）──────────────
//: ⚠️ 第一版问答页**完全没有接持久化**，`turns` 只活在内存里——刷新就丢。
//:    而 L7 的验收标准写的是「刷新/重登不丢历史」，那条此前只在 API 层测过
//:    （`l7_selftest.py`），**用户界面上并未兑现**。这里补上。
const convId = ref(null)
const convs = ref([])

const history = computed(() => buildHistory(turns.value))

async function refreshConversations() {
  try {
    convs.value = (await api.get('/conversations')).data
  } catch {
    convs.value = []          // 列表拿不到不该阻塞提问
  }
}

/** 把扁平的 messages 还原成 turns。
 *
 *  ⚠️ 消息表只持久化了 `rewritten_query / cypher / evidence`，
 *     **没有** `intent / entities / row_count`。所以恢复出来的轮次
 *     只显示答案 + 改写 + Cypher + 证据子图，**不显示那三个标签**——
 *     宁可少显示，也不要在刷新后编造它们。
 */
async function loadConversation(id) {
  busy.value = true
  turns.value = []
  convId.value = id
  pinned.value = null
  candidatePick.value = { turn: -1, names: [] }
  try {
    // ⚠️ **必须显式传 limit**。后端默认值曾经是 6（= 3 轮），前端不带参数就
    //    只拿到最后 3 轮 —— 用户的第 4 轮之前**凭空消失**，界面上没有任何提示
    //    （会话按钮显示「(18)」，点开只有 3 轮，自相矛盾）。
    //    这里显式要 200 条（= 100 轮），真的被截断时也会明确告诉用户。
    const { data } = await api.get(`/conversations/${id}/messages`,
                                   { params: { limit: 200 } })
    const out = []
    for (const m of data) {
      if (m.role === 'user') {
        out.push({ question: m.content, answer: '', meta: null })
      } else {
        const last = out[out.length - 1]
        if (!last) continue
        last.answer = m.content
        last.meta = {
          rewritten: m.rewritten_query || '',
          ...(m.clarification ? { ...m.clarification, step: '澄清' } : {}),
          cypher: m.cypher,
          evidence: m.evidence,
          restored: true,     // 标记"这是从库里恢复的"，模板据此少显示几个标签
        }
      }
    }
    turns.value = out
    // 拿到 200 条说明后面可能还有——明说，别让用户以为历史就这么多
    if (data.length >= 200) {
      ElMessage.warning('这个会话很长，只加载了最近 200 条消息')
    }
  } catch (e) {
    ElMessage.error('加载会话历史失败：' + humanizeError(e))
    turns.value = []
  } finally {
    busy.value = false
  }
}

async function newConversation() {
  busy.value = true
  try {
    const { data } = await api.post('/conversations', { title: '' })
    convId.value = data.id
    turns.value = []
    pinned.value = null
    candidatePick.value = { turn: -1, names: [] }
    await refreshConversations()
  } catch (e) {
    ElMessage.error('新建会话失败：' + humanizeError(e))
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  busy.value = true
  await refreshConversations()
  // 默认打开最近一个会话——用户刷新页面最想要的就是"接着刚才继续"
  if (convs.value.length) await loadConversation(convs.value[0].id)
  busy.value = false
})

/** 落库一轮对话（失败不影响已算出的答案）。 */
async function persist(text, data) {
  try {
    if (!convId.value) {
      const { data: c } = await api.post('/conversations', { title: '' })
      convId.value = c.id
    }
    await api.post(`/conversations/${convId.value}/messages`,
                   { role: 'user', content: text })
    await api.post(`/conversations/${convId.value}/messages`, {
      role: 'assistant', content: data.answer,
      rewritten_query: data.rewritten, cypher: data.cypher,
      evidence: data.evidence,
      clarification: data.step === '澄清' ? {
        intent: data.intent, entities: data.entities, drug_groups: data.drug_groups || [],
        drug_candidates: data.drug_candidates || [],
      } : null,
    })
    await refreshConversations()
  } catch {
    // 写库失败不该影响"答案已经算出来"这件事（/ask 与 /conversations 是分开的接口）
  }
}

async function askQuestion(raw, confirmed = false) {
  const text = String(raw || '').trim()
  if (!text || busy.value) return
  candidatePick.value = { turn: -1, names: [] }
  busy.value = true
  try {
    // ⚠️ 这里**不用**捕获后静默——`/ask` 可能因为 LLM 未配置(503)、索引未建、
    //    查询失败(500) 而报错，用户必须看到原因，否则就是"点了没反应"。
    const { data } = await api.post('/ask', {
      question: text, history: confirmed ? [] : history.value,
    }, { timeout: ASK_TIMEOUT_MS })
    turns.value.push({ question: text, answer: data.answer, meta: data })
    if (q.value.trim() === text) q.value = ''
    pinned.value = null      // 新问题 → 右栏跟到最新一轮
    await persist(text, data) // 落库（失败静默，不打断体验）
  } catch (e) {
    ElMessage.error('提问失败：' + humanizeError(e))
  } finally {
    busy.value = false
  }
}

function send() {
  return askQuestion(q.value)
}

function isPicked(index, name) {
  return candidatePick.value.turn === index && candidatePick.value.names.includes(name)
}

function toggleCandidate(index, name) {
  if (candidatePick.value.turn !== index) candidatePick.value = { turn: index, names: [] }
  const names = candidatePick.value.names
  if (names.includes(name)) {
    candidatePick.value = { turn: index, names: names.filter((item) => item !== name) }
  } else if (names.length < 2) {
    candidatePick.value = { turn: index, names: [...names, name] }
  }
}

function queryPickedPair(index) {
  if (candidatePick.value.turn !== index || candidatePick.value.names.length !== 2) return
  const [first, second] = candidatePick.value.names
  candidatePick.value = { turn: -1, names: [] }
  askQuestion(`${first}和${second}能一起吃吗？`, true)
}

/** 把 `/ask` 返回的证据（原始图结构）适配成 EvidenceGraph 要的形状。
 *
 *  ⚠️ 边标签只放关系类型（「相互作用」），**不拼等级**。
 *    上一版拼成「相互作用（高风险）」，9 个字在 440px 的证据栏里
 *    会把第一环半径顶到 199，两个节点直接被推出画布。
 *    等级已经由答案顶部的印章和右栏的「等级」一行表达，边上不必重复。
 */
function asGraph(ev) {
  if (!ev || !ev.nodes) return { nodes: [], edges: [] }
  const nodes = (ev.nodes || []).filter((n) => n.name).map((n) => ({
    id: n.name,
    label: n.name,
    type: n.label || (n.labels && n.labels[0]) || 'Node',
  }))
  const edges = (ev.edges || []).filter((e) => e.from && e.to).map((e) => ({
    source: e.from, target: e.to,
    label: typeLabel(e.type),
    // 无向关系（相互作用）不画箭头；有方向的（禁忌/推荐用药）才画
    directed: isDirected(e.type),
  }))
  return { nodes, edges }
}

const STEP_HINT = {
  ok: '',
  领域拒答: '当前问答限定在药品、疾病和用药安全相关内容。',
  澄清: '存在多个候选或指代不明确时先回问，不擅自推断药名。',
  无实体: '请使用完整的药品或疾病名称。',
  白名单未过: '本次查询未执行。',
  执行失败: '查询未完成，不代表没有相关记录。',
  超条数上限: '结果过多，请缩小查询范围。',
}

// ── 右栏：证据常驻 ────────────────────────────────────────────
//:
//: 为什么把证据从"答案下方的折叠"搬到右栏：
//:   这个系统的卖点是**每条回答都能回到具体的边**，而折叠意味着"默认不看"。
//:   上一版用户要展开才能看见 Cypher 和子图——最该被看见的东西藏在最深的交互里。
//:   放到右栏后，证据与答案同屏，不用任何操作就知道"它凭什么这么说"。
//:
//: 右栏显示哪一轮：优先**用户点过的那一轮**（pinned），否则跟最新一轮。
//: 这样翻历史时不会因为点了别的轮次而失去上下文。
const pinned = ref(null)
const eviIdx = computed(() => {
  if (pinned.value !== null && turns.value[pinned.value]) return pinned.value
  for (let i = turns.value.length - 1; i >= 0; i -= 1) {
    if (turns.value[i].meta) return i
  }
  return null
})
const evi = computed(() => (eviIdx.value === null
  ? null
  : { i: eviIdx.value, t: turns.value[eviIdx.value] }))

function pin(i) { pinned.value = pinned.value === i ? null : i }

/** 这一轮里最高的一档严重程度 → 决定答案顶部盖哪枚章。
 *  只从证据边的 `props.level` 取，不从答案文本里猜。 */
const LEVEL_ORDER = ['Major', 'Moderate', 'Minor', 'Unknown']
function levelOf(t) {
  const edges = (t.meta && t.meta.evidence && t.meta.evidence.edges) || []
  for (const lv of LEVEL_ORDER) {
    if (edges.some((e) => (e.props || {}).level === lv)) return lv
  }
  return ''
}
function stampClass(lv) {
  if (lv === 'Major') return 'ph-stamp--danger'
  if (lv === 'Moderate') return 'ph-stamp--warn'
  return 'ph-stamp--muted'
}

//: 证据的"体量"与出处。
//: 为什么单独算这四项：**它们不依赖入库**
//:   —— row_count / rows_preview 是当时的查询结果，没持久化；
//:   而节点数、关系数、等级、来源都在 evidence 里，翻历史也一定拿得到。
//: 上一版右栏只有"命中行数 / 忠实度"两行，翻到历史轮次就全变成"未入库"，
//: 一整栏看起来像坏了。
const eviFacts = computed(() => {
  const t = evi.value && evi.value.t
  const meta = (t && t.meta) || {}
  const ev = meta.evidence || {}
  const nodes = ev.nodes || []
  const edges = ev.edges || []
  const lv = levelOf(t || {})
  const src = ev.interaction ? ev.interaction.source : edges.find((edge) => edge.props?.source)?.props.source
  return {
    nodes: nodes.length,
    edges: edges.length,
    level: lv ? `${levelLabel(lv)} ${lv}` : '—',
    source: sourceLabel(src),
  }
})

//: 数据来源只翻这三个——图谱里只有它们三种写法，其余原样显示不硬翻。
const SOURCE_CN = { ddinter: 'DDInter', insert: '说明书抽取', opencmkg: 'OpenCMKG' }
function sourceLabel(s) {
  if (!s) return '—'
  return SOURCE_CN[String(s).toLowerCase()] || s
}

const faithfulText = computed(() => {
  const meta = evi.value && evi.value.t && evi.value.t.meta
  if (meta?.restored) return '核对结果未保存'
  if (meta?.evidence_consistent === false) return '查询结果与依据不一致，请谨慎参考'
  if (meta?.faithful === false) return '名称与依据不一致，请谨慎参考'
  return meta?.faithful === true ? '回答中的名称与依据核对通过' : '未校验'
})
</script>

<template>
  <div class="ask">
    <header class="ph-page">
      <h1>智能问答</h1>
      <p>用中文问一句；只在图谱有据可查时作答，并给出依据。</p>
      <!-- 会话：放在标题右侧，不再单独占一张卡片 -->
      <div class="ph-page__aside ask__convs">
        <el-select v-model="convId" size="small" placeholder="最近会话"
                   class="ask__convSel" data-test="conv-select"
                   :disabled="busy" @change="loadConversation">
          <el-option v-for="c in convs" :key="c.id" :value="c.id"
                     :label="`${c.title || '会话 ' + c.id}（${c.message_count}）`" />
        </el-select>
        <el-button size="small" plain data-test="new-conv"
                   :disabled="busy" @click="newConversation">新对话</el-button>
      </div>
    </header>

    <div class="ask__body">
      <!-- 左：对话 -->
      <div ref="scroller" class="ask__stream">
        <div v-if="!turns.length" class="ask__empty">
          <p class="ask__emptyTitle">问一句试试</p>
          <p class="ask__emptySub">
            系统只依据图谱作答——查不到会明确拒答，不会用常识硬编。
          </p>
          <div class="ask__examples">
            <button v-for="ex in EXAMPLES" :key="ex" type="button"
                    class="ask__example" @click="useExample(ex)">
              <span>{{ ex }}</span><b aria-hidden="true">→</b>
            </button>
          </div>
        </div>

        <div v-for="(t, i) in turns" :key="`${convId}-${i}`" class="ask__turn" :data-test="`turn-${i}`">
          <div class="ask__q"><span>{{ t.question }}</span></div>

          <div class="ask__a" :class="{ 'is-pinned': eviIdx === i }">
            <div class="ask__aTop">
              <!-- 章：只从证据边上的 level 推导，推导不出就不盖章 -->
              <span v-if="levelOf(t)" class="ph-stamp" :class="stampClass(levelOf(t))"
                    data-test="answer-level">{{ levelLabel(levelOf(t)) }} {{ levelOf(t) }}</span>
              <span v-if="t.meta && t.meta.faithful === false"
                    class="ph-stamp ph-stamp--warn">回答与依据可能不一致</span>
              <button v-if="t.meta" type="button" class="ask__pin"
                      :class="{ on: eviIdx === i }"
                      :data-test="`pin-${i}`" @click="pin(i)">
                {{ eviIdx === i ? '右栏在看这一轮' : '在右栏看依据' }}
              </button>
            </div>

            <div class="ask__text" :data-test="`answer-${i}`">{{ t.answer || '…' }}</div>

            <DrugChoices v-if="t.meta?.drug_groups?.length" :meta="t.meta" :busy="busy"
                         @confirm="askQuestion($event, true)" />
            <el-button v-else-if="t.meta?.restored && !t.meta.step && t.answer.includes('在图谱里对应多个条目')"
                       :disabled="busy" size="small" @click="askQuestion(t.question, true)">重新获取候选药品</el-button>

            <div v-if="t.meta?.step === '澄清' && t.meta.drug_candidates?.length >= 2"
                 class="ask__candidates">
              <p>
                选择两种药物
                <small>已选 {{ candidatePick.turn === i ? candidatePick.names.length : 0 }}/2</small>
              </p>
              <div class="ask__candidateList">
                <button v-for="name in t.meta.drug_candidates" :key="name" type="button"
                        class="ph-chip" :class="{ 'is-picked': isPicked(i, name) }"
                        :aria-pressed="isPicked(i, name)" :disabled="busy"
                        @click="toggleCandidate(i, name)">
                  {{ name }}
                </button>
              </div>
              <el-button size="small" type="primary"
                         :disabled="busy || candidatePick.turn !== i || candidatePick.names.length !== 2"
                         :data-test="`confirm-pair-${i}`"
                         @click="queryPickedPair(i)">
                查询这两种药
              </el-button>
            </div>

            <!-- 多轮改写：改写后和原问题不同才显示，否则是噪音 -->
            <p v-if="t.meta && t.meta.rewritten && t.meta.rewritten !== t.question"
               class="ask__rewritten" data-test="rewritten">
              根据上下文理解为：{{ t.meta.rewritten }}
            </p>

            <p v-if="t.meta?.step === '澄清'" class="ph-hint">等待确认，尚未查询</p>
            <div v-else-if="t.meta && !t.meta.restored" class="ask__tags">
              <span>查询类型：{{ t.meta.intent || '—' }}</span>
              <span v-for="e in t.meta.entities" :key="e">{{ e }}</span>
              <span v-if="t.meta.step === 'ok'" data-test="row-count">{{ t.meta.evidence?.interaction?.level_label || `查询返回 ${t.meta.row_count} 条记录` }}</span>
            </div>
            <!-- 从库里恢复的轮次没有 intent/entities/row_count（未持久化），如实说明 -->
            <p v-else-if="t.meta" class="ask__restored">
              历史问答记录
            </p>

            <p v-if="t.meta && t.meta.step !== '澄清' && STEP_HINT[t.meta.step]"
               class="ph-hint ask__step">
              {{ STEP_HINT[t.meta.step] }}
            </p>
          </div>
        </div>
      </div>

      <!-- 右：依据（常驻）。这一栏是本轮改版的主角 -->
      <aside class="ask__evi" aria-label="这一轮的依据">
        <div class="ask__eviHead">
          <span class="ask__eviLabel">依据</span>
          <span class="ask__eviRound">{{ evi ? `第 ${evi.i + 1} 轮` : '尚无' }}</span>
        </div>

        <p v-if="evi?.t.meta?.step === '澄清'" class="ask__eviEmpty">等待确认查询对象，尚未执行查询。</p>
        <p v-else-if="evi?.t.meta?.step === '领域拒答'" class="ask__eviEmpty" data-test="scope-refusal">
          本轮未执行图谱查询，没有用药结论或证据。请单独提出用药问题。
        </p>
        <p v-else-if="evi?.t.meta?.step && evi.t.meta.step !== 'ok'" class="ask__eviEmpty">
          {{ STEP_HINT[evi.t.meta.step] || '本轮没有可用的查询依据。' }}
        </p>
        <p v-else-if="evi?.t.meta?.restored && !evi.t.meta.evidence"
           class="ask__eviEmpty">这轮历史对话没有保存查询语句或图谱证据，请查看左侧答复。</p>
        <template v-else-if="evi && evi.t.meta">
          <EvidenceGraph v-if="evi.t.meta.evidence?.nodes?.length" :graph="asGraph(evi.t.meta.evidence)" />
          <p v-else class="ph-hint">本轮没有可展示的图谱依据，不能据此判断用药安全。</p>

          <!-- 四行"体量 + 出处"：翻历史也拿得到，不会变成一片"未入库" -->
          <div class="ask__eviRows">
            <div><span>节点</span><b>{{ eviFacts.nodes }}</b></div>
            <div><span>关系</span><b>{{ eviFacts.edges }}</b></div>
            <div><span>等级</span><b>{{ eviFacts.level }}</b></div>
            <div><span>来源</span><b>{{ eviFacts.source }}</b></div>
          </div>

          <!-- 这两项是"当时那次查询"的结果，没入库就如实说，不装成 0 -->
          <div class="ask__eviChips">
            <span v-if="evi.t.meta.row_count !== undefined && evi.t.meta.row_count !== null">
              查询返回 {{ evi.t.meta.row_count }} 条记录
            </span>
            <span v-else>记录条数未保存</span>
            <span>{{ faithfulText }}</span>
          </div>

          <p class="ask__eviLabel">实际执行的 CYPHER</p>
          <p v-if="evi.t.meta.evidence?.interaction?.match_method === 'direct'">匹配依据：药品节点直接记录</p>
          <p v-if="evi.t.meta.evidence?.params?.pairs">查询参数：{{ JSON.stringify(evi.t.meta.evidence.params) }}</p>
          <pre class="ask__code" data-test="cypher">{{ evi.t.meta.cypher || '（未生成）' }}</pre>

          <!-- ⚠️ 恢复出来的轮次**没有** rows_preview（未入库）。宁可明说"没保存"，
               也不要留半截空壳。
               （为什么不去补存：那 20 行原始数据体积大，而答案已经是对它的解读；
                更关键的是图谱若变了，会出现"旧行配新答案"的不一致。） -->
          <p v-if="evi.t.meta.restored" class="ph-muted">
            历史记录未保存查询结果明细。
          </p>
          <details v-else-if="evi.t.meta.rows_preview" class="ask__rows">
            <summary>命中结果（最多 20 行）</summary>
            <pre>{{ JSON.stringify(evi.t.meta.rows_preview, null, 1) }}</pre>
          </details>
        </template>

        <p v-else class="ask__eviEmpty">
          提问之后，这一栏会显示答案背后的子图、Cypher 与命中行数——
          不用展开任何折叠，就能看到结论是怎么来的。
        </p>
      </aside>
    </div>

    <!-- 输入区：固定在底部 -->
    <div class="ask__composer">
      <div class="ask__composerBox">
        <el-input v-model="q" type="textarea" resize="none"
                  :autosize="{ minRows: 1, maxRows: 5 }"
                  placeholder="问一句，例如：卡维地洛和依度沙班能一起吃吗？"
                  data-test="ask-q" :disabled="busy"
                  @keydown.enter.exact.prevent="send" />
        <el-button type="primary" :loading="busy" data-test="ask-send"
                   @click="send">提问</el-button>
      </div>
      <p class="ask__hint">
        药名不明确时，请核对包装并选择具体药品。查询结果不能替代医生或药师的专业判断。
      </p>
    </div>
  </div>
</template>

<style scoped>
/* 三行骨架：标题（自动高）→ 对话/证据（flex:1）→ 输入区（贴底） */
.ask {
  display: flex;
  flex-direction: column;
  height: calc(100vh - var(--ph-s5) * 2);
  min-height: 460px;
}
.ask > .ph-page { flex: none; }

.ask__convs { display: flex; align-items: center; gap: var(--ph-s2); }
.ask__convSel { width: 210px; }

/* ── 主体：左对话 / 右依据 ─────────────────────────────── */
.ask__body {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  /* 证据栏 440：340 只放得下两三个节点，遇到"类风湿关节炎 14 个推荐药"
     这种邻域就挤成一团还溢出。加宽的 100px 全部给图。 */
  grid-template-columns: minmax(0, 1fr) 440px;
  gap: 22px;
  padding-top: var(--ph-s2);
}

.ask__stream {
  min-height: 0;
  overflow-y: auto;
  padding-right: var(--ph-s1);
  scroll-behavior: smooth;
}

/* 空态：欢迎语 + 三个示例，垂直居中 */
.ask__empty {
  height: 100%;
  display: flex; flex-direction: column;
  align-items: center; justify-content: center;
  text-align: center;
  padding: var(--ph-s5) var(--ph-s3);
}
.ask__emptyTitle {
  margin: 0 0 var(--ph-s2);
  font-size: 19px; font-weight: 700; color: var(--ph-ink);
}
.ask__emptySub {
  margin: 0 0 var(--ph-s5);
  max-width: 34em;
  font-size: 13px; line-height: 1.7; color: var(--ph-ink-2);
}
.ask__examples {
  display: grid; gap: var(--ph-s2);
  width: 100%; max-width: 440px;
}
.ask__example {
  appearance: none;
  display: flex; align-items: center; justify-content: space-between;
  gap: var(--ph-s3);
  padding: 10px var(--ph-s4);
  border: 1px solid var(--ph-line);
  border-radius: var(--ph-radius);
  background: var(--ph-surface);
  color: var(--ph-ink);
  font-family: inherit; font-size: 13px;
  text-align: left; cursor: pointer;
  transition: border-color .15s ease, color .15s ease;
}
.ask__example:hover { border-color: var(--ph-brand); color: var(--ph-brand); }
.ask__example b { color: var(--ph-brand); font-weight: 600; }

/* ── 一轮问答：问右、答左 ───────────────────────────────── */
.ask__turn { margin-bottom: var(--ph-s5); }

/* 问题：描边浅底，不抢答案的位置 */
.ask__q { display: flex; justify-content: flex-end; margin-bottom: var(--ph-s3); }
.ask__q span {
  max-width: 78%;
  padding: 8px 13px;
  border: 1px solid var(--ph-line);
  border-radius: var(--ph-radius);
  background: var(--ph-surface);
  color: var(--ph-ink-2);
  font-size: 13px; line-height: 1.65;
}

/* 答案：左侧 2px 竖线＝批注。竖线变深表示"右栏正在看这一轮" */
.ask__a {
  border-left: 2px solid var(--ph-line);
  padding-left: var(--ph-s4);
  transition: border-color .15s ease;
}
.ask__a.is-pinned { border-left-color: var(--ph-brand); }

.ask__aTop {
  display: flex; align-items: center; gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
  min-height: 26px;
}
.ask__pin {
  appearance: none; cursor: pointer;
  margin-left: auto;
  padding: 2px 8px;
  border: 1px solid var(--ph-line);
  border-radius: 4px;
  background: transparent;
  color: var(--ph-ink-3);
  font-family: inherit; font-size: 11.5px;
}
.ask__pin:hover { border-color: var(--ph-brand); color: var(--ph-brand); }
.ask__pin.on {
  border-color: var(--ph-brand); color: var(--ph-brand);
  background: var(--ph-brand-soft);
}

.ask__text {
  white-space: pre-wrap;
  font-size: 14px; line-height: 1.85;
  color: var(--ph-ink);
}
.ask__rewritten { margin: var(--ph-s2) 0 0; font-size: 12px; color: var(--ph-ink-3); }
.ask__restored { margin: var(--ph-s2) 0 0; font-size: 12px; color: var(--ph-ink-3); }
.ask__candidates {
  display: grid; gap: 8px; justify-items: start;
  margin-top: 12px; padding: 10px 12px;
  border: 1px solid var(--ph-line); border-radius: 6px;
  background: #fbfbfa;
}
.ask__candidates p { margin: 0; font-size: 12px; color: var(--ph-ink-2); }
.ask__candidates small { margin-left: 6px; color: var(--ph-ink-3); }
.ask__candidateList {
  display: flex; flex-wrap: wrap; gap: 6px;
  max-height: 168px; overflow-y: auto; padding-right: 4px;
}
.ask__candidateList .ph-chip.is-picked {
  border-color: var(--ph-brand); background: var(--ph-brand-soft);
  color: var(--ph-brand); font-weight: 600;
}

/* 标签：描边小方块，不用药丸形——药丸是"状态"，这些是"检索到的字段" */
.ask__tags {
  display: flex; flex-wrap: wrap; gap: 5px;
  margin-top: var(--ph-s3);
}
.ask__tags span {
  padding: 2px 7px;
  border: 1px solid var(--ph-line);
  border-radius: 3px;
  font-size: 11.5px;
  color: var(--ph-ink-2);
}
.ask__step { margin-top: var(--ph-s3); }

/* ── 依据栏 ─────────────────────────────────────────────── */
.ask__evi {
  min-height: 0;
  overflow-y: auto;
  border-left: 1px solid var(--ph-line);
  padding-left: var(--ph-s5);
  display: flex; flex-direction: column; gap: 10px;
}
.ask__eviHead {
  display: flex; align-items: baseline; justify-content: space-between;
  gap: var(--ph-s2);
}
.ask__eviLabel {
  margin: 0;
  font-size: 10.5px; font-weight: 600;
  letter-spacing: .16em;
  color: var(--ph-ink-3);
}
.ask__eviRound { font-size: 11.5px; color: var(--ph-ink-3); }
.ask__eviRows {
  border-top: 1px solid var(--ph-line);
  margin-top: var(--ph-s1);
}
.ask__eviRows div {
  display: flex; align-items: baseline; justify-content: space-between;
  padding: 7px 0;
  border-bottom: 1px solid var(--ph-line);
  font-size: 12px; color: var(--ph-ink-2);
}
.ask__eviRows b { font-size: 12.5px; color: var(--ph-ink); font-weight: 650; }
.ask__eviChips { display: flex; flex-wrap: wrap; gap: 5px; }
.ask__eviChips span {
  padding: 2px 7px;
  border: 1px solid var(--ph-line);
  border-radius: 3px;
  font-size: 11px;
  color: var(--ph-ink-3);
}
.ask__eviEmpty {
  margin: var(--ph-s2) 0 0;
  font-size: 12px; line-height: 1.8; color: var(--ph-ink-3);
}

.ask__code {
  margin: 0;
  padding: 10px 12px;
  border-radius: 4px;
  background: #f5f5f2;
  color: var(--ph-ink-2);
  font-family: var(--ph-mono);
  font-size: 11.5px; line-height: 1.7;
  /* 右栏只有 340px，Cypher 必然超出。
     让它在栏内折行，而不是横向滚动——横向滚动条会挡住最后半行。 */
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.ask__rows summary {
  cursor: pointer;
  font-size: 11.5px;
  color: var(--ph-ink-2);
  padding: 4px 0;
}
.ask__rows pre {
  margin: 6px 0 0;
  padding: 10px 12px;
  border-radius: 4px;
  background: #f5f5f2;
  font-family: var(--ph-mono);
  font-size: 11px; line-height: 1.65;
  color: var(--ph-ink-2);
  max-height: 240px;
  overflow: auto;
}

/* ── 输入区 ─────────────────────────────────────────────── */
.ask__composer {
  flex: none;
  padding-top: var(--ph-s3);
  margin-top: var(--ph-s3);
  border-top: 1px solid var(--ph-line);
}
.ask__composerBox { display: flex; align-items: flex-end; gap: var(--ph-s2); }
.ask__hint {
  margin: var(--ph-s2) 0 0;
  font-size: 11px; line-height: 1.7;
  color: var(--ph-ink-3);
}

/* 窄屏：依据栏沉到对话下面 */
@media (max-width: 900px) {
  .ask { height: calc(100vh - var(--ph-s4) * 2); }
  .ask__body { grid-template-columns: minmax(0, 1fr); gap: var(--ph-s4); }
  .ask__evi {
    border-left: 0;
    border-top: 1px solid var(--ph-line);
    padding: var(--ph-s4) 0 0;
  }
  .ask__convSel { width: 150px; }
  .ask__q span { max-width: 88%; }
  .ask__hint { display: none; }
}
</style>
