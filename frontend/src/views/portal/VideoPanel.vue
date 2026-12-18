<script setup>
import { computed, onBeforeUnmount, onDeactivated, ref, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { Delete, Link, Search, VideoPlay } from '@element-plus/icons-vue'
import { portalAdminApi } from '@/api/portal'
import ListPageStatus from '@/components/ListPageStatus.vue'
import TableTools from '@/components/TableTools.vue'
import { useListPage } from '@/composables/useListPage'
import { useTableView } from '@/composables/useTableView'
import { isAccessDenied } from '@/utils/errors'
import { msgSuccessText, msgWarning } from '@/utils/feedback'
import { statusDictionary } from '@/utils/status'
import { gradeLabels, isAccessory } from './familyConfiguration.mjs'
import {
  canBindVideos, groupVideoPreview, selectedChanges, videoBindBody, videoBindSummary, videoPreviewBody,
} from './colorVideos.mjs'

const props = defineProps({ families: { type: Array, required: true }, fullscreen: Boolean })
defineEmits(['fullscreen'])
const hairFamilies = computed(() => props.families.filter(family => family.status === 'enabled' && !isAccessory(family)))
const availability = statusDictionary([[true, '缺视频', 'warning'], [false, '有视频', 'success']])
const bindingStatus = statusDictionary([['enabled', '启用', 'success'], ['disabled', '停用'], ['unbound', '未绑定']])
const columns = [
  { key: 'family', label: '产品族' }, { key: 'grade', label: '档次' }, { key: 'color', label: '色号' },
  { key: 'video', label: '视频' }, { key: 'source', label: '视频来源' }, { key: 'status', label: '状态' },
]
const { density, densityClass, visibleKeys } = useTableView('portal-color-videos', columns)
const {
  list, loading, error, errorMessage, hasData, isEmpty, searchForm, appliedSearchForm, hasPendingSearch,
  handleSearch, handleReset, fetchList,
} = useListPage((params, { signal }) => portalAdminApi.colorVideos(params, signal), {
  searchForm: { family_code: '', grade: '', missing_only: false },
})
const filtered = computed(() => Object.values(appliedSearchForm.value).some(Boolean))
const denied = computed(() => isAccessDenied(error.value))
watch(denied, value => { if (value) list.value = [] })
const targetName = row => `${row.family_name} · ${gradeLabels[row.grade]} · ${row.color_code}`
const sourceName = row => !row.shot_grade ? '—' : row.borrowed ? `借用 ${gradeLabels[row.shot_grade]}` : '本档次'
const borrowedVersions = computed(() => new Map(list.value.filter(row => row.borrowed).map(row => [row.public_id, row.row_version])))
const previewSource = row => row.action === 'update' && !row.borrowed && borrowedVersions.value.get(row.public_id) === row.expected_version
  ? '借用改为本档次' : sourceName(row)

const player = ref(null), videoUrl = ref(''), videoError = ref('')
let videoController
function closePlayer() {
  videoController?.abort()
  if (videoUrl.value) URL.revokeObjectURL(videoUrl.value)
  videoUrl.value = ''
  videoError.value = ''
  player.value = null
}
async function play(row) {
  closePlayer()
  player.value = row
  videoController = new AbortController()
  const { signal } = videoController
  try {
    const blob = await portalAdminApi.previewVideo(row.video_asset_id, signal)
    if (signal.aborted) return
    if (!(blob instanceof Blob) || blob.type !== 'video/mp4' || !blob.size) throw new Error('Invalid video response')
    videoUrl.value = URL.createObjectURL(blob)
  } catch (e) {
    if (!signal.aborted) videoError.value = isAccessDenied(e) ? '没有查看视频的权限。' : '视频暂时无法读取，请关闭后重试。'
  }
}

const batchOpen = ref(false), removing = ref(null), saving = ref(false)
const productCode = ref(''), reason = ref(''), dialogError = ref('')
const previewing = ref(false), groups = ref(null)
const groupLabels = { create: '新建', update: '更新', unchanged: '不变' }
const selectedCount = computed(() => selectedChanges(groups.value).length)
const canConfirm = computed(() => !previewing.value && !saving.value && canBindVideos(groups.value, reason.value))
let previewController, disposed = false
function resetPreview() {
  previewController?.abort()
  previewing.value = false
  groups.value = null
  reason.value = ''
  dialogError.value = ''
}
function closeEditor() {
  resetPreview()
  batchOpen.value = false
  removing.value = null
  productCode.value = ''
}
async function preview() {
  if (saving.value || previewing.value) return
  resetPreview()
  let body
  try { body = videoPreviewBody(productCode.value) }
  catch (e) { dialogError.value = e.message; return }
  previewController = new AbortController()
  const { signal } = previewController
  previewing.value = true
  try {
    const data = await portalAdminApi.previewColorVideos(body, signal)
    if (!signal.aborted) groups.value = groupVideoPreview(data)
  } catch (e) {
    if (!signal.aborted) dialogError.value = e?.response?.data?.message || '预览失败，请重试。'
  } finally {
    if (!signal.aborted) previewing.value = false
  }
}

async function save() {
  const row = removing.value
  if (saving.value || !reason.value.trim() || (!row && !canConfirm.value)) return
  saving.value = true
  dialogError.value = ''
  try {
    let notice
    if (row) {
      await portalAdminApi.unbindColorVideo(row.public_id, reason.value.trim(), row.row_version)
      notice = '已解绑商品视频'
    } else {
      const result = await portalAdminApi.bindColorVideos(videoBindBody(groups.value, reason.value))
      notice = videoBindSummary(result)
    }
    if (disposed) return
    closeEditor()
    msgSuccessText(notice)
    await fetchList()
  } catch (e) {
    if (disposed) return
    if (e?.response?.status === 409) {
      if (row) {
        closeEditor()
        msgWarning('绑定已变化，正在刷新列表，请核对后再解绑。')
        await fetchList()
      } else {
        resetPreview()
        dialogError.value = '绑定或素材已变化，请重新预览。'
      }
    } else {
      dialogError.value = e?.response?.data?.message || '操作失败，请刷新列表后重试。'
    }
  } finally {
    saving.value = false
  }
}
function closeDialogs() {
  closePlayer()
  closeEditor()
}
onBeforeRouteLeave(() => !saving.value)
onDeactivated(closeDialogs)
onBeforeUnmount(() => {
  disposed = true
  closeDialogs()
})
</script>

<template>
  <FilterBar label="商品视频筛选" :loading="loading" :pending="hasPendingSearch" @search="handleSearch" @reset="handleReset">
    <el-select v-model="searchForm.family_code" aria-label="产品族" placeholder="全部产品族" clearable class="filter-w-md">
      <el-option v-for="family in hairFamilies" :key="family.code" :label="family.display_name" :value="family.code" />
    </el-select>
    <el-select v-model="searchForm.grade" aria-label="档次" placeholder="全部档次" clearable class="filter-w-md">
      <el-option v-for="(label, grade) in gradeLabels" :key="grade" :label="label" :value="grade" />
    </el-select>
    <el-checkbox v-model="searchForm.missing_only">只看缺视频</el-checkbox>
  </FilterBar>
  <div class="action-bar">
    <div v-permission="'portal_site:admin'">
      <GlassButton v-permission="'asset:admin'" :left-icon="Link" variant="primary" :disabled="saving || denied" @click="batchOpen = true">按文件名批量绑定</GlassButton>
    </div>
    <TableTools v-model:visible-keys="visibleKeys" v-model:density="density" :columns="columns"
      :fullscreen="fullscreen" :loading="loading" @refresh="fetchList" @fullscreen="$emit('fullscreen')" />
  </div>
  <ListPageStatus :error="denied ? '查看商品视频需要同时拥有门户站点和素材管理权限。' : errorMessage"
    :has-data="hasData" :paged="false" @retry="fetchList" />
  <el-table v-loading="loading" :data="list" border class="list-table" :class="densityClass" v-sticky-scrollbar>
    <template #empty>
      <el-empty v-if="isEmpty" :image-size="96" :description="filtered ? '没有符合条件的色号' : '暂无已发布的头发商品色号'">
        <GlassButton v-if="filtered" left-icon="RefreshLeft" @click="handleReset">重置筛选</GlassButton>
      </el-empty>
    </template>
    <el-table-column v-if="visibleKeys.includes('family')" prop="family_name" label="产品族" min-width="180" max-width="280" show-overflow-tooltip />
    <el-table-column v-if="visibleKeys.includes('grade')" label="档次" min-width="190" max-width="240" :sort-by="row => gradeLabels[row.grade]" show-overflow-tooltip>
      <template #default="{ row }">{{ gradeLabels[row.grade] }}</template>
    </el-table-column>
    <el-table-column v-if="visibleKeys.includes('color')" prop="color_code" label="色号" min-width="120" max-width="180" show-overflow-tooltip />
    <el-table-column v-if="visibleKeys.includes('video')" label="视频" min-width="110" max-width="150" :sort-by="row => Number(row.missing)">
      <template #default="{ row }"><StatusBadge :value="row.missing" :dictionary="availability" /></template>
    </el-table-column>
    <el-table-column v-if="visibleKeys.includes('source')" label="视频来源" min-width="220" max-width="270" :sort-by="sourceName" show-overflow-tooltip>
      <template #default="{ row }">{{ sourceName(row) }}</template>
    </el-table-column>
    <el-table-column v-if="visibleKeys.includes('status')" label="状态" prop="status" min-width="110" max-width="150">
      <template #default="{ row }"><StatusBadge :value="row.status || 'unbound'" :dictionary="bindingStatus" /></template>
    </el-table-column>
    <el-table-column label="操作" min-width="180" max-width="220" fixed="right" class-name="table-action-column" :sortable="false">
      <template #default="{ row }">
        <div v-if="row.public_id" v-permission="'portal_site:admin'" class="table-actions">
          <GlassButton v-if="row.video_asset_id" v-permission="'asset:admin'" variant="link" :left-icon="VideoPlay" @click="play(row)">看视频</GlassButton>
          <GlassButton v-permission="'asset:admin'" variant="link" link-tone="danger" :left-icon="Delete" :disabled="loading || saving || !!error" @click="removing = row">解绑</GlassButton>
        </div>
      </template>
    </el-table-column>
  </el-table>

  <el-dialog v-if="batchOpen" :model-value="true" title="按文件名批量绑定" class="portal-video-batch" width="760px"
    append-to-body :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @update:model-value="closeEditor">
    <el-form label-position="top" :disabled="saving" @submit.prevent>
      <el-form-item label="产品代码">
        <div v-permission="'portal_site:admin'" class="preview-search">
          <el-input v-model="productCode" aria-label="产品代码" placeholder="如 genius_weft，留空预览全部" maxlength="32" clearable @input="resetPreview" @keyup.enter="preview" />
          <GlassButton v-permission="'asset:admin'" :left-icon="Search" :loading="previewing" :disabled="saving" @click="preview">预览</GlassButton>
        </div>
      </el-form-item>
      <el-alert v-if="dialogError" :title="dialogError" type="error" :closable="false" show-icon />
      <template v-if="groups">
        <section v-if="groups.conflicts.length" class="preview-group">
          <h3>对不上（{{ groups.conflicts.length }}）</h3>
          <el-alert title="请先处理以下文件，或按产品代码缩小范围后重新预览。" type="warning" :closable="false" show-icon />
          <ul>
            <li v-for="(conflict, index) in groups.conflicts" :key="index">
              <div>{{ conflict.file_name }}<p>{{ conflict.reason }}</p></div>
            </li>
          </ul>
        </section>
        <template v-for="(label, action) in groupLabels" :key="action">
          <section v-if="groups[action].length" class="preview-group">
            <h3>{{ label }}（{{ groups[action].length }}）</h3>
            <ul>
              <li v-for="row in groups[action]" :key="[row.family_public_id, row.grade, row.color_key].join(':')">
                <el-checkbox v-if="action !== 'unchanged'" v-model="row.selected" :aria-label="targetName(row)" />
                <div class="preview-target">
                  {{ targetName(row) }}
                  <p>{{ row.file_name }} · {{ previewSource(row) }}</p>
                </div>
                <div v-permission="'portal_site:admin'">
                  <GlassButton v-permission="'asset:admin'" variant="link" :left-icon="VideoPlay" :disabled="saving" @click="play(row)">看视频</GlassButton>
                </div>
              </li>
            </ul>
          </section>
        </template>
        <el-empty v-if="!groups.create.length && !groups.update.length && !groups.unchanged.length && !groups.conflicts.length"
          :image-size="72" description="没有匹配的视频，请核对产品代码和素材文件名。" />
        <el-form-item v-if="groups.create.length || groups.update.length" label="操作原因" required>
          <el-input v-model="reason" aria-label="操作原因" maxlength="500" />
        </el-form-item>
      </template>
    </el-form>
    <template #footer>
      <div v-permission="'portal_site:admin'" class="dialog-footer">
        <span v-if="groups" class="selection-count">已选 {{ selectedCount }} 条{{ selectedCount > 500 ? '，每次最多绑定 500 条' : '' }}</span>
        <GlassButton variant="ghost" :disabled="saving" @click="closeEditor">取消</GlassButton>
        <GlassButton v-permission="'asset:admin'" variant="primary" :loading="saving" :disabled="!canConfirm" @click="save">确认绑定</GlassButton>
      </div>
    </template>
  </el-dialog>

  <el-dialog v-if="removing" :model-value="true" title="解绑商品视频" class="portal-video-unbind" width="480px"
    append-to-body :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @update:model-value="closeEditor">
    <p class="target-name">{{ targetName(removing) }}</p>
    <el-alert v-if="dialogError" :title="dialogError" type="error" :closable="false" show-icon />
    <el-form label-position="top" :disabled="saving" @submit.prevent>
      <el-form-item label="解绑原因" required>
        <el-input v-model="reason" aria-label="解绑原因" maxlength="500" />
      </el-form-item>
    </el-form>
    <template #footer>
      <div v-permission="'portal_site:admin'" class="dialog-footer">
        <GlassButton variant="ghost" :disabled="saving" @click="closeEditor">取消</GlassButton>
        <GlassButton v-permission="'asset:admin'" variant="danger" :loading="saving" :disabled="!reason.trim()" @click="save">确认解绑</GlassButton>
      </div>
    </template>
  </el-dialog>

  <el-dialog v-if="player" :model-value="true" title="看视频" class="portal-video-player" width="640px" append-to-body @update:model-value="closePlayer">
    <p class="target-name">{{ targetName(player) }}</p>
    <el-alert v-if="videoError" :title="videoError" type="error" :closable="false" show-icon />
    <video v-else-if="videoUrl" :src="videoUrl" :aria-label="targetName(player)" controls playsinline autoplay muted />
    <p v-else role="status">正在读取视频…</p>
    <template #footer><GlassButton @click="closePlayer">关闭</GlassButton></template>
  </el-dialog>
</template>

<style scoped>
.preview-search { display: flex; gap: 10px; width: 100%; }
.preview-search .el-input { flex: 1; min-width: 0; }
.preview-group, .target-name { margin: 0 0 16px; overflow-wrap: anywhere; }
.preview-group h3 { margin: 0 0 8px; font-size: 15px; color: var(--text-primary); }
.preview-group ul { list-style: none; margin: 0; padding: 0; }
.preview-group li { display: flex; align-items: center; gap: 10px; padding: 8px 0; }
.preview-group p { color: var(--text-secondary); font-size: 13px; margin: 4px 0 0; }
.preview-target { flex: 1; min-width: 0; }
.selection-count { align-self: center; color: var(--text-secondary); }
.el-alert { margin-bottom: 12px; }
video { display: block; width: 100%; max-height: 60dvh; }
</style>
