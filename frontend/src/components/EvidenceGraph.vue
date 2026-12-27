<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import G6 from '@antv/g6'
import { typeLabel } from '../labels'
import { ingredientPath } from '../ingredientPath'

// ⚠️ 这里钉的是 **G6 v4**（package.json 里 ^4.8）。v5 的 API 完全不同。
//
// ## 为什么坐标是**自己算**的，不用 G6 的布局引擎
//
// 这是踩了三轮之后的结论，值得写清楚：
//
// * 第一版：不指定 layout → G6 把节点摆成**一条直线**（137 个节点挤成一横排）。
// * 第二版：改用 `force` → 布局是**异步**的，节点会持续移动，而 `fitView`
//   在落位前就把画布放大了 → **节点被甩出视口**，只剩一堆连线指向原位置。
// * 第三版：改用 `radial` + 渲染后 `fitView(30)` → `fitView` 抛错被我 try/catch 吞掉
//   → 画布停在默认视角、节点在视口外 → **整张图空白**（而 DOM 层的摘要照常显示）。
//
// 三次都是"布局引擎行为不确定"导致的。而我们要的形态非常简单：
// **枢纽在正中间、其余等角距排在外圈**——那就是几行三角函数。
// **自己算坐标 = 同步、确定、不需要 fitView 兜底。**
//
// ## 其余几条不变的设计
//
// * **无向关系不画箭头**（`INTERACTS_WITH` 无向；单箭头/双箭头都是无根据的暗示）；
// * **边多时不画边标签**（>6 条），关系类型由下方文字摘要承担；
// * **节点上限 15**，超出按度数取前 15，并在摘要里说清"另有 N 个未画出"；
// * 节点是**圆角矩形、宽度按字数算**，超过 12 字截断成 `…`。
const props = defineProps({
  graph: { type: Object, required: true },
  maxNodes: { type: Number, default: 15 },
  friendly: { type: Boolean, default: false },
})

const box = ref(null)
const path = computed(() => props.maxNodes >= 4 ? ingredientPath(props.graph || {}) : null)
const note = ref('')
const summary = ref('')
const renderFailed = ref(false)
const hasMore = ref(false)
const canvasH = ref(340)
let graph = null

//: 节点用「浅底 + 深边 + 深字」，不是实色块。
//: 实色块在浅画布上像一排按钮，五个以上就糊成色带；浅底卡片更像标签，
//: 文字压在上面读得清——和设计样张里那两个药名块是同一个形制。
//: ⚠️ canvas 吃不到 CSS 变量，这里只能写十六进制；改 theme.css 主色时同步这几个值。
const NODE_COLOR = {
  Drug: { bg: '#e9eff6', line: '#1a3a5c', text: '#16202b' },
  Disease: { bg: '#e7efe9', line: '#3f6f50', text: '#1d3325' },
  Population: { bg: '#f7eedc', line: '#96652a', text: '#3a2a15' },
  Symptom: { bg: '#eef0f2', line: '#98a1ad', text: '#3d454e' },
  default: { bg: '#f2f1ee', line: '#c3bfb7', text: '#3d454e' },
}
const LEVEL_COLOR = { Major: '#a82f27', Moderate: '#96601b', Minor: '#98a1ad' }

const FONT = 11.5
const CHAR_W = 13
const NODE_H = 28
const MAX_LABEL = 12
const MAX_LABELED_EDGES = 6
/** 相邻节点之间留的横向空隙（算环半径用） */
const GAP = 18
/** 每环之间的径向间距 */
const RING_GAP = 74

//: 窄容器（问答页右栏 340px）要用另一套参数：
//:   环形布局的宽度需求 ≈ 2R + 节点宽，而 R 又要给边标签让位。
//:   在 340px 里还按 180px 的节点宽 + 9 字边标签算，R 会到 199——
//:   左右两个节点直接落到画布外（实测：三节点的图只看得见中心那一个）。
//:   所以窄容器下：标签截到 7 字、节点最宽 104、环间距收到 56、不画边标签。
//: 证据栏从 340 加到 440 后，普通两三个节点的图可以用"宽"的那套参数；
//: 真正卡住的是**节点数**：14 个推荐药连成一圈，即使 440px 也放不下，
//: 必须把节点缩窄（5 字 / 78px）并关掉边标签，否则压缩后横向重叠。
const NARROW_W = 380
const NARROW_LABEL = 5
const NARROW_NODE_W = 78
const NARROW_RING_GAP = 56
const COMPACT_NODES = 7

