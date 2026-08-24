<template>
  <section class="auto-apply-panel" aria-labelledby="auto-apply-title">
    <div class="auto-apply-head">
      <div class="head-copy">
        <div class="head-title-row">
          <el-icon aria-hidden="true"><Promotion /></el-icon>
          <h3 id="auto-apply-title">批量自动投递</h3>
          <el-tag v-if="batch" :type="batchStatusType" size="small" effect="plain">
            {{ batchStatusText }}
          </el-tag>
        </div>
        <p>按推荐规则顺序投递 BOSS 与智联岗位；失败会继续，需人工处理时自动暂停。</p>
      </div>
      <el-button
        type="primary"
        :disabled="!recommendationReady || activeBatch"
        @click="openRules"
      >
        {{ batch && !activeBatch ? '创建新批次' : '设置投递规则' }}
      </el-button>
    </div>

    <div v-if="batch" class="batch-progress" role="status" aria-live="polite">
      <div class="progress-heading">
        <span>
          批次 #{{ batch.id }}
          <template v-if="batch.current_job_title"> · 正在处理「{{ batch.current_job_title }}」</template>
        </span>
        <b>{{ batch.processed_count }} / {{ batch.total_count }}</b>
      </div>
      <el-progress
        :percentage="batchPercentage"
        :status="batchProgressStatus"
        :stroke-width="8"
        :show-text="false"
      />
      <div class="metric-row">
        <span class="metric success">成功 {{ batch.success_count }}</span>
        <span class="metric danger">失败 {{ batch.failed_count }}</span>
        <span class="metric muted">跳过 {{ batch.skipped_count }}</span>
        <span v-if="batch.cancelled_count" class="metric muted">
          已取消 {{ batch.cancelled_count }}
        </span>
        <span class="metric">剩余 {{ remainingCount }}</span>
      </div>

      <el-alert
        v-if="batch.status === 'WAITING_USER'"
        class="batch-alert"
        type="warning"
        :closable="false"
        show-icon
        :title="batch.error_message || '请在调试 Chrome 中处理登录或验证码，然后继续。'"
      />
      <el-alert
        v-else-if="batch.status === 'CANCEL_REQUESTED'"
        class="batch-alert"
        type="info"
        :closable="false"
        show-icon
        title="正在等待当前岗位处理结束，随后停止剩余投递。"
      />
      <el-alert
        v-else-if="batch.error_message && !['COMPLETED', 'CANCELLED'].includes(batch.status)"
        class="batch-alert"
        type="error"
        :closable="false"
        show-icon
        :title="batch.error_message"
      />

      <div v-if="activeBatch" class="batch-actions">
        <el-button
          v-if="batch.status === 'WAITING_USER'"
          type="warning"
          :loading="batchActionLoading"
          @click="resumeBatch"
        >
          已处理，继续投递
        </el-button>
        <el-button
          v-if="!['CANCEL_REQUESTED'].includes(batch.status)"
          plain
          type="danger"
          :loading="batchActionLoading"
          @click="cancelBatch"
        >
          停止批次
        </el-button>
      </div>

      <el-collapse class="item-collapse">
        <el-collapse-item :title="`查看本批 ${batch.total_count} 个岗位明细`" name="items">
          <div class="batch-items">
            <div v-for="item in batch.items" :key="item.id" class="batch-item">
              <div class="item-copy">
                <div class="item-title-row">
                  <b>{{ item.job_title }}</b>
                  <el-tag size="small" effect="plain" :type="platformType(item.platform)">
                    {{ platformText(item.platform) }}
                  </el-tag>
                </div>
                <span>{{ item.company_name || '公司信息未提供' }}</span>
              </div>
              <div class="item-side">
                <span>{{ Math.round(Number(item.match_score || 0)) }} 分</span>
                <el-tag :type="itemStatusType(item.status)" size="small" effect="plain">
                  {{ itemStatusText(item.status) }}
                </el-tag>
              </div>
              <div v-if="item.error_message" class="item-error">{{ item.error_message }}</div>
              <div v-if="item.contact_message" class="batch-message">
                <div class="message-label">
                  <span>已确认沟通文案</span>
                  <el-tag size="small" effect="plain" :type="messageSourceType(item.message_source)">
                    {{ messageSourceText(item.message_source) }}
                  </el-tag>
                  <el-tag v-if="item.message_edited" size="small" effect="plain" type="info">
                    用户已编辑
                  </el-tag>
                </div>
                <p>{{ item.contact_message }}</p>
              </div>
              <div v-if="item.platform === 'zhipin'" class="batch-delivery-note">
                <b>BOSS：沟通消息 + 站内简历</b>
                <span>发送沟通文案后，会继续点击会话窗口的“发简历”；如账号未配置站内简历，批次会暂停。</span>
              </div>
              <div v-else-if="item.message_source === 'NOT_APPLICABLE'" class="batch-delivery-note">
                <b>智联：站内在线简历</b>
                <span>执行时复用调试 Chrome 中已登录的智联账号；如需选择简历或完善资料，批次会暂停。</span>
              </div>
            </div>
          </div>
        </el-collapse-item>
      </el-collapse>
    </div>

    <p v-else class="empty-tip">
      推荐完成后可设置最低匹配分、投递数量和间隔。支持 BOSS 直聘与智联招聘。
    </p>

    <el-dialog
      v-model="rulesVisible"
      class="auto-apply-dialog"
      title="设置批量自动投递"
      width="min(720px, calc(100vw - 32px))"
      align-center
      :close-on-click-modal="false"
      :before-close="beforeCloseRules"
      @opened="resetDialogScroll"
      @closed="resetDialog"
    >
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        title="这会执行真实投递：BOSS 会发送沟通文案并继续发送站内简历，智联使用站内在线简历。遇到验证会暂停。"
        class="rules-alert"
      />

      <el-form label-position="top" class="rules-form">
        <div class="form-grid">
          <el-form-item label="投递简历" required>
            <el-select v-model="rules.resume_id" placeholder="选择简历" style="width: 100%">
              <el-option
                v-for="resume in resumes"
                :key="resume.id"
                :label="resume.is_active ? `${resume.file_name}（当前）` : resume.file_name"
                :value="resume.id"
              />
            </el-select>
            <div class="field-help">用于 JobFlow 匹配与记录；BOSS 和智联实际发送的是各自账号中配置的站内简历。</div>
          </el-form-item>
          <el-form-item label="最低匹配分">
            <el-input-number
              v-model="rules.min_score"
              :min="0"
              :max="100"
              :step="5"
              controls-position="right"
              style="width: 100%"
            />
          </el-form-item>
          <el-form-item label="本批投递数量">
            <el-input-number
              v-model="rules.batch_size"
              :min="1"
              :max="20"
              controls-position="right"
              style="width: 100%"
            />
            <div class="field-help">单批上限 20 个岗位</div>
          </el-form-item>
          <el-form-item label="岗位间隔">
            <el-input-number
              v-model="rules.interval_seconds"
              :min="10"
              :max="300"
              :step="10"
              controls-position="right"
              style="width: 100%"
            />
            <div class="field-help">10–300 秒，降低连续操作风险</div>
          </el-form-item>
        </div>

        <el-form-item label="硬性条件">
          <el-switch
            v-model="rules.exclude_hard_fail"
            active-text="排除学历或经验硬性不符的岗位"
          />
        </el-form-item>
        <el-form-item label="BOSS 文案偏好与降级模板">
          <el-input
            v-model="rules.message_template"
            type="textarea"
            :rows="3"
            maxlength="500"
            show-word-limit
            placeholder="AI 会参考这里的表达风格；生成失败时直接使用该模板"
          />
          <div class="field-help">
            仅用于 BOSS 岗位；智联不发送首条文案。模板可使用 {candidate_name}、{job_title}、{company_name}
          </div>
        </el-form-item>
      </el-form>

      <div class="preview-card">
        <div class="preview-head">
          <div>
            <b>执行预览</b>
            <span v-if="preview && !previewDirty">
              {{ preview.selected_count }} 个将投递 · AI 文案 {{ aiMessageCount }} 条 · 降级 {{ fallbackMessageCount }} 条 · 站内简历 {{ preview.selected_count }} 份 · 约 {{ estimatedTime }}
            </span>
            <span v-else-if="previewing || previewRefreshPending">正在根据新规则更新岗位预览…</span>
          </div>
          <el-button
            size="small"
            :loading="previewing || previewRefreshPending"
            :disabled="previewing || previewRefreshPending"
            @click="requestPreview"
          >
            {{ previewDirty ? '生成预览文案' : '重新生成' }}
          </el-button>
        </div>
        <div v-if="previewing || previewRefreshPending" class="preview-loading" role="status" aria-live="polite">
          <el-skeleton :rows="4" animated />
        </div>
        <div v-else-if="preview && !previewDirty" class="preview-content">
          <div v-if="preview.selected_count" class="preview-items">
            <div v-for="item in preview.items" :key="item.job_id" class="preview-item">
              <div class="preview-item-head">
                <div class="preview-job-copy">
                  <div class="item-title-row">
                    <b>{{ item.title }}</b>
                    <el-tag size="small" effect="plain" :type="platformType(item.platform)">
                      {{ platformText(item.platform) }}
                    </el-tag>
                  </div>
                  <span>{{ item.company_name || '公司信息未提供' }}</span>
                </div>
                <div class="preview-message-meta">
                  <el-tag size="small" effect="plain" :type="messageSourceType(item.message_source)">
                    {{ messageSourceText(item.message_source) }}
                  </el-tag>
                  <el-tag v-if="item.message_edited" size="small" effect="plain" type="info">
                    已编辑
                  </el-tag>
                  <strong>{{ Math.round(Number(item.match_score)) }} 分</strong>
                </div>
              </div>
              <el-input
                v-if="item.message_source !== 'NOT_APPLICABLE'"
                v-model="item.contact_message"
                type="textarea"
                :rows="3"
                resize="vertical"
                maxlength="500"
                show-word-limit
                :aria-label="`${item.title}的首条沟通文案`"
                :aria-invalid="Boolean(messageErrors[item.job_id])"
                @input="onMessageInput(item)"
                @blur="validatePreviewMessage(item)"
              />
              <div v-else class="zhaopin-resume-note">
                <b>智联站内在线简历</b>
                <span>执行时复用调试 Chrome 中已登录的智联账号；如需选择简历或完善资料，批次会暂停。</span>
              </div>
              <p v-if="messageErrors[item.job_id]" class="message-error" role="alert">
                {{ messageErrors[item.job_id] }}
              </p>
              <p v-else-if="item.generation_error" class="generation-note">
                {{ item.generation_error }}，你可以直接修改后继续。
              </p>
            </div>
          </div>
          <el-empty
            v-else
            class="preview-empty"
            description="没有岗位符合当前规则"
            :image-size="44"
          />
          <div v-if="excludedSummary" class="excluded-summary">已排除：{{ excludedSummary }}</div>
        </div>
        <p v-else class="preview-placeholder">调整规则后请重新生成，系统会展示每个岗位的平台与实际投递方式。</p>
      </div>

      <el-checkbox
        v-model="confirmed"
        class="confirm-check"
        :disabled="!preview || previewDirty || !preview.selected_count"
      >
        我确认系统将向上述 {{ preview?.selected_count || 0 }} 个岗位执行真实投递
      </el-checkbox>

      <template #footer>
        <el-button @click="closeRules">取消</el-button>
        <el-button
          type="primary"
          :loading="creating"
          :disabled="!canCreate"
          @click="createBatch"
        >
          确认并开始
        </el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Promotion } from '@element-plus/icons-vue'
