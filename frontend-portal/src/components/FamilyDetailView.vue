<script setup>
import ProductImage from './ProductImage.vue'
import ProductMedia from './ProductMedia.vue'
import SelectionPanel from './SelectionPanel.vue'
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { unitPrice as price, beijingTime } from '../presentation.mjs'
import { additionalQuantity, additionalStockLabel, minimumQuantity, stockLimitFrom } from '../state/checkout.mjs'
import {
  accessoryColors, axisOptions, colorGroups, formatGrams, gradeOptions, gramsFor, isAccessory, lengthOptions,
  mergeAvailability, resolveAccessory, resolveSelection, stepQuantity, stockLabel, switchNotice,
} from '../state/family.mjs'
const POLL_MS = 30000
const props = defineProps({ api: { type: Object, required: true }, session: { type: Object, required: true },
  checkout: { type: Object, required: true }, state: { type: Object, required: true }, code: { type: String, required: true } })
const emit = defineEmits(['collection', 'checkout'])
const family = shallowRef(null), variants = shallowRef([]), busy = ref(true), error = ref(null)
const wanted = ref({}), quantity = ref(1), addError = ref(null), added = ref('')
const notice = ref(''), fadePhoto = ref(false)
const purchaseDock = ref(null), layout = ref(null)
watch(layout, (element, previous, onCleanup) => {
  if (!element || !props.session.capabilities.place_order) return
  // The list starts below the header and back link, then sticks as the page scrolls.
  const desktop = window.matchMedia('(min-width: 1181px)')
  const measureTop = () => {
    if (desktop.matches) element.style.setProperty('--family-layout-top', `${Math.max(0, Math.ceil(element.getBoundingClientRect().top))}px`)
  }
  measureTop()
  window.addEventListener('scroll', measureTop, { passive: true })
  window.addEventListener('resize', measureTop)
  onCleanup(() => {
    window.removeEventListener('scroll', measureTop)
    window.removeEventListener('resize', measureTop)
  })
}, { flush: 'post' })
watch(purchaseDock, (element, previous, onCleanup) => {
  if (!element) return
  const shell = element.closest('.portal-shell')
  const previousHeight = shell?.style.getPropertyValue('--purchase-dock-height')
  const measure = () => shell?.style.setProperty('--purchase-dock-height', `${Math.ceil(element.getBoundingClientRect().height)}px`)
  const observer = new ResizeObserver(measure)
  observer.observe(element); measure()
  onCleanup(() => {
    observer.disconnect()
    if (previousHeight) shell?.style.setProperty('--purchase-dock-height', previousHeight)
    else shell?.style.removeProperty('--purchase-dock-height')
  })
}, { flush: 'post' })
let controller, pollController, timer, disposed = false
const accessory = computed(() => isAccessory(family.value))
const selection = computed(() => accessory.value
  ? resolveAccessory(family.value.option_axes, variants.value, wanted.value)
  : resolveSelection(variants.value, wanted.value))
const axes = computed(() => family.value.option_axes.map((axis, index) => ({
  label: axis.label, options: axisOptions(family.value.option_axes, variants.value, selection.value.optionValues, index),
})))
const groups = computed(() => accessory.value
  ? [{ type: 'accessory', colors: accessoryColors(variants.value, selection.value.optionValues) }]
  : colorGroups(variants.value, selection.value.grade, selection.value.length))
const variant = computed(() => selection.value.variant)
const additional = computed(() => variant.value ? additionalQuantity(variant.value, props.state.lines) : null)
const canOrder = computed(() => props.session.capabilities.place_order && variant.value?.unit_price != null && minimumQuantity(variant.value) !== null)
const lineGrams = computed(() => variant.value ? gramsFor({ unit_weight_grams: variant.value.unit_weight_grams, quantity: quantity.value }) : null)

