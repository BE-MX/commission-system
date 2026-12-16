<template>
  <el-drawer
    v-model="c.visible.value"
    :direction="isMobile ? 'btt' : 'rtl'"
    :size="isMobile ? '92%' : '640px'"
    :title="c.form.value.historical_only ? '补录历史沟通' : c.step.value === 'review' ? '核对跟进记录' : '记一条跟进'"
    class="followup-composer"
    append-to-body
    destroy-on-close
    :before-close="beforeClose"
    @dragover="blockFileDrop"
    @drop="blockFileDrop"
    @closed="c.handleClosed()"
  >
    <!-- 第一步：输入 -->
    <section v-if="c.step.value === 'input'" class="composer-body" @paste="c.onPaste">
      <el-form label-position="top">
        <div v-if="c.form.value.prep_id && c.form.value.prep" class="prep-context-bar">
          <el-tag effect="plain">{{ c.form.value.prep.template_code }}</el-tag><strong>本次目标：{{ c.form.value.prep.goal }}</strong>
          <span>已关联准备卡</span><GlassButton variant="link" @click="c.form.value.prep_id = null; c.form.value.prep = null">解除关联</GlassButton>
          <GlassButton variant="link" @click="c.changePrep">换场景</GlassButton>
        </div>
        <el-form-item label="客户（可留空，AI 会从截图认）">
          <el-select
            v-model="c.form.value.customer_id" filterable remote clearable reserve-keyword
            :remote-method="c.searchCustomers" :loading="c.searching.value" placeholder="店名 / 编号 / 微信备注"
            :disabled="c.form.value.historical_only || !!c.form.value.source_task_id" class="full" @change="c.loadCustomerContext"
          >
            <template #empty>{{ c.searching.value ? '搜索中…' : c.customerSearchHint.value }}</template>
            <el-option v-for="opt in c.customerOptions.value" :key="opt.id" :value="opt.id" :label="opt.shop_name"
                       :disabled="!opt.writable">
              <span>{{ opt.shop_name }}</span>
              <span class="option-meta">{{ optionMeta(opt) }}</span>
            </el-option>
          </el-select>
          <p v-if="c.recordOnly.value" class="hint">可记录流失客户的沟通，客户归属和待办不变。</p>
          <GlassButton v-if="!c.form.value.historical_only && !c.form.value.source_task_id" variant="link" left-icon="Plus" class="prospect-btn" @click="prospectRef.open()">新客户，快速建档</GlassButton>
        </el-form-item>
        <div class="row-2">
          <el-form-item label="跟进日期">
            <el-date-picker v-model="c.form.value.followup_date" type="date" value-format="YYYY-MM-DD"
                            :disabled-date="isFuture" class="full" />
          </el-form-item>
          <el-form-item label="沟通方式">
            <el-select v-model="c.form.value.channel" clearable placeholder="可留空" class="full">
              <el-option v-for="v in c.dicts.domestic_followup_channel" :key="v" :value="v" :label="v" />
            </el-select>
          </el-form-item>
        </div>
        <div class="drop-zone" :class="{ 'is-dragging': dragDepth > 0 }"
             @dragenter="onDragEnter" @dragover="onDragOver" @dragleave="onDragLeave" @drop="onDrop">
          <el-form-item label="跟进内容">
            <el-input v-model="c.form.value.raw_text" type="textarea" :autosize="{ minRows: 5, maxRows: 12 }"
                      placeholder="记录沟通内容，也可粘贴或拖入微信截图" />
          </el-form-item>
          <el-form-item label="沟通截图" class="screenshot-field">
            <AppUpload :model-value="uploadedAttachments" :upload-fn="c.uploadAttachment"
                       accept="image/png,image/jpeg,image/webp" :max-size-mb="10" :limit="9"
                       multiple transfer :show-list="false" @paste.stop @drop.stop="dragDepth = 0">
              <GlassButton variant="outline" left-icon="Upload">选择截图</GlassButton>
            </AppUpload>
            <p class="hint">最多 9 张，每张不超过 10MB</p>
          </el-form-item>
          <div class="shots">
            <div v-for="a in c.attachments.value" :key="a.id || a.previewUrl" class="shot">
              <img v-if="a.previewUrl" :src="a.previewUrl" :alt="a.file_name">
              <span v-else class="shot-name">{{ a.file_name }}</span>
              <span v-if="a.uploading" class="shot-state">上传中</span>
              <button type="button" class="shot-remove" aria-label="移除截图" @click="c.removeAttachment(a)">
                <span class="shot-remove-dot" aria-hidden="true">×</span>
              </button>
            </div>
          </div>
          <el-form-item label="通话录音（可选）" class="recording-field">
            <FollowupRecordingPanel :recordings="c.recordings.value" editable :allow-organize="false"
                                    @uploaded="r => c.recordings.value.some(x => x.id === r.id) || c.recordings.value.push(r)"
                                    @update="rows => c.recordings.value = rows"
                                    @remove="r => c.recordings.value = c.recordings.value.filter(x => x.id !== r.id)" />
          </el-form-item>
        </div>
        <section v-if="c.openActionTasks.value.length" class="action-tasks">
          <h3>顺便完成 <span>该客户由我承办的行动待办</span></h3>
          <div v-for="task in c.openActionTasks.value" :key="task.id" class="action-task-row">
            <div><strong>{{ task.title }}</strong><p>{{ dueLabel(task) }}<template v-if="task.payload.done_criteria"> · 完成标准：{{ task.payload.done_criteria }}</template></p></div>
            <GlassButton variant="outline" link-tone="success" @click="actionDialogs.open('complete', task)">完成</GlassButton>
          </div>
        </section>
        <FollowupOutcomeFields :form="c.form.value" :dicts="c.dicts" :shareable="!c.form.value.historical_only && !c.restricted.value && !!c.form.value.customer_id"
                               :progress="!!c.form.value.responsibility_version" :stage="!c.form.value.historical_only && !c.restricted.value && !!c.form.value.responsibility_version" />
        <FollowupGuideFields :form="c.form.value" />
        <p v-if="c.form.value.historical_only" class="hint">填写今天以前的实际沟通日期，记录保存到客户历史。</p>
        <div v-if="!c.form.value.historical_only && !c.restricted.value" class="row-2">
          <el-form-item label="下次跟进（可选，填了就生成待办）">
            <el-date-picker v-model="c.form.value.next_date" type="date" value-format="YYYY-MM-DD" clearable
                            :disabled-date="beforeFollowup" class="full" />
          </el-form-item>
          <el-form-item label="方式">
            <el-select v-model="c.form.value.next_method" clearable class="full">
              <el-option v-for="v in c.dicts.domestic_followup_channel" :key="v" :value="v" :label="v" />
            </el-select>
          </el-form-item>
        </div>
        <FollowupPlanPurpose v-if="c.needsPlanPurpose.value" :form="c.form.value" :assignees="c.planAssignees.value" />
        <el-form-item v-if="c.form.value.next_date && !c.form.value.historical_only && !c.restricted.value" label="下次跟进内容">
          <el-input v-model="c.form.value.next_plan" maxlength="500" />
        </el-form-item>
      </el-form>
    </section>

    <!-- AI 整理中 -->
    <section v-else-if="c.step.value === 'parsing'" class="composer-body">
      <p class="parsing-tip">{{ c.attachments.value.length ? '正在识别截图并整理内容。' : 'AI 正在整理。' }}可以先关闭，稍后在「我的草稿」里继续。</p>
      <el-skeleton :rows="8" animated />
    </section>

    <!-- 第二步：核对 -->
    <section v-else class="composer-body">
      <el-alert v-if="c.aiFailed.value" type="warning" :closable="false" show-icon
                :title="c.attachments.value.length ? 'AI 未能完成整理。请参考下方保留的内容，手动填写。' : 'AI 未能完成整理。请参考下方保留的原文，手动填写。'" />
      <details v-if="c.form.value.raw_text" class="ocr-box" open>
        <summary>原文</summary>
        <pre>{{ c.form.value.raw_text }}</pre>
      </details>
      <FollowupAttachmentPreview v-if="c.visible.value && c.attachments.value.length" :attachments="c.attachments.value" show-recognition />
      <FollowupRecordingPanel v-if="c.visible.value && c.recordings.value.length" :recordings="c.recordings.value"
                              @update="rows => c.recordings.value = rows" />
      <el-form label-position="top">
        <div v-if="c.form.value.prep_id && c.form.value.prep" class="prep-context-bar">
          <el-tag effect="plain">{{ c.form.value.prep.template_code }}</el-tag><strong>本次目标：{{ c.form.value.prep.goal }}</strong>
          <span>已关联准备卡</span><GlassButton variant="link" @click="c.form.value.prep_id = null; c.form.value.prep = null">解除关联</GlassButton>
        </div>
        <el-form-item label="客户">
          <el-select v-model="c.form.value.customer_id" filterable remote clearable :remote-method="c.searchCustomers"
                     placeholder="店名 / 编号 / 微信备注"
                     :loading="c.searching.value" :disabled="!!c.form.value.source_task_id" class="full" @change="c.loadCustomerContext">
            <template #empty>{{ c.searching.value ? '搜索中…' : c.customerSearchHint.value }}</template>
            <el-option v-for="opt in c.customerOptions.value" :key="opt.id" :value="opt.id" :label="opt.shop_name"
                       :disabled="!opt.writable">
              <span>{{ opt.shop_name }}</span>
              <span class="option-meta">{{ optionMeta(opt) }}</span>
            </el-option>
          </el-select>
          <p v-if="c.recordOnly.value" class="hint">可记录流失客户的沟通，客户归属和待办不变。</p>
          <p v-if="!c.customerWritable.value" class="hint hint-danger">这个客户不归你负责，不能记录跟进，请换一个客户</p>
          <p v-if="c.form.value.customerConfidence" class="hint">AI 匹配，置信度 {{ Math.round(c.form.value.customerConfidence * 100) }}%，请确认</p>
        </el-form-item>
        <div class="row-2">
          <el-form-item label="跟进日期">
            <el-date-picker v-model="c.form.value.followup_date" type="date" value-format="YYYY-MM-DD"
                            :disabled-date="isFuture" class="full" />
          </el-form-item>
          <el-form-item label="沟通方式">
            <el-select v-model="c.form.value.channel" clearable class="full">
              <el-option v-for="v in c.dicts.domestic_followup_channel" :key="v" :value="v" :label="v" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item label="一句话摘要">
          <el-input v-model="c.form.value.summary" maxlength="500" />
        </el-form-item>
        <FollowupOutcomeFields :form="c.form.value" :dicts="c.dicts" :shareable="!c.restricted.value"
                               :progress="!!c.form.value.responsibility_version" :stage="!c.restricted.value && !!c.form.value.responsibility_version" />

        <FollowupFactGroups v-model:contents="c.form.value.contents" v-model:questions="c.form.value.questionsToSalesperson"
                            v-model:next-steps="c.form.value.nextSteps" @add="c.addRow('contents', 'content')" />
        <FollowupItemList title="异常" kind="issue" :rows="c.form.value.issues"
                          :categories="c.dicts.domestic_followup_category" :record-only="c.recordOnly.value" @add="c.addRow('issues', 'issue')" />
        <FollowupItemList title="意见建议" kind="suggestion" :rows="c.form.value.suggestions"
                          :categories="c.dicts.domestic_followup_category" :record-only="c.recordOnly.value" @add="c.addRow('suggestions', 'suggestion')" />

        <el-form-item label="客户状态变化">
          <el-check-tag v-for="v in c.dicts.domestic_followup_state_change" :key="v" class="state-tag"
                        :checked="c.form.value.state_changes.includes(v)" @change="toggleState(v)">{{ v }}</el-check-tag>
        </el-form-item>

        <FollowupNextSteps v-if="!c.form.value.historical_only && !c.restricted.value && (c.form.value.nextSteps.length || (!c.form.value.next_date && !c.form.value.next_plan))"
                           v-model="c.form.value.nextSteps" v-model:disposition="c.form.value.disposition"
                           v-model:disposition-note="c.form.value.disposition_note"
                           :has-responsibility="!!c.form.value.responsibility_version" :assignees="c.planAssignees.value"
                           :channels="c.dicts.domestic_followup_channel" />
        <div v-if="!c.restricted.value && !c.form.value.nextSteps.length && (c.form.value.next_date || c.form.value.next_plan)" class="row-2">
          <el-form-item label="下次跟进日期">
            <el-date-picker v-model="c.form.value.next_date" type="date" value-format="YYYY-MM-DD" clearable
                            :disabled-date="beforeFollowup" class="full" />
          </el-form-item>
          <el-form-item label="方式">
            <el-select v-model="c.form.value.next_method" clearable class="full">
              <el-option v-for="v in c.dicts.domestic_followup_channel" :key="v" :value="v" :label="v" />
            </el-select>
          </el-form-item>
        </div>
        <FollowupPlanPurpose v-if="c.needsPlanPurpose.value" :form="c.form.value" :assignees="c.planAssignees.value" />
        <p v-if="c.form.value.next_date && !c.restricted.value && !c.form.value.nextSteps.length" class="hint">
          {{ weekdayLabel(c.form.value.next_date) }}<template v-if="c.form.value.nextExpression"> · 依据：原话「{{ c.form.value.nextExpression }}」</template>
        </p>
        <p v-if="basisHint && !c.restricted.value && !c.form.value.nextSteps.length" class="hint hint-warn">{{ basisHint }}</p>
        <el-form-item v-if="!c.restricted.value && !c.form.value.nextSteps.length && (c.form.value.next_date || c.form.value.next_plan)" label="下次跟进内容">
          <el-input v-model="c.form.value.next_plan" maxlength="500" placeholder="留空则不生成待办" />
        </el-form-item>

        <section v-if="c.openActionTasks.value.length" class="action-tasks">
          <h3>顺便完成 <span>行动待办只能手动完成，并填写说明</span></h3>
          <div v-for="task in c.openActionTasks.value" :key="task.id" class="action-task-row">
            <div><strong>{{ task.title }}</strong><p>{{ dueLabel(task) }}<template v-if="task.payload.done_criteria"> · 完成标准：{{ task.payload.done_criteria }}</template></p></div>
            <GlassButton variant="outline" link-tone="success" @click="actionDialogs.open('complete', task)">完成</GlassButton>
          </div>
        </section>
        <el-form-item v-if="c.openTasks.value.length" label="本客户未完成的待办（勾选＝本次一并完成）">
          <el-checkbox-group v-model="c.form.value.closeTaskIds" class="stack">
            <el-checkbox v-for="t in c.openTasks.value" :key="t.id" :value="t.id">{{ t.title }}（{{ dueLabel(t) }}）</el-checkbox>
          </el-checkbox-group>
        </el-form-item>
        <el-form-item v-if="c.openItems.value.length" label="未结的异常 / 意见">
          <div v-for="item in c.openItems.value" :key="item.id" class="open-item">
            <el-checkbox :model-value="isResolved(item)" @change="v => c.toggleResolved(item, v)">
              {{ item.category }}：{{ item.text }}
            </el-checkbox>
            <el-input v-if="isResolved(item)" v-model="resolvedRow(item).resolution" placeholder="怎么解决的（可选）" />
          </div>
        </el-form-item>

        <el-alert v-if="c.form.value.unreadable.length" type="warning" :closable="false" title="AI 没读到的内容">
          <ul class="plain-list"><li v-for="u in c.form.value.unreadable" :key="u">{{ u }}</li></ul>
        </el-alert>
      </el-form>
    </section>

    <template #footer>
      <p v-if="c.step.value === 'review' && c.saveBlocker.value" class="hint hint-warn save-blocker" role="status">{{ c.saveBlocker.value }}</p>
      <div class="dialog-footer composer-footer">
        <template v-if="c.step.value === 'input'">
          <GlassButton :disabled="!c.canSubmit.value || !c.canSave.value" :loading="c.saving.value" @click="c.saveDirect">直接保存</GlassButton>
          <GlassButton v-if="!c.form.value.historical_only" variant="primary" left-icon="MagicStick" :disabled="!c.canSubmit.value || !c.customerWritable.value" :loading="c.saving.value" @click="c.startAi">AI 整理</GlassButton>
        </template>
        <template v-else-if="c.step.value === 'review'">
          <GlassButton variant="link" @click="discardWithConfirm">作废草稿</GlassButton>
          <GlassButton variant="primary" :loading="c.saving.value" :disabled="!c.canSave.value" @click="c.confirm">确认保存</GlassButton>
        </template>
        <GlassButton v-else @click="c.close()">稍后再看</GlassButton>
      </div>
    </template>
  </el-drawer>
  <QuickProspectDialog ref="prospectRef" @created="c.selectProspect" @existing="c.selectProspect" />
  <FollowupActionDialogs ref="actionDialogs" @saved="c.loadCustomerContext(c.form.value.customer_id)" />
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import GlassButton from '@/components/GlassButton.vue'
import AppUpload from '@/components/AppUpload.vue'
import FollowupRecordingPanel from './FollowupRecordingPanel.vue'
import { currentBeijingDate, formatCalendarDate } from '@/utils/datetime'
import { confirmAction, isFeedbackCancelled } from '@/utils/feedback'
import { nextBasisHint, taskDueLabel, weekdayLabel } from '../followupDraft'
import FollowupItemList from './FollowupItemList.vue'
import FollowupAttachmentPreview from './FollowupAttachmentPreview.vue'
import FollowupOutcomeFields from './FollowupOutcomeFields.vue'
import FollowupNextSteps from './FollowupNextSteps.vue'
import FollowupGuideFields from './FollowupGuideFields.vue'
import FollowupFactGroups from './FollowupFactGroups.vue'
import FollowupActionDialogs from './FollowupActionDialogs.vue'
import FollowupPlanPurpose from './FollowupPlanPurpose.vue'
import QuickProspectDialog from './QuickProspectDialog.vue'