import {
  cancelAutoApplyBatch,
  createAutoApplyBatch,
  getAutoApplyBatch,
  getLatestAutoApplyBatch,
  getResumes,
  previewAutoApply,
  resumeAutoApplyBatch,
} from '@/api'

const props = defineProps({
  jobIds: { type: Array, default: () => [] },
  recommendationReady: { type: Boolean, default: false },
})
const emit = defineEmits(['applications-changed'])

const ACTIVE_STATUSES = new Set(['QUEUED', 'RUNNING', 'WAITING_USER', 'CANCEL_REQUESTED'])
const rulesVisible = ref(false)
const resumes = ref([])
const preview = ref(null)
const previewDirty = ref(true)
const previewing = ref(false)
const previewRefreshPending = ref(false)
const creating = ref(false)
const confirmed = ref(false)
const messageErrors = reactive({})
const batch = ref(null)
const polling = ref(false)
const batchActionLoading = ref(false)
let pollTimer = null
let previewTimer = null
let previewRequestId = 0

const rules = reactive({
  resume_id: null,
  min_score: 75,
  exclude_hard_fail: true,
  batch_size: 5,
  interval_seconds: 30,
  message_template: '',
})

const activeBatch = computed(() => ACTIVE_STATUSES.has(batch.value?.status))
const batchPercentage = computed(() => {
  if (!batch.value?.total_count) return 0
  return Math.round((batch.value.processed_count / batch.value.total_count) * 100)
})
const remainingCount = computed(() =>
  Math.max(0, (batch.value?.total_count || 0) - (batch.value?.processed_count || 0)),
)
const batchStatusText = computed(() => ({
  QUEUED: '排队中', RUNNING: '投递中', WAITING_USER: '等待人工处理',
  CANCEL_REQUESTED: '正在停止', CANCELLED: '已停止', COMPLETED: '已完成',
  PARTIAL: '部分完成', FAILED: '执行失败',
}[batch.value?.status] || batch.value?.status || ''))
const batchStatusType = computed(() => ({
  COMPLETED: 'success', PARTIAL: 'warning', FAILED: 'danger', WAITING_USER: 'warning',
  CANCELLED: 'info', CANCEL_REQUESTED: 'info', RUNNING: 'primary',
}[batch.value?.status] || 'info'))
const batchProgressStatus = computed(() => ({
  COMPLETED: 'success', PARTIAL: 'warning', FAILED: 'exception', CANCELLED: 'warning',
}[batch.value?.status]))
const estimatedTime = computed(() => {
  const seconds = preview.value?.estimated_seconds || 0
  if (seconds < 60) return `${seconds} 秒`
  return `${Math.ceil(seconds / 60)} 分钟`
})
const excludedSummary = computed(() => {
  const labels = {
    unavailable: '不可用', already_applied: '已投递', unsupported_platform: '暂不支持的平台',
    missing_source_url: '缺少原始链接', no_match: '无匹配结果', hard_fail: '硬性不符',
    below_score: '低于分数线',
  }
  return Object.entries(preview.value?.excluded_counts || {})
    .filter(([, count]) => count)
    .map(([key, count]) => `${labels[key] || key} ${count}`)
    .join('，')
})
const aiMessageCount = computed(() =>
  (preview.value?.items || []).filter((item) => item.message_source === 'AI').length,
)
const fallbackMessageCount = computed(() =>
  (preview.value?.items || []).filter((item) =>
    !['AI', 'NOT_APPLICABLE'].includes(item.message_source),
  ).length,
)
const messagesValid = computed(() => (preview.value?.items || []).every((item) => {
  if (item.message_source === 'NOT_APPLICABLE') return true
  const value = (item.contact_message || '').trim()
  return value.length > 0 && value.length <= 500 && !messageErrors[item.job_id]
}))
const canCreate = computed(() => Boolean(
  rules.resume_id
  && preview.value?.selected_count
  && !previewDirty.value
  && !previewing.value
  && messagesValid.value
  && confirmed.value,
))

