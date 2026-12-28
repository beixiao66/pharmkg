<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api, { humanizeError } from '../api'
import AdminOverview from './AdminOverview.vue'

defineProps({ username: String })
defineEmits(['logout'])
const sections = { overview: '运营概览', users: '账号管理', doctors: '医生审核', ingredients: '成分与复方', audit: '操作审计' }
const days = ref(7)
const statuses = { draft: '草稿', pending: '待审核', approved: '已通过', rejected: '已驳回', baseline: '基线已导入' }
const syncs = { not_synced: '未同步', synced: '已同步', failed: '同步失败' }
const status = ref('')
const roles = { user: '普通用户', doctor: '医生', admin: '管理员' }
const section = ref('overview')
const keyword = ref('')
const role = ref('')
const page = ref(1)
const result = ref({ items: [], total: 0, size: 15 })
const busy = ref(false)
const error = ref('')
let sequence = 0

async function load(current = 1) {
  const request = ++sequence
  page.value = current
  busy.value = true
  error.value = ''
  result.value = { items: [], total: 0, size: 15 }
  const params = section.value === 'overview' ? { days: days.value } : { page: current }
  if (['doctors', 'ingredients'].includes(section.value)) params.status = status.value || undefined
  if (section.value === 'users') Object.assign(params, { keyword: keyword.value, role: role.value || undefined })
  try {
    const { data } = await api.get(`/admin/${section.value}`, { params })
    if (request === sequence) result.value = data
  } catch (failure) {
    if (request === sequence) error.value = humanizeError(failure)
  } finally {
    if (request === sequence) busy.value = false
  }
}
watch(section, () => { status.value = ''; load() }, { immediate: true })

async function decide(title, path, body, method = 'post') {
  try {
    const hint = path.startsWith('doctors/') ? '审核意见将展示给申请人。请先线下核实身份，勿填写隐私。' : '请填写操作原因，勿录入患者隐私。'
    const { value } = await ElMessageBox.prompt(hint, title, {
      confirmButtonText: '确认', cancelButtonText: '取消', inputType: 'textarea',
      inputValidator: text => (text?.trim().length >= 2 && text.trim().length <= 300) || '请输入 2–300 字',
    })
    busy.value = true
    const { data } = await api.request({ method, url: `/admin/${path}`, data: { ...body, reason: value.trim() } })
    if (data?.sync_status === 'failed') ElMessage.warning('批准已保存，但图谱同步失败，可稍后重试')
    else ElMessage.success('操作已记录')
  } catch (failure) {
    if (failure === 'cancel' || failure === 'close') return
    ElMessage.error(humanizeError(failure))
  }
  await load(page.value)
}
const dateText = value => new Date(value).toLocaleString('zh-CN', { hour12: false })
const recoveryOpen = ref(false)
const issuing = ref(false)
const recovery = reactive({ username: '', code: '', expires_at: '' })
const recoveryDisplayText = computed(() => recovery.code.match(/.{1,4}/g)?.join('-') || '')

async function issueRecovery(row) {
  if (issuing.value) return
  issuing.value = true
  try {
    const { value } = await ElMessageBox.prompt(
      `请先线下核验「${row.username}」的账号身份。填写核验及发放原因，勿录入密码、完整证件号等敏感信息。`,
      `发放一次性找回码：${row.username}`,
      {
        confirmButtonText: '发放', cancelButtonText: '取消', inputType: 'textarea',
        inputValidator: text => (text?.trim().length >= 2 && text.trim().length <= 300) || '请输入 2–300 字',
      },
    )
    const { data } = await api.post(`/admin/users/${row.id}/recovery-code`, { reason: value.trim() })
    Object.assign(recovery, { username: data.username, code: data.recovery_code, expires_at: data.expires_at })
    recoveryOpen.value = true
    await load(page.value)
  } catch (failure) {
    if (!['cancel', 'close', 'validationFailed'].includes(failure)) ElMessage.error(humanizeError(failure))
  } finally {
    issuing.value = false
  }
}

function clearRecovery() {
  Object.assign(recovery, { username: '', code: '', expires_at: '' })
}

