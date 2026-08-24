<template>
  <div class="resumes-page">
    <!-- 简历文件区 -->
    <section class="panel">
      <header class="panel-header">
        <span class="panel-title"><el-icon><Document /></el-icon>简历文件</span>
        <el-button type="primary" size="small" :icon="Upload" :loading="uploading" @click="fileInput?.click()">上传简历</el-button>
        <input ref="fileInput" type="file" accept=".pdf,.doc,.docx,.png,.jpg,.jpeg" hidden @change="handleUpload" />
      </header>
      <el-empty v-if="!resumes.length" description="暂无简历文件，上传后将自动解析生成求职画像" :image-size="60" />
      <div v-else class="resume-cards">
        <div v-for="r in resumes" :key="r.id" class="resume-card" :class="{ active: r.is_active }">
          <div class="resume-card-head">
            <span class="file-icon"><el-icon :size="22"><Document /></el-icon></span>
            <div class="resume-card-info">
              <div class="resume-name" :title="r.file_name">{{ r.file_name }}</div>
              <div class="resume-meta">
                <el-tag size="small" :type="parseTag(r.parse_status)" effect="plain">{{ parseText(r.parse_status) }}</el-tag>
                <span>{{ (r.file_size / 1024).toFixed(0) }} KB</span>
              </div>
            </div>
          </div>
          <div v-if="r.parse_status === 'FAILED' && r.fail_reason" class="resume-fail" :title="r.fail_reason">
            {{ r.fail_reason }}
          </div>
          <div class="resume-card-actions">
            <el-tag v-if="r.is_active" size="small" type="success" effect="dark" round>当前简历</el-tag>
           <el-button v-else-if="r.parse_status === 'SUCCESS'" size="small" plain :icon="Check" @click="handleActivate(r)">设为当前</el-button>
            <el-button v-if="r.parse_status !== 'SUCCESS' && r.parse_status !== 'PARSING'" link type="primary" size="small" @click="handleParse(r)">重新解析</el-button>
            <el-button link type="danger" size="small" class="resume-delete" :disabled="r.parse_status === 'PARSING'" @click="handleDelete(r)">删除</el-button>
          </div>
          <div v-if="r.parse_status === 'PARSING'" class="parse-overlay">
            <div class="parse-spinner"></div>
            <span class="parse-text">解析中…</span>
          </div>
        </div>
      </div>
    </section>

    <!-- 主网格：画像 | 偏好 -->
    <div class="main-grid">
      <!-- 求职画像 -->
      <section class="panel">
        <header class="panel-header">
          <span class="panel-title">
            <el-icon><User /></el-icon>求职画像
            <el-tag v-if="profile" size="small" effect="plain" :type="profile.status === 'CONFIRMED' ? 'success' : 'info'">
              {{ profile.status === 'CONFIRMED' ? '已确认' : '草稿' }}
            </el-tag>
          </span>
          <el-tooltip
            v-if="profile"
            content="确认后此画像将用于岗位匹配和智能推荐。画像随时可修改，修改后再次确认即可更新。"
            placement="top"
          >
            <el-button type="primary" size="small" :loading="savingProfile" @click="handleSaveProfile">确认画像</el-button>
          </el-tooltip>
        </header>

        <template v-if="profile">
          <el-form label-position="top" class="profile-form">
            <div class="form-grid">
              <el-form-item label="姓名"><el-input v-model="profileForm.name" /></el-form-item>
              <el-form-item label="求职意向"><el-input v-model="profileForm.title" placeholder="如 Java后端开发" /></el-form-item>
              <el-form-item label="所在城市"><el-input v-model="profileForm.city" /></el-form-item>
              <el-form-item label="学历">
                <el-select v-model="profileForm.education_level" style="width: 100%">
                  <el-option v-for="e in ['博士', '硕士', '本科', '大专']" :key="e" :label="e" :value="e" />
                </el-select>
              </el-form-item>
              <el-form-item label="毕业学校"><el-input v-model="profileForm.school" /></el-form-item>
              <el-form-item label="专业"><el-input v-model="profileForm.major" /></el-form-item>
              <el-form-item label="工作年限">
                <el-input-number v-model="profileForm.years_of_experience" :min="0" :max="40" controls-position="right" style="width: 100%" />
              </el-form-item>
              <el-form-item label="电话"><el-input v-model="profileForm.phone" /></el-form-item>
              <el-form-item label="邮箱"><el-input v-model="profileForm.email" /></el-form-item>
            </div>
            <el-form-item label="个人简介">
              <el-input v-model="profileForm.summary" type="textarea" :rows="3" />
            </el-form-item>
          </el-form>

          <el-divider content-position="left">技能</el-divider>
          <div class="skill-area">
            <el-tag v-for="s in profile.skills" :key="s.id" closable size="large" class="skill-tag" @close="handleDeleteSkill(s)">
              {{ s.name }}
            </el-tag>
            <el-input v-model="newSkill" size="small" placeholder="添加技能，回车确认" style="width: 160px" @keyup.enter="handleAddSkill" />
          </div>

          <el-divider content-position="left">教育 / 工作 / 项目经历</el-divider>
          <el-timeline>
            <el-timeline-item v-for="e in profile.experiences" :key="e.id" :timestamp="expRange(e)">
              <div class="exp-item">
                <b>{{ e.school_or_company || e.title }}</b>
                <el-tag size="small" class="exp-tag">{{ expTypeText(e.type) }}</el-tag>
                <el-tag v-if="e.title && e.title !== e.school_or_company" size="small" type="info" effect="plain" class="exp-tag">{{ e.title }}</el-tag>
                <el-button link type="danger" size="small" class="exp-del" @click="handleDeleteExp(e)">删除</el-button>
                <div class="exp-desc">{{ e.description }}</div>
              </div>
            </el-timeline-item>
          </el-timeline>
          <el-button type="primary" plain size="small" :icon="Plus" @click="expDialogVisible = true">添加经历</el-button>
        </template>

        <template v-else>
          <p class="empty-tip">尚未建立求职画像，可上传简历自动生成，或手动填写下方信息创建。</p>
          <el-form :model="profileForm" label-position="top" class="manual-form">
            <div class="form-grid">
              <el-form-item label="姓名"><el-input v-model="profileForm.name" /></el-form-item>
              <el-form-item label="求职意向"><el-input v-model="profileForm.title" placeholder="如 Java后端开发" /></el-form-item>
              <el-form-item label="所在城市"><el-input v-model="profileForm.city" /></el-form-item>
              <el-form-item label="学历">
                <el-select v-model="profileForm.education_level" style="width: 100%">
                  <el-option v-for="e in ['博士', '硕士', '本科', '大专']" :key="e" :label="e" :value="e" />
                </el-select>
              </el-form-item>
              <el-form-item label="毕业学校"><el-input v-model="profileForm.school" /></el-form-item>
              <el-form-item label="专业"><el-input v-model="profileForm.major" /></el-form-item>
            </div>
            <el-button type="primary" :loading="savingProfile" @click="handleCreateProfile">创建画像</el-button>
          </el-form>
        </template>
      </section>

      <!-- 求职偏好 -->
      <section class="panel">
        <header class="panel-header">
          <span class="panel-title"><el-icon><Aim /></el-icon>求职偏好</span>
          <el-button type="primary" plain size="small" :icon="Refresh" :loading="syncingPref" :disabled="!profile" @click="handleSyncPref">从画像同步</el-button>
        </header>

        <el-alert
          v-if="consistencyWarning"
          type="warning"
          :closable="false"
          show-icon
          :title="consistencyWarning"
          style="margin-bottom: 14px"
        />

        <el-form label-position="top" size="default">
          <el-form-item label="目标职位">
            <el-select v-model="pref.target_positions" multiple filterable allow-create default-first-option style="width: 100%" placeholder="如 Java后端开发" />
          </el-form-item>
          <el-form-item label="期望城市">
            <el-select v-model="pref.cities" multiple filterable allow-create default-first-option style="width: 100%" placeholder="如 上海" />
          </el-form-item>
          <el-form-item label="薪资范围 (元/月)" :error="salaryRangeError">
            <div class="salary-range">
              <el-input-number v-model="pref.salary_min" :min="0" :step="1000" controls-position="right" style="flex: 1" />
              <span class="range-sep">~</span>
              <el-input-number v-model="pref.salary_max" :min="0" :step="1000" controls-position="right" style="flex: 1" />
            </div>
          </el-form-item>
          <el-form-item label="岗位类型">
            <el-checkbox-group v-model="pref.job_types">
              <el-checkbox value="全职">全职</el-checkbox>
              <el-checkbox value="实习">实习</el-checkbox>
              <el-checkbox value="校招">校招</el-checkbox>
            </el-checkbox-group>
          </el-form-item>
          <el-form-item label="关键词">
            <el-select v-model="pref.keywords" multiple filterable allow-create default-first-option style="width: 100%" placeholder="如 Java" />
          </el-form-item>
          <el-form-item label="行业偏好">
            <el-select v-model="pref.industries" multiple filterable allow-create default-first-option style="width: 100%" placeholder="如 互联网、金融">
              <el-option v-for="i in ['互联网/IT', '金融', '教育', '制造业', '电商', '医疗', '房地产', '咨询', '游戏', '新能源']" :key="i" :label="i" :value="i" />
            </el-select>
          </el-form-item>
          <el-form-item label="公司类型">
            <el-select v-model="pref.company_types" multiple filterable allow-create default-first-option style="width: 100%" placeholder="如 上市公司、国企">
              <el-option v-for="c in ['上市公司', '国企', '外商独资', '合资', '民营/私企', '创业公司', '事业单位']" :key="c" :label="c" :value="c" />
            </el-select>
          </el-form-item>
          <el-form-item label="自动匹配">
            <el-switch v-model="pref.is_auto_match" />
            <span class="form-hint">导入岗位后自动跑匹配评分</span>
          </el-form-item>
        </el-form>
        <div class="pref-save-row">
          <el-button type="primary" :loading="savingPref" @click="handleSavePref">保存偏好</el-button>
        </div>
      </section>
    </div>

    <!-- AI 简历分析 -->
    <section class="panel">
      <header class="panel-header">
        <span class="panel-title"><el-icon><MagicStick /></el-icon>AI 简历分析</span>
      </header>
      <p class="analysis-intro">对比简历画像与岗位 JD，找出技能缺口与表达问题，给出针对性修改建议。AI 不会直接改写简历，而是帮你定位差距，由你确认事实后自行修改。</p>
      <el-radio-group v-model="analysisMode" style="margin-bottom: 14px">
        <el-radio value="general">通用优化建议</el-radio>
        <el-radio value="gap" :disabled="!profile">针对岗位差距分析</el-radio>
      </el-radio-group>

      <div v-if="analysisMode === 'general'">
        <el-button type="warning" plain :icon="MagicStick" :loading="suggesting" :disabled="!profile" @click="handleSuggestions">
          生成简历修改建议
        </el-button>
      </div>

      <div v-else class="gap-controls">
        <el-select v-model="selectedJobId" filterable placeholder="选择目标岗位" style="width: 340px" :loading="loadingJobs">
          <el-option v-for="j in jobOptions" :key="j.id" :label="j.title + ' - ' + (j.company_name || '')" :value="j.id" />
        </el-select>
        <el-button type="warning" plain :icon="MagicStick" :loading="suggesting" :disabled="!selectedJobId" @click="handleGapAnalysis">
          分析差距
        </el-button>
      </div>

      <div v-if="suggestions" class="suggestion-area">
        <el-alert
          v-if="suggestions.available === false"
          type="info"
          :closable="false"
          show-icon
          :title="suggestions.message"
        />
        <template v-else-if="suggestions.mode === 'gap_analysis'">
          <div class="gap-score-row">
            <el-progress type="dashboard" :percentage="suggestions.suggestions.match_score || 0" :width="120" :color="scoreColor" />
            <div class="gap-score-label">
              <div class="match-score">整体匹配度</div>
              <div class="match-level">{{ matchLevelText }}</div>
            </div>
          </div>
          <div class="gap-section">
            <div class="reason-label">已具备技能</div>
            <div class="tag-list">
              <el-tag v-for="s in suggestions.suggestions.matched_skills" :key="'m' + s" type="success" effect="plain" class="gap-tag">{{ s }}</el-tag>
              <span v-if="!suggestions.suggestions.matched_skills?.length" class="text-muted">无</span>
            </div>
          </div>
          <div class="gap-section">
            <div class="reason-label">缺失技能</div>
            <div class="tag-list">
              <el-tag v-for="s in suggestions.suggestions.missing_skills" :key="'ms' + s" type="danger" effect="plain" class="gap-tag">{{ s }}</el-tag>
              <span v-if="!suggestions.suggestions.missing_skills?.length" class="text-muted">无</span>
            </div>
          </div>
          <div v-if="suggestions.suggestions.experience_gaps?.length" class="gap-section">
            <div class="reason-label">经历差距</div>
            <ul class="gap-list">
              <li v-for="(s, i) in suggestions.suggestions.experience_gaps" :key="i">{{ s }}</li>
            </ul>
          </div>
          <div v-if="suggestions.suggestions.expression_issues?.length" class="gap-section">
            <div class="reason-label">表达问题</div>
            <ul class="gap-list">
              <li v-for="(s, i) in suggestions.suggestions.expression_issues" :key="i">{{ s }}</li>
            </ul>
          </div>
          <div v-if="suggestions.suggestions.top_suggestions?.length" class="gap-section top-suggestions">
            <div class="reason-label">优先修改建议</div>
            <ol class="gap-list">
              <li v-for="(s, i) in suggestions.suggestions.top_suggestions" :key="i">{{ s }}</li>
            </ol>
          </div>
          <div v-if="suggestions.suggestions.evidence_questions?.length" class="gap-section">
            <div class="reason-label">证据追问（确认你是否有这些经历，有则补进简历）</div>
            <div v-for="(q, i) in suggestions.suggestions.evidence_questions" :key="i" class="evidence-item">
              <el-tag size="small" type="warning" effect="plain">{{ q.skill }}</el-tag>
              <span>{{ q.question }}</span>
            </div>
          </div>
        </template>
        <template v-else>
          <div class="suggest-item">
            <b>个人简介建议</b>
            <p>{{ suggestions.suggestions.summary_suggestion || '-' }}</p>
          </div>
          <div class="suggest-item">
            <b>技能补强建议</b>
            <p>{{ suggestions.suggestions.skills_suggestion || '-' }}</p>
          </div>
          <div v-if="suggestions.suggestions.experience_suggestions?.length" class="suggest-item">
            <b>经历描述优化</b>
            <ul>
              <li v-for="(s, i) in suggestions.suggestions.experience_suggestions" :key="i">{{ s }}</li>
            </ul>
          </div>
          <div v-if="suggestions.suggestions.highlight_points?.length" class="suggest-item">
            <b>可突出亮点</b>
            <ul>
              <li v-for="(s, i) in suggestions.suggestions.highlight_points" :key="i">{{ s }}</li>
            </ul>
          </div>
        </template>
      </div>
    </section>

    <!-- 添加经历弹窗 -->
    <el-dialog v-model="expDialogVisible" title="添加经历" width="520px">
      <el-form :model="expForm" label-width="90px">
        <el-form-item label="类型">
          <el-select v-model="expForm.type" style="width: 100%">
            <el-option label="教育经历" value="education" />
            <el-option label="工作经历" value="work" />
            <el-option label="项目经历" value="project" />
            <el-option label="证书" value="certificate" />
            <el-option label="获奖" value="award" />
          </el-select>
        </el-form-item>
        <el-form-item label="机构/公司"><el-input v-model="expForm.school_or_company" /></el-form-item>
        <el-form-item v-if="expForm.type === 'education'" label="学历"><el-input v-model="expForm.degree" /></el-form-item>
        <el-form-item v-if="expForm.type === 'education'" label="专业"><el-input v-model="expForm.major" /></el-form-item>
        <el-form-item v-else label="职位/名称"><el-input v-model="expForm.title" /></el-form-item>
        <el-form-item label="起止时间">
          <el-date-picker v-model="expRangeValue" type="daterange" value-format="YYYY-MM-DD" start-placeholder="开始" end-placeholder="结束" style="width: 100%" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="expForm.description" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="expDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="handleAddExp">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Aim, Check, Document, MagicStick, Plus, Refresh, Upload, User } from '@element-plus/icons-vue'
