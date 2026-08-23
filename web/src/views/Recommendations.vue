<template>
  <div>
    <section class="panel">
      <header class="panel-header">
        <span class="panel-title">
          <el-icon><TrendCharts /></el-icon>
          推荐岗位
          <span v-if="items.length" class="result-count">{{ items.length }} 条</span>
        </span>

        <div class="rec-controls">
          <label class="batch-field">
            <span>本次处理</span>
            <el-input-number
              v-model="batchSize"
              class="batch-input"
              :min="1"
              :max="MAX_BATCH_SIZE"
              :step="10"
              controls-position="right"
              size="small"
              :disabled="processing"
              aria-label="本次处理岗位数量"
              @change="saveBatchSize"
            />
            <span>个</span>
            <span class="batch-limit">上限 {{ MAX_BATCH_SIZE }}</span>
          </label>
          <el-button v-if="processing" plain type="danger" size="small" @click="stop">
            停止
          </el-button>
          <template v-else>
            <el-button type="primary" size="small" :icon="CaretRight" @click="start(false)">
              开始推荐
            </el-button>
            <el-tooltip content="忽略缓存，重新调用模型评估本批岗位" placement="bottom">
              <el-button plain size="small" :icon="Refresh" @click="start(true)">
                重新计算
              </el-button>
            </el-tooltip>
          </template>
        </div>
      </header>

      <div v-if="streamState !== 'idle'" class="stream-status" role="status" aria-live="polite">
        <div class="stream-heading">
          <span class="stream-title">{{ statusText }}</span>
          <span class="stream-count">{{ processed }} / {{ total }}</span>
        </div>
        <el-progress
          :percentage="progressPercentage"
          :status="progressStatus"
          :stroke-width="8"
          :show-text="false"
        />
        <div class="stream-meta">
          <span v-if="!total">当前没有可用岗位</span>
          <span v-else-if="availableTotal > total">
            共 {{ availableTotal }} 个可用岗位，本批处理 {{ total }} 个
          </span>
          <span v-else-if="forceRefresh">本批忽略缓存并重新计算</span>
          <span v-else>未变化的岗位会直接复用缓存，不会重复调用模型</span>
          <span v-if="forceRefresh && availableTotal > total" class="force-hint">
            本批忽略缓存并重新计算
          </span>
          <span v-if="failed" class="failed-count">失败 {{ failed }} 个</span>
        </div>
        <div v-if="lastError" class="stream-error">最近错误：{{ lastError }}</div>
      </div>

      <AutoApplyBatchPanel
        :job-ids="items.map((item) => item.id)"
        :recommendation-ready="['completed', 'partial'].includes(streamState)"
        @applications-changed="markApplied"
      />

      <div v-if="processing && !items.length" class="skeleton-list" aria-label="正在生成推荐结果">
        <el-skeleton v-for="index in 3" :key="index" :rows="2" animated />
      </div>

      <TransitionGroup v-else-if="items.length" name="rec-list" tag="div" class="rec-list">
        <div
          v-for="item in items"
          :key="item.id"
          class="rec-item hoverable"
          role="link"
          tabindex="0"
          :aria-label="`查看岗位：${item.title}`"
          @click="$router.push(`/jobs/${item.id}`)"
          @keydown.enter="$router.push(`/jobs/${item.id}`)"
        >
          <div class="rec-rank">
            <div class="score-badge" :class="levelClass(item.match?.recommend_level)">
              {{ item.match?.match_score != null ? Math.round(Number(item.match.match_score)) : '-' }}
            </div>
            <el-tag
              :type="levelType(item.match?.recommend_level)"
              size="small"
              effect="plain"
              class="level-tag"
            >
              {{ item.match?.recommend_level ?? '-' }}
            </el-tag>
          </div>
          <div class="rec-body">
            <div class="rec-title-row">
              <b class="rec-title">{{ item.title }}</b>
              <span class="rec-company">{{ item.company_name }}</span>
              <span class="rec-city"><el-icon><Location /></el-icon>{{ item.city }}</span>
              <span class="salary-text rec-salary">{{ item.salary_text }}</span>
            </div>
            <div class="rec-reason">
              <el-tag
                v-if="item.match?.hard_fail"
                type="danger"
                size="small"
                effect="plain"
                class="hard-fail-tag"
              >
                硬性不符
              </el-tag>
              {{ item.match?.recommend_reason }}
            </div>
            <div class="rec-tags">
              <el-tag
                v-for="tag in item.tags?.slice(0, 5)"
                :key="tag"
                size="small"
                type="info"
                effect="plain"
              >
                {{ tag }}
              </el-tag>
            </div>
          </div>
          <div class="rec-actions">
            <el-tag v-if="item.is_applied" type="success" effect="plain" size="small">
              已投递
            </el-tag>
            <el-button
              v-else
              size="small"
              type="primary"
              @click.stop="$router.push(`/jobs/${item.id}`)"
            >
              查看
            </el-button>
          </div>
        </div>
      </TransitionGroup>

      <el-empty
        v-else-if="!processing"
        :description="emptyDescription"
        :image-size="100"
      />
    </section>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { CaretRight, Location, Refresh, TrendCharts } from '@element-plus/icons-vue'
