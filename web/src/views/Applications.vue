<template>
  <div class="apps-page">
    <section class="board-hero">
      <div>
        <p class="eyebrow">APPLICATION WORKSPACE</p>
        <h1>投递看板</h1>
        <p class="hero-copy">集中查看投递进度、人工接管任务和每个岗位的下一步动作。</p>
      </div>
      <el-button :icon="RefreshLeft" :loading="loading" @click="load">刷新看板</el-button>
    </section>

    <section class="metric-grid" aria-label="投递统计">
      <button class="metric-card" type="button" @click="clearStatusFilter">
        <span class="metric-label">全部投递</span>
        <strong>{{ summary.total }}</strong>
        <span class="metric-hint">当前筛选范围</span>
      </button>
      <button class="metric-card metric-card-success" type="button" @click="selectStatus('SUBMITTED')">
        <span class="metric-label">今日已投递</span>
        <strong>{{ summary.submitted_today }}</strong>
        <span class="metric-hint">平台与邮件投递</span>
      </button>
      <button class="metric-card metric-card-warning" type="button" @click="selectStatus('WAITING_USER')">
        <span class="metric-label">需要处理</span>
        <strong>{{ summary.attention_count }}</strong>
        <span class="metric-hint">人工接管或投递失败</span>
      </button>
      <button class="metric-card metric-card-accent" type="button" @click="selectStatus('INTERVIEW')">
        <span class="metric-label">面试 / Offer</span>
        <strong>{{ interviewAndOfferCount }}</strong>
        <span class="metric-hint">进入后续流程</span>
      </button>
    </section>

    <section class="filter-panel" aria-label="投递筛选">
      <div class="filter-heading">
        <div>
          <h2>筛选投递记录</h2>
          <span>统计会随平台、渠道和关键词同步更新</span>
        </div>
        <span class="range-note">当前显示 {{ apps.length }} / {{ total }} 条</span>
      </div>
      <div class="filter-controls">
        <el-input
          v-model="filters.q"
          class="keyword-input"
          clearable
          placeholder="搜索岗位或公司"
          :prefix-icon="Search"
          @keyup.enter="applyFilters"
          @clear="applyFilters"
        />
        <el-select v-model="filters.platform" clearable placeholder="全部平台" @change="applyFilters">
          <el-option label="BOSS 直聘" value="zhipin" />
          <el-option label="智联招聘" value="zhaopin" />
          <el-option label="其他平台" value="other" />
        </el-select>
        <el-select v-model="filters.channel" clearable placeholder="全部渠道" @change="applyFilters">
          <el-option label="平台自动投递" value="PLATFORM" />
          <el-option label="邮箱投递" value="EMAIL" />
          <el-option label="模拟投递" value="MOCK" />
        </el-select>
        <el-button type="primary" :icon="Search" @click="applyFilters">应用筛选</el-button>
        <el-button
          v-if="filters.q || filters.platform || filters.channel || statusFilter"
          class="filter-reset"
          text
          @click="resetFilters"
        >
          清除筛选
        </el-button>
      </div>
      <div class="status-strip" aria-label="按状态筛选">
        <span class="status-strip-label">按状态查看</span>
        <div class="status-filters">
          <button class="status-filter" :class="{ active: !statusFilter }" type="button" @click="clearStatusFilter">
            <span>全部</span><b>{{ summary.total }}</b>
          </button>
          <button
            v-for="(label, key) in statusMap"
            :key="key"
            class="status-filter"
            :class="{ active: statusFilter === key }"
            type="button"
            @click="selectStatus(key)"
          >
            <span class="status-dot" :style="{ background: dotColor(key) }"></span>
            <span>{{ label }}</span>
            <b>{{ countByStatus(key) }}</b>
          </button>
        </div>
      </div>
    </section>

    <section v-if="loading && !apps.length" class="loading-state" aria-live="polite">
      <el-skeleton :rows="5" animated />
    </section>
    <section v-else-if="!groups.some((group) => group.items.length)" class="empty-state">
      <el-icon :size="42"><Document /></el-icon>
      <h2>还没有匹配的投递记录</h2>
      <p>从岗位详情或智能推荐发起投递后，记录会出现在这里。</p>
      <el-button v-if="statusFilter || filters.q || filters.platform || filters.channel" @click="resetFilters">
        清除筛选
      </el-button>
    </section>

    <section v-else class="board-grid" aria-label="投递状态看板">
      <article
        v-for="group in groups"
        :key="group.key"
        class="status-group"
        :class="[`status-group-${group.key.toLowerCase()}`, { 'drop-active': dropTarget === group.key }]"
        @dragover.prevent="dropTarget = group.key"
        @dragleave="clearDropTarget(group.key)"
        @drop.prevent="dropTo(group.key)"
      >
        <header class="group-head">
          <span class="status-dot" :style="{ background: dotColor(group.key) }"></span>
          <div>
            <h2>{{ group.label }}</h2>
            <span>{{ countByStatus(group.key) }} 条记录</span>
          </div>
          <span class="group-page-count">本页 {{ group.items.length }}</span>
        </header>

        <div v-if="group.items.length" class="card-list">
          <article
            v-for="item in group.items"
            :key="item.id"
            class="app-card"
            draggable="true"
            tabindex="0"
            :aria-label="`${item.company_name || '未知公司'} ${item.job_title || '未命名岗位'}，${statusText(item.status)}`"
            @dragstart="startDrag(item)"
            @dragend="endDrag"
            @click="openDetail(item)"
            @keydown.enter="openDetail(item)"
          >
            <div class="card-topline">
              <span v-if="item.match_score !== null && item.match_score !== undefined" class="score-pill">
                {{ Math.round(item.match_score) }} 分
              </span>
              <span v-if="item.recommend_level" class="level-pill">{{ item.recommend_level }} 推荐</span>
              <span class="card-time">{{ timeText(item.sent_at || item.updated_at || item.created_at) }}</span>
            </div>
            <h3>{{ item.job_title || '未命名岗位' }}</h3>
            <p class="company-line">
              <el-icon><OfficeBuilding /></el-icon>
              {{ item.company_name || '未知公司' }}
            </p>
            <div class="card-meta">
              <el-tag size="small" effect="plain">{{ channelText(item.channel, item.platform) }}</el-tag>
              <span v-if="item.resume_id" class="meta-item"><el-icon><Document /></el-icon>简历 #{{ item.resume_id }}</span>
              <span v-if="item.batch_id" class="meta-item"><el-icon><DataLine /></el-icon>批次 #{{ item.batch_id }}</span>
            </div>
            <p v-if="item.status === 'WAITING_USER'" class="attention-line">
              {{ item.waiting_reason || '需要你处理浏览器页面后继续' }}
            </p>
            <p v-else-if="item.status === 'FAILED'" class="error-line">
              {{ item.error_message || item.note || '投递失败，可重试或关闭' }}
            </p>
          </article>
        </div>
        <div v-else class="group-empty">拖动记录到这里，或使用详情中的状态按钮</div>
      </article>
    </section>

    <div v-if="pages > 1" class="pagination-wrap">
      <span>第 {{ page }} / {{ pages }} 页</span>
      <el-pagination
        background
        layout="prev, pager, next"
        :current-page="page"
        :page-count="pages"
        @current-change="changePage"
      />
      <el-select v-model="pageSize" size="small" @change="changePageSize">
        <el-option :value="20" label="20 条 / 页" />
        <el-option :value="50" label="50 条 / 页" />
        <el-option :value="100" label="100 条 / 页" />
      </el-select>
    </div>

    <el-drawer
      v-model="drawerVisible"
      :title="detail ? `${detail.job_title || '投递详情'} · ${detail.company_name || '未知公司'}` : '投递详情'"
      size="520px"
    >
      <template v-if="detail">
        <div class="detail-status-row">
          <div>
            <span class="detail-kicker">当前状态</span>
            <div class="detail-status-value">
              <span class="status-dot" :style="{ background: dotColor(detail.status) }"></span>
              {{ statusText(detail.status) }}
            </div>
          </div>
          <el-tag :type="statusTag(detail.status)" effect="light">{{ channelText(detail.channel, detail.platform) }}</el-tag>
        </div>

        <div v-if="detail.status === 'WAITING_USER'" class="attention-panel">
          <div class="attention-title"><el-icon><WarningFilled /></el-icon>需要你处理后才能继续</div>
          <p>{{ detail.waiting_reason || detail.note || '请检查招聘平台浏览器页面。' }}</p>
          <el-button type="warning" :loading="resuming" @click="resumePlatform">继续自动投递</el-button>
        </div>
        <div v-else-if="detail.status === 'FAILED'" class="error-panel">
          <div class="attention-title"><el-icon><WarningFilled /></el-icon>这次投递没有完成</div>
          <p>{{ detail.error_message || detail.note || '没有记录具体失败原因。' }}</p>
        </div>

        <section class="detail-section">
          <div class="section-title"><span>岗位快照</span><a v-if="detail.source_url" :href="detail.source_url" target="_blank" rel="noreferrer">打开平台岗位</a></div>
          <div class="detail-grid">
            <div><span>岗位</span><b>{{ detail.job_title || '-' }}</b></div>
            <div><span>公司</span><b>{{ detail.company_name || '-' }}</b></div>
            <div><span>城市</span><b>{{ detail.job_city || '-' }}</b></div>
            <div><span>薪资</span><b>{{ detail.salary_text || '-' }}</b></div>
          </div>
        </section>

        <section class="detail-section">
          <div class="section-title"><span>投递信息</span></div>
          <div class="detail-grid">
            <div><span>匹配分</span><b>{{ detail.match_score !== null && detail.match_score !== undefined ? `${Math.round(detail.match_score)} 分` : '-' }}</b></div>
            <div><span>推荐等级</span><b>{{ detail.recommend_level || '-' }}</b></div>
            <div><span>投递简历</span><b>{{ detail.resume_id ? `简历 #${detail.resume_id}` : '-' }}</b></div>
            <div><span>投递时间</span><b>{{ timeText(detail.sent_at || detail.created_at) }}</b></div>
            <div><span>自动投递批次</span><b>{{ detail.batch_id ? `#${detail.batch_id} · ${batchStatusText(detail.batch_status)}` : '单岗位投递' }}</b></div>
            <div><span>任务状态</span><b>{{ taskStatusText(detail.task_status) }}</b></div>
          </div>
        </section>

        <section class="detail-section">
          <div class="section-title"><span>下一步状态</span><small>拖拽之外也可以用按钮操作</small></div>
          <div class="transition-btns">
            <el-button
              v-for="target in allowedTransitions"
              :key="target"
              size="small"
              :type="btnType(target)"
              @click="handleTransition(target)"
            >
              {{ statusText(target) }}
            </el-button>
            <span v-if="!allowedTransitions.length" class="end-tip">当前状态没有可用的后续流转</span>
          </div>
        </section>

        <section class="detail-section">
          <div class="section-title"><span>状态时间线</span></div>
          <el-timeline v-if="detail.events?.length">
            <el-timeline-item
              v-for="event in detail.events"
              :key="event.id"
              :timestamp="timeText(event.created_at)"
              :type="event.to_status === 'FAILED' ? 'danger' : event.to_status === 'WAITING_USER' ? 'warning' : 'primary'"
            >
              <div class="event-title">{{ statusText(event.to_status) }} <el-tag size="small" effect="plain">{{ operatorText(event.operator) }}</el-tag></div>
              <p>{{ event.comment || '状态已更新' }}</p>
            </el-timeline-item>
          </el-timeline>
          <p v-else class="muted-copy">暂无状态事件</p>
        </section>
      </template>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  DataLine,
  Document,
  OfficeBuilding,
  RefreshLeft,
  Search,
  WarningFilled,
} from '@element-plus/icons-vue'
import {
  getApplication,
  getApplicationSummary,
  getApplications,
  submitPlatformApplication,
  updateApplicationStatus,
} from '@/api'