import {
  activateResume, addExperience, addSkill, createProfile, deleteExperience, deleteResume, deleteSkill,
  getCurrentProfile, getJobs, getPreference, getProfileSuggestions, getResumes, parseResume,
  savePreference, syncPreferenceFromProfile, updateProfile, uploadResume,
} from '@/api'

const resumes = ref([])
const profile = ref(null)
const uploading = ref(false)
const savingProfile = ref(false)
const savingPref = ref(false)
const syncingPref = ref(false)
const newSkill = ref('')
const fileInput = ref(null)
const expDialogVisible = ref(false)

const analysisMode = ref('general')
const selectedJobId = ref(null)
const jobOptions = ref([])
const loadingJobs = ref(false)
const suggestions = ref(null)
const suggesting = ref(false)

const pref = reactive({
  target_positions: [], cities: [], salary_min: null, salary_max: null,
  job_types: [], industries: [], company_types: [], keywords: [], is_auto_match: true,
})

const profileForm = reactive({
  name: '', title: '', phone: '', email: '', city: '',
  education_level: '', school: '', major: '', years_of_experience: 0, summary: '',
})

const expForm = reactive({
  type: 'work', school_or_company: '', degree: '', major: '', title: '',
  description: '', start_date: null, end_date: null,
})
const expRangeValue = ref([])

