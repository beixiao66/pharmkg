<script setup>
import { computed } from 'vue'

const props = defineProps({ risk: { type: Object, required: true } })
//: 等级 → 印章的颜色与文案。
//: ⚠️ 未收录**不给绿色**：绿色在中文 UI 里＝安全，而"图谱没收录"与
//:    "临床上没有风险"在这里根本分不开（全图只有 15 万条 DDInter 边）。
const LABEL = { Major: '高风险', Moderate: '中等风险', Minor: '轻微', Unknown: '等级未知' }
function stampCls(lv) {
  if (lv === 'Major') return 'ph-stamp--danger'
  if (lv === 'Moderate') return 'ph-stamp--warn'
  return 'ph-stamp--muted'
}
//: 决策 #42 把「人群」与「过敏史」拆成两个字段，这里合起来只用于判断"设没设过"
const hasAnyTag = computed(() =>
  ((props.risk.population_tags || []).length +
   (props.risk.allergy_history || []).length) > 0)
</script>

<template>
  <div class="rk">
    <!-- ① 逐对相互作用 ------------------------------------------------ -->
    <h3 class="rk__h">① 药物两两相互作用<span class="rk__n">{{ risk.pairs.length }} 对</span></h3>
    <el-empty v-if="!risk.pairs.length" description="药箱里不足两味药" />

    <div v-for="(p, i) in risk.pairs" :key="i" class="rk__item" :data-test="`pair-${i}`">
      <div class="rk__row">
        <div class="rk__pair"><b>{{ p.drug_a }}</b><i>↔</i><b>{{ p.drug_b }}</b></div>
        <span v-if="p.level" class="ph-stamp" :class="stampCls(p.level)">
          {{ LABEL[p.level] || p.level }}<template v-if="p.level"> · {{ p.level }}</template>
        </span>
        <span v-else class="ph-stamp ph-stamp--muted" data-test="no-record">未收录</span>
        <span class="rk__src">{{ p.source || p.note || '—' }}</span>
      </div>
      <p v-if="p.risk_hint" class="rk__hint" data-test="risk-hint">{{ p.risk_hint }}</p>
    </div>

    <!-- ② 人群与过敏史 ------------------------------------------------ -->
    <h3 class="rk__h">② 特殊人群与过敏史</h3>
    <p v-if="!hasAnyTag" class="ph-muted">
      还没有设置人群标签或过敏史 —— 设置了才会做这一项检查。
    </p>
    <template v-else>
      <p class="rk__set">
        已设：{{ [...(risk.population_tags || []), ...(risk.allergy_history || [])].join('、') }}
      </p>
      <el-empty v-if="!risk.population.length" description="没有查到相关禁忌记录，不代表一定安全，请结合说明书咨询医生或药师" />
      <div v-for="(h, i) in risk.population" :key="i" class="rk__item" :data-test="`pop-${i}`">
        <div class="rk__row">
          <div class="rk__pair"><b>{{ h.drug }}</b><i>禁用于</i><b>{{ h.tag }}</b></div>
          <span class="ph-stamp ph-stamp--danger">禁忌</span>
          <span class="rk__src">
            {{ h.graph_node && h.graph_node !== h.tag ? '说明书 · 已对齐' : '说明书' }}
          </span>
        </div>
        <p class="rk__hint">{{ h.evidence || '（无原句）' }}</p>
      </div>
    </template>

    <!-- ③ 覆盖度 ------------------------------------------------------ -->
    <h3 class="rk__h">③ 数据覆盖</h3>
    <dl class="rk__cov">
      <div><dt>药箱药数</dt><dd>{{ risk.coverage.box_size }}</dd></div>
      <div><dt>检查的药对</dt><dd>{{ risk.coverage.pairs_checked }}</dd></div>
      <div><dt>相互作用边</dt><dd>{{ risk.coverage.interaction_edges_total.toLocaleString() }}</dd></div>
      <div>
        <dt>人群禁忌边</dt>
        <dd>{{ risk.coverage.population_edges_total }}
          <span class="rk__sub">high {{ risk.coverage.population_edges_high }}</span>
        </dd>
      </div>
    </dl>
    <p class="ph-hint">{{ risk.coverage.note }}</p>
  </div>
</template>

<style scoped>
/* 行式清单：每一对药占一行，等级在右成"一列章"。
   比逐对一张小卡紧凑得多——药箱有 6 对时，原来要滚三屏。 */
.rk__h {
  display: flex; align-items: baseline; gap: var(--ph-s2);
  margin: var(--ph-s5) 0 var(--ph-s2);
  font-size: 13px; font-weight: 650;
  color: var(--ph-ink);
}
.rk__h:first-child { margin-top: 0; }
.rk__n { font-size: 11.5px; font-weight: 500; color: var(--ph-ink-3); }

.rk__item { border-bottom: 1px solid var(--ph-line); padding: 9px 0; }
.rk__item:last-child { border-bottom: 0; }
.rk__row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto 112px;
  align-items: center; gap: 10px;
}
.rk__pair { font-size: 13px; color: var(--ph-ink); }
.rk__pair b { font-weight: 600; }
.rk__pair i { font-style: normal; color: var(--ph-ink-3); margin: 0 6px; }
.rk__src {
  font-size: 10.5px; color: var(--ph-ink-3);
  text-align: right; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis;
}
.rk__hint {
  margin: 5px 0 0;
  font-size: 12px; line-height: 1.75;
  color: var(--ph-ink-2);
}
.rk__set { margin: 0 0 var(--ph-s2); font-size: 12px; color: var(--ph-ink-2); }

/* 覆盖度：四格数字，竖排标签。这段是免责的依据，必须一眼看到 */
.rk__cov {
  display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 0; margin: 0 0 var(--ph-s2);
  border-top: 1px solid var(--ph-line);
}
.rk__cov div { padding: 10px 10px 10px 0; border-bottom: 1px solid var(--ph-line); }
.rk__cov dt { font-size: 10.5px; color: var(--ph-ink-3); margin-bottom: 4px; }
.rk__cov dd {
  margin: 0; font-size: 16px; font-weight: 650;
  color: var(--ph-ink); letter-spacing: -.01em;
}
.rk__sub { font-size: 10.5px; font-weight: 400; color: var(--ph-ink-3); margin-left: 4px; }

@media (max-width: 900px) {
  .rk__row { grid-template-columns: minmax(0, 1fr) auto; }
  .rk__src { display: none; }
  .rk__cov { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