function shortLabel(s, max = MAX_LABEL) {
  if (!s) return ''
  return s.length > max ? s.slice(0, max) + '…' : s
}
function nodeWidth(label, maxChars = MAX_LABEL, cap = 180) {
  return Math.min(cap, Math.max(56, shortLabel(label, maxChars).length * CHAR_W + 18))
}

function pick(src) {
  const all = (src.nodes || []).filter((n) => n && n.id)
  const deg = new Map(all.map((n) => [n.id, 0]))
  for (const e of src.edges || []) {
    if (deg.has(e.source)) deg.set(e.source, deg.get(e.source) + 1)
    if (deg.has(e.target)) deg.set(e.target, deg.get(e.target) + 1)
  }
  const kept = all.length <= props.maxNodes
    ? all
    : [...all].sort((a, b) => (deg.get(b.id) || 0) - (deg.get(a.id) || 0)).slice(0, props.maxNodes)
  const ids = new Set(kept.map((n) => n.id))
  const edges = (src.edges || []).filter((e) => ids.has(e.source) && ids.has(e.target))
  return { nodes: kept, edges, total: all.length, truncated: kept.length < all.length, deg }
}

/**
 * **自己算坐标**：枢纽居中，其余等角距向外环排。
 *
 * 环的容量按"该环周长能放下几个节点"算，放不下就开下一环——
 * 这样节点数变化时**永远不会有重叠**，也不依赖任何布局引擎。
 */
/** 矩形相交判定：任意两个节点是否重叠（节点宽按名字算，高固定）。 */
function _hasOverlap(pos, widths) {
  const items = [...pos.entries()]
  for (let a = 0; a < items.length; a += 1) {
    for (let b = a + 1; b < items.length; b += 1) {
      const [ia, pa] = items[a]
      const [ib, pb] = items[b]
      const wa = widths.get(ia) || 90
      const wb = widths.get(ib) || 90
      if (Math.abs(pa.x - pb.x) < (wa + wb) / 2 && Math.abs(pa.y - pb.y) < NODE_H) {
        return true
      }
    }
  }
  return false
}