const consistencyWarning = computed(() => {
  if (!profile.value) return ''
  const posMismatch = profile.value.title && pref.target_positions.length && profile.value.title !== pref.target_positions[0]
  const cityMismatch = profile.value.city && pref.cities.length && profile.value.city !== pref.cities[0]
  if (posMismatch && cityMismatch) return '画像求职意向、城市与偏好不一致，可能影响岗位匹配准确度'
  if (posMismatch) return '画像求职意向与偏好目标职位不一致，可能影响岗位匹配准确度'
  if (cityMismatch) return '画像所在城市与偏好期望城市不一致，可能影响岗位匹配准确度'
  return ''
})

const salaryRangeError = computed(() => {
  if (pref.salary_min == null || pref.salary_max == null) return ''
  if (pref.salary_min >= pref.salary_max) return '最高薪资必须高于最低薪资'
  return ''
})

const scoreColor = computed(() => {
  const s = suggestions.value?.suggestions?.match_score || 0
  if (s >= 80) return '#16a34a'
  if (s >= 60) return '#0d9488'
  if (s >= 40) return '#d97706'
  return '#dc2626'
})

const matchLevelText = computed(() => {
  const s = suggestions.value?.suggestions?.match_score || 0
  if (s >= 80) return '高度匹配'
  if (s >= 60) return '较好匹配'
  if (s >= 40) return '部分匹配'
  return '匹配度较低'
})