async function copyRecovery() {
  if (!recovery.code) return
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(recovery.code)
    } else {
      const field = document.createElement('textarea')
      field.value = recovery.code
      field.style.position = 'fixed'
      field.style.opacity = '0'
      document.body.appendChild(field)
      field.select()
      const copied = document.execCommand('copy')
      field.remove()
      if (!copied) throw new Error('copy failed')
    }
    ElMessage.success('找回码已复制')
  } catch {
    ElMessage.warning('浏览器未能自动复制，请手动选中找回码复制')
  }
}
const proposalOpen = ref(false)
const proposal = reactive({ drug: '', source: '', reason: '', components: [], complete: false })
const editingId = ref(null)
const revision = ref(1)
const proposing = ref(false)
const blankComponent = () => ({ ingredient: '', english: '', ddinter_id: '' })
function openProposal() {
  editingId.value = null
  revision.value = 1
  Object.assign(proposal, { drug: '', source: '', reason: '', components: [blankComponent()], complete: false })
  proposalOpen.value = true
}
function editProposal(row) {
  editingId.value = row.id
  revision.value = row.revision || 1
  const parts = row.components?.length ? row.components : [blankComponent()]
  Object.assign(proposal, {
    drug: row.drug, source: row.source || '', reason: row.reason || '', complete: Boolean(row.complete),
    components: parts.map(part => ({ ingredient: part.ingredient || '', english: part.english || '', ddinter_id: part.ddinter_id || '' })),
  })
  proposalOpen.value = true
}
const isMulti = () => proposal.components.length > 1
const filledComponents = row => (row.components?.length ? row.components : [row]).filter(part => part.ingredient || part.english || part.ddinter_id)
const canApprove = row => row.status === 'pending' && row.complete && filledComponents(row).length > 0
    && filledComponents(row).every(part => part.ingredient && part.english && part.ddinter_id) && row.source
async function submitProposal(draft = false) {
  if (!proposal.drug.trim()) {
    ElMessage.warning('请填写图谱药品名称')
    return
  }
  if (isMulti() && proposal.components.length > 32) {
    ElMessage.warning('单条记录最多 32 个成分')
    return
  }
  if (!draft) {
    if (!proposal.source.trim() || proposal.reason.trim().length < 2 || !proposal.components.length
      || proposal.components.some(part => Object.values(part).some(value => !value.trim()))) {
      ElMessage.warning('提交审核需补齐全部成分、证据链接和至少两字理由；未完成可先保存草稿')
      return
    }
    if (isMulti() && !proposal.complete) {
      ElMessage.warning('请先对照该制剂完整说明书，勾选全部有效成分确认')
      return
    }
  }
  proposing.value = true
  try {
    const components = proposal.components.map(part => Object.fromEntries(Object.entries(part).map(([key, value]) => [key, value.trim()])))
    const data = { drug: proposal.drug.trim(), source: proposal.source.trim(), reason: proposal.reason.trim(),
      components, complete: isMulti() ? proposal.complete : true, status: draft ? 'draft' : 'pending', revision: revision.value }
    if (editingId.value) await api.put(`/admin/ingredients/${editingId.value}`, data)
    else await api.post('/admin/ingredients', data)
    ElMessage.success(draft ? '草稿已保存，不会同步到图谱' : editingId.value ? '资料已更新，请重新审核' : '候选已保存，仍需单独批准')
    proposalOpen.value = false
    await load(page.value)
  } catch (failure) {
    ElMessage.error(humanizeError(failure))
  } finally {
    proposing.value = false
  }
}
</script>