watch(
  () => [
    rules.min_score,
    rules.exclude_hard_fail,
    rules.batch_size,
    ...props.jobIds,
  ],
  () => {
    if (rulesVisible.value) schedulePreviewRefresh()
  },
)

watch(
  () => rules.interval_seconds,
  () => {
    confirmed.value = false
    if (preview.value && !previewDirty.value) {
      preview.value.estimated_seconds = Math.max(0, preview.value.selected_count - 1)
        * rules.interval_seconds
    }
  },
)

watch(
  () => rules.message_template,
  () => {
    previewDirty.value = true
    confirmed.value = false
  },
)

watch(
  () => rules.resume_id,
  () => {
    confirmed.value = false
  },
)

function itemStatusText(status) {
  return {
    PENDING: '等待中', RUNNING: '投递中', WAITING_USER: '等待处理', SUCCESS: '成功',
    FAILED: '失败', SKIPPED: '已跳过', CANCELLED: '已取消',
  }[status] || status
}

function itemStatusType(status) {
  return {
    SUCCESS: 'success', FAILED: 'danger', WAITING_USER: 'warning', RUNNING: 'primary',
    SKIPPED: 'info', CANCELLED: 'info',
  }[status] || 'info'
}

function messageSourceText(source) {
  return {
    AI: 'AI 生成', TEMPLATE: '模板降级', DEFAULT: '默认降级',
    NOT_APPLICABLE: '站内简历',
  }[source] || '已确认'
}