function fillProfileForm(p) {
  Object.assign(profileForm, {
    name: p.name || '', title: p.title || '', phone: p.phone || '', email: p.email || '',
    city: p.city || '', education_level: p.education_level || '', school: p.school || '',
    major: p.major || '', years_of_experience: p.years_of_experience || 0, summary: p.summary || '',
  })
}

function parseText(s) {
  return { PENDING: '待解析', PARSING: '解析中', SUCCESS: '解析成功', FAILED: '解析失败' }[s] || s
}
function parseTag(s) {
  return { SUCCESS: 'success', FAILED: 'danger', PARSING: 'warning' }[s] || 'info'
}
function expTypeText(t) {
  return { education: '教育', work: '工作', project: '项目', certificate: '证书', award: '获奖', other: '其他' }[t] || t
}
function expRange(e) {
  const fmt = (d) => (d ? String(d).slice(0, 10) : '至今')
  return `${fmt(e.start_date)} ~ ${fmt(e.end_date)}`
}

async function loadAll() {
  try { resumes.value = await getResumes() } catch { /* 忽略 */ }
  try {
    profile.value = await getCurrentProfile()
    if (profile.value) fillProfileForm(profile.value)
  } catch {
    profile.value = null
  }
  try {
    Object.assign(pref, await getPreference())
  } catch { /* 忽略 */ }
}

