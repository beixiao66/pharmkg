<script setup>
import { onMounted, onUnmounted, ref, watch } from 'vue'
import api from './api'
import LoginView from './views/LoginView.vue'
import AdminView from './views/AdminView.vue'
import MedicineBoxView from './views/MedicineBoxView.vue'
import AskView from './views/AskView.vue'
import DataBoardView from './views/DataBoardView.vue'
import GraphView from './views/GraphView.vue'
import QueryView from './views/QueryView.vue'
import ConsultationView from './views/ConsultationView.vue'

//: 侧栏导航。
//:
//: ⚠️ 关于图标：上一版**放弃了图标**，注释写的是"手写 path 在 17px 下认不出来，
//:    像一堆括号和逗号"。真正的原因不是图标不可行，而是那组 path 没有统一规格
//:    （各自的坐标系、线宽、圆角都不一样）。
//:    现在统一规格：24 网格、1.6 线宽、圆头圆角、只用描边不填色。
//:    在这个规格下 17px 是能认的——图标负责"扫"，文字负责"确认"。
//:    真觉得碍事的话，把模板里的 <svg> 删掉即可，文字本身是完整的。
const ICONS = {
  // 对话气泡
  ask: 'M20.5 11.6a7.7 7.7 0 0 1-8 7.7H8.4L4 22l1.3-3.9A7.7 7.7 0 1 1 20.5 11.6Z',
  // 放大镜
  query: 'M4.1 10.5a6.4 6.4 0 1 0 12.8 0 6.4 6.4 0 1 0-12.8 0M15.3 15.3 20 20',
  // 药箱（提手 + 箱体 + 十字）
  box: 'M4 8.5h16v10.2a1.8 1.8 0 0 1-1.8 1.8H5.8A1.8 1.8 0 0 1 4 18.7Z'
    + 'M8.6 8.5V6.2A1.8 1.8 0 0 1 10.4 4.4h3.2a1.8 1.8 0 0 1 1.8 1.8v2.3'
    + 'M12 11.6v5M9.5 14.1h5',
  // 三点连线
  graph: 'M3.7 17.5a2.3 2.3 0 1 0 4.6 0 2.3 2.3 0 1 0-4.6 0'
    + 'M15.2 17.5a2.3 2.3 0 1 0 4.6 0 2.3 2.3 0 1 0-4.6 0'
    + 'M9.7 6a2.3 2.3 0 1 0 4.6 0 2.3 2.3 0 1 0-4.6 0'
    + 'M10.6 7.9 7.3 15.4M13.4 7.9l3.3 7.5M8.3 17.5h7.4',
  // 柱状
  board: 'M4 20h16M7.5 20v-6.5M12 20V8M16.5 20v-9.5',
}

const NAV = [
  { k: 'ask', t: '问答服务' },
  { k: 'query', t: '用药查询' },
  { k: 'box', t: '我的药箱' },
  { k: 'graph', t: '图谱浏览' },
  { k: 'board', t: '数据看板' },
]
const TABS = NAV.map((n) => n.k)
const savedTab = localStorage.getItem('smartmed:tab') || ''
const initialTab = savedTab === 'consult' ? 'ask' : savedTab

const token = ref(localStorage.getItem('token') || '')
//: **记住上次所在的页签**：刷新后回到同一页，而不是被弹回"智能问答"。
const tab = ref(TABS.includes(initialTab) ? initialTab : 'ask')
const askMode = ref(savedTab === 'consult'
  ? 'doctor'
  : (localStorage.getItem('smartmed:ask-mode') || 'ai'))
watch(askMode, (value) => {
  try { localStorage.setItem('smartmed:ask-mode', value) } catch { /* 隐私模式 */ }
})
watch(tab, (v) => {
  try { localStorage.setItem('smartmed:tab', v) } catch { /* 隐私模式下可能抛 */ }
})