const props = defineProps({ composer: { type: Object, required: true } })
const c = props.composer
const prospectRef = ref(null)
const actionDialogs = ref(null)
// AppUpload 单独计算在途数量，传入已完成项避免重复占用名额；附件状态仍由 composer 管理。
const uploadedAttachments = computed(() => c.attachments.value.filter(a => !a.uploading))

const media = window.matchMedia('(max-width: 768px)')
const isMobile = ref(media.matches)
const syncMedia = e => { isMobile.value = e.matches }
onMounted(() => media.addEventListener('change', syncMedia))
onBeforeUnmount(() => media.removeEventListener('change', syncMedia))

// 日期选择器的 Date 是日历标签，不做时区换算（utils/datetime.js 的约定）；「今天」每次现取，页面开过午夜也对
const isFuture = d => formatCalendarDate(d) > currentBeijingDate()
// 下次跟进不能早于本次跟进日期（后端同样校验，这里提前挡住）
const beforeFollowup = d => Boolean(c.form.value.followup_date) && formatCalendarDate(d) < c.form.value.followup_date
const basisHint = computed(() => nextBasisHint(c.form.value))
const dueLabel = t => taskDueLabel(t, currentBeijingDate())
const isResolved = item => c.form.value.resolvedItems.some(r => r.item_id === item.id)
const resolvedRow = item => c.form.value.resolvedItems.find(r => r.item_id === item.id)