const statusMap = {
  PENDING: '待投递',
  SUBMITTING: '投递中',
  WAITING_USER: '等待人工',
  SUBMITTED: '已投递',
  WAITING: '待反馈',
  TEST: '笔试',
  INTERVIEW: '面试',
  OFFER: 'Offer',
  FAILED: '投递失败',
  REJECTED: '未通过',
  CLOSED: '已关闭',
}

const statusOrder = Object.keys(statusMap)
const TRANSITIONS = {
  PENDING: ['SUBMITTING', 'CLOSED'],
  SUBMITTING: ['WAITING_USER', 'SUBMITTED', 'FAILED', 'CLOSED'],
  WAITING_USER: ['SUBMITTING', 'FAILED', 'CLOSED'],
  SUBMITTED: ['WAITING', 'TEST', 'INTERVIEW', 'OFFER', 'REJECTED', 'CLOSED'],
  WAITING: ['TEST', 'INTERVIEW', 'OFFER', 'REJECTED', 'CLOSED'],
  TEST: ['INTERVIEW', 'OFFER', 'REJECTED', 'CLOSED'],
  INTERVIEW: ['OFFER', 'REJECTED', 'CLOSED'],
  OFFER: ['CLOSED'],
  FAILED: ['SUBMITTING', 'CLOSED'],
  REJECTED: ['CLOSED'],
  CLOSED: [],
}

