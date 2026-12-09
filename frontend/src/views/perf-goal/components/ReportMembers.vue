<template>
  <section v-if="node.follow_ups?.length" class="report-board-block" aria-labelledby="report-board-follow-title">
    <div class="report-board-section-head">
      <h2 id="report-board-follow-title">专项跟进</h2>
      <span>连续 2 个月没完成目标</span>
    </div>
    <ul class="report-board-card report-board-follow" role="list">
      <li v-for="row in node.follow_ups" :key="row.kind + row.name">
        <strong>{{ row.name }}<small v-if="row.team && node.scope === 'company'">{{ row.team }}</small></strong>
        <span v-for="item in row.items" :key="item.metric">{{ item.text }}</span>
      </li>
    </ul>
  </section>

  <section v-if="showMembers" class="report-board-block" aria-labelledby="report-board-members-title">
    <div class="report-board-section-head">
      <h2 id="report-board-members-title">成员本月情况</h2>
      <span>共 {{ members.length }} 人 · 需关注的排在前面</span>
    </div>
    <ul class="report-board-card report-board-members" role="list">
      <li v-for="member in members" :key="member.id">
        <div class="report-board-member-head">
          <strong>{{ member.name }}<small v-if="member.captain">队长</small></strong>
          <span class="report-board-level-chip" :class="'is-' + member.level">{{ LEVEL_TEXT[member.level] }}</span>
        </div>
        <dl>
          <div v-for="cell in member.cells" :key="cell.key" :class="'is-' + cell.level">
            <dt>{{ cell.name }}</dt>
            <dd><b>{{ cell.achieved }}</b><small>{{ cell.target === '未设目标' ? cell.target : '目标 ' + cell.target }}</small>
              <em v-if="cell.level !== 'none'">{{ cell.rate }}</em></dd>
          </div>
        </dl>
      </li>
    </ul>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { LEVEL_TEXT, boardMembers } from '../reportBoardState.js'

const props = defineProps({ node: { type: Object, required: true } })
const members = computed(() => boardMembers(props.node))
// A team report lists everyone; the company list is long, so it stays in the ranking sheet.
const showMembers = computed(() => props.node.scope === 'team' && members.value.length > 0)
</script>
