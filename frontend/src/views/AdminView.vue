<script setup>
import { reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api, { humanizeError } from '../api'
import AdminOverview from './AdminOverview.vue'

defineProps({ username: String })
defineEmits(['logout'])
const sections = { overview: '运营概览', users: '账号管理', doctors: '医生审核', ingredients: '成分审核', audit: '操作审计' }
const days = ref(7)
const statuses = { pending: '待审核', approved: '已通过', rejected: '已驳回' }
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
const proposalOpen = ref(false)
const proposal = reactive({ drug: '', ingredient: '', english: '', ddinter_id: '', source: '', reason: '' })
const proposing = ref(false)
function openProposal() {
  Object.assign(proposal, { drug: '', ingredient: '', english: '', ddinter_id: '', source: '', reason: '' })
  proposalOpen.value = true
}
async function submitProposal() {
  if (Object.values(proposal).some(value => !value.trim())) {
    ElMessage.warning('请填写全部字段，候选不会根据相似名称自动补全')
    return
  }
  if (proposal.reason.trim().length < 2) {
    ElMessage.warning('请填写至少 2 字核验依据')
    return
  }
  proposing.value = true
  try {
    const data = Object.fromEntries(Object.entries(proposal).map(([key, value]) => [key, value.trim()]))
    await api.post('/admin/ingredients', data)
    ElMessage.success('候选已保存，仍需单独批准')
    proposalOpen.value = false
    await load(1)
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
            <el-table-column label="操作" width="105" fixed="right"><template #default="{ row }">
              <span v-if="row.role === 'admin'">受保护</span>
              <el-button v-else link :type="row.is_active ? 'danger' : 'primary'" @click="decide(`${row.is_active ? '停用' : '启用'}账号：${row.username}`, `users/${row.id}/activation`, { active: !row.is_active }, 'patch')">{{ row.is_active ? '停用' : '启用' }}</el-button>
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
            <el-table-column label="有效成分" prop="ingredient" min-width="110"><template #default="{ row }">{{ row.ingredient || '待核验补充' }}</template></el-table-column>
            <el-table-column label="英文 / DDInter 编号" min-width="195"><template #default="{ row }">{{ row.english || '—' }}<br>{{ row.ddinter_id || '—' }}</template></el-table-column>
            <el-table-column label="核验来源" min-width="170" show-overflow-tooltip><template #default="{ row }">{{ row.source || '缺少来源' }}</template></el-table-column>
            <el-table-column label="审核" width="90"><template #default="{ row }"><el-tag :type="row.status === 'approved' ? 'success' : row.status === 'rejected' ? 'danger' : 'warning'">{{ statuses[row.status] }}</el-tag></template></el-table-column>
            <el-table-column label="图谱同步" min-width="140"><template #default="{ row }"><template v-if="row.status === 'approved'"><el-tag :type="row.sync_status === 'synced' ? 'success' : row.sync_status === 'failed' ? 'danger' : 'info'">{{ syncs[row.sync_status] }}</el-tag><span v-if="row.sync_error" class="sync-error" :title="row.sync_error">{{ row.sync_error }}</span></template><span v-else>—</span></template></el-table-column>
            <el-table-column label="审核意见" prop="reason" min-width="150" />
            <el-table-column label="操作" fixed="right" width="136"><template #default="{ row }">
              <template v-if="row.status === 'pending'">
                <el-button v-if="row.ingredient && row.english && row.ddinter_id && row.source" link type="primary" @click="decide(`批准成分映射：${row.drug}`, `ingredients/${row.id}/review`, { status: 'approved' })">批准</el-button>
                <el-button link type="danger" @click="decide(`驳回成分候选：${row.drug}`, `ingredients/${row.id}/review`, { status: 'rejected' })">驳回</el-button>
              </template>
              <el-button v-else-if="row.status === 'approved' && row.sync_status !== 'synced'" link type="primary" @click="decide(`重试图谱同步：${row.drug}`, `ingredients/${row.id}/sync`, {})">重试同步</el-button>
              <span v-else-if="row.reviewed_by">管理员 #{{ row.reviewed_by }}</span>
            </template></el-table-column>
          </template>
          <el-table-column label="时间" width="195"><template #default="{ row }">{{ dateText(row.created_at) }}</template></el-table-column>
        </el-table>
        <el-pagination v-if="section !== 'overview' && result.total" :current-page="page" :page-size="result.size" :total="result.total" layout="total, prev, pager, next" @current-change="load" />
      </main>
    </div>
    <el-dialog v-model="proposalOpen" title="登记成分候选" width="min(620px, 94vw)">
      <p class="dialog-tip">仅登记经人工核验的单一成分证据。保存后不会修改图谱；批准时服务端再次核验，再受控同步。复方制剂不适用。</p>
      <el-form label-position="top" @submit.prevent="submitProposal">
        <el-form-item label="图谱药品名称（精确）"><el-input v-model="proposal.drug" maxlength="160" /></el-form-item>
        <el-form-item label="有效成分中文名"><el-input v-model="proposal.ingredient" maxlength="120" /></el-form-item>
        <el-form-item label="DDInter 英文成分名"><el-input v-model="proposal.english" maxlength="200" /></el-form-item>
        <el-form-item label="DDInter 成分编号"><el-input v-model="proposal.ddinter_id" maxlength="32" placeholder="例如 DDInter20" /></el-form-item>
        <el-form-item label="核验来源（说明书、监管机构或数据库证据的 HTTPS 链接）"><el-input v-model="proposal.source" maxlength="500" /></el-form-item>
        <el-form-item label="登记理由"><el-input v-model="proposal.reason" type="textarea" maxlength="300" show-word-limit /></el-form-item>
        <el-button type="primary" :loading="proposing" @click="submitProposal">保存为待审核</el-button>
      </el-form>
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
@media(max-width:800px){ .workspace { grid-template-columns:minmax(0,1fr); gap:12px; padding-top:12px; } nav { display:flex; overflow:auto; } nav button { white-space:nowrap; } main { padding:14px; } }
</style>