const apps = ref([])
const loading = ref(false)
const statusFilter = ref('')
const filters = reactive({ q: '', platform: '', channel: '' })
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
const pages = ref(0)
const summary = ref({ total: 0, counts: {}, submitted_today: 0, attention_count: 0 })
const drawerVisible = ref(false)
const detail = ref(null)
const resuming = ref(false)
const dragging = ref(null)
const dropTarget = ref('')

const groups = computed(() => {
  const visibleStatuses = statusFilter.value ? [statusFilter.value] : statusOrder
  return visibleStatuses.map((key) => ({
    key,
    label: statusMap[key],
    items: apps.value.filter((item) => item.status === key),
  }))
})

const allowedTransitions = computed(() => TRANSITIONS[detail.value?.status] || [])
const interviewAndOfferCount = computed(() => (summary.value.counts?.INTERVIEW || 0) + (summary.value.counts?.OFFER || 0))

function params() {
  return {
    status: statusFilter.value || undefined,
    platform: filters.platform || undefined,
    channel: filters.channel || undefined,
    q: filters.q.trim() || undefined,
    page: page.value,
    page_size: pageSize.value,
  }
}

async function load() {
  loading.value = true
  try {
    const query = params()
    const [pageData, summaryData] = await Promise.all([
      getApplications(query),
      getApplicationSummary({
        platform: filters.platform || undefined,
        channel: filters.channel || undefined,
        q: filters.q.trim() || undefined,
      }),
    ])
    apps.value = pageData.items || []
    total.value = pageData.total || 0
    pages.value = pageData.pages || 0
    page.value = pageData.page || page.value
    summary.value = summaryData || { total: 0, counts: {}, submitted_today: 0, attention_count: 0 }
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || error.message || '投递看板加载失败')
  } finally {
    loading.value = false
  }
}

