<script setup>
import { computed, ref } from 'vue'
import { confirmedQuestion } from '../askContext'

const props = defineProps({ meta: Object, busy: Boolean })
const emit = defineEmits(['confirm'])
const selection = ref([])
const question = computed(() => confirmedQuestion(props.meta.rewritten, props.meta.drug_groups,
  selection.value, props.meta.entities))
</script>

<template>
  <section class="choices">
    <div v-if="meta.entities.length">已识别：{{ meta.entities.join('、') }}</div>
    <fieldset v-for="(group, index) in meta.drug_groups" :key="group.start" :disabled="busy">
      <legend>「{{ group.term }}」请选择一种</legend>
      <label v-for="name in group.options" :key="name">
        <input v-model="selection[index]" type="radio" :value="name"
               :disabled="meta.entities.includes(name) || (selection.includes(name) && selection[index] !== name)" />
        {{ name }}
      </label>
    </fieldset>
    <span v-if="question">将查询：{{ question }}</span>
    <el-button type="primary" size="small" :disabled="busy || !question"
               @click="emit('confirm', { question, names: [...selection] })">
      {{ meta.intent === '相互作用' ? '确认并查询相互作用' : '确认并继续查询' }}
    </el-button>
  </section>
</template>

<style scoped>
.choices { display: grid; gap: 12px; justify-items: start; margin-top: 12px; font-size: 13px; }
fieldset { min-width: 0; width: 100%; max-height: 180px; overflow: auto; border: 1px solid var(--ph-line); border-radius: 6px; }
label { display: inline-flex; align-items: center; gap: 4px; padding: 6px; cursor: pointer; }
input { accent-color: var(--ph-brand); }
</style>