function layout(nodes, hubId, widths, W, minFirstRing = 0, ringGap = RING_GAP) {
  const pos = new Map()
  const cx = W / 2
  const rest = nodes.filter((n) => n.id !== hubId)

  let ring = 1
  let idx = 0
  const rings = []
  while (idx < rest.length) {
    const base = 60 + ring * ringGap
    // ⚠️ **第一环要额外让位给边标签**。
    //    实测：两节点的图里，环半径 134 − 两个半宽 ≈ 只有 57px 的空隙，
    //    而标签「相互作用（高风险）」约 95px，两边都被节点压住，只看得见中间几个字。
    //    所以第一环半径至少要能容纳：枢纽半宽 + 该节点半宽 + 标签宽 + 余量。
    const R = ring === 1 ? Math.max(base, minFirstRing) : base
    // ⚠️ **用这一批里最宽的名字**来算容量，不能用平均值。
    //    实测：「慢性淋巴细胞性甲状腺炎」(161px) 混在一堆短名里，
    //    平均值只有 ~95px，于是这一环塞了 6 个 → 长名和邻居撞在一起
    //    （dx=74，需要 116）。按最宽算 = 少放几个 + 多开一环，宁可图大一圈。
    const maxW = rest.slice(idx).reduce((s, n) => Math.max(s, widths.get(n.id) || 90), 0)
    const capOf = (R) => Math.max(3, Math.floor((2 * Math.PI * R) / (maxW + GAP)))
    const cnt = Math.min(capOf(R), rest.length - idx)
    rings.push({ R, from: idx, cnt, ring })
    idx += cnt
    ring += 1
  }
    // ⚠️ **先摆，再检测碰撞，有碰撞就整体放大重摆**。
    //
    //    为什么不能只靠"算容量"：碰撞不只发生在同一环内，还发生在
    //    ① 枢纽 vs 第一环的长名（180px 的名，半宽 90 + 枢纽半宽 48 > 第一环半径 134）；
    //    ② 相邻两环角度接近时。
    //    实测「类风湿关节炎（疾病）」那张图就有 2 处重叠——
    //    「祖师麻片」压着「慢性淋巴细胞性甲状腺炎」、「妊娠合并…」两个叠在一起。
    //
    //    放大是**单调**的：半径越大，同环弦长与环间距都变大，所以一定会收敛。
    //    代价是画布变高（实测 +12%~25%），但**重叠比图高糟糕得多**，页面本来就能滚。
    let scale = 1
    let H = 320
    for (let iter = 0; iter < 15; iter += 1) {
      pos.clear()
      const maxR = rings.length ? rings[rings.length - 1].R * scale : 0
      H = Math.max(320, 2 * (maxR + NODE_H + 24))
      const cy = H / 2
      if (hubId) pos.set(hubId, { x: cx, y: cy })
      for (const rg of rings) {
        for (let k = 0; k < rg.cnt; k += 1) {
          // ⚠️ **每一环错开起始角**：否则内环与外环在同一个角度的两个节点会与圆心
          //    完全共线，「中心→外环节点」的连线会从内环节点背后穿过去，
          //    看起来就像"两者之间有一条边"（实测误判过，数据里其实没有）。
          const a = (2 * Math.PI * k) / rg.cnt + (rg.ring - 1) * (Math.PI / rg.cnt)
          pos.set(rest[rg.from + k].id, {
            x: cx + rg.R * scale * Math.cos(a),
            y: cy + rg.R * scale * Math.sin(a),
          })
        }
      }
      if (!_hasOverlap(pos, widths)) break
      scale *= 1.12
    }
    // ⚠️ 最后一道兜底：环放大后若左右仍超出画布，按 x 方向收回来。
    //    只会出现在容器特别窄的时候；宁可节点挤一点，也不能让一半图落在画布外
    //    （实测：340px 的右栏里，三个节点的图只看得见中心那一个）。
    let maxOff = 0
    for (const [id, p] of pos) {
      maxOff = Math.max(maxOff, Math.abs(p.x - cx) + (widths.get(id) || 60) / 2)
    }
    const limit = W / 2 - 4
    if (maxOff > limit) {
      const k = limit / maxOff
      for (const p of pos.values()) p.x = cx + (p.x - cx) * k
    }

    // ⚠️ 收紧纵向：环形布局按"整圈"算高度，但节点常常只占中间一条水平线
    //    （两个外圈节点正好在 0° 和 180°）。不收紧的话，
    //    340px 宽的右栏里会留出一大块上下空白，把 Cypher 挤到看不见。
    //    pad 取 36 而不是 14：第一环的边标签在线上方 18px，得给它留位置。
    if (pos.size) {
      let minY = Infinity
      let maxY = -Infinity
      for (const p of pos.values()) {
        minY = Math.min(minY, p.y)
        maxY = Math.max(maxY, p.y)
      }
      const pad = NODE_H / 2 + 30
      const top = minY - pad
      const bottom = maxY + pad
      if (bottom - top < H) {
        for (const p of pos.values()) p.y -= top
        H = bottom - top
      }
    }
    return { pos, H }
}