function applyFilters() {
  page.value = 1
  load()
}

function resetFilters() {
  filters.q = ''
  filters.platform = ''
  filters.channel = ''
  statusFilter.value = ''
  page.value = 1
  load()
}

function selectStatus(status) {
  statusFilter.value = status
  page.value = 1
  load()
}

function clearStatusFilter() {
  selectStatus('')
}

function changePage(nextPage) {
  page.value = nextPage
  load()
}

function changePageSize() {
  page.value = 1
  load()
}

async function openDetail(item) {
  try {
    detail.value = await getApplication(item.id)
    drawerVisible.value = true
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || error.message || '投递详情加载失败')
  }
}

async function handleTransition(target) {
  if (!detail.value) return
  try {
    await updateApplicationStatus(detail.value.id, {
      status: target,
      comment: `用户手动更新为${statusText(target)}`,
    })
    ElMessage.success(`已更新为「${statusText(target)}」`)
    detail.value = await getApplication(detail.value.id)
    await load()
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || error.message || '状态更新失败')
  }
}

async function resumePlatform() {
  if (!detail.value) return
  resuming.value = true
  try {
    await submitPlatformApplication(detail.value.id, { resume: true })
    ElMessage.success('已继续自动投递，请稍候查看状态')
    detail.value = await getApplication(detail.value.id)
    await load()
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || error.message || '恢复失败')
  } finally {
    resuming.value = false
  }
}

function startDrag(item) { dragging.value = item }
function endDrag() { dragging.value = null; dropTarget.value = '' }
function clearDropTarget(key) { if (dropTarget.value === key) dropTarget.value = '' }

async function dropTo(target) {
  const item = dragging.value
  endDrag()
  if (!item || item.status === target) return
  if (!(TRANSITIONS[item.status] || []).includes(target)) {
    ElMessage.warning(`不能从「${statusText(item.status)}」直接更新为「${statusText(target)}」`)
    return
  }
  try {
    await updateApplicationStatus(item.id, { status: target, comment: `拖拽更新为${statusText(target)}` })
    ElMessage.success(`已更新为「${statusText(target)}」`)
    await load()
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || error.message || '状态更新失败')
  }
}

