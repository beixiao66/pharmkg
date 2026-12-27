<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import api, { humanizeError } from '../api'

const props = defineProps({ role: { type: String, default: 'user' } })
const consultations = ref([])
const selected = ref(null)
const messages = ref([])
const chatPanel = ref(null)
const subject = ref('')
const draft = ref('')
const firstMessage = ref('')
const busy = ref(false)
let pollHandle = null
let socket = null
let retryHandle = null
let refreshHandle = null
let retries = 0
let refreshing = false
let refreshQueued = false
let disposed = false
let messageRequest = 0
let listRequest = 0
const lastRead = new Map()
const connected = ref(false)

const isDoctor = computed(() => props.role === 'doctor')
const selectedId = computed(() => selected.value?.id)
const waiting = computed(() => isDoctor.value && selected.value?.status === 'open')

function selectItem(item) {
  if (selectedId.value !== item?.id) {
    messageRequest++
    messages.value = []
    draft.value = ''
  }
  selected.value = item
}

async function loadList() {
  const request = ++listRequest
  try {
    const { data } = await api.get('/consultations')
    if (disposed || request !== listRequest) return
    consultations.value = data
    if (selectedId.value) {
      const latest = consultations.value.find((item) => item.id === selectedId.value)
      selectItem(latest || null)
    }
  } catch (error) {
    ElMessage.error('加载问诊列表失败：' + humanizeError(error))
  }
}

async function loadMessages() {
  const id = selectedId.value
  if (!id || waiting.value || disposed || document.hidden) return
  const request = ++messageRequest
  const stale = () => disposed || request !== messageRequest || id !== selectedId.value
  try {
    let after = messages.value.length ? messages.value[messages.value.length - 1].id : 0
    while (true) {
      const page = (await api.get(`/consultations/${id}/messages`, { params: { after } })).data
      if (stale()) return
      if (page.length) {
        messages.value.push(...page)
        after = page[page.length - 1].id
        await nextTick()
        if (stale()) return
        if (chatPanel.value) chatPanel.value.scrollTop = chatPanel.value.scrollHeight
      }
      if (page.length < 500) break
    }
    const newest = messages.value.reduce(
      (latest, message) => message.sender_role === props.role ? latest : Math.max(latest, message.id),
      0,
    )
    if (document.hidden || !newest || newest <= (lastRead.get(id) || 0)) return
    try {
      await api.post(`/consultations/${id}/read`, null, { params: { through: newest } })
    } catch (error) {
      ElMessage.error('更新已读状态失败：' + humanizeError(error))
      return
    }
    lastRead.set(id, Math.max(lastRead.get(id) || 0, newest))
    if (!stale()) await loadList()
  } catch (error) {
    if (!stale()) ElMessage.error('加载问诊消息失败：' + humanizeError(error))
  }
}

async function openConsultation(item) {
  selectItem(item)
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
    if (selectedId.value === item.id) selectItem(data)
    await loadList()
    await loadMessages()
  } catch (error) {
    ElMessage.error('接诊失败：' + humanizeError(error))
  }
}

async function sendMessage() {
  if (!draft.value.trim() || !selectedId.value || busy.value) return
  const id = selectedId.value
  const text = draft.value
  busy.value = true
  try {
    await api.post(`/consultations/${id}/messages`, {
      content: text.trim(),
    })
    if (id === selectedId.value && draft.value === text) draft.value = ''
    await refreshLive()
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
    if (selectedId.value === data.id) selectItem(data)
    await loadList()
  } catch (error) {
    ElMessage.error('结束问诊失败：' + humanizeError(error))
  }
}

function resume() {
  if (!document.hidden) refreshLive()
}

onMounted(() => {
  document.addEventListener('visibilitychange', resume)
  refreshLive()
  connectEvents()
  pollHandle = window.setInterval(() => {
    if (!connected.value) refreshLive()
  }, 20000)
})
onUnmounted(() => {
  disposed = true
  document.removeEventListener('visibilitychange', resume)
  window.clearInterval(pollHandle)
  window.clearTimeout(retryHandle)
  window.clearTimeout(refreshHandle)
  if (socket) {
    socket.onopen = null
    socket.onmessage = null
    socket.onclose = null
    socket.onerror = null
    socket.close()
    socket = null
  }
})

async function refreshLive() {
  if (disposed) return
  if (refreshing) {
    refreshQueued = true
    return
  }
  refreshing = true
  try {
    do {
      refreshQueued = false
      await loadList()
      await loadMessages()
    } while (refreshQueued && !disposed)
  } finally {
    refreshing = false
  }
}

function connectEvents() {
  if (disposed) return
  if (!localStorage.getItem('token') || typeof WebSocket === 'undefined') return
  const scheme = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  socket = new WebSocket(`${scheme}//${window.location.host}/api/consultations/events`)
  socket.onopen = () => {
    const token = localStorage.getItem('token')
    if (socket && token) socket.send(token)
    else if (socket) socket.close()
  }
  socket.onmessage = (event) => {
    if (event.data === 'ready') {
      connected.value = true
      retries = 0
      refreshLive()
    } else if (event.data === 'changed') {
      window.clearTimeout(refreshHandle)
      refreshHandle = window.setTimeout(refreshLive, 120)
    }
  }
  socket.onclose = (event) => {
    connected.value = false
    if (disposed) return
    if (event.code === 4401) {
      localStorage.removeItem('token')
      window.dispatchEvent(new Event('smartmed:logout'))
      return
    }
    retries += 1
    retryHandle = window.setTimeout(connectEvents, Math.min(15000, 1000 * 2 ** retries))
  }
  socket.onerror = () => {
    if (socket) socket.close()
  }
}
</script>

<template>
  <div>
    <header class="ph-page">
      <h1>医生在线问诊</h1>
      <p v-if="isDoctor">接诊后可查看患者描述并回复。
        <small class="consult-live" :class="{ ok: connected }">{{ connected ? '实时更新已连接' : '正在重新连接实时更新（仍可手动发送）' }}</small>
      </p>
      <p v-else>发起模拟问诊后，等待医生角色的用户接诊并回复。
        <small class="consult-live" :class="{ ok: connected }">{{ connected ? '实时更新已连接' : '正在重新连接实时更新（仍可手动发送）' }}</small>
      </p>
    </header>
    <el-alert title="本功能仅用于模拟医患交流。医生账号未经执业资质核验，不提供真实诊疗服务。"
              type="info" :closable="false" style="margin-bottom:16px" />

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
            <em v-if="item.unread_count" class="consult-unread" :aria-label="`${item.unread_count} 条未读`">{{ item.unread_count }}</em>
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
          <div v-if="selected" ref="chatPanel" class="consult-messages">
            <el-empty v-if="!messages.length" :description="waiting ? '接诊后可查看患者描述' : '还没有消息'" />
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
.consult-item { position: relative; }
.consult-item b { padding-right: 32px; overflow-wrap: anywhere; }
.consult-unread { position: absolute; top: 10px; right: 10px; padding: 1px 6px; border-radius: 10px; color: #fff; background: var(--ph-brand); font-size: 11px; font-style: normal; }
.consult-live { display: inline-block; margin-left: 8px; font-size: 12px; color: var(--ph-ink-3); }
.consult-live::before { content: ''; display: inline-block; width: 6px; height: 6px; margin-right: 4px; border-radius: 50%; background: var(--ph-ink-3); }
.consult-live.ok::before { background: var(--ph-accent); }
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