async function loadJobOptions() {
  loadingJobs.value = true
  try {
    const res = await getJobs({ page: 1, page_size: 50 })
    jobOptions.value = res.items || res || []
  } catch {
    jobOptions.value = []
  } finally {
    loadingJobs.value = false
  }
}

async function handleUpload(event) {
  const file = event.target.files?.[0]
  if (!file) return
  uploading.value = true
  try {
    await uploadResume(file)
    ElMessage.success('上传成功')
    await loadAll()
  } finally {
    uploading.value = false
    event.target.value = ''
  }
}

const parsingId = ref(null)
const parseTimer = ref(null)

async function handleParse(r) {
  await parseResume(r.id)
  parsingId.value = r.id
  ElMessage.info('解析任务已启动，完成后将自动生成新画像')
  if (parseTimer.value) clearInterval(parseTimer.value)
  let attempts = 0
  parseTimer.value = setInterval(async () => {
    attempts++
    try {
      const list = await getResumes()
      const cur = list.find((x) => x.id === r.id)
      if (cur) {
        resumes.value = list
        if (cur.parse_status !== 'PARSING') {
          clearInterval(parseTimer.value)
          parseTimer.value = null
          parsingId.value = null
          if (cur.parse_status === 'SUCCESS') {
            ElMessage.success('简历解析完成，已生成新的求职画像')
          } else {
            ElMessage.warning(cur.fail_reason || '简历解析失败，可检查文件内容后重试')
          }
          await loadAll()
        }
      }
    } catch { /* ignore poll errors */ }
    if (attempts > 30) {
      clearInterval(parseTimer.value)
      parseTimer.value = null
      parsingId.value = null
      ElMessage.warning('解析超时，请稍后刷新查看结果')
      await loadAll()
    }
  }, 2000)
}

