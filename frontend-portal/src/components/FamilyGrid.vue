<script setup>
import ProductImage from './ProductImage.vue'
import { isAccessory } from '../state/family.mjs'
const props = defineProps({ families: { type: Array, required: true }, ungrouped: { type: Number, default: 0 }, ungroupedImageUrl: String })
const emit = defineEmits(['open', 'other'])
const lengths = family => family.lengths.length ? (family.lengths.length > 1 ? `${family.lengths[0]}"–${family.lengths.at(-1)}"` : `${family.lengths[0]}"`) : ''
function accessorySummary(family) {
  const specs = family.option_axes.map(({ values }) => values.every(value => /^\d/.test(value))
    ? values.join(', ')
    : values.map((value, index) => index ? value.toLowerCase() : value).join(' or '))
  return [...specs, `${family.color_count} ${family.color_count === 1 ? 'color' : 'colors'}`].join(' · ')
}
function ordering(family) {
  const unit = isAccessory(family) ? family.sale_units.join(' or ') : family.sale_unit
  return `Min. ${family.min_order_qty} ${unit}` + (Number(family.step_qty) > 1 ? `, steps of ${family.step_qty}` : '')
}
</script>

<template>
  <div class="product-grid family-grid">
    <article v-for="family in props.families" :key="family.code" class="product-card">
      <a :href="`/collection/${family.code}`" class="product-open" @click.prevent="emit('open', family.code)">
        <div class="product-art"><ProductImage :url="family.image_url" :fallback-url="family.fallback_image_url" size="full" :alt="family.display_name" /></div>
        <div class="product-caption">
          <div class="product-line"><h2>{{ family.display_name }}</h2><span aria-hidden="true">↗</span></div>
          <p v-if="isAccessory(family)" class="muted">{{ accessorySummary(family) }}</p>
          <p v-else class="muted">{{ lengths(family) }}<span v-if="family.grades.length"> · {{ family.grades.length }} {{ family.grades.length > 1 ? 'ratios' : 'ratio' }}</span> · {{ family.variant_count }} options</p>
          <p class="small muted">{{ ordering(family) }}</p>
        </div>
      </a>
    </article>
    <article v-if="ungrouped" class="product-card">
      <button type="button" class="product-open" @click="emit('other')">
        <div class="product-art"><ProductImage :url="ungroupedImageUrl" size="full" /></div>
        <div class="product-caption"><div class="product-line"><h2>Other products</h2><span aria-hidden="true">↗</span></div><p class="muted">{{ ungrouped }} {{ ungrouped === 1 ? 'item' : 'items' }}</p></div>
      </button>
    </article>
  </div>
</template>