function optionMeta(opt) {
  if (opt.record_only) return '流失 · 可记跟进'
  if (opt.writable === false) return `当前跟进人 ${opt.assignee_name || opt.owner_name || '待分配'} · 请在客户总览查看协作操作`
  return opt.matched_alias ? `别名：${opt.matched_alias}` : (opt.owner_name || '')
}

// 拖拽截图：dragenter/leave 在子元素间来回触发，用深度计数判断是否还在区域内
const dragDepth = ref(0)
const hasFiles = event => Array.from(event.dataTransfer?.types || []).includes('Files')
function onDragEnter(event) {
  if (!hasFiles(event)) return
  event.preventDefault()
  dragDepth.value += 1
}
function onDragOver(event) {
  if (hasFiles(event)) event.preventDefault()  // 不阻止默认就收不到 drop，浏览器会直接打开图片
}
function onDragLeave(event) {
  if (hasFiles(event)) dragDepth.value = Math.max(dragDepth.value - 1, 0)
}
function onDrop(event) {
  if (!hasFiles(event)) return
  event.preventDefault()
  dragDepth.value = 0
  c.onDrop(event)
}

// 抽屉任何位置松手放图都不让浏览器在当前页打开图片（会丢掉正在写的内容）；真正添加只在 drop-zone 里
function blockFileDrop(event) {
  if (hasFiles(event)) event.preventDefault()
}