async function handleActivate(r) {
  try {
    await activateResume(r.id)
    ElMessage.success(`已将「${r.file_name}」设为当前简历`)
    await loadAll()
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '切换失败')
  }
}

async function handleDelete(r) {
  try {
    await ElMessageBox.confirm(`确定删除简历「${r.file_name}」吗？`, '提示', { type: 'warning' })
    await deleteResume(r.id)
    ElMessage.success('已删除')
    await loadAll()
  } catch (e) {
    if (e === 'cancel' || e === 'close') return
    ElMessage.error(e?.response?.data?.detail || e.message || '删除失败')
  }
}

async function handleSaveProfile() {
  savingProfile.value = true
  try {
    await updateProfile(profile.value.id, { ...profileForm })
    ElMessage.success('画像已确认，将用于岗位匹配和推荐')
    await loadAll()
  } finally {
    savingProfile.value = false
  }
}

async function handleCreateProfile() {
  savingProfile.value = true
  try {
    await createProfile({ ...profileForm })
    ElMessage.success('画像创建成功')
    await loadAll()
  } finally {
    savingProfile.value = false
  }
}

async function handleAddSkill() {
  const name = newSkill.value.trim()
  if (!name) return
  await addSkill(profile.value.id, { name })
  newSkill.value = ''
  await loadAll()
}