<template>
  <div class="console">
    <header><strong>智能用药系统 · 管理中心</strong><span>{{ username }}</span><el-button text @click="$emit('logout')">退出登录</el-button></header>
    <div class="workspace">
      <nav aria-label="管理导航">
        <button v-for="(label, key) in sections" :key="key" :aria-current="section === key ? 'page' : undefined" @click="section = key">{{ label }}</button>
      </nav>
      <main v-loading="busy">
        <h1>{{ sections[section] }}</h1>
        <form @submit.prevent="load()">
          <el-select v-if="section === 'overview'" v-model="days" aria-label="问答统计周期" @change="load()">
            <el-option v-for="period in [1, 7, 30, 90]" :key="period" :value="period" :label="`问答 · 近 ${period} 天`" />
          </el-select>
          <el-select v-if="['doctors', 'ingredients'].includes(section)" v-model="status" :placeholder="section === 'doctors' ? '全部审核状态' : '全部候选状态'" clearable @change="load()">
            <el-option v-for="(label, key) in statuses" :key="key" :value="key" :label="label" />
          </el-select>
          <template v-if="section === 'users'">
            <el-input v-model="keyword" placeholder="搜索用户名" clearable maxlength="64" />
            <el-select v-model="role" placeholder="全部角色" clearable @change="load()">
              <el-option v-for="(label, key) in roles" :key="key" :value="key" :label="label" />
            </el-select>
          </template>
          <el-button native-type="submit" type="primary">{{ section === 'users' ? '查询' : '刷新' }}</el-button>
          <el-button v-if="section === 'ingredients'" type="primary" plain @click="openProposal">登记候选</el-button>
        </form>
        <el-alert v-if="error" type="error" :title="error" :closable="false" />
        <template v-else-if="section === 'overview'">
          <AdminOverview v-if="result.outcomes" :stats="result" @navigate="section = $event" />
        </template>
        <el-table v-else :key="section" :data="result.items" row-key="id" empty-text="暂无记录">
          <el-table-column label="编号" prop="id" width="80" />
          <template v-if="section === 'users'">
            <el-table-column label="用户名" prop="username" min-width="140" />
            <el-table-column label="角色" width="100"><template #default="{ row }">{{ roles[row.role] }}</template></el-table-column>
            <el-table-column label="所属医院" prop="hospital" min-width="130" />
            <el-table-column label="状态" width="92"><template #default="{ row }"><el-tag :type="row.is_active ? 'success' : 'danger'">{{ row.is_active ? '正常' : '已停用' }}</el-tag></template></el-table-column>
            <el-table-column label="操作" width="178" fixed="right"><template #default="{ row }">
              <span v-if="row.role === 'admin'">受保护</span>
              <template v-else>
                <el-button link type="primary" :disabled="!row.is_active || issuing" @click="issueRecovery(row)">发放找回码</el-button>
                <el-button link :type="row.is_active ? 'danger' : 'primary'" @click="decide(`${row.is_active ? '停用' : '启用'}账号：${row.username}`, `users/${row.id}/activation`, { active: !row.is_active }, 'patch')">{{ row.is_active ? '停用' : '启用' }}</el-button>
              </template>
            </template></el-table-column>
          </template>
          <template v-if="section === 'doctors'">
            <el-table-column label="申请人" prop="username" min-width="120" />
            <el-table-column label="申报医院" prop="hospital" min-width="150" />
            <el-table-column label="接诊权限" min-width="110"><template #default="{ row }">{{ row.is_active ? statuses[row.doctor_status] : '账号已停用' }}</template></el-table-column>
            <el-table-column label="审核意见" prop="review_reason" min-width="160" />
            <el-table-column label="审核" fixed="right" width="135"><template #default="{ row }">
              <template v-if="row.is_active && row.doctor_status === 'pending'">
                <el-button link type="primary" @click="decide(`通过申请：${row.username}`, `doctors/${row.id}/review`, { status: 'approved' })">通过</el-button>
                <el-button link type="danger" @click="decide(`驳回申请：${row.username}`, `doctors/${row.id}/review`, { status: 'rejected' })">驳回</el-button>
              </template>
              <span v-else-if="row.reviewed_by">管理员 #{{ row.reviewed_by }}</span>
            </template></el-table-column>
          </template>
          <template v-if="section === 'audit'">
            <el-table-column label="管理员 ID" prop="actor_id" width="115" />
            <el-table-column label="操作" prop="action" min-width="130" />
            <el-table-column label="对象" prop="target" min-width="130" />
            <el-table-column label="原因" prop="reason" min-width="180" />
          </template>
          <template v-if="section === 'ingredients'">
            <el-table-column label="药品名称" prop="drug" min-width="150" />
            <el-table-column label="有效成分（中文 / 英文 / DDInter 编号）" min-width="265"><template #default="{ row }">
              <div v-for="(part, index) in filledComponents(row)" :key="index" class="component-row"><strong>{{ part.ingredient || '待补充中文名' }}</strong><small>{{ part.english || '待补充英文名' }} · {{ part.ddinter_id || '待补充编号' }}</small></div>
              <span v-if="!filledComponents(row).length">待补充</span>
            </template></el-table-column>
            <el-table-column label="核验来源" min-width="170" show-overflow-tooltip><template #default="{ row }">{{ row.source || '缺少来源' }}</template></el-table-column>
            <el-table-column label="审核" width="96"><template #default="{ row }"><el-tag :type="row.status === 'approved' || row.status === 'baseline' ? 'success' : row.status === 'rejected' ? 'danger' : row.status === 'draft' ? 'info' : 'warning'">{{ statuses[row.status] }}</el-tag></template></el-table-column>
            <el-table-column label="图谱同步" min-width="140"><template #default="{ row }"><template v-if="row.status === 'approved'"><el-tag :type="row.sync_status === 'synced' ? 'success' : row.sync_status === 'failed' ? 'danger' : 'info'">{{ syncs[row.sync_status] }}</el-tag><span v-if="row.sync_error" class="sync-error" :title="row.sync_error">{{ row.sync_error }}</span></template><span v-else>{{ row.status === 'baseline' ? '已导入' : '—' }}</span></template></el-table-column>
            <el-table-column label="审核意见" prop="reason" min-width="150" />
            <el-table-column label="操作" fixed="right" width="186"><template #default="{ row }">
              <template v-if="['draft', 'pending', 'rejected'].includes(row.status)">
                <el-button v-if="canApprove(row)" link type="primary" @click="decide(`批准成分映射：${row.drug}`, `ingredients/${row.id}/review`, { status: 'approved', revision: row.revision })">批准</el-button>
                <el-button v-if="row.status === 'pending'" link type="danger" @click="decide(`驳回成分候选：${row.drug}`, `ingredients/${row.id}/review`, { status: 'rejected', revision: row.revision })">驳回</el-button>
                <el-button link type="primary" @click="editProposal(row)">{{ row.status === 'draft' ? '继续填写' : '补充资料' }}</el-button>
              </template>
              <el-button v-else-if="row.status === 'approved' && row.sync_status !== 'synced'" link type="primary" @click="decide(`重试图谱同步：${row.drug}`, `ingredients/${row.id}/sync`, {})">重试同步</el-button>
              <span v-else-if="row.status === 'approved' && row.reviewed_by">管理员 #{{ row.reviewed_by }}</span>
              <span v-else-if="row.status === 'baseline'">原始基线清单</span>
            </template></el-table-column>
          </template>
          <el-table-column label="时间" width="195"><template #default="{ row }">{{ dateText(row.created_at) }}</template></el-table-column>
        </el-table>
        <el-pagination v-if="section !== 'overview' && result.total" :current-page="page" :page-size="result.size" :total="result.total" layout="total, prev, pager, next" @current-change="load" />
      </main>
    </div>
    <el-dialog v-model="proposalOpen" :title="editingId ? `补充成分资料：${proposal.drug}` : '登记成分候选'" width="min(760px, 94vw)">
      <p class="dialog-tip">按具体制剂说明书登记全部有效成分，每个成分填写对应的 DDInter 英文名和编号。草稿不会同步；提交审核及批准时由服务端再次核验。批准前不写入图谱。</p>
      <el-form label-position="top" @submit.prevent="submitProposal">
        <el-form-item label="图谱药品名称（精确，保存后不可更名）"><el-input v-model="proposal.drug" maxlength="160" :disabled="Boolean(editingId)" /></el-form-item>
        <el-form-item label="核验来源（说明书、监管机构或数据库证据的 HTTPS 链接）"><el-input v-model="proposal.source" maxlength="500" /></el-form-item>
        <div v-for="(part, index) in proposal.components" :key="index" class="component">
          <div class="component__head"><strong>有效成分 {{ index + 1 }}</strong><el-button v-if="proposal.components.length > 1" link type="danger" @click="proposal.components.splice(index, 1)">移除</el-button></div>
          <el-form-item label="成分中文名"><el-input v-model="part.ingredient" maxlength="120" /></el-form-item>
          <el-form-item label="DDInter 英文成分名"><el-input v-model="part.english" maxlength="200" /></el-form-item>
          <el-form-item label="DDInter 成分编号"><el-input v-model="part.ddinter_id" maxlength="32" placeholder="例如 DDInter20" /></el-form-item>
        </div>
        <el-button plain :disabled="proposal.components.length >= 32" @click="proposal.components.push(blankComponent())">添加成分</el-button>
        <el-checkbox v-if="isMulti()" v-model="proposal.complete" class="complete-check">已对照该具体制剂的完整说明书，以上为全部有效成分</el-checkbox>
        <el-form-item label="登记理由"><el-input v-model="proposal.reason" type="textarea" maxlength="300" show-word-limit /></el-form-item>
        <div class="dialog-actions"><el-button :loading="proposing" @click="submitProposal(true)">保存草稿</el-button><el-button type="primary" :loading="proposing" @click="submitProposal(false)">{{ editingId ? '提交重新审核' : '提交审核' }}</el-button></div>
      </el-form>
    </el-dialog>
    <el-dialog v-model="recoveryOpen" title="一次性密码找回码" width="min(480px, 94vw)" :close-on-click-modal="false" @closed="clearRecovery">
      <p class="recovery-tip">仅用于 <strong>{{ recovery.username }}</strong>。请通过已核验的线下方式交给本人；关闭后不再显示明文，如遗失请联系管理员重新发放。</p>
      <div class="recovery-code" aria-label="找回码" data-test="recovery-code-value">{{ recoveryDisplayText }}</div>
      <p class="recovery-expiry">有效期至：{{ dateText(recovery.expires_at) }}。使用一次后立即失效，重设密码会使该账号的旧登录失效。</p>
      <p class="recovery-tip">找回码等同于临时重置凭证，请勿截图转发、发到群聊或写入工单；管理员操作记录只保存发放原因，不保存找回码。</p>
      <template #footer>
        <el-button @click="recoveryOpen = false">我已交付，关闭</el-button>
        <el-button type="primary" @click="copyRecovery">复制找回码</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.console { min-height: 100vh; background: var(--ph-page); color: var(--ph-ink); }