function messageSourceType(source) {
  return {
    AI: 'success', TEMPLATE: 'warning', DEFAULT: 'info', NOT_APPLICABLE: 'primary',
  }[source] || 'info'
}

function platformText(platform) {
  return { zhipin: 'BOSS 直聘', zhaopin: '智联招聘' }[platform] || platform || '招聘平台'
}

function platformType(platform) {
  return { zhipin: 'danger', zhaopin: 'primary' }[platform] || 'info'
}

function validatePreviewMessage(item) {
  if (item.message_source === 'NOT_APPLICABLE') {
    delete messageErrors[item.job_id]
    return true
  }
  const value = (item.contact_message || '').trim()
  if (!value) messageErrors[item.job_id] = '沟通文案不能为空'
  else if (value.length > 500) messageErrors[item.job_id] = '沟通文案不能超过 500 个字符'
  else delete messageErrors[item.job_id]
  return !messageErrors[item.job_id]
}

function onMessageInput(item) {
  item.message_edited = true
  confirmed.value = false
  const value = (item.contact_message || '').trim()
  if (value && value.length <= 500) delete messageErrors[item.job_id]
}

function notifyAppliedItems() {
  const ids = (batch.value?.items || [])
    .filter((item) => item.status === 'SUCCESS')
    .map((item) => item.job_id)
  if (ids.length) emit('applications-changed', ids)
}