async function handleDeleteSkill(s) {
  await deleteSkill(profile.value.id, s.id)
  await loadAll()
}

async function handleAddExp() {
  const [start, end] = expRangeValue.value || []
  await addExperience(profile.value.id, {
    ...expForm, start_date: start || null, end_date: end || null,
  })
  expDialogVisible.value = false
  expRangeValue.value = []
  Object.assign(expForm, { type: 'work', school_or_company: '', degree: '', major: '', title: '', description: '', start_date: null, end_date: null })
  ElMessage.success('经历已添加')
  await loadAll()
}

async function handleDeleteExp(e) {
  await deleteExperience(profile.value.id, e.id)
  await loadAll()
}

async function handleSyncPref() {
  syncingPref.value = true
  try {
    const synced = await syncPreferenceFromProfile()
    Object.assign(pref, synced)
    ElMessage.success('已从画像同步求职偏好')
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '同步失败，请先确认画像')
  } finally {
    syncingPref.value = false
  }
}

async function handleSavePref() {
  if (salaryRangeError.value) {
    ElMessage.error(salaryRangeError.value)
    return
  }
  savingPref.value = true
  try {
    await savePreference({ ...pref })
    ElMessage.success('求职偏好已保存')
  } catch (e) {
    const detail = e?.response?.data?.detail
    const message = Array.isArray(detail) ? detail[0]?.msg : detail
    ElMessage.error(message || '求职偏好保存失败')
  } finally {
    savingPref.value = false
  }
}

async function handleSuggestions() {
  if (!profile.value) return
  suggesting.value = true
  try {
    suggestions.value = await getProfileSuggestions(profile.value.id)
  } finally {
    suggesting.value = false
  }
}

async function handleGapAnalysis() {
  if (!profile.value || !selectedJobId.value) return
  suggesting.value = true
  try {
    suggestions.value = await getProfileSuggestions(profile.value.id, selectedJobId.value)
  } finally {
    suggesting.value = false
  }
}

onMounted(() => {
  loadAll()
  loadJobOptions()
})
</script>

