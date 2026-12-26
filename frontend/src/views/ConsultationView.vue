<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import api, { humanizeError } from '../api'

const props = defineProps({ role: { type: String, default: 'user' } })
const consultations = ref([])
const selected = ref(null)
const messages = ref([])
const subject = ref('')
const draft = ref('')
const firstMessage = ref('')
const busy = ref(false)
let pollHandle = null

const isDoctor = computed(() => props.role === 'doctor')
const selectedId = computed(() => selected.value?.id)

async function loadList() {
  try {
    consultations.value = (await api.get('/consultations')).data
    if (selectedId.value) {
      const latest = consultations.value.find((item) => item.id === selectedId.value)
      if (latest) selected.value = latest
    }
  } catch (error) {
    ElMessage.error('加载问诊列表失败：' + humanizeError(error))
  }
}

async function loadMessages() {
  if (!selectedId.value) return
  try {
    messages.value = (await api.get(`/consultations/${selectedId.value}/messages`)).data
  } catch (error) {
    ElMessage.error('加载问诊消息失败：' + humanizeError(error))
  }
}

async function openConsultation(item) {
  selected.value = item
  await loadMessages()
}

async function startConsultation() {
  if (!subject.value.trim() || !firstMessage.value.trim() || busy.value) return
  busy.value = true
  try {
    const { data } = await api.post('/consultations', {
      subject: subject.value.trim(), content: firstMessage.value.trim(),
    })
    subject.value = ''
    firstMessage.value = ''
    await loadList()
    await openConsultation(data)
  } catch (error) {
    ElMessage.error('发起问诊失败：' + humanizeError(error))
  } finally {
    busy.value = false
  }
}

async function acceptConsultation(item) {
  try {
    const { data } = await api.post(`/consultations/${item.id}/accept`)
    selected.value = data
    await loadList()
    await loadMessages()
  } catch (error) {
    ElMessage.error('接诊失败：' + humanizeError(error))
  }
}

async function sendMessage() {
  if (!draft.value.trim() || !selectedId.value || busy.value) return
  busy.value = true
  try {
    await api.post(`/consultations/${selectedId.value}/messages`, {
      content: draft.value.trim(),
    })
    draft.value = ''
    await Promise.all([loadMessages(), loadList()])
  } catch (error) {
    ElMessage.error('发送失败：' + humanizeError(error))
  } finally {
    busy.value = false
  }
}

async function closeConsultation() {
  if (!selectedId.value) return
  try {
    const { data } = await api.post(`/consultations/${selectedId.value}/close`)
    selected.value = data
    await loadList()
  } catch (error) {
    ElMessage.error('结束问诊失败：' + humanizeError(error))
  }
}

onMounted(async () => {
  await loadList()
  pollHandle = window.setInterval(() => {
    loadList()
    loadMessages()
  }, 5000)
})
onUnmounted(() => window.clearInterval(pollHandle))
</script>

<template>
  <div>
    <header class="ph-page">
      <h1>医生在线问诊</h1>
      <p v-if="isDoctor">查看待接诊患者，接诊后与患者进行真人交流。</p>
      <p v-else>向在线医生发起问诊，由医生本人回复。这里不是 AI 自动答复。</p>
    </header>

    <el-row :gutter="14">
      <el-col :xs="24" :md="9">
        <el-card shadow="never" class="consult-list">
          <template #header>{{ isDoctor ? '待接诊与我的患者' : '我的问诊' }}</template>
          <div v-if="!isDoctor" class="consult-create">
            <el-input v-model="subject" maxlength="120" placeholder="问诊主题，如：服药后不适" />
            <el-input v-model="firstMessage" type="textarea" :rows="3" maxlength="4000"
                      placeholder="描述你的问题与情况" />
            <el-button type="primary" :loading="busy" @click="startConsultation">
              发起问诊
            </el-button>
          </div>
          <el-empty v-if="!consultations.length" description="暂时没有问诊记录" />
          <button v-for="item in consultations" :key="item.id" type="button"
                  class="consult-item" :class="{ active: selectedId === item.id }"
                  @click="openConsultation(item)">
            <b>{{ item.subject }}</b>
            <span>{{ isDoctor ? `患者：${item.patient_name}` : (item.doctor_name || '等待医生接诊') }}</span>
            <small>{{ item.status === 'open' ? '待接诊' : item.status === 'active' ? '问诊中' : '已结束' }}
              · {{ item.last_message || '暂无消息' }}</small>
          </button>
        </el-card>
      </el-col>

      <el-col :xs="24" :md="15">
        <el-card shadow="never" class="consult-chat">
          <template #header>
            <div class="consult-head">
              <span>{{ selected?.subject || '选择一条问诊' }}</span>
              <span v-if="selected?.hospital" class="ph-muted">{{ selected.hospital }}</span>
              <el-button v-if="isDoctor && selected?.status === 'open'" size="small"
                         type="primary" @click="acceptConsultation(selected)">接诊</el-button>
              <el-button v-if="selected?.status === 'active'" size="small"
                         @click="closeConsultation">结束问诊</el-button>
            </div>
          </template>
          <div v-if="selected" class="consult-messages">
            <el-empty v-if="!messages.length" description="还没有消息" />
            <article v-for="message in messages" :key="message.id"
                     class="consult-message" :class="{ mine: message.sender_role === role }">
              <small>{{ message.sender_role === 'doctor' ? '医生' : '患者' }} · {{ message.sender_name }}</small>
              <p>{{ message.content }}</p>
            </article>
          </div>
          <el-empty v-else description="选择问诊后查看消息" />
          <div v-if="selected?.status === 'active'" class="consult-compose">
            <el-input v-model="draft" type="textarea" :rows="3" maxlength="4000"
                      placeholder="输入消息" @keydown.ctrl.enter.prevent="sendMessage" />
            <el-button type="primary" :loading="busy" @click="sendMessage">发送</el-button>
          </div>
          <p v-else-if="selected?.status === 'open'" class="ph-muted">
            {{ isDoctor ? '接诊后即可回复患者。' : '等待医生接诊，医生接诊后即可继续发送消息。' }}
          </p>
          <p v-else-if="selected?.status === 'closed'" class="ph-muted">本次问诊已结束。</p>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<style scoped>
.consult-list, .consult-chat { min-height: 460px; }
.consult-create { display: grid; gap: 8px; margin-bottom: 14px; }
.consult-item {
  display: grid; width: 100%; gap: 4px; padding: 10px; margin: 5px 0;
  text-align: left; color: var(--ph-ink); background: transparent;
  border: 1px solid var(--ph-line); border-radius: 6px; cursor: pointer;
}
.consult-item.active { border-color: var(--ph-brand); background: var(--ph-brand-soft); }
.consult-item span, .consult-item small { color: var(--ph-muted); }
.consult-item small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.consult-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.consult-messages { display: grid; align-content: start; gap: 10px; min-height: 280px; max-height: 55vh; overflow-y: auto; }
.consult-message { width: fit-content; max-width: 82%; padding: 8px 12px; border-radius: 8px; background: var(--ph-page); }
.consult-message.mine { justify-self: end; background: var(--ph-brand-soft); }
.consult-message small { color: var(--ph-muted); }
.consult-message p { margin: 5px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.consult-compose { display: grid; gap: 8px; margin-top: 12px; }
.consult-compose .el-button { justify-self: end; }
</style>