function setBatch(value) {
  batch.value = value
  notifyAppliedItems()
  if (activeBatch.value) startPolling()
  else stopPolling()
}

async function refreshBatch() {
  if (!batch.value?.id || polling.value) return
  polling.value = true
  try {
    setBatch(await getAutoApplyBatch(batch.value.id))
  } finally {
    polling.value = false
  }
}

function startPolling() {
  if (pollTimer) return
  pollTimer = window.setInterval(refreshBatch, 2000)
}

function stopPolling() {
  if (pollTimer) window.clearInterval(pollTimer)
  pollTimer = null
}

async function openRules() {
  if (!props.recommendationReady || !props.jobIds.length) {
    ElMessage.warning('请先等待本批智能推荐处理完成')
    return
  }
  resumes.value = await getResumes()
  if (!resumes.value.length) {
    ElMessage.warning('请先在简历管理中上传简历')
    return
  }
  rules.resume_id = resumes.value.find((resume) => resume.is_active)?.id || resumes.value[0].id
  rulesVisible.value = true
  await loadPreview()
}

function clearScheduledPreview() {
  if (previewTimer) window.clearTimeout(previewTimer)
  previewTimer = null
  previewRefreshPending.value = false
}

function schedulePreviewRefresh() {
  clearScheduledPreview()
  previewRequestId += 1
  previewDirty.value = true
  previewRefreshPending.value = true
  confirmed.value = false
  previewTimer = window.setTimeout(() => {
    previewTimer = null
    previewRefreshPending.value = false
    if (rulesVisible.value) loadPreview({ preserveEdited: true })
  }, 400)
}

function editedMessageSnapshot() {
  return new Map((preview.value?.items || [])
    .filter((item) => item.message_edited)
    .map((item) => [item.job_id, {
      contact_message: item.contact_message,
      message_source: item.message_source,
      message_model: item.message_model,
      message_edited: true,
      generation_error: item.generation_error,
    }]))
}