async function load() {
  controller?.abort(); controller = new AbortController(); busy.value = true; error.value = null
  try {
    const data = await props.api.family(props.code, controller.signal)
    if (disposed) return
    family.value = data; variants.value = data.variants
    quantity.value = minimumQuantity(variant.value || {}) ?? 1
  } catch (problem) { if (!['STALE_SCOPE', 'REQUEST_ABORTED'].includes(problem.code)) error.value = problem }
  finally { if (!disposed) busy.value = false }
}
async function poll() {
  if (disposed || pollController || document.visibilityState !== 'visible' || !family.value) return
  pollController = new AbortController()
  try {
    const data = await props.api.familyAvailability(props.code, pollController.signal)
    if (!disposed) {
      if (accessory.value) wanted.value = displayedOptions()
      variants.value = mergeAvailability(variants.value, data.items)
    }
  } catch { /* Keep the last verified view; the quote re-validates stock anyway. */ }
  finally { pollController = null }
}
function displayedOptions() {
  const { optionValues, colorKey } = selection.value
  return { optionValues, colorKey }
}
function choose(patch, event, changedValue) {
  const before = variant.value
  wanted.value = { ...(accessory.value ? displayedOptions() : wanted.value), ...patch }
  fadePhoto.value = !('length' in patch) && event?.detail > 0
  if (accessory.value) notice.value = switchNotice(before, variant.value, changedValue)
  addError.value = null; added.value = ''
  quantity.value = minimumQuantity(selection.value.variant || {}) ?? 1
}
function chooseAxis(index, value, event) {
  const optionValues = selection.value.optionValues.slice()
  optionValues[index] = value
  choose({ optionValues }, event, value)
}
function step(direction) {
  const item = variant.value
  quantity.value = stepQuantity(quantity.value, item.step_qty, minimumQuantity(item), direction); addError.value = null
}
async function add() {
  const item = variant.value
  addError.value = null
  try {
    if (!await props.checkout.add(item, quantity.value) || item.item_id !== variant.value?.item_id) return
    const limit = props.checkout.state.lines.find(line => line.item_id === item.item_id).max_order_qty
    variants.value = variants.value.map(row => row.item_id === item.item_id ? { ...row, max_order_qty: limit } : row)
    added.value = accessory.value
      ? `${[...item.option_values, item.color_code].join(' · ')} added.`
      : `${item.grade_label} · ${item.length}" · ${item.color_code} added.`
    quantity.value = minimumQuantity(item)
  } catch (problem) {
    const limit = stockLimitFrom(problem, item.item_id)
    if (limit !== undefined) variants.value = variants.value.map(row => row.item_id === item.item_id ? { ...row, max_order_qty: limit } : row)
    if (item.item_id === variant.value?.item_id && problem.code !== 'STALE_SCOPE') addError.value = problem
  }
}
onMounted(() => { load(); timer = setInterval(poll, POLL_MS); document.addEventListener('visibilitychange', poll) })
onBeforeUnmount(() => { disposed = true; clearInterval(timer); document.removeEventListener('visibilitychange', poll); controller?.abort(); pollController?.abort() })
</script>

