<template>
  <section ref="section" class="report-achievement" aria-labelledby="report-achievement-title">
    <div class="report-achievement-etching" aria-hidden="true"></div>
    <div class="report-achievement-content">
      <div class="report-achievement-label"><span :class="{ 'has-arrived': visible }" aria-hidden="true">✓</span>本期成果</div>
      <h2 id="report-achievement-title">{{ title }}</h2>
      <p>完成率 {{ rate }} · {{ boardTargetText(highlight.metric, highlight) }}</p>
      <button type="button" class="report-achievement-link" aria-haspopup="dialog" @click="openShare">
        预览成果卡 <i class="report-board-chevron" aria-hidden="true"></i>
      </button>
    </div>
    <strong class="report-achievement-value">{{ result }}</strong>
  </section>

  <dialog ref="dialog" class="report-board-dialog report-achievement-dialog" aria-labelledby="report-share-title" @click.self="dialog.close()">
    <div class="report-achievement-dialog-content">
      <header class="report-board-section-head">
        <h2 id="report-share-title">成果分享卡</h2>
        <button type="button" class="report-board-close" aria-label="关闭成果卡" autofocus @click="dialog.close()">×</button>
      </header>
      <div ref="shareCard" class="report-achievement-art">
        <div class="report-achievement-etching" aria-hidden="true"></div>
        <img ref="shareLogo" :src="logo" width="86" height="31" alt="LeShine" />
        <p>{{ periodLabel }} · {{ scopeName }}</p>
        <p v-if="asOf" class="report-achievement-cutoff">截至 {{ asOf }}</p>
        <h3>{{ title }}</h3>
        <strong>{{ rate }}</strong>
        <p>完成 {{ actual }} · {{ target }}</p>
        <p v-if="highlight.gap > 0">超出目标 {{ difference }}</p>
      </div>
      <div class="report-achievement-actions">
        <button class="report-achievement-save" type="button" :disabled="saving" @click="saveImage">{{ saving ? '正在生成…' : '保存图片' }}</button>
        <output aria-live="polite">{{ feedback }}</output>
      </div>
    </div>
  </dialog>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { downloadBlob } from '@/utils/download.js'
import { metricMeta } from '../helpers.js'
import { boardMetricValue, boardRate, boardTargetText } from '../reportBoardState.js'

const props = defineProps({
  highlight: { type: Object, required: true },
  periodLabel: { type: String, required: true },
  asOf: { type: String, default: '' },
  scopeName: { type: String, required: true },
  logo: { type: String, required: true },
})

const section = ref(null)
const dialog = ref(null)
const shareCard = ref(null)
const shareLogo = ref(null)
const visible = ref(false)
const saving = ref(false)
const feedback = ref('')
let observer

const title = computed(() => metricMeta(props.highlight.metric).name + (props.highlight.gap > 0 ? '超额达标' : '已达标'))
const rate = computed(() => boardRate(props.highlight.rate))
const actual = computed(() => boardMetricValue(props.highlight.metric, props.highlight.achieved, { compact: true }))
const target = computed(() => boardTargetText(props.highlight.metric, props.highlight))
const difference = computed(() => boardMetricValue(props.highlight.metric, props.highlight.gap, { compact: true }))
const result = computed(() => props.highlight.gap > 0 ? '+' + difference.value : rate.value)

