<template>
  <aside class="update-reference" aria-label="待更新参考">
    <header>
      <div>
        <StatusBadge size="small" effect="plain" :type="knowledgeUpdateSource(item.source_type).tagType">{{ knowledgeUpdateSource(item.source_type).label }}</StatusBadge>
        <h3>{{ item.title }}</h3>
      </div>
      <GlassButton variant="ghost" left-icon="Close" aria-label="关闭待更新参考" @click="$emit('close')" />
    </header>
    <p class="reference-note">仅供核对，不会自动改写正文。</p>
    <div class="reference-content">{{ item.content }}</div>
    <section v-if="item.suggested_refs?.length" class="reference-refs">
      <h4>可能受影响的段落</h4>
      <article v-for="ref in item.suggested_refs" :key="`${ref.document_id}-${ref.section_index}`">
        <strong>{{ ref.title || `文档 #${ref.document_id}` }}</strong>
        <span>第 {{ ref.section_index }} 段</span>
        <p v-if="ref.snippet">{{ ref.snippet }}</p>
      </article>
    </section>
  </aside>
</template>

<script setup>
import { knowledgeUpdateSource } from '../knowledgeUpdateState.js'

defineProps({ item: { type: Object, required: true } })
defineEmits(['close'])
</script>

<style scoped>
.update-reference { min-width: 0; min-height: 0; padding: 16px; overflow-y: auto; border-left: 1px solid var(--border-color); background: var(--page-bg); }
.update-reference header { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.update-reference h3 { margin: 8px 0 0; color: var(--text-primary); font-size: 15px; line-height: 1.5; }
.reference-note { margin: 10px 0; color: var(--text-secondary); font-size: 12px; line-height: 1.6; }
.reference-content { color: var(--text-primary); font-size: 13px; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }
.reference-refs { margin-top: 20px; }
.reference-refs h4 { margin: 0 0 8px; color: var(--text-secondary); font-size: 12px; }
.reference-refs article { display: grid; gap: 4px; margin-bottom: 10px; padding: 10px; border: 1px solid var(--border-color); border-radius: var(--radius-md, 8px); background: var(--card-bg); }
.reference-refs strong { color: var(--text-primary); font-size: 13px; }
.reference-refs span, .reference-refs p { margin: 0; color: var(--text-secondary); font-size: 12px; line-height: 1.6; }
</style>