//: 当前用户名。
//: 上一版侧栏底部只有一行"退出登录"——用户没法确认自己是谁在查用药记录，
//: 这在"药箱"这种个人数据场景里很别扭。所以补上名字：
//:   · 登录时 LoginView 写进 localStorage，这里直接读；
//:   · 刷新后若没有（换过浏览器、或早先版本登录过），用 /auth/me 补一次；
//:   · **不做头像**：这不是社交产品，一个名字已经说明"这是谁的数据"。
const user = ref(localStorage.getItem('smartmed:user') || '')
const role = ref('')
const sessionError = ref(false)
const doctorStatus = ref('')
const reviewReason = ref('')

async function ensureUser() {
  if (!token.value) return
  const expected = token.value
  sessionError.value = false
  try {
    const { data } = await api.get('/auth/me')
    if (expected !== token.value) return
    if (data && data.username) {
      user.value = data.username
      role.value = data.role || 'user'
      doctorStatus.value = data.doctor_status
      reviewReason.value = data.review_reason
      try { localStorage.setItem('smartmed:user', user.value) } catch { /* 隐私模式 */ }
      try { localStorage.setItem('smartmed:role', role.value) } catch { /* 隐私模式 */ }
    }
  } catch {
    if (expected === token.value) sessionError.value = true
  }
}

watch(token, (v) => {
  if (v) {
    user.value = localStorage.getItem('smartmed:user') || ''
    role.value = ''
    ensureUser()
  } else {
    user.value = ''
    role.value = ''
  }
})

function onLogout() { token.value = '' }
onMounted(() => {
  window.addEventListener('smartmed:logout', onLogout)
  ensureUser()
})
onUnmounted(() => window.removeEventListener('smartmed:logout', onLogout))

function logout() {
  localStorage.removeItem('token')
  localStorage.removeItem('smartmed:user')
  localStorage.removeItem('smartmed:role')
  localStorage.removeItem('smartmed:hospital')
  token.value = ''
  user.value = ''
}
</script>

<template>
  <!-- 未登录：整屏给登录页（它自己是左右分栏，需要满高） -->
  <LoginView v-if="!token" @logged-in="token = $event" />
  <div v-else-if="!role" class="main__inner">
    <p v-if="!sessionError">正在确认账号身份…</p>
    <template v-else>无法确认登录状态。<el-button @click="ensureUser">重试</el-button><el-button @click="logout">退出</el-button></template>
  </div>
  <AdminView v-else-if="role === 'admin'" :username="user" @logout="logout" />

  <!-- 已登录：左侧导航 + 内容区 -->
  <div v-else class="app">
    <aside class="side">
      <div class="side__brand">
        <span class="side__mark" aria-hidden="true">Rx</span>
        <span class="side__name">智能用药系统</span>
      </div>

      <nav class="side__nav" aria-label="主导航">
        <p class="side__label">工作区</p>
        <button v-for="n in NAV" :key="n.k" type="button"
                :class="['side__item', { on: tab === n.k }]"
                :aria-current="tab === n.k ? 'page' : undefined"
                :data-test="`nav-${n.k}`" @click="tab = n.k">
          <svg class="side__icon" viewBox="0 0 24 24" aria-hidden="true">
            <path :d="ICONS[n.k]" />
          </svg>
          <span>{{ n.t }}</span>
        </button>
      </nav>

      <div class="side__foot">
        <p class="side__note">本系统提供用药知识查询与风险提示，仅供参考，不替代医生或药师的专业判断。</p>
        <!-- 谁 → 退出。两件事放在一行，比单独挂一个"退出登录"合理得多。 -->
        <div class="side__who">
          <span class="side__whoName" :title="user || '已登录'">{{ user || '已登录' }}</span>
          <button type="button" class="side__quit"
                  data-test="logout" @click="logout">退出登录</button>
        </div>
      </div>
    </aside>

    <main class="main">
      <!-- 问答页要放"对话 + 证据"两栏，1180 的阅读宽度不够用：
           中间被挤窄、证据栏只有 340 装不下多节点图。
           只给这一页放宽，表格页（看板/查询）仍然保持 1180——
           那些页面要的是可读的行长，不是更大的画布。 -->
      <div class="main__inner" :class="{ 'main__inner--wide': tab === 'ask' && askMode === 'ai' }">
        <section v-if="tab === 'ask'" class="qa-workspace">
          <div class="qa-switch" role="tablist" aria-label="选择问答方式">
            <button type="button" role="tab" :aria-selected="askMode === 'ai'"
                    :class="['qa-switch__tab', { active: askMode === 'ai' }]"
                    data-test="ask-tab-ai" @click="askMode = 'ai'">
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3h11A2.5 2.5 0 0 1 20 5.5v8a2.5 2.5 0 0 1-2.5 2.5H11l-4.5 4v-4H6.5A2.5 2.5 0 0 1 4 13.5Z" />
                <path d="M8 8h8M8 11h5" />
              </svg>
              AI 智能问答
            </button>
            <button type="button" role="tab" :aria-selected="askMode === 'doctor'"
                    :class="['qa-switch__tab', { active: askMode === 'doctor' }]"
                    data-test="ask-tab-doctor" @click="askMode = 'doctor'">
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M8 3.5v4a4 4 0 0 0 8 0v-4M6 3.5h4M14 3.5h4M12 11.5v2a5 5 0 0 0 10 0v-1" />
                <circle cx="20" cy="10" r="1" />
                <path d="M8.5 20.5h7M12 17v3.5" />
              </svg>
              医生在线问诊
            </button>
          </div>
          <AskView v-if="askMode === 'ai'" />
          <el-result v-else-if="role === 'doctor' && doctorStatus !== 'approved'"
                     :icon="doctorStatus === 'rejected' ? 'warning' : 'info'"
                     :title="doctorStatus === 'rejected' ? '接诊申请未通过' : '接诊申请待审核'"
                     :sub-title="reviewReason || '审核通过后即可查看待接诊列表。'">
            <template #extra>
              <p v-if="sessionError">状态更新失败，请稍后重试。</p>
              <el-button @click="ensureUser">刷新审核状态</el-button>
            </template>
          </el-result>
          <ConsultationView v-else :role="role" />
        </section>
        <QueryView v-else-if="tab === 'query'" />
        <GraphView v-else-if="tab === 'graph'" />
        <DataBoardView v-else-if="tab === 'board'" />
        <MedicineBoxView v-else />
      </div>
    </main>
  </div>