import { streamRecommendations } from '@/api'
import AutoApplyBatchPanel from '@/components/AutoApplyBatchPanel.vue'

const DEFAULT_BATCH_SIZE = 20
const MAX_BATCH_SIZE = 200
const BATCH_SIZE_KEY = 'jobflow_recommendation_batch_size'

const savedBatchSize = Number(localStorage.getItem(BATCH_SIZE_KEY))
const batchSize = ref(
  Number.isInteger(savedBatchSize) && savedBatchSize >= 1 && savedBatchSize <= MAX_BATCH_SIZE
    ? savedBatchSize
    : DEFAULT_BATCH_SIZE,
)
const items = ref([])
const processing = ref(false)
const streamState = ref('idle')
const processed = ref(0)
const total = ref(0)
const availableTotal = ref(0)
const failed = ref(0)
const lastError = ref('')
const forceRefresh = ref(false)
let streamController = null

const progressPercentage = computed(() =>
  total.value ? Math.round((processed.value / total.value) * 100) : 0,
)
const progressStatus = computed(() => {
  if (streamState.value === 'completed') return 'success'
  if (streamState.value === 'partial' || streamState.value === 'failed') return 'exception'
  if (streamState.value === 'stopped') return 'warning'
  return undefined
})
const statusText = computed(() => {
  if (streamState.value === 'running') return '正在逐条生成推荐'
  if (streamState.value === 'completed') {
    return total.value ? '本批推荐已完成' : '暂无可处理岗位'
  }
  if (streamState.value === 'partial') return '处理完成，部分岗位失败'
  if (streamState.value === 'stopped') return '已停止处理'
  if (streamState.value === 'failed') return '推荐服务连接失败'
  return ''
})
const emptyDescription = computed(() =>
  streamState.value === 'failed'
    ? '推荐服务暂时不可用，请检查模型配置后重试'
    : '暂无推荐结果，请先完善简历画像并导入岗位',
)

function levelType(level) {
  return { S: 'danger', A: 'warning', B: 'primary', C: 'info', D: 'info' }[level] || 'info'
}

function levelClass(level) {
  return { S: 'level-s', A: 'level-a', B: 'level-b', C: 'level-c', D: 'level-d' }[level] || 'level-d'
}

function normalizedBatchSize() {
  const value = Math.round(Number(batchSize.value) || DEFAULT_BATCH_SIZE)
  return Math.min(MAX_BATCH_SIZE, Math.max(1, value))
}

function saveBatchSize() {
  batchSize.value = normalizedBatchSize()
  localStorage.setItem(BATCH_SIZE_KEY, String(batchSize.value))
}

function resetProgress() {
  items.value = []
  processed.value = 0
  total.value = 0
  availableTotal.value = 0
  failed.value = 0
  lastError.value = ''
}

function handleStreamEvent(event) {
  if (event.type === 'start') {
    total.value = Number(event.total) || 0
    availableTotal.value = Number(event.available_total) || 0
    forceRefresh.value = Boolean(event.refresh)
    return
  }
  if (event.type === 'item') {
    processed.value = Number(event.processed) || processed.value
    failed.value = Number(event.failed) || 0
    if (!items.value.some((item) => item.id === event.item.id)) {
      items.value = [...items.value, event.item]
    }
    return
  }
  if (event.type === 'error') {
    processed.value = Number(event.processed) || processed.value
    failed.value = Number(event.failed) || failed.value + 1
    lastError.value = event.message || '岗位推荐计算失败'
    return
  }
  if (event.type === 'complete') {
    processed.value = Number(event.processed) || 0
    failed.value = Number(event.failed) || 0
    availableTotal.value = Number(event.available_total) || availableTotal.value
    items.value = [...items.value].sort((left, right) => {
      const hardFailDiff = Number(Boolean(left.match?.hard_fail)) - Number(Boolean(right.match?.hard_fail))
      if (hardFailDiff) return hardFailDiff
      return Number(right.match?.match_score || 0) - Number(left.match?.match_score || 0)
    })
    streamState.value = failed.value ? 'partial' : 'completed'
  }
}

async function start(force = false) {
  if (processing.value) return
  saveBatchSize()
  resetProgress()
  streamState.value = 'running'
  forceRefresh.value = force
  processing.value = true
  streamController = new AbortController()

  try {
    await streamRecommendations(
      { batch_size: batchSize.value, refresh: force },
      { signal: streamController.signal, onEvent: handleStreamEvent },
    )
    if (streamState.value === 'running') {
      streamState.value = failed.value ? 'partial' : 'completed'
    }
    if (failed.value) {
      ElMessage.warning(`本批完成，其中 ${failed.value} 个岗位处理失败`)
    }
  } catch (error) {
    if (error?.name === 'AbortError') {
      streamState.value = 'stopped'
      return
    }
    streamState.value = 'failed'
    lastError.value = error?.message || '推荐服务连接失败'
    ElMessage.error(lastError.value)
  } finally {
    processing.value = false
    streamController = null
  }
}