function statusText(status) { return statusMap[status] || status || '-' }
function countByStatus(status) { return summary.value.counts?.[status] || 0 }
function statusTag(status) {
  return { WAITING_USER: 'warning', FAILED: 'danger', REJECTED: 'danger', OFFER: 'success', SUBMITTED: 'success', WAITING: 'primary', INTERVIEW: 'warning', TEST: 'warning' }[status] || 'info'
}
function btnType(status) { return status === 'OFFER' ? 'success' : ['FAILED', 'REJECTED', 'CLOSED'].includes(status) ? 'danger' : 'primary' }
function dotColor(status) {
  return { PENDING: '#94a3b8', SUBMITTING: '#3b82f6', WAITING_USER: '#f59e0b', SUBMITTED: '#16a34a', WAITING: '#2563eb', TEST: '#d97706', INTERVIEW: '#ea580c', OFFER: '#15803d', FAILED: '#dc2626', REJECTED: '#dc2626', CLOSED: '#64748b' }[status] || '#94a3b8'
}
function platformText(platform) { return { zhipin: 'BOSS 直聘', zhaopin: '智联招聘' }[platform] || platform || '其他平台' }
function channelText(channel, platform) {
  if (channel === 'PLATFORM' && platform === 'zhipin') return 'BOSS · 消息 + 简历'
  if (channel === 'PLATFORM' && platform === 'zhaopin') return '智联 · 站内简历'
  return channel === 'PLATFORM' ? `${platformText(platform)}自动投递` : ({ EMAIL: '邮箱投递', MOCK: '模拟投递' }[channel] || channel || '-')
}
function batchStatusText(status) { return { QUEUED: '排队中', RUNNING: '执行中', WAITING_USER: '等待人工', COMPLETED: '已完成', PARTIAL: '部分完成', FAILED: '失败', CANCELLED: '已取消' }[status] || status || '-' }
function taskStatusText(status) { return { QUEUED: '排队中', RUNNING: '执行中', WAITING_USER: '等待人工', SUCCESS: '已完成', FAILED: '失败' }[status] || status || '无异步任务' }
function operatorText(operator) { return { USER: '用户', SYSTEM: '系统', AGENT: '自动投递' }[operator] || operator || '系统' }
function timeText(value) { return value ? String(value).slice(0, 16).replace('T', ' ') : '-' }

onMounted(load)
</script>