async function draw() {
  // ⚠️ **必须等 DOM 更新完**。watch 回调在 DOM patch **之前**执行，
  //    此时容器可能还没进 DOM（`v-if` 刚翻成 true）或宽度还是 0，
  //    G6 在零宽/隐藏容器上渲染 = **一片空白**。
  //    "两节点那张图空着"就是这一类时序问题。
  await nextTick()
  if (graph) { graph.destroy(); graph = null }
  const el = box.value
  if (!el) return

  const { nodes: rawNodes, edges: rawEdges, total, truncated, deg } = pick(props.graph || {})
  renderFailed.value = false
  hasMore.value = truncated
  if (!rawNodes.length) {
    summary.value = ''
    note.value = ''
    graph = null
    renderFailed.value = true
    return
  }

  // ⚠️ **外层节点按类型聚簇**，而不是按度数随意排。
  //    图谱浏览给的是"整个邻域"：一个中心 + 药物/疾病/食物/科室混在一起，
  //    外层之间还有互相连线。同类散落时，跨类型的长连线会把图搅成一团。
  //    把同类型排在一起后：① 同色成片、图例对得上；② 跨类型连线不再是"横穿全图"。
  //    排序键：类型出现次数降序 → 类型名 → 度数降序（同类型内部度数高的靠前）。
  const typeOf = new Map(rawNodes.map((n) => [n.id, n.type || 'other']))
  const typeCount = {}
  for (const n of rawNodes) {
    const ty = typeOf.get(n.id) || 'other'
    typeCount[ty] = (typeCount[ty] || 0) + 1
  }
  const ordered = [...rawNodes].sort((a, b) => {
    const ta = typeOf.get(a.id) || 'other'
    const tb = typeOf.get(b.id) || 'other'
    if (typeCount[tb] !== typeCount[ta]) return typeCount[tb] - typeCount[ta]
    if (ta !== tb) return ta < tb ? -1 : 1
    return (deg.get(b.id) || 0) - (deg.get(a.id) || 0)
  })
  rawNodes.length = 0
  rawNodes.push(...ordered)
  // 枢纽 = 度数最高的节点（骨肽片 137 / 类风湿关节炎 23），天然是中心
  let hubId = null
  let best = -1
  for (const n of rawNodes) {
    const d = deg.get(n.id) || 0
    if (d > best) { best = d; hubId = n.id }
  }

  // ⚠️ 宽度取不到（0）或取得**太小**都要兜底。
  //    实测教训：`v-show` 隐藏时是 0；而卡片刚 patch 完时可能量到几十像素——
  //    不是 0，所以"只判 0"的兜底不会触发，G6 画布就只有几十像素宽，
  //    节点全被裁到框外，**页面显示为一块空框**（两节点那张图就是这样）。
  //    下界从 400 降到 260：问答页的证据栏只有 340px 宽，
  //    卡在 400 会让画布撑破容器、右侧被裁掉一截。
  const measured = el.clientWidth || 0
  const W = measured || 260
  const compact = W < NARROW_W || rawNodes.length > COMPACT_NODES

  //: 节点宽度要在量到画布宽度之后再算——窄容器要用更小的截断与上限，
  //: 否则环半径会大到把外圈节点推出画布。
  const widths = new Map(rawNodes.map((n) => [
    n.id,
    nodeWidth(n.label || n.id,
      compact ? NARROW_LABEL : MAX_LABEL,
      compact ? NARROW_NODE_W : 180),
  ]))

  // 枢纽的名字要给完整一点：它通常就是这一问的主语（"类风湿关节炎"7 个字）。
  // 外圈节点截到 5 字还能靠图例和答案补，中心被截断会让整张图说不清在讲什么。
  if (compact && hubId) {
    widths.set(hubId, Math.min(Math.max(widths.get(hubId) || 0, 7 * CHAR_W + 18), W - 32))
  }

  // 边标签只在"边少 + 画布够宽"时画：窄栏里边标签会把第一环撑爆
  const showEdgeLabels = rawEdges.length <= MAX_LABELED_EDGES && !compact
  const maxLabelChars = showEdgeLabels
    ? rawEdges.reduce((m, e) => Math.max(m, (e.label || '').length), 0)
    : 0
  // 字宽按 10px/字 估（fontSize=10），横竖都要留白
  const labelW = maxLabelChars * 10 + 26
  const maxHalfW = Math.max(...widths.values()) / 2
  const minFirstRing = showEdgeLabels ? maxHalfW * 2 + labelW : 0

  const { pos, H } = layout(rawNodes, hubId, widths, W, minFirstRing,
    compact ? NARROW_RING_GAP : RING_GAP)
  canvasH.value = H

  // 摘要 + 截断说明（图形放弃的细节由文字承担）
  const byType = {}
  for (const n of rawNodes) {
    const t = typeLabel(n.type) || '实体'
    byType[t] = (byType[t] || 0) + 1
  }
  const typePart = Object.entries(byType).map(([k, v]) => `${v} 个${k}`).join('、')
  const kinds = [...new Set(rawEdges.map((e) => e.label).filter(Boolean))]
  const relPart = kinds.length
    ? `关系：${kinds.slice(0, 3).join('、')}${kinds.length > 3 ? ` 等 ${kinds.length} 种` : ''}`
    : '无连线'
  const cut = truncated ? `；另有 ${total - rawNodes.length} 个未画出，完整清单见上面的答案` : ''
  summary.value = `图中画了 ${rawNodes.length} 个节点（${typePart}），${rawEdges.length} 条连线（${relPart}）${cut}。`
  note.value = truncated ? `节点过多，只画了关联最多的 ${rawNodes.length} 个（共 ${total} 个）。` : ''

  // ⚠️ **连线从节点中心出发**（`anchorPoints: [[0.5, 0.5]]`），线会从方块背后穿过、
  //    只在空隙里露出来——看起来更像辐射状，而不是"边框对边框"。
  //    但**有向边的箭头会落在中心、被方块盖住**，方向就读不出来了。
  //    所以只在"**全部是无向边**"的图里启用（相互作用这类占绝大多数）。
  //    注意用 `rawEdges` 判定：`edges` 在这之后才构造，提前引用会 TDZ 报错。
  const allUndirected = rawEdges.every((e) => e.directed !== true)

  const nodes = rawNodes.map((n) => {
    const p = pos.get(n.id) || { x: W / 2, y: H / 2 }
    const c = NODE_COLOR[n.type] || NODE_COLOR.default
    return {
      id: n.id,
      label: shortLabel(n.label || n.id,
        compact ? (n.id === hubId ? 7 : NARROW_LABEL) : MAX_LABEL),
      type: 'rect',
      x: p.x,
      y: p.y,
      ...(allUndirected ? { anchorPoints: [[0.5, 0.5]] } : {}),
      size: [widths.get(n.id), NODE_H],
      style: {
        fill: c.bg,
        radius: 5,
        // 枢纽靠"更粗的边"标识，不靠换颜色——换色会和实体类型抢语义
        stroke: c.line,
        lineWidth: n.id === hubId ? 2 : 1,
      },
      labelCfg: { position: 'center', style: { fontSize: FONT, fill: c.text } },
    }
  })

  const edges = rawEdges.map((e, i) => ({
    id: `e${i}`,
    source: e.source,
    target: e.target,
    label: showEdgeLabels ? (e.label || '') : '',
    style: {
      stroke: LEVEL_COLOR[String(e.label || '').match(/Major|Moderate|Minor/)?.[0]] || '#b8b4ab',
      lineWidth: 1.4,
      endArrow: e.directed === true,
      endArrowType: 'vee',
    },
    labelCfg: showEdgeLabels
      ? {
          autoRotate: true,
          refY: -18,
          style: {
            fontSize: 10, fill: '#606266',
            background: { fill: 'rgba(255,255,255,.9)', padding: [2, 3] },
          },
        }
      : {},
  }))

  // ⚠️ **不给 layout**：节点自带 x/y，G6 直接用。
  //    也不设 fitView —— 坐标是按当前画布尺寸算的，本来就都落在可视区内。
  //
  //    try/catch 是**诊断用**的：前几轮"空白"里有一部分可能是 G6 内部抛错，
  //    而 async 函数里抛出会变成 unhandled rejection——**页面上一点痕迹都没有**，
  //    只能靠控制台。现在把错误直接写到 figure 下方，截图就能看见。
  try {
    graph = new G6.Graph({
      container: el,
      width: W,
      height: H,
      modes: { default: ['drag-canvas', 'zoom-canvas', 'drag-node'] },
      defaultNode: { type: 'rect' },
      defaultEdge: { type: 'line' },
      animate: false,
    })
    graph.data({ nodes, edges })
    graph.render()
    // 有些情况下容器尺寸与建图时的尺寸不一致，显式同步一次
    try { graph.changeSize(el.clientWidth || W, H) } catch { /* 忽略 */ }
    if (!graph.getNodes().length) {
      note.value = '（图为空：G6 拿到了数据但没画出节点，请把控制台报错发我）'
      renderFailed.value = true
    }
  } catch (e) {
    graph = null
    note.value = `（图形渲染失败：${e && e.message ? e.message : e}）`
    renderFailed.value = true
  }
}