async function loadPreview({ preserveEdited = false } = {}) {
  clearScheduledPreview()
  const requestId = ++previewRequestId
  const editedMessages = preserveEdited ? editedMessageSnapshot() : new Map()
  const payload = {
    job_ids: [...props.jobIds],
    min_score: rules.min_score,
    exclude_hard_fail: rules.exclude_hard_fail,
    batch_size: rules.batch_size,
    interval_seconds: rules.interval_seconds,
    message_template: rules.message_template || null,
  }
  previewing.value = true
  confirmed.value = false
  Object.keys(messageErrors).forEach((key) => delete messageErrors[key])
  try {
    const nextPreview = await previewAutoApply(payload)
    if (requestId !== previewRequestId) return
    nextPreview.items.forEach((item) => {
      const edited = editedMessages.get(item.job_id)
      if (edited) Object.assign(item, edited)
    })
    preview.value = nextPreview
    previewDirty.value = false
  } catch (error) {
    if (requestId !== previewRequestId) return
    const timedOut = error?.code === 'ECONNABORTED'
    const handledByInterceptor = [400, 403, 404, 500].includes(error?.response?.status)
    if (!handledByInterceptor) {
      ElMessage.error(timedOut
        ? 'AI 文案生成超时，请检查模型服务后重试；现有预览内容不会被覆盖'
        : '生成投递预览失败，请检查模型服务或稍后重试')
    }
  } finally {
    if (requestId === previewRequestId) previewing.value = false
  }
}

function hasEditedPreviewMessages() {
  return Boolean(preview.value?.items?.some((item) => item.message_edited))
}

async function confirmDiscardMessages(actionText) {
  if (!hasEditedPreviewMessages()) return true
  try {
    await ElMessageBox.confirm(
      `你修改过岗位沟通文案，${actionText}会丢失这些修改。`,
      '放弃已编辑的文案？',
      { confirmButtonText: actionText, cancelButtonText: '保留修改', type: 'warning' },
    )
    return true
  } catch {
    return false
  }
}

async function requestPreview() {
  if (await confirmDiscardMessages('重新生成')) await loadPreview()
}

async function closeRules() {
  if (await confirmDiscardMessages('关闭')) rulesVisible.value = false
}

function beforeCloseRules(done) {
  confirmDiscardMessages('关闭').then((allowed) => {
    if (allowed) done()
  })
}

async function createBatch() {
  if (!canCreate.value) return
  const invalidItem = preview.value.items.find((item) => !validatePreviewMessage(item))
  if (invalidItem) return
  creating.value = true
  try {
    const value = await createAutoApplyBatch({
      job_ids: props.jobIds,
      resume_id: rules.resume_id,
      min_score: rules.min_score,
      exclude_hard_fail: rules.exclude_hard_fail,
      batch_size: rules.batch_size,
      interval_seconds: rules.interval_seconds,
      message_template: rules.message_template || null,
      messages: preview.value.items
        .filter((item) => item.message_source !== 'NOT_APPLICABLE')
        .map((item) => ({
          job_id: item.job_id,
          contact_message: item.contact_message.trim(),
          message_source: item.message_source,
          message_model: item.message_model || null,
          message_edited: Boolean(item.message_edited),
          generation_error: item.generation_error || null,
        })),
    })
    setBatch(value)
    rulesVisible.value = false
    ElMessage.success(`已启动批次 #${value.id}，将依次处理 ${value.total_count} 个岗位`)
  } finally {
    creating.value = false
  }
}

async function cancelBatch() {
  if (!batch.value) return
  try {
    await ElMessageBox.confirm(
      '当前岗位可能仍在处理中；停止后不会再投递剩余岗位。',
      '停止自动投递批次？',
      { confirmButtonText: '停止批次', cancelButtonText: '继续投递', type: 'warning' },
    )
  } catch {
    return
  }
  batchActionLoading.value = true
  try {
    setBatch(await cancelAutoApplyBatch(batch.value.id))
    ElMessage.success('已提交停止请求')
  } finally {
    batchActionLoading.value = false
  }
}