<template>
  <section class="family-page">
    <a href="/collection" class="text-button family-back" @click.prevent="emit('collection')">← All products</a>
    <div v-if="error" class="empty-state" role="alert"><h2>We couldn’t load this product.</h2><p>{{ error.message }}</p><button class="button primary" @click="load">Try again</button><small v-if="error.traceId">Reference: {{ error.traceId }}</small></div>
    <div v-else-if="busy" class="family-layout" aria-hidden="true"><div class="family-gallery product-skeleton"><div></div></div><div class="product-skeleton"><span></span><span></span></div></div>
    <div v-else-if="family && variant" ref="layout" class="family-layout">
      <div class="family-gallery">
        <div v-if="accessory" class="family-image" :class="{ 'fade-photo': fadePhoto }">
          <ProductImage :url="variant.image_url"
            size="full" eager :alt="`${family.display_name}, ${variant.color_code}`" />
        </div>
        <ProductMedia v-else v-model:fade-photo="fadePhoto" :variant="variant" :variants="variants" :name="family.display_name" />
        <p class="family-caption">
          <strong>{{ variant.color_code }}</strong>
          <template v-if="accessory">
            <span v-for="(value, index) in selection.optionValues" :key="index" class="muted"> · {{ value }}</span>
            <template v-if="!variant.image_url"><br /><span class="muted">No photo of this item yet.</span></template>
          </template>
          <template v-else>
            <span v-if="variant.color_label !== variant.color_code"> · {{ variant.color_label }}</span>
            <span class="muted"> · {{ variant.grade_label }} · {{ variant.length }}"</span>
          </template>
        </p>
      </div>
      <div class="family-options">
        <h1>{{ family.display_name }}</h1>
        <p v-if="session.capabilities.view_price" class="detail-price">{{ price(variant.unit_price) }}<small v-if="variant.unit_price != null"> / {{ variant.sale_unit }}</small></p>
        <template v-if="accessory">
          <template v-for="(axis, index) in axes" :key="axis.label">
            <dl v-if="axis.options.length === 1" class="option-fixed"><dt>{{ axis.label }}</dt><dd>{{ axis.options[0].value }}</dd></dl>
            <fieldset v-else class="option-row">
              <legend>{{ axis.label }}</legend>
              <button v-for="option in axis.options" :key="option.value" type="button" :class="['option-chip', { muted: !option.available }]"
                :aria-pressed="option.value === selection.optionValues[index]" @click="chooseAxis(index, option.value, $event)">{{ option.value }}</button>
            </fieldset>
          </template>
          <p class="option-notice" role="status">{{ notice }}</p>
        </template>
        <template v-else>
          <fieldset class="option-row"><legend>Ratio</legend><button v-for="option in gradeOptions(variants)" :key="option.value" type="button" :class="['option-chip', { muted: !option.available }]" :aria-pressed="option.value === selection.grade" @click="choose({ grade: option.value }, $event)">{{ option.label }}</button></fieldset>
          <fieldset class="option-row"><legend>Length</legend><button v-for="option in lengthOptions(variants, selection.grade)" :key="option.value" type="button" :class="['option-chip', { muted: !option.available }]" :aria-pressed="option.value === selection.length" @click="choose({ length: option.value })">{{ option.value }}"</button></fieldset>
        </template>
        <fieldset class="option-row colors"><legend>Color <span class="muted">· {{ variant.color_code }}</span></legend>
          <div v-for="group in groups" :key="group.type" class="color-group"><span v-if="group.label" class="small muted">{{ group.label }}</span><div>
            <button v-for="color in group.colors" :key="color.color_key" type="button"
              :class="['swatch-chip', { unavailable: color.availability !== 'available', 'text-only': accessory && !color.swatch_url }]"
              :aria-pressed="color.color_key === selection.colorKey" :aria-label="`${color.color_code}, ${stockLabel(color)}`"
              :title="color.color_label" @click="choose({ colorKey: color.color_key }, $event)">
              <span v-if="!accessory || color.swatch_url" class="swatch-thumb"><ProductImage :url="color.swatch_url || color.image_url" size="thumb" alt="" /></span>
              <span>{{ color.color_code }}</span>
            </button>
          </div></div>
        </fieldset>

      </div>
      <SelectionPanel v-if="session.capabilities.place_order" class="family-selection" :checkout="checkout" :state="state" @checkout="emit('checkout')" />
    </div>
    <div v-else class="empty-state"><h2>This product is not available right now.</h2><button class="button secondary" @click="emit('collection')">Back to collection</button></div>
    <aside v-if="family && variant && !busy && !error" ref="purchaseDock" class="family-purchase-dock" aria-label="Product purchase">
      <div class="family-purchase-dock-inner">
        <p :class="['stock-state', variant.availability]" role="status"><span aria-hidden="true">●</span> {{ stockLabel(variant) }}<span v-if="variant.inventory_observed_at" class="muted"> · checked {{ beijingTime(variant.inventory_observed_at) }}</span></p>
        <div v-if="canOrder" class="family-purchase">
          <div class="purchase-row"><div class="stepper"><button type="button" class="icon-button" aria-label="Decrease quantity" :disabled="state.checkingQuantity || Number(quantity) <= minimumQuantity(variant)" @click="step(-1)">−</button><label><span class="sr-only">Quantity</span><input v-model="quantity" type="number" inputmode="numeric" :min="minimumQuantity(variant)" :step="variant.step_qty" max="10000" :disabled="state.checkingQuantity" @input="addError = null" /></label><button type="button" class="icon-button" aria-label="Increase quantity" :disabled="state.checkingQuantity || Number(quantity) + variant.step_qty > 10000" @click="step(1)">+</button></div>
          <button type="button" class="button primary" :disabled="state.checkingQuantity" @click="add">{{ additional === 0 || variant.availability !== 'available' ? 'Check stock and add' : 'Add to selection' }}</button></div>
          <p class="small muted">{{ variant.sale_unit }} · minimum {{ variant.min_order_qty }}, in steps of {{ variant.step_qty }}<span v-if="lineGrams != null"> · {{ formatGrams(lineGrams) }}</span><span v-if="additional !== null"> · {{ additionalStockLabel(additional) }}</span></p>
          <p v-if="addError" class="alert error small" role="alert">{{ addError.message }}</p>
          <p v-if="added" class="added-note small" role="status"><span aria-hidden="true">✓</span> {{ added }}</p>
        </div>
        <p v-else-if="!session.capabilities.place_order" class="small muted">Your access is for browsing. Contact your representative to request ordering access.</p>
        <p v-else-if="variant.unit_price == null" class="small muted">Contact your representative for a price before ordering this item.</p>
        <p class="small muted purchase-disclaimer">Availability is not a stock reservation. Final quantities and shipping are confirmed by your representative.</p>
      </div>
    </aside>
  </section>
</template>