const nothing = computed(() => !props.graph || !(props.graph.nodes || []).length)
const displayedNote = computed(() => {
  if (!props.friendly) return note.value
  if (renderFailed.value) return '图形暂时无法显示，请查看左侧答复。'
  return hasMore.value ? '图中展示主要关联，完整内容请查看左侧答复。' : ''
})

//: 图例只列**这张图里真出现过**的类型，不把九种实体全铺一遍——
//: 两节点的图底下摆五行图例，等于告诉用户"还有三样你没看到"。
const legend = computed(() => {
  const types = [...new Set(((props.graph && props.graph.nodes) || [])
    .map((n) => n.type)
    .filter(Boolean))]
  return types.slice(0, 5).map((t) => ({
    t,
    label: typeLabel(t) || t,
    c: (NODE_COLOR[t] || NODE_COLOR.default).line,
  }))
})

let observer
let lastWidth = 0
onMounted(() => {
  observer = new ResizeObserver(([entry]) => {
    const width = entry.target.clientWidth
    if (width && width !== lastWidth && entry.target === box.value) {
      lastWidth = width
      draw()
    }
  })
  if (box.value) {
    lastWidth = box.value.clientWidth
    observer.observe(box.value)
  }
  draw()
})
watch(box, (element) => {
  observer?.disconnect()
  if (element) {
    lastWidth = element.clientWidth
    observer?.observe(element)
  }
})
watch(() => props.graph, draw, { deep: true })
onBeforeUnmount(() => {
  observer?.disconnect()
  if (graph) graph.destroy()
})
</script>