header, form { display:flex; align-items:center; gap:12px; }
header { padding:14px 4%; background:var(--ph-surface); border-bottom:1px solid var(--ph-line); }
header strong { margin-right:auto; color:var(--ph-brand); font-size:17px; }
.workspace { display:grid; grid-template-columns:168px minmax(0,1fr); gap:24px; max-width:1440px; padding:32px 4%; margin:auto; }
nav button { display:block; width:100%; padding:13px 16px; text-align:left; border:0; background:none; border-radius:6px; cursor:pointer; font:inherit; color:var(--ph-ink-2); }
nav button:hover, nav button[aria-current] { color:var(--ph-brand); background:var(--ph-brand-soft); font-weight:600; }
main { background:var(--ph-surface); border:1px solid var(--ph-line); padding:24px; border-radius:10px; min-width:0; }
h1 { margin:0 0 18px; font-size:22px; }
form { flex-wrap:wrap; margin-bottom:18px; }
form .el-input, form .el-select { max-width:200px; }
.el-pagination { margin-top:18px; overflow:auto; }
.sync-error { display:block; max-width:150px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:12px; color:var(--el-color-danger); }
.dialog-tip { margin:0 0 16px; line-height:1.7; color:var(--ph-ink-2); }
.el-dialog .el-form { display:block; }
.component { padding:14px; margin-bottom:12px; border:1px solid var(--ph-line); border-radius:8px; }
.component__head { display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; }
.dialog-actions, .complete-check { margin-top:16px; }
.recovery-tip { margin:0 0 14px; line-height:1.75; color:var(--ph-ink-2); }
.recovery-code { padding:18px 10px; border:1px solid var(--ph-line); border-radius:8px; background:#f1f6fb; color:var(--ph-brand); font:700 clamp(20px, 6vw, 30px)/1.3 ui-monospace, Consolas, monospace; letter-spacing:.06em; text-align:center; user-select:all; overflow-wrap:anywhere; }
.recovery-expiry { margin:12px 0 14px; font-size:13px; line-height:1.7; color:var(--ph-ink); }
.component-row { padding:3px 0; }
.component-row small { display:block; color:var(--ph-ink-2); }
@media(max-width:800px){ .workspace { grid-template-columns:minmax(0,1fr); gap:12px; padding-top:12px; } nav { display:flex; overflow:auto; } nav button { white-space:nowrap; } main { padding:14px; } }
</style>