async function resumeBatch() {
  if (!batch.value) return
  batchActionLoading.value = true
  try {
    setBatch(await resumeAutoApplyBatch(batch.value.id))
    ElMessage.success('已继续自动投递')
  } finally {
    batchActionLoading.value = false
  }
}

function resetDialog() {
  clearScheduledPreview()
  previewRequestId += 1
  previewing.value = false
  preview.value = null
  previewDirty.value = true
  confirmed.value = false
  Object.keys(messageErrors).forEach((key) => delete messageErrors[key])
}

function resetDialogScroll() {
  window.requestAnimationFrame(() => {
    document.querySelector('.auto-apply-dialog .el-dialog__body')?.scrollTo({ top: 0 })
  })
}

onMounted(async () => {
  const latest = await getLatestAutoApplyBatch()
  if (latest) setBatch(latest)
})
onBeforeUnmount(() => {
  stopPolling()
  clearScheduledPreview()
  previewRequestId += 1
})
</script>

<style scoped>
.auto-apply-panel {
  margin-top: 14px;
  padding: 14px;
  border: 1px solid var(--jf-border);
  border-radius: 12px;
  background: var(--jf-surface);
}

.auto-apply-head,
.head-title-row,
.item-title-row,
.progress-heading,
.metric-row,
.preview-head,
.batch-item,
.item-side {
  display: flex;
  align-items: center;
}

.auto-apply-head,
.progress-heading,
.preview-head,
.batch-item {
  justify-content: space-between;
}

.auto-apply-head {
  gap: 16px;
}

.head-copy {
  min-width: 0;
}

.head-title-row {
  gap: 7px;
}

.item-title-row {
  gap: 8px;
  min-width: 0;
}

.item-title-row b { min-width: 0; }

.head-title-row h3 {
  margin: 0;
  color: var(--jf-ink);
  font-size: 15px;
}

.head-copy p,
.empty-tip,
.preview-placeholder {
  margin: 5px 0 0;
  color: var(--jf-muted);
  font-size: 13px;
  line-height: 1.6;
}

.batch-progress {
  margin-top: 14px;
  padding-top: 13px;
  border-top: 1px solid var(--jf-border);
}

.progress-heading {
  gap: 12px;
  margin-bottom: 9px;
  color: var(--jf-ink-soft);
  font-size: 13px;
}

.progress-heading span {
  min-width: 0;
  overflow-wrap: anywhere;
}