function stop() {
  streamController?.abort()
}

function markApplied(jobIds) {
  const applied = new Set(jobIds)
  items.value = items.value.map((item) =>
    applied.has(item.id) ? { ...item, is_applied: true } : item,
  )
}

onMounted(() => start(false))
onBeforeUnmount(() => streamController?.abort())
</script>

<style scoped>
.panel {
  background: var(--jf-surface);
  border: 1px solid var(--jf-border);
  border-radius: var(--jf-radius);
  padding: 16px 20px;
}

.panel-header {
  gap: 16px;
  flex-wrap: wrap;
}

.panel-title {
  min-width: 0;
}

.result-count {
  color: var(--jf-muted);
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
}

.rec-controls,
.batch-field {
  display: flex;
  align-items: center;
  gap: 8px;
}

.rec-controls {
  flex-wrap: wrap;
  justify-content: flex-end;
}

.batch-field {
  color: var(--jf-ink-soft);
  font-size: 13px;
  white-space: nowrap;
}

.batch-input {
  width: 112px;
}

.batch-limit {
  color: var(--jf-muted);
  font-size: 12px;
}

.stream-status {
  margin-top: 14px;
  padding: 12px 14px;
  background: var(--jf-bg);
  border: 1px solid var(--jf-border);
  border-radius: 10px;
}

.stream-heading,
.stream-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.stream-heading {
  margin-bottom: 9px;
}

.stream-title {
  color: var(--jf-ink);
  font-size: 14px;
  font-weight: 600;
}

.stream-count {
  color: var(--jf-ink-soft);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}

.stream-meta,
.stream-error {
  margin-top: 8px;
  color: var(--jf-muted);
  font-size: 12px;
  line-height: 1.5;
}

.failed-count,
.stream-error {
  color: var(--el-color-danger);
}

.force-hint {
  color: var(--el-color-warning-dark-2);
}

.stream-error {
  overflow-wrap: anywhere;
}

.skeleton-list {
  display: grid;
  gap: 22px;
  margin-top: 22px;
}

.rec-list {
  margin-top: 8px;
}

.rec-item {
  display: flex;
  gap: 16px;
  align-items: flex-start;
  padding: 16px 12px;
  border-bottom: 1px solid var(--jf-border);
  border-radius: 10px;
}

.rec-item:last-child {
  border-bottom: none;
}

.rec-item:focus-visible {
  outline: 2px solid var(--el-color-primary);
  outline-offset: 2px;
}

.rec-rank {
  width: 60px;
  text-align: center;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
}

.score-badge {
  width: 52px;
  height: 52px;
  border-radius: 14px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  font-weight: 800;
  color: #fff;
}

.level-s {
  background: #dc2626;
}

.level-a {
  background: #ea580c;
}

.level-b {
  background: #0d9488;
}

.level-c {
  background: #94a3b8;
}

.level-d {
  background: #cbd5e1;
}

.level-tag {
  margin: 0;
}

.rec-body {
  flex: 1;
  min-width: 0;
}

.rec-title-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.rec-title {
  color: var(--jf-ink);
  font-size: 16px;
  overflow-wrap: anywhere;
}

.rec-company {
  color: var(--jf-ink-soft);
  font-size: 14px;
  overflow-wrap: anywhere;
}

.rec-city {
  color: var(--jf-muted);
  font-size: 13px;
  display: inline-flex;
  align-items: center;
  gap: 2px;
}

.rec-salary {
  font-size: 14px;
}

.rec-reason {
  color: var(--jf-ink-soft);
  font-size: 13px;
  margin-top: 6px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.hard-fail-tag {
  margin-right: 6px;
}

.rec-tags {
  margin-top: 8px;
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}

.rec-actions {
  flex-shrink: 0;
}

.rec-list-enter-active {
  transition: opacity 180ms ease, transform 180ms ease;
}

.rec-list-enter-from {
  opacity: 0;
  transform: translateY(6px);
}

.rec-list-move {
  transition: transform 180ms ease;
}

@media (prefers-reduced-motion: reduce) {
  .rec-list-enter-active,
  .rec-list-move {
    transition: none;
  }
}

@media (max-width: 720px) {
  .panel {
    padding: 14px;
  }

  .rec-controls {
    width: 100%;
    justify-content: flex-start;
  }

  .stream-meta {
    align-items: flex-start;
    flex-direction: column;
    gap: 4px;
  }

  .rec-item {
    gap: 10px;
    padding-inline: 4px;
  }

  .rec-rank {
    width: 50px;
  }

  .score-badge {
    width: 46px;
    height: 46px;
    border-radius: 12px;
    font-size: 18px;
  }

  .rec-actions {
    display: none;
  }
}
</style>