function toggleState(value) {
  const list = c.form.value.state_changes
  c.form.value.state_changes = list.includes(value) ? list.filter(v => v !== value) : [...list, value]
}

async function beforeClose(done) {
  const step = c.step.value
  const dirty = step === 'input' && (c.form.value.raw_text.trim() || c.attachments.value.length || c.recordings.value.length)
  if (!dirty && !(step === 'review' && c.reviewDirty())) return done()
  try {
    if (step === 'review') await confirmAction('改动还没保存，草稿会保留在『我的草稿』，确定关闭？', '关闭核对')
    else await confirmAction('写的内容还没保存，关掉就没了。', '放弃这条跟进？')
    done()
  } catch (e) { if (!isFeedbackCancelled(e)) throw e }
}

async function discardWithConfirm() {
  try {
    await confirmAction('作废后这份草稿不会进入客户记录，原文和截图保留 7 天。', '作废草稿')
    await c.discard()
  } catch (e) { if (!isFeedbackCancelled(e)) throw e }
}
</script>

<style scoped>
.composer-body { display: flex; flex-direction: column; gap: 12px; }
.prep-context-bar { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; padding: 10px 12px; border-radius: var(--radius-md); background: var(--tag-neutral-bg); }
.prep-context-bar > span { color: var(--text-secondary); font-size: 12px; }
.full { width: 100%; }
.row-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.option-meta { float: right; color: var(--text-secondary); font-size: 12px; }
.prospect-btn { margin-top: 4px; }
.hint { margin: 4px 0 0; font-size: 12px; color: var(--text-secondary); }
.hint-warn { color: var(--color-warning-text); }
.hint-danger { color: var(--color-danger); }
.drop-zone { display: flex; flex-direction: column; gap: 8px; margin: -6px; padding: 6px; border: 1px dashed transparent; border-radius: var(--radius-sm, 6px); transition: border-color 150ms ease; }
.drop-zone.is-dragging { border-color: var(--color-primary); }
.shots { display: flex; flex-wrap: wrap; gap: 8px; }
.shot { position: relative; width: 72px; height: 96px; border-radius: var(--radius-sm, 6px); overflow: hidden; border: 1px solid var(--border-color); background: var(--tag-neutral-bg); }
.shot img { width: 100%; height: 100%; object-fit: cover; }
.shot-state { position: absolute; inset: auto 0 0; padding: 2px; font-size: 11px; text-align: center; color: var(--text-on-dark); background: var(--overlay-scrim); }
/* 热区 32×32（手机 44×44），视觉圆点保持 20px，贴右上角 */
.shot-remove { position: absolute; top: 0; right: 0; display: flex; align-items: flex-start; justify-content: flex-end; width: 32px; height: 32px; padding: 2px; border: 0; background: transparent; cursor: pointer; }
.shot-remove-dot { display: flex; align-items: center; justify-content: center; width: 20px; height: 20px; border-radius: 50%; color: var(--text-on-dark); background: var(--overlay-scrim); transition: transform 160ms var(--ease-out-strong); }
.shot-remove:active .shot-remove-dot { transform: scale(0.95); }
.shot-name { display: block; padding: 6px; font-size: 11px; word-break: break-all; color: var(--text-secondary); }
.screenshot-field { margin-bottom: 0; }
.parsing-tip { margin: 0 0 12px; color: var(--text-secondary); }
.state-tag { margin: 0 6px 6px 0; }
.stack { display: flex; flex-direction: column; align-items: flex-start; }
.open-item { display: flex; flex-direction: column; gap: 4px; width: 100%; margin-bottom: 6px; }
.plain-list { margin: 4px 0 0; padding-left: 18px; }
.ocr-box pre { white-space: pre-wrap; font-size: 12px; background: var(--tag-neutral-bg); padding: 8px; border-radius: var(--radius-sm, 6px); }
.composer-footer { display: flex; justify-content: flex-end; gap: 8px; }
.save-blocker { margin: 0 0 8px; text-align: end; }
.action-tasks { display: flex; flex-direction: column; gap: 8px; }
.action-tasks h3 { margin: 0; font-size: 14px; }
.action-tasks h3 span { margin-left: 6px; color: var(--text-secondary); font-size: 12px; font-weight: 400; }
.action-task-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 12px; border: 1px solid var(--border-color); border-radius: var(--radius-sm); }
.action-task-row strong { font-size: 13px; }
.action-task-row p { margin: 4px 0 0; color: var(--text-secondary); font-size: 12px; }
@media (max-width: 768px) {
  .row-2 { grid-template-columns: 1fr; }
  .composer-footer { position: sticky; bottom: 0; }
  .composer-footer :deep(button) { flex: 1; min-height: 44px; }
  .shot-remove { width: 44px; height: 44px; }
}
</style>