<style scoped>
.apps-page { width: 100%; max-width: 1480px; margin: 0 auto; display: flex; flex-direction: column; gap: 20px; min-width: 0; }
.board-hero { display: flex; justify-content: space-between; align-items: flex-end; gap: 24px; padding: 4px 2px 0; }
.eyebrow { margin: 0 0 7px; color: var(--jf-primary); font-size: 11px; font-weight: 800; letter-spacing: .14em; }
.board-hero h1 { margin: 0; color: var(--jf-ink); font-size: clamp(24px, 2.4vw, 34px); line-height: 1.15; letter-spacing: -.02em; }
.hero-copy { margin: 8px 0 0; color: var(--jf-muted); font-size: 13px; }
.board-hero > .el-button { min-height: 38px; padding-inline: 16px; }
.metric-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.metric-card { position: relative; min-height: 112px; padding: 16px 18px; border: 1px solid var(--jf-border); border-radius: 16px; background: var(--jf-surface); text-align: left; cursor: pointer; color: inherit; font: inherit; transition: border-color .18s ease, background .18s ease, transform .18s ease; }
.metric-card::before { content: ''; position: absolute; inset: 0 auto 0 0; width: 3px; border-radius: 16px 0 0 16px; background: var(--jf-primary); }
.metric-card-success::before { background: #16a34a; }.metric-card-warning::before { background: #d97706; }.metric-card-accent::before { background: #2563eb; }
.metric-card:hover, .metric-card:focus-visible { border-color: var(--jf-border-strong); background: var(--jf-primary-softer); transform: translateY(-1px); outline: none; }
.metric-card strong { display: block; margin: 9px 0 3px; color: var(--jf-ink); font-size: 29px; line-height: 1; letter-spacing: -.03em; }
.metric-card-success strong { color: #15803d; }.metric-card-warning strong { color: #b45309; }.metric-card-accent strong { color: #1d4ed8; }
.metric-label { color: var(--jf-ink); font-size: 13px; font-weight: 700; }.metric-hint { color: var(--jf-muted); font-size: 11px; }
.filter-panel { display: flex; flex-direction: column; gap: 14px; padding: 18px; border: 1px solid var(--jf-border); border-radius: 16px; background: var(--jf-surface); }
.filter-heading { display: flex; justify-content: space-between; align-items: center; gap: 16px; }.filter-heading h2 { margin: 0; color: var(--jf-ink); font-size: 16px; letter-spacing: -.01em; }.filter-heading span { color: var(--jf-muted); font-size: 12px; }.range-note { white-space: nowrap; }
.filter-controls { display: grid; grid-template-columns: minmax(220px, 1fr) 160px 160px auto auto; gap: 10px; align-items: center; }.keyword-input { min-width: 0; }.filter-controls .el-select { width: 100%; }.filter-controls .el-button { min-height: 36px; }.filter-reset { color: var(--jf-ink-soft); }
.status-strip { display: flex; flex-direction: column; gap: 8px; padding-top: 2px; }.status-strip-label { color: var(--jf-muted); font-size: 11px; font-weight: 700; letter-spacing: .02em; }.status-filters { display: flex; flex-wrap: wrap; gap: 7px; }
.status-filter { display: inline-flex; align-items: center; gap: 6px; min-height: 32px; padding: 5px 10px; border: 1px solid var(--jf-border); border-radius: 999px; background: var(--jf-surface); color: var(--jf-ink-soft); cursor: pointer; font: inherit; font-size: 12px; white-space: nowrap; transition: background .16s ease, border-color .16s ease, color .16s ease; }.status-filter:hover, .status-filter:focus-visible, .status-filter.active { border-color: var(--jf-primary); background: var(--jf-primary-softer); color: var(--jf-ink); outline: none; }.status-filter b { color: var(--jf-ink); font-size: 12px; }.status-dot { width: 8px; height: 8px; flex: 0 0 auto; border-radius: 50%; }
.board-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(285px, 1fr)); gap: 14px; align-items: start; }.status-group { min-width: 0; overflow: hidden; border: 1px solid var(--jf-border); border-radius: 16px; background: var(--jf-surface); transition: border-color .16s ease, box-shadow .16s ease; }.status-group.drop-active { border-color: var(--jf-primary); box-shadow: 0 0 0 3px var(--jf-primary-softer); }.status-group-waiting_user { border-color: #f4d7a0; }.status-group-failed { border-color: #efc1bd; }
.group-head { display: flex; align-items: center; gap: 9px; min-height: 58px; padding: 12px 14px; border-bottom: 1px solid var(--jf-border); background: #f8fcfb; }.group-head > div { min-width: 0; flex: 1; }.group-head h2 { margin: 0; color: var(--jf-ink); font-size: 14px; }.group-head span { color: var(--jf-muted); font-size: 11px; }.group-page-count { white-space: nowrap; }
.card-list { display: flex; flex-direction: column; gap: 8px; padding: 8px; }.app-card { min-width: 0; padding: 12px; border: 1px solid transparent; border-radius: 12px; cursor: grab; outline: none; }.app-card:hover, .app-card:focus-visible { border-color: var(--jf-border); background: #fbfefd; outline: none; }.app-card:active { cursor: grabbing; }
.card-topline, .card-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }.card-topline { min-height: 21px; }.score-pill, .level-pill { padding: 3px 7px; border-radius: 6px; font-size: 11px; font-weight: 700; }.score-pill { background: #ecfdf5; color: #047857; }.level-pill { background: #eff6ff; color: #1d4ed8; }.card-time { margin-left: auto; color: var(--jf-muted); font-size: 11px; }
.app-card h3 { overflow: hidden; margin: 8px 0 4px; color: var(--jf-ink); font-size: 14px; line-height: 1.4; text-overflow: ellipsis; white-space: nowrap; }.company-line { display: flex; align-items: center; gap: 5px; margin: 0 0 10px; overflow: hidden; color: var(--jf-muted); font-size: 12px; text-overflow: ellipsis; white-space: nowrap; }.card-meta { min-height: 24px; }.meta-item { display: inline-flex; align-items: center; gap: 3px; min-width: 0; color: var(--jf-muted); font-size: 11px; white-space: nowrap; }
.attention-line, .error-line { display: -webkit-box; overflow: hidden; margin: 9px 0 0; font-size: 11px; line-height: 1.45; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }.attention-line { color: #a16207; }.error-line { color: #b91c1c; }
.group-empty, .empty-state { color: var(--jf-muted); text-align: center; }.group-empty { padding: 25px 14px; font-size: 12px; }.empty-state { display: flex; flex-direction: column; align-items: center; padding: 64px 20px; border: 1px dashed var(--jf-border-strong); border-radius: 16px; background: var(--jf-surface); }.empty-state .el-icon { color: var(--jf-primary); }.empty-state h2 { margin: 12px 0 6px; color: var(--jf-ink); font-size: 17px; }.empty-state p { max-width: 420px; margin: 0 0 16px; font-size: 13px; }.loading-state { padding: 22px; border: 1px solid var(--jf-border); border-radius: 16px; background: var(--jf-surface); }
.pagination-wrap { display: flex; align-items: center; justify-content: center; gap: 12px; color: var(--jf-muted); font-size: 12px; }.pagination-wrap .el-pagination { margin: 0; }
.detail-status-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 12px 14px; border-radius: 12px; background: #f8fcfb; }.detail-kicker { display: block; margin-bottom: 5px; color: var(--jf-muted); font-size: 11px; }.detail-status-value { display: flex; align-items: center; gap: 7px; color: var(--jf-ink); font-size: 16px; font-weight: 700; }
.attention-panel, .error-panel { margin-top: 14px; padding: 14px; border-radius: 12px; }.attention-panel { border: 1px solid #f3d39a; background: #fffbeb; }.error-panel { border: 1px solid #f2b8b5; background: #fef2f2; }.attention-title { display: flex; align-items: center; gap: 6px; color: #92400e; font-size: 14px; font-weight: 700; }.error-panel .attention-title { color: #991b1b; }.attention-panel p, .error-panel p { margin: 8px 0 12px; color: var(--jf-muted); font-size: 13px; line-height: 1.55; }
.detail-section { padding: 16px 0; border-bottom: 1px solid var(--jf-border); }.section-title { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; color: var(--jf-ink); font-size: 14px; font-weight: 700; }.section-title a { color: var(--jf-primary); font-size: 12px; font-weight: 500; }.section-title small { color: var(--jf-muted); font-size: 11px; font-weight: 400; }.detail-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }.detail-grid div { min-width: 0; }.detail-grid span, .detail-grid b { display: block; }.detail-grid span { margin-bottom: 4px; color: var(--jf-muted); font-size: 11px; }.detail-grid b { overflow: hidden; color: var(--jf-ink); font-size: 13px; text-overflow: ellipsis; white-space: nowrap; }.transition-btns { display: flex; flex-wrap: wrap; gap: 8px; }.end-tip, .muted-copy { color: var(--jf-muted); font-size: 12px; }.event-title { display: flex; align-items: center; gap: 8px; color: var(--jf-ink); font-size: 13px; font-weight: 600; }.event-title .el-tag { font-weight: 400; }.event-title + p { margin: 5px 0 0; color: var(--jf-muted); font-size: 12px; line-height: 1.5; }
@media (max-width: 1180px) { .filter-controls { grid-template-columns: minmax(200px, 1fr) 150px 150px auto; }.filter-reset { grid-column: 4; }.board-grid { grid-template-columns: repeat(2, minmax(285px, 1fr)); } }
@media (max-width: 760px) { .board-hero, .filter-heading { align-items: flex-start; flex-direction: column; }.metric-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }.filter-controls { grid-template-columns: minmax(0, 1fr); }.filter-controls .el-select, .keyword-input { width: 100%; max-width: none; }.filter-reset { grid-column: auto; }.board-grid { grid-template-columns: minmax(0, 1fr); }.pagination-wrap { flex-wrap: wrap; } }
@media (max-width: 430px) { .metric-grid { grid-template-columns: minmax(0, 1fr); }.detail-grid { grid-template-columns: minmax(0, 1fr); }.filter-panel { padding: 14px; } }
</style>