.progress-heading b {
  color: var(--jf-ink);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.metric-row {
  flex-wrap: wrap;
  gap: 8px 14px;
  margin-top: 9px;
  color: var(--jf-ink-soft);
  font-size: 12px;
}

.metric.success {
  color: var(--el-color-success);
}

.metric.danger,
.item-error {
  color: var(--el-color-danger);
}

.batch-message {
  grid-column: 1 / -1;
  min-width: 0;
  padding-top: 8px;
  border-top: 1px dashed var(--jf-border);
}

.message-label {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  color: var(--jf-muted);
  font-size: 12px;
}

.batch-message p {
  margin: 6px 0 0;
  color: var(--jf-ink-soft);
  font-size: 12px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.batch-delivery-note,
.zhaopin-resume-note {
  border: 1px solid var(--jf-border);
  border-radius: 10px;
  background: var(--jf-primary-softer);
  color: var(--jf-ink-soft);
  font-size: 13px;
  line-height: 1.6;
}

.batch-delivery-note {
  grid-column: 1 / -1;
  padding: 9px 11px;
}
.batch-delivery-note b,
.batch-delivery-note span { display: block; }
.batch-delivery-note b { color: var(--jf-ink); font-size: 12px; }
.batch-delivery-note span { margin-top: 2px; font-size: 11px; }

.zhaopin-resume-note {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 11px 12px;
}

.zhaopin-resume-note b { color: var(--jf-ink); }

.metric.muted {
  color: var(--jf-muted);
}

.batch-alert,
.batch-actions,
.item-collapse {
  margin-top: 12px;
}

.batch-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.batch-items,
.preview-items {
  display: grid;
  gap: 8px;
}

.batch-item {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  padding: 9px 10px;
  border: 1px solid var(--jf-border);
  border-radius: 8px;
}

.item-copy {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.item-copy b {
  color: var(--jf-ink);
  font-size: 13px;
  overflow-wrap: anywhere;
}

.item-copy span,
.item-side {
  color: var(--jf-muted);
  font-size: 12px;
}

.item-side {
  flex-shrink: 0;
  gap: 8px;
}

.item-error {
  grid-column: 1 / -1;
  font-size: 11px;
  overflow-wrap: anywhere;
}

.rules-alert {
  margin-bottom: 12px;
}

.rules-form :deep(.el-form-item) {
  margin-bottom: 14px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 14px;
}

.field-help {
  width: 100%;
  margin-top: 4px;
  color: var(--jf-muted);
  font-size: 12px;
  line-height: 1.5;
}

.preview-card {
  padding: 12px;
  background: var(--jf-bg);
  border: 1px solid var(--jf-border);
  border-radius: 10px;
}

.preview-head {
  gap: 12px;
}

.preview-head > div {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.preview-head b {
  color: var(--jf-ink);
  font-size: 14px;
}

.preview-head span {
  color: var(--jf-muted);
  font-size: 12px;
}

.preview-content {
  margin-top: 10px;
}

:deep(.preview-empty) {
  padding: 16px 0 10px;
}

.preview-loading {
  min-height: 150px;
  margin-top: 14px;
}

.preview-item {
  display: grid;
  gap: 9px;
  padding: 11px;
  background: var(--jf-surface);
  border: 1px solid var(--jf-border);
  border-radius: 7px;
  color: var(--jf-ink-soft);
  font-size: 13px;
}

.preview-item-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.preview-job-copy {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.preview-job-copy b {
  color: var(--jf-ink);
  font-size: 13px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.preview-job-copy span {
  color: var(--jf-muted);
  font-size: 12px;
  overflow-wrap: anywhere;
}

.preview-message-meta {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 6px;
}

.preview-message-meta strong {
  color: var(--jf-ink);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.message-error,
.generation-note {
  margin: -2px 0 0;
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.message-error {
  color: var(--el-color-danger);
}

.generation-note {
  color: var(--el-color-warning-dark-2);
}

.excluded-summary {
  margin-top: 9px;
  color: var(--jf-muted);
  font-size: 12px;
  line-height: 1.6;
}

.confirm-check {
  margin-top: 14px;
  white-space: normal;
}

:deep(.auto-apply-dialog) {
  display: flex;
  flex-direction: column;
  max-height: min(860px, calc(100dvh - 48px));
  margin: auto;
  overflow: hidden;
}

:deep(.auto-apply-dialog .el-dialog__header) {
  flex: 0 0 auto;
  margin-right: 0;
  padding: 18px 20px 12px;
}

:deep(.auto-apply-dialog .el-dialog__body) {
  flex: 1 1 auto;
  min-height: 0;
  padding: 8px 20px 16px;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
}

:deep(.auto-apply-dialog .el-dialog__footer) {
  flex: 0 0 auto;
  padding: 12px 20px 16px;
  border-top: 1px solid var(--jf-border);
  background: var(--jf-surface);
}

@media (max-width: 720px) {
  .auto-apply-head {
    align-items: flex-start;
    flex-direction: column;
  }

  .batch-item {
    align-items: flex-start;
    grid-template-columns: 1fr;
  }

  .auto-apply-head > .el-button {
    width: 100%;
  }

  .form-grid {
    grid-template-columns: 1fr;
  }

  .item-side {
    width: 100%;
    justify-content: space-between;
  }

  .item-error {
    grid-column: 1;
  }

  .batch-message {
    grid-column: 1;
  }

  .preview-item-head {
    flex-direction: column;
  }

  .preview-message-meta {
    width: 100%;
    justify-content: flex-start;
  }
}

@media (max-height: 700px) {
  :deep(.auto-apply-dialog) {
    max-height: calc(100dvh - 24px);
  }

  :deep(.auto-apply-dialog .el-dialog__header) {
    padding-top: 14px;
  }

  :deep(.auto-apply-dialog .el-dialog__footer) {
    padding-bottom: 12px;
  }
}
</style>
