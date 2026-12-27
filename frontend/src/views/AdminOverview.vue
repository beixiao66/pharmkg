<script setup>
defineProps({ stats: { type: Object, required: true } })
defineEmits(['navigate'])
const stages = { state: '索引加载', intent: '意图识别', rewrite: '问题改写', reclassify: '意图复核',
  cypher: '查询生成与校验', query: '图谱查询', evidence: '证据整理', answer: '回答生成', other: '其他' }
</script>

<template>
  <section>
    <div class="metrics">
      <div>问答请求<strong>{{ stats.total }}</strong></div>
      <div>问答成功率<strong>{{ stats.total ? `${stats.success_rate}%` : '—' }}</strong></div>
      <div>平均耗时<strong>{{ stats.total ? `${stats.average_ms} ms` : '—' }}</strong></div>
      <div>模型调用次数<strong>{{ stats.llm_calls }}</strong></div>
    </div>
    <p>成功率为正常生成回答的请求占比，不代表医学准确率。{{ !stats.total ? '当前周期暂无问答记录。' : '' }}</p>
    <div class="panels">
      <div><h2>问答结果</h2>
        <div v-for="(count, outcome) in stats.outcomes" :key="outcome" class="line">
          {{ outcome }}<b>{{ count }}</b>
        </div>
      </div>
      <div><h2>失败阶段</h2>
        <p v-if="!stats.outcomes['失败']">暂无失败记录</p>
        <div v-for="(count, key) in stats.failures" :key="key" class="line">{{ stages[key] }}<b>{{ count }}</b></div>
      </div>
      <div><h2>当前待办</h2>
        <button class="line" @click="$emit('navigate', 'doctors')">医生待审核<b>{{ stats.pending_doctors }} ›</b></button>
        <button class="line" @click="$emit('navigate', 'ingredients')">成分待审核<b>{{ stats.pending_ingredients }} ›</b></button>
        <button class="line" @click="$emit('navigate', 'ingredients')">已批准但未同步<b>{{ stats.pending_sync }} ›</b></button>
      </div>
      <div><h2>问诊状态 · 全部</h2>
        <div class="line">待接诊<b>{{ stats.consultations.open || 0 }}</b></div>
        <div class="line">进行中<b>{{ stats.consultations.active || 0 }}</b></div>
        <div class="line">已结束<b>{{ stats.consultations.closed || 0 }}</b></div>
      </div>
    </div>
    <h2>图谱覆盖 · 当前</h2>
    <p v-if="!stats.coverage">暂时无法连接图谱，请稍后刷新。其他统计不受影响。</p>
    <p v-else-if="!stats.coverage.total">尚无可统计的药品节点。</p>
    <template v-else>
      <el-progress :percentage="Number((stats.coverage.direct * 100 / stats.coverage.total).toFixed(2))" />
      <p>共 {{ stats.coverage.total }} 个有效药品节点，其中 {{ stats.coverage.direct }} 个有直接相互作用记录，{{ stats.coverage.mapped }} 个有已核实成分映射。两项可能重叠。</p>
    </template>
  </section>
</template>

<style scoped>
.metrics, .panels { display:grid; gap:14px; grid-template-columns:repeat(auto-fit,minmax(min(100%,160px),1fr)); }
.metrics div { padding:16px; background:var(--ph-brand-soft); border-radius:8px; font-size:14px; }
strong { display:block; margin-top:10px; color:var(--ph-brand); font-size:24px; }
.panels { grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr)); }
.panels > div { border:1px solid var(--ph-line); padding:16px; border-radius:8px; }
h2 { font-size:16px; margin:20px 0 12px; }
.panels h2 { margin-top:0; }
.line { display:flex; justify-content:space-between; width:100%; padding:6px 0; font-size:14px; }
button { cursor:pointer; background:none; border:0; color:var(--ph-brand); }
p { font-size:14px; color:var(--ph-ink-2); line-height:1.7; }
</style>