</template>

<style scoped>
.app {
  display: grid;
  grid-template-columns: 216px minmax(0, 1fr);
  min-height: 100%;
  background: var(--ph-page);
}

/* ── 侧栏 ───────────────────────────────────────────────────
   五个功能是五个**并列的工作区**，不是表单选项，所以用左侧导航。
   选中态：淡品牌底 + 左侧 2px 实线——形状和位置都变，不只靠颜色。 */
.side {
  position: sticky; top: 0;
  align-self: start;
  height: 100vh;
  display: flex;
  flex-direction: column;
  padding: var(--ph-s4) var(--ph-s3);
  background: var(--ph-surface);
  border-right: 1px solid var(--ph-line);
}

.side__brand {
  display: flex; align-items: center; gap: var(--ph-s2);
  padding: var(--ph-s2) var(--ph-s2) var(--ph-s5);
}
.side__mark {
  display: inline-grid; place-items: center;
  width: 26px; height: 26px; border-radius: 6px;
  background: var(--ph-brand); color: #fff;
  font-size: 11px; font-weight: 700;
}
.side__name {
  font-size: 14.5px; font-weight: 700; letter-spacing: .01em;
  color: var(--ph-ink);
}

.side__nav { display: flex; flex-direction: column; gap: 2px; }
.side__label {
  margin: 0 0 var(--ph-s2);
  padding: 0 var(--ph-s3);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: .16em;
  color: var(--ph-ink-3);
}