<style scoped>
.resumes-page { display: flex; flex-direction: column; gap: 16px; }
.panel {
  background: var(--jf-surface);
  border: 1px solid var(--jf-border);
  border-radius: var(--jf-radius);
  padding: 16px 20px;
}
.resume-cards { display: flex; flex-wrap: wrap; gap: 12px; }
.resume-card {
  position: relative;
  width: 220px;
  min-height: 120px;
  border: 1px solid var(--jf-border-strong);
  border-radius: var(--jf-radius-sm);
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  transition: border-color 0.18s ease, background 0.18s ease, box-shadow 0.18s ease;
  background: var(--jf-surface);
}
.resume-card:hover { border-color: var(--jf-primary); }
.resume-card.active {
  border-color: var(--jf-primary);
  background: var(--jf-primary-softer);
  box-shadow: 0 0 0 1px var(--jf-primary) inset;
}
.resume-card-head { display: flex; align-items: center; gap: 10px; min-height: 40px; }
.file-icon {
  width: 40px; height: 40px; border-radius: 10px; flex-shrink: 0;
  background: var(--jf-primary-softer); color: var(--jf-primary);
  display: flex; align-items: center; justify-content: center;
}
.resume-card-info { flex: 1; min-width: 0; }
.resume-name { font-size: 14px; font-weight: 600; color: var(--jf-ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.resume-meta { font-size: 12px; color: var(--jf-muted); display: flex; gap: 8px; align-items: center; margin-top: 4px; }
.resume-fail { font-size: 12px; color: var(--jf-danger); line-height: 1.4; }
.resume-card-actions { display: flex; align-items: center; gap: 8px; min-height: 32px; }
.resume-delete { margin-left: auto; flex-shrink: 0; }
.main-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  align-items: start;
}
@media (max-width: 1100px) {
  .main-grid { grid-template-columns: 1fr; }
}
.form-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 0 16px;
}
@media (max-width: 900px) {
  .form-grid { grid-template-columns: 1fr 1fr; }
}
.profile-form :deep(.el-form-item) { margin-bottom: 14px; }
.profile-form :deep(.el-form-item__label) { padding-bottom: 4px; }
.empty-tip { color: var(--jf-ink-soft); font-size: 13px; margin-bottom: 14px; }
.skill-area { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.skill-tag { margin: 0; }
.exp-item { font-size: 14px; }
.exp-tag { margin-left: 6px; }
.exp-del { margin-left: 6px; }
.exp-desc { color: var(--jf-ink-soft); font-size: 13px; margin-top: 4px; line-height: 1.6; }
.salary-range { display: flex; align-items: center; gap: 8px; width: 100%; }
.range-sep { color: var(--jf-muted); }
.pref-save-row { display: flex; justify-content: flex-end; }
.analysis-intro { color: var(--jf-ink-soft); font-size: 13px; margin-bottom: 14px; line-height: 1.7; }
.gap-controls { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.suggestion-area {
  margin-top: 16px;
  background: var(--jf-accent-soft);
  border: 1px solid #fed7aa;
  border-radius: 10px;
  padding: 16px 18px;
}
.suggest-item { margin-bottom: 10px; font-size: 14px; }
.suggest-item ul { padding-left: 20px; color: var(--jf-ink-soft); }
.suggest-item p { color: var(--jf-ink-soft); margin-top: 4px; line-height: 1.6; }
.gap-score-row { display: flex; align-items: center; gap: 18px; margin-bottom: 18px; }
.gap-score-label .match-score { font-size: 16px; font-weight: 700; color: var(--jf-ink); }
.gap-score-label .match-level { font-size: 13px; color: var(--jf-muted); margin-top: 2px; }
.gap-section { margin-bottom: 14px; }
.gap-section .reason-label { font-weight: 600; color: var(--jf-ink); margin-bottom: 6px; font-size: 13px; }
.tag-list { display: flex; flex-wrap: wrap; gap: 6px; }
.gap-tag { margin: 0; }
.gap-list { padding-left: 20px; color: var(--jf-ink-soft); line-height: 1.8; }
.gap-list li { margin-bottom: 4px; }
.top-suggestions {
  background: #fff;
  border: 1px solid #fed7aa;
  border-radius: 8px;
  padding: 12px 14px;
}
.evidence-item { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; font-size: 13px; color: var(--jf-ink-soft); }

.parse-overlay {
  position: absolute;
  inset: 0;
  background: rgba(255, 255, 255, 0.85);
  border-radius: var(--jf-radius-sm);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  z-index: 10;
}
.parse-spinner {
  width: 28px;
  height: 28px;
  border: 3px solid var(--jf-border-strong);
  border-top-color: var(--jf-primary);
  border-radius: 50%;
  animation: jf-spin 0.8s linear infinite;
}
@keyframes jf-spin { to { transform: rotate(360deg); } }
.parse-text { font-size: 12px; color: var(--jf-ink-soft); }

.form-hint { margin-left: 10px; font-size: 12px; color: var(--jf-muted); }
</style>