onMounted(() => {
  if (!('IntersectionObserver' in window) || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  observer = new IntersectionObserver(entries => {
    if (!entries.some(entry => entry.isIntersecting)) return
    visible.value = true
    observer.disconnect()
  }, { threshold: .55 })
  observer.observe(section.value)
})
onBeforeUnmount(() => observer?.disconnect())

function openShare() {
  feedback.value = ''
  dialog.value.showModal()
}

async function saveImage() {
  saving.value = true
  feedback.value = ''
  try {
    await shareLogo.value.decode()
    if (!dialog.value?.open) return
    const palette = getComputedStyle(shareCard.value)
    const canvas = document.createElement('canvas')
    canvas.width = 900
    canvas.height = 640
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('Canvas unavailable')
    ctx.fillStyle = palette.getPropertyValue('--rb-night')
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.strokeStyle = palette.getPropertyValue('--rb-champagne')
    ctx.globalAlpha = .25
    ctx.lineWidth = 2
    for (const radius of [65, 98, 131, 164, 197, 230]) {
      ctx.beginPath()
      ctx.arc(823, 45, radius, 0, Math.PI * 2)
      ctx.stroke()
    }
    ctx.globalAlpha = 1
    ctx.drawImage(shareLogo.value, 60, 46, 158, 56)
    const font = palette.getPropertyValue('--rb-font').trim()
    ctx.fillStyle = palette.getPropertyValue('--rb-on-night')
    ctx.font = '28px ' + font
    ctx.fillText(props.periodLabel + ' · ' + props.scopeName, 60, 154, 780)
    if (props.asOf) {
      ctx.font = '23px ' + font
      ctx.fillText('截至 ' + props.asOf, 60, 190, 780)
    }
    ctx.font = '600 40px ' + font
    ctx.fillText(title.value, 60, 253, 780)
    ctx.fillStyle = palette.getPropertyValue('--rb-champagne')
    ctx.font = '650 140px ' + font
    ctx.fillText(rate.value, 55, 393, 790)
    ctx.fillStyle = palette.getPropertyValue('--rb-on-night')
    ctx.font = '29px ' + font
    ctx.fillText('完成 ' + actual.value + ' · ' + target.value, 60, 482, 780)
    if (props.highlight.gap > 0) ctx.fillText('超出目标 ' + difference.value, 60, 556, 780)
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'))
    if (!blob) throw new Error('PNG generation failed')
    if (!dialog.value?.open) return
    downloadBlob({ data: blob }, 'LeShine-绩效成果.png')
    feedback.value = '图片已生成'
  } catch {
    feedback.value = '图片生成失败，请重试。'
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.report-achievement {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 3px 12px;
  isolation: isolate; position: relative; overflow: hidden; margin-top: 14px; padding: 13px 14px 5px;
  border: 1px solid color-mix(in srgb, var(--rb-gold) 24%, var(--rb-wash)); border-radius: 18px;
  color: var(--rb-gold-ink); background: var(--rb-wash);
}
.report-achievement-content, .report-achievement-value { position: relative; z-index: 1; }
.report-achievement-label { display: flex; align-items: center; gap: 7px; font-size: 11px; font-weight: 700; letter-spacing: .04em; }
.report-achievement-label span { display: grid; place-items: center; width: 17px; height: 17px; border-radius: 50%; color: var(--rb-champagne); background: var(--rb-night); }
.report-achievement h2 { margin: 5px 0 3px; }
.report-achievement p { font-size: 11px; }
.report-achievement-value { font-size: clamp(14px, 4vw, 28px); letter-spacing: -.045em; padding-bottom: 8px; overflow-wrap: anywhere; }
.report-achievement .report-achievement-link { display: inline-flex; align-items: center; gap: 7px; padding: 0; border: 0; background: none; font-size: 12px; font-weight: 700; min-height: 44px; transition: transform 160ms var(--rb-ease); }
.report-achievement-link:active { transform: scale(.973); }
.report-achievement-etching {
  position: absolute; z-index: 0; inset: -90px -115px auto auto; width: 224px; height: 224px; border-radius: 50%;
  background: repeating-radial-gradient(circle at center, transparent 0 15px, color-mix(in srgb,var(--rb-gold) 28%,transparent) 15px 16px);
  pointer-events: none;
}
.report-achievement-label .has-arrived { animation: report-achievement-stamp 280ms var(--rb-ease) both; }
.report-achievement-dialog { width: min(calc(100% - 24px), 480px); }
.report-achievement-dialog-content { padding: 4px 13px 13px; }
.report-achievement-art { background: var(--rb-night); color: var(--rb-on-night); position: relative; isolation: isolate; overflow: hidden; padding: 20px 18px 23px; border-radius: 15px; }
.report-achievement-art > :not(.report-achievement-etching) { position: relative; z-index: 1; }
.report-achievement-art img { display: block; object-fit: contain; margin-bottom: 12px; }
.report-achievement-art h3 { margin: 12px 0 4px; font-size: 17px; overflow-wrap: anywhere; }
.report-achievement-art strong { display: block; padding-bottom: 8px; color: var(--rb-champagne); font-size: clamp(35px, 12vw, 62px); line-height: 1.15; letter-spacing: -.07em; overflow-wrap: anywhere; }
.report-achievement-art p { font-size: 12px; overflow-wrap: anywhere; }
.report-achievement-art .report-achievement-cutoff { color: var(--rb-champagne); font-size: 11px; }
.report-achievement-art p + p { margin-top: 4px; }
.report-achievement-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 9px; padding-top: 11px; font-size: 11px; color: var(--rb-muted); }
.report-achievement-actions .report-achievement-save { min-height: 44px; padding: 0 13px; border: 0; border-radius: 9px; background: var(--rb-night); color: var(--rb-on-night); font-size: 12px; font-weight: 650; }
@keyframes report-achievement-stamp { from { opacity: .48; transform: scale(.84); } to { opacity: 1; transform: none; } }
@media (hover: hover) and (pointer: fine) { .report-achievement-link:hover { text-decoration: underline; text-underline-offset: 3px; } }
@media (prefers-reduced-motion: reduce) {
  .report-achievement-label .has-arrived { animation: none; }
  .report-achievement .report-achievement-link { transition: none; }
  .report-achievement-link:active { transform: none; }
}
</style>