<template>
  <div v-if="path" class="evi evi__path" data-test="evidence-graph" role="group" aria-label="有效成分匹配路径">
    <div v-for="branch in path.branches" :key="branch.drug" class="evi__branch">
      <strong>{{ branch.drug }}</strong>
      <span class="evi__link">{{ branch.link }}</span>
      <div class="evi__ingredient">{{ branch.ingredient }}<small v-if="branch.code">{{ branch.code }}</small></div>
    </div>
    <div class="evi__relation">{{ path.relation }}</div>
  </div>
  <div v-else class="evi">
    <p v-if="summary && !friendly" class="evi__sum" data-test="graph-summary">{{ summary }}</p>
    <div v-if="!nothing" ref="box" class="evi__canvas" data-test="evidence-graph"
         :style="{ height: canvasH + 'px' }" />
    <p v-if="nothing" class="evi__note">
      这个回答没有可画的证据子图。
    </p>
    <template v-else>
      <p v-if="!friendly" class="evi__note">
        <b>描边更粗的是枢纽</b>；无向关系不画箭头——存储方向不代表语义方向。
        <span v-if="note" class="evi__warn"> ⚠️ {{ note }}</span>
      </p>
      <p v-else-if="displayedNote" class="evi__note">{{ displayedNote }}</p>
      <div v-if="legend.length" class="evi__legend">
        <span v-for="l in legend" :key="l.t">
          <i :style="{ background: l.c }"></i>{{ l.label }}
        </span>
      </div>
    </template>
  </div>
</template>

<style scoped>
.evi { min-width: 0; }
.evi__path {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  border: 1px solid var(--ph-line);
  border-radius: 6px;
  padding: 12px 8px;
  gap: 0 12px;
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
  text-align: center;
}
.evi__branch {
  display: grid;
  grid-row: span 3;
  grid-template-rows: subgrid;
  min-width: 0;
}
.evi__branch strong, .evi__ingredient {
  display: grid;
  align-content: center;
  padding: 7px 4px;
  border: 1px solid #476888;
  background: #edf3fa;
  border-radius: 5px;
  color: #193a5c;
}
.evi__ingredient { border-color: #78968e; background: #eff6f4; color: #244e46; }
.evi__ingredient small { font-size: 11px; }
.evi__link { color: var(--ph-ink-2); padding: 6px 0; }
.evi__link::after { content: ' ↓'; }
.evi__relation {
  grid-column: 1 / -1;
  position: relative;
  padding-top: 20px;
  color: var(--ph-ink-2);
}
.evi__relation::before {
  content: '';
  position: absolute;
  inset: 0 calc(25% - 3px) auto;
  height: 14px;
  border: solid #78968e;
  border-width: 0 1px 1px;
}
.evi__sum {
  margin: 0 0 6px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--ph-ink-2);
}
/* 画布：只留一条边线，不加底色——深色方块会把证据"做成一张卡"，
   而它其实是答案的一部分。 */
.evi__canvas {
  border: 1px solid var(--ph-line);
  border-radius: 4px;
  background: #fbfbfa;
  overflow: hidden;
}
.evi__note {
  margin: 6px 0 0;
  font-size: 11.5px;
  line-height: 1.7;
  color: var(--ph-ink-3);
}
.evi__note b { color: var(--ph-ink-2); font-weight: 600; }
.evi__warn { color: var(--ph-warn); }

/* 图例：小方块 + 名称。色块取节点边框色，和图上一致 */
.evi__legend {
  display: flex; flex-wrap: wrap; gap: 12px;
  margin-top: 8px;
}
.evi__legend span {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: 11px;
  color: var(--ph-ink-3);
}
.evi__legend i {
  display: block;
  width: 8px; height: 8px;
  border-radius: 2px;
}
</style>

