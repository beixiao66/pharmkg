<script setup>
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import api, { humanizeError } from '../api'

// ## 设计意图（这一版为什么长这样）
//
// 上一版是一张 420px 的默认样式 Element 卡片，**信息量几乎为零**：
// 用户看不出"这是什么系统、能做什么"，也不知道自己为什么要注册。
//
// 这一版改成**左右分栏**：
//   左 = 品牌与价值主张（标题 + 一句话说明 + 4 条真实能力 + 图谱规模数字）
//   右 = 表单卡片（登录 / 注册 分段切换）
//
// 左栏那些数字是**真的**（63,931 节点 / 505,445 关系 / 150,522 对相互作用），
// 来自 data/quality/graph_quality.json —— 不是装饰性文案。
// 对一个"知识图谱系统"来说，规模本身就是可信度的一部分。
//
// 移动端（< 900px）左栏收成顶部的一段摘要，表单优先。
const emit = defineEmits(['logged-in'])

//: 'login' | 'register' —— 一个卡片两种模式，而不是两个页面
const mode = ref('login')
const resetting = ref(false)
const username = ref('')
const password = ref('')
const recoveryCode = ref('')
const newPassword = ref('')
const confirmPassword = ref('')
const accountRole = ref('user')
const hospital = ref('')
const busy = ref(false)
//: 提交过才显示校验错误，避免一进页面就红一片
const touched = ref(false)


const FEATURES = [
  { t: '自然语言提问', d: '问「A 和 B 能一起吃吗」，命中即给分级与出处' },
  { t: '药箱联用风险', d: '把自己在吃的药放进去，逐对检查相互作用' },
  { t: '人群禁忌提醒', d: '根据个人标签核对已收录的禁忌记录' },
  { t: '查询依据', d: '查看查询语句与相关图谱记录' },
]

const uErr = computed(() => {
  if (!touched.value) return ''
  if (username.value.trim().length < 3) return '用户名至少 3 个字符'
  return ''
})
const pErr = computed(() => {
  if (!touched.value || resetting.value) return ''
  if (password.value.length < 6) return '密码至少 6 个字符'
  return ''
})
const codeErr = computed(() => {
  const value = recoveryCode.value.replace(/[\s-]/g, '').toUpperCase()
  if (!touched.value || !resetting.value || /^[A-Z0-9]{12}$/.test(value)) return ''
  return '请输入 12 位字母或数字找回码'
})
const newPasswordErr = computed(() => {
  if (!touched.value || !resetting.value || (newPassword.value.length >= 6 && newPassword.value.length <= 128)) return ''
  return '新密码需为 6–128 个字符'
})
const confirmPasswordErr = computed(() => {
  if (!touched.value || !resetting.value || confirmPassword.value === newPassword.value) return ''
  return '两次输入的新密码不一致'
})
const canSubmit = computed(() => resetting.value
  ? username.value.trim().length >= 3
    && /^[A-Z0-9]{12}$/.test(recoveryCode.value.replace(/[\s-]/g, '').toUpperCase())
    && newPassword.value.length >= 6 && newPassword.value.length <= 128
    && confirmPassword.value === newPassword.value
  : username.value.trim().length >= 3 && password.value.length >= 6 &&
    (mode.value !== 'register' || accountRole.value !== 'doctor' || hospital.value.trim()))

function openReset() {
  resetting.value = true
  touched.value = false
  password.value = ''
  recoveryCode.value = ''
  newPassword.value = ''
  confirmPassword.value = ''
}

function backToLogin() {
  resetting.value = false
  touched.value = false
  recoveryCode.value = ''
  newPassword.value = ''
  confirmPassword.value = ''
}

function switchMode(next) {
  backToLogin()
  mode.value = next
}