.side__item {
  appearance: none;
  display: flex; align-items: center; gap: 10px;
  width: 100%;
  min-height: 38px;
  padding: 0 var(--ph-s3);
  border: 0; border-radius: 6px;
  background: transparent;
  color: var(--ph-ink-2);
  font-family: inherit; font-size: 13.5px; font-weight: 500;
  text-align: left; cursor: pointer;
  transition: background .15s ease, color .15s ease;
}
.side__item:hover { background: #f4f4f1; color: var(--ph-ink); }
.side__item.on {
  background: var(--ph-brand-soft);
  color: var(--ph-brand);
  font-weight: 650;
  box-shadow: inset 2px 0 0 var(--ph-brand);
}

.side__icon {
  flex: none;
  width: 17px; height: 17px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.6;
  stroke-linecap: round;
  stroke-linejoin: round;
  opacity: .78;
}
.side__item.on .side__icon { opacity: 1; }

.side__foot { margin-top: auto; padding-top: var(--ph-s4); }
.side__note {
  margin: 0 0 var(--ph-s2);
  padding: 0 var(--ph-s3);
  font-size: 11px; line-height: 1.7; color: var(--ph-ink-3);
}

/* 当前用户 + 退出：一行，名字左、动作右。
   退出用小字而不是按钮——它是低频且不可逆的动作，
   给一个和导航同级的按钮会让人误点。 */
.side__who {
  display: flex; align-items: center; justify-content: space-between;
  gap: 8px;
  padding: var(--ph-s3) var(--ph-s3) 0;
  border-top: 1px solid var(--ph-line);
}
.side__whoName {
  font-size: 12.5px; font-weight: 600;
  color: var(--ph-ink-2);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.side__quit {
  appearance: none; border: 0; padding: 2px 0;
  background: none; cursor: pointer;
  font-family: inherit; font-size: 11.5px;
  color: var(--ph-ink-3);
  transition: color .15s ease;
}
.side__quit:hover { color: var(--ph-danger); }

/* ── 内容区 ───────────────────────────────────────────────── */
.main { min-width: 0; }
.main__inner {
  max-width: 1180px;
  margin: 0 auto;
  padding: var(--ph-s5) var(--ph-s5) var(--ph-s7);
}
/* 1440 是"再多就该分行"的界线：左栏约 930、证据栏 440。
   窗口更窄时按 min() 自适应，不会出现横向滚动。 */
.main__inner--wide { max-width: 1440px; }
.qa-switch {
  display: inline-flex;
  gap: 4px;
  padding: 4px;
  margin-bottom: var(--ph-s4);
  border: 1px solid var(--ph-line);
  border-radius: 8px;
  background: var(--ph-surface);
}
.qa-switch__tab {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-height: 36px;
  padding: 0 16px;
  border: 0;
  border-radius: 5px;
  color: var(--ph-ink-3);
  background: transparent;
  cursor: pointer;
  font: inherit;
  font-size: 14px;
}
.qa-switch__tab svg {
  width: 18px;
  height: 18px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.6;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.qa-switch__tab:hover { color: var(--ph-ink); }
.qa-switch__tab.active { color: var(--ph-brand); font-weight: 600; background: var(--ph-brand-soft); }
.qa-switch__tab:focus-visible { outline: 2px solid var(--ph-brand); outline-offset: 2px; }

/* ── 窄屏：侧栏变成顶部横向条 ─────────────────────────────── */
@media (max-width: 900px) {
  .app { grid-template-columns: 1fr; }
  .side {
    position: static;
    height: auto;
    flex-direction: row;
    align-items: center;
    gap: var(--ph-s2);
    padding: var(--ph-s2) var(--ph-s3);
    border-right: 0;
    border-bottom: 1px solid var(--ph-line);
    overflow-x: auto;
  }
  .side__brand { padding: 0 var(--ph-s2) 0 0; }
  .side__name { display: none; }
  .side__nav { flex-direction: row; gap: 2px; }
  .side__label { display: none; }
  .side__item { min-height: 34px; padding: 0 10px; white-space: nowrap; gap: 7px; }
  .side__item.on { box-shadow: inset 0 -2px 0 var(--ph-brand); }
  .side__foot { margin-top: 0; padding-top: 0; margin-left: auto; }
  .side__note { display: none; }
  /* 窄屏侧栏变横条，只留"退出"——名字在标题里没有位置 */
  .side__who { border-top: 0; padding: 0; }
  .side__whoName { display: none; }
  .main__inner { padding: var(--ph-s4) var(--ph-s4) var(--ph-s6); }
}
</style>