async function submit() {
  touched.value = true
  if (!canSubmit.value || busy.value) return
  busy.value = true
  try {
    if (resetting.value) {
      await api.post('/auth/password-recovery', {
        username: username.value.trim(),
        code: recoveryCode.value.replace(/[\s-]/g, '').toUpperCase(),
        new_password: newPassword.value,
      })
      backToLogin()
      ElMessage.success('密码已重设，请使用新密码登录')
      return
    }
    const path = mode.value === 'login' ? '/auth/login' : '/auth/register'
    const { data } = await api.post(path, {
      username: username.value.trim(), password: password.value,
      ...(mode.value === 'register'
        ? { role: accountRole.value,
            hospital: accountRole.value === 'doctor' ? hospital.value.trim() : null }
        : {}),
    })
    localStorage.setItem('token', data.access_token)
    // 记下名字：侧栏底部要显示"当前是谁"。
    // 不做头像——一个人的学习记录不值得配一张图，名字就够了。
    if (data.username) localStorage.setItem('smartmed:user', data.username)
    if (data.role) localStorage.setItem('smartmed:role', data.role)
    if (data.hospital) localStorage.setItem('smartmed:hospital', data.hospital)
    ElMessage.success(`已登录：${data.username}`)
    emit('logged-in', data.access_token)
  } catch (e) {
    // ⚠️ **不要把原始 detail 直接甩给用户**。第一版写的是
    //    `typeof d === 'string' ? d : JSON.stringify(d)` ——
    //    而 422 的 detail 是**数组**，于是整坨
    //    `[{"type":"string_too_short","loc":["body","password"],...}]` 弹在了页面上。
    //    现在统一走 humanizeError()（见 src/api.js），它会翻成人话。
    ElMessage.error(humanizeError(e))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="auth">
    <!-- 左：品牌与价值主张 -->
    <section class="auth__brand">
      <div class="auth__brandInner">
        <p class="auth__logo">
          <span class="auth__mark" aria-hidden="true">Rx</span>
          智能用药系统
        </p>
        <h1 class="auth__title">基于 AI 与知识图谱<br />智能用药系统</h1>
        <p class="auth__lede">
          查询药物相互作用与说明书禁忌，了解用药风险和数据来源。
        </p>

        <ul class="auth__feats">
          <li v-for="f in FEATURES" :key="f.t">
            <span class="auth__tick" aria-hidden="true">✓</span>
            <span>
              <b>{{ f.t }}</b>
              <i>{{ f.d }}</i>
            </span>
          </li>
        </ul>

        <dl class="auth__stats">
          <div><dt>63,931</dt><dd>图谱节点</dd></div>
          <div><dt>505,445</dt><dd>关系</dd></div>
          <div><dt>150,522</dt><dd>相互作用对</dd></div>
        </dl>
      </div>
    </section>

    <!-- 右：表单 -->
    <section class="auth__panel">
      <div class="auth__card">
        <div class="auth__seg" role="tablist" aria-label="登录或注册">
          <button type="button" role="tab"
                  :aria-selected="mode === 'login'"
                  :class="['auth__segBtn', { on: mode === 'login' }]"
                  data-test="tab-login" @click="switchMode('login')">登录</button>
          <button type="button" role="tab"
                  :aria-selected="mode === 'register'"
                  :class="['auth__segBtn', { on: mode === 'register' }]"
                  data-test="tab-register" @click="switchMode('register')">注册</button>
        </div>

        <div v-if="resetting" class="auth__resetHead">
          <button type="button" class="auth__link auth__back" data-test="back-login" @click="backToLogin">← 返回登录</button>
          <span class="auth__pill">找回密码</span>
        </div>
        <h2 class="auth__cardTitle">
          {{ resetting ? '重置密码' : (mode === 'login' ? '欢迎回来' : '创建账号') }}
        </h2>
        <p class="auth__cardSub">
          {{ resetting
            ? '输入注册时使用的用户名，核验后即可设置新密码。'
            : mode === 'login'
            ? '登录后可以保存药箱与提问历史。'
            : '注册即创建，不需要邮箱验证。' }}
        </p>

        <form class="auth__form" @submit.prevent="submit">
          <label class="auth__label" for="ph-user">用户名</label>
          <el-input id="ph-user" v-model="username" size="large"
                    placeholder="至少 3 个字符" autocomplete="username"
                    data-test="username" :class="{ 'is-bad': uErr }" />
          <p v-if="uErr" class="auth__err" role="alert">{{ uErr }}</p>

          <template v-if="!resetting">
          <label class="auth__label" for="ph-pass">密码</label>
          <el-input id="ph-pass" v-model="password" size="large" type="password"
                    show-password placeholder="至少 6 个字符" maxlength="128"
                    autocomplete="current-password"
                    data-test="password" :class="{ 'is-bad': pErr }" />
          <p v-if="pErr" class="auth__err" role="alert">{{ pErr }}</p>
          <p v-if="mode === 'login'" class="auth__forgot">
            <button type="button" class="auth__link" data-test="forgot-password" @click="openReset">忘记密码？</button>
          </p>
          </template>

          <template v-if="resetting">
            <p class="auth__notice">
              请联系管理员线下核验账号身份，获取一次性找回码。找回码 15 分钟内有效，使用后即失效。
            </p>
            <label class="auth__label" for="ph-recovery">找回码</label>
            <el-input id="ph-recovery" v-model="recoveryCode" size="large"
                      placeholder="输入 12 位找回码" maxlength="16"
                      autocomplete="one-time-code" spellcheck="false"
                      data-test="recovery-code" :class="{ 'is-bad': codeErr }" />
            <p v-if="codeErr" class="auth__err" role="alert">{{ codeErr }}</p>

            <label class="auth__label" for="ph-new-pass">新密码</label>
            <el-input id="ph-new-pass" v-model="newPassword" size="large" type="password"
                      show-password placeholder="6–128 个字符" maxlength="128"
                      autocomplete="new-password"
                      data-test="new-password" :class="{ 'is-bad': newPasswordErr }" />
            <p v-if="newPasswordErr" class="auth__err" role="alert">{{ newPasswordErr }}</p>

            <label class="auth__label" for="ph-confirm-pass">确认新密码</label>
            <el-input id="ph-confirm-pass" v-model="confirmPassword" size="large" type="password"
                      show-password placeholder="再次输入新密码" maxlength="128"
                      autocomplete="new-password"
                      data-test="confirm-password" :class="{ 'is-bad': confirmPasswordErr }" />
            <p v-if="confirmPasswordErr" class="auth__err" role="alert">{{ confirmPasswordErr }}</p>
          </template>

          <template v-if="mode === 'register' && !resetting">
            <label class="auth__label" for="ph-role">账号类型</label>
            <el-select id="ph-role" v-model="accountRole" size="large" style="width:100%"
                       data-test="account-role">
              <el-option label="普通用户" value="user" />
              <el-option label="医生" value="doctor" />
            </el-select>
            <template v-if="accountRole === 'doctor'">
              <label class="auth__label" for="ph-hospital">所属医院</label>
              <el-input id="ph-hospital" v-model="hospital" size="large"
                        placeholder="填写医院名称" data-test="doctor-hospital" />
              <p class="auth__legal">注册后须经管理员审核方可接诊。仅供毕业设计演示，不代表执业资质认证。</p>
            </template>
          </template>

          <el-button type="primary" size="large" native-type="submit"
                     class="auth__submit" :loading="busy"
                     :data-test="resetting ? 'reset-submit' : 'login'">
            {{ busy ? '处理中…' : (resetting ? '确认重置密码' : (mode === 'login' ? '登录' : '注册并登录')) }}
          </el-button>

          <p v-if="!resetting" class="auth__switch">
            {{ mode === 'login' ? '还没有账号？' : '已经有账号了？' }}
            <button type="button" class="auth__link" data-test="register"
                    @click="switchMode(mode === 'login' ? 'register' : 'login')">
              {{ mode === 'login' ? '去注册' : '去登录' }}
            </button>
          </p>
        </form>

        <p class="auth__legal">
          本系统提供用药知识查询与风险提示，仅供参考，不替代医生或药师的专业判断。
        </p>
      </div>
    </section>
  </div>
</template>

<style scoped>
.auth {
  display: grid;
  grid-template-columns: 40fr 60fr;
  min-height: 100%;
  /* 左栏深色、右栏浅底 —— 一眼分出"品牌"与"操作" */
  background: var(--ph-page);
}

/* ── 左栏 ───────────────────────────────────────────────── */
.auth__brand {
  position: relative;
  overflow: hidden;
  display: flex;
  align-items: center;
  padding: 0 clamp(24px, 2.6vw, 44px);
  color: #fff;
  /* 深钢蓝：与 --ph-brand 同族，左上稍亮、右下压深。
     不用渐变条纹或图案——左栏已经有标题、四条能力、三个数字，够了。 */
  background:
    radial-gradient(120% 120% at 0% 0%, #2f5b82 0%, #1a3a5c 45%, #0f2438 100%);
}
/* 一层柔光，避免大块纯色显得平 */
.auth__brand::after {
  content: '';
  position: absolute;
  inset: -20% -10% auto auto;
  width: 520px; height: 520px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(255,255,255,.16), transparent 62%);
  pointer-events: none;
}
.auth__brandInner { position: relative; width: 100%; max-width: 330px; margin: 0 auto; }

.auth__logo {
  display: flex; align-items: center; gap: var(--ph-s2);
  margin: 0 0 34px;
  font-size: 15px; font-weight: 650; letter-spacing: .1em;
  opacity: .95;
}
.auth__mark {
  display: inline-grid; place-items: center;
  width: 30px; height: 30px; border-radius: 8px;
  background: rgba(255,255,255,.16);
  border: 1px solid rgba(255,255,255,.28);
  font-size: 12px; font-weight: 700; letter-spacing: 0;
}

.auth__title {
  margin: 0 0 var(--ph-s4);
  font-size: clamp(24px, 2.2vw, 31px);
  line-height: 1.26;
  letter-spacing: -.01em;
  font-weight: 700;
}
.auth__lede {
  margin: 0 0 24px;
  max-width: 44ch;
  font-size: 13px; line-height: 1.75;
  color: rgba(255,255,255,.82);
}

.auth__feats { list-style: none; margin: 0 0 var(--ph-s6); padding: 0; }
.auth__feats li {
  display: flex; gap: 9px;
  padding: 10px 0;
  border-top: 1px solid rgba(255,255,255,.14);
}
.auth__feats li:last-child { border-bottom: 1px solid rgba(255,255,255,.14); }
.auth__tick {
  flex: none; margin-top: 2px;
  width: 18px; height: 18px; border-radius: 50%;
  display: grid; place-items: center;
  background: rgba(255,255,255,.18);
  font-size: 11px;
}
.auth__feats b { display: block; font-size: 13px; font-weight: 600; }
.auth__feats i {
  display: block; margin-top: 2px;
  font-style: normal; font-size: 12px; line-height: 1.6;
  color: rgba(255,255,255,.72);
}

.auth__stats {
  display: flex; flex-wrap: wrap; gap: 18px;
  margin: 0; padding-top: 14px;
}
.auth__stats div { min-width: 72px; }
.auth__stats dt {
  font-size: 16px; font-weight: 700; letter-spacing: -.02em;
}
.auth__stats dd {
  margin: 2px 0 0; font-size: 10.5px; color: rgba(255,255,255,.64);
}

/* ── 右栏 ───────────────────────────────────────────────── */
.auth__panel {
  display: flex; align-items: center; justify-content: center;
  /* ⚠️ `min-width: 0` 必须写。grid 子项默认 `min-width: auto`，
   *    会按"内容最小宽度"决定轨道，于是卡片（含自定义 minimum 的输入框）
   *    把整条轨道撑得比视口还宽 —— 窄屏上表现为**卡片右侧被裁掉**。
   *    这是 grid 布局最常见的溢出原因，比加 `overflow:hidden` 治标得多。 */
  min-width: 0;
  padding: var(--ph-s6) var(--ph-s5);
}
.auth__card {
  width: 100%; max-width: 392px;
  padding: var(--ph-s6);
  background: var(--ph-surface);
  border: 1px solid var(--ph-line);
  border-radius: var(--ph-radius-lg);
  box-shadow: var(--ph-shadow);
}

/* 分段切换：用两段等高按钮，选中态用实心主色，未选用浅底 */
.auth__seg {
  display: grid; grid-template-columns: 1fr 1fr;
  gap: 2px; padding: 3px;
  background: #f1f5f9;
  border-radius: 10px;
}
.auth__segBtn {
  appearance: none; border: 0; cursor: pointer;
  min-height: 36px; border-radius: 8px;
  background: transparent; color: var(--ph-ink-2);
  font-family: inherit; font-size: 14px; font-weight: 600;
  transition: background .18s ease, color .18s ease, box-shadow .18s ease;
}
.auth__segBtn:hover { color: var(--ph-ink); }
.auth__segBtn.on {
  background: var(--ph-surface); color: var(--ph-brand);
  box-shadow: var(--ph-shadow-sm);
}

.auth__cardTitle {
  margin: var(--ph-s5) 0 var(--ph-s1);
  font-size: 22px; font-weight: 700; letter-spacing: -.01em;
}
.auth__cardSub {
  margin: 0 0 var(--ph-s5);
  font-size: 13px; line-height: 1.6; color: var(--ph-ink-2);
}

.auth__form { display: block; }
.auth__label {
  display: block; margin: var(--ph-s4) 0 var(--ph-s2);
  font-size: 13px; font-weight: 600; color: var(--ph-ink);
}
.auth__err {
  margin: var(--ph-s1) 0 0;
  font-size: 12px; color: var(--ph-danger);
}
.auth__submit {
  width: 100%; margin-top: var(--ph-s5);
  height: 44px; /* 触控目标 ≥44px */
  font-weight: 600;
}
.auth__forgot { margin: 9px 0 0; text-align: right; font-size: 12px; }
.auth__forgot .auth__link { font-size: 12px; }
.auth__resetHead { display: flex; align-items: center; justify-content: space-between; margin: var(--ph-s5) 0 0; }
.auth__back { font-size: 13px; padding: 0; text-decoration: none; }
.auth__pill { padding: 4px 9px; border-radius: 999px; background: #eaf0f6; color: #355472; font-size: 11px; }
.auth__resetHead + .auth__cardTitle { margin-top: var(--ph-s3); }
.auth__notice { margin: var(--ph-s4) 0 0; padding: 11px 12px; border-radius: 7px; background: #f1f6fb; color: #516b84; font-size: 12px; line-height: 1.65; }

.auth__switch {
  margin: var(--ph-s4) 0 0;
  font-size: 13px; color: var(--ph-ink-2); text-align: center;
}
.auth__link {
  appearance: none; border: 0; padding: 0 2px;
  background: none; cursor: pointer;
  color: var(--ph-brand); font: inherit; font-weight: 600;
  text-decoration: underline; text-underline-offset: 2px;
}

.auth__legal {
  margin: var(--ph-s5) 0 0; padding-top: var(--ph-s4);
  border-top: 1px solid var(--ph-line);
  font-size: 12px; line-height: 1.7; color: var(--ph-ink-3);
}

/* 校验失败的输入框描边（Element 自己的红字提示保留，这里只加边） */
.is-bad :deep(.el-input__wrapper) {
  box-shadow: 0 0 0 1px var(--ph-danger) inset;
}

/* ── 响应式：窄屏把左栏收成顶部摘要，表单优先 ─────────────── */
@media (max-width: 900px) {
  .auth { grid-template-columns: 1fr; }
  .auth__brand { padding: var(--ph-s6) var(--ph-s5); }
  .auth__feats, .auth__stats { display: none; } /* 手机上没有空间讲这些 */
  .auth__title { font-size: 28px; }
  .auth__lede { margin-bottom: var(--ph-s4); font-size: 14px; }
  .auth__panel { padding: var(--ph-s5) var(--ph-s4) var(--ph-s6); }
  .auth__card { box-shadow: var(--ph-shadow-sm); }
}</style>
