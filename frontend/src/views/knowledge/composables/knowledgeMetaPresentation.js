export function parseAliasList(rawText) {
  const seen = []
  for (const part of String(rawText || '').split(/[,，;\n]+/)) {
    const clean = part.trim()
    if (clean && !seen.includes(clean)) seen.push(clean.slice(0, 80))
  }
  return seen.slice(0, 20)
}

export function formatAliasList(aliases) {
  return Array.isArray(aliases) ? aliases.filter(Boolean).join(', ') : ''
}

export function canAccessRevisionMeta({ document, canSave, hasWritePermission }) {
  return Boolean(
    canSave
    && hasWritePermission
    && document
    && document.node_type === 'document'
    && document.revision_id,
  )
}

export function disclosureHintMeta(section) {
  if (!section) {
    return { tone: 'neutral', title: '尚未选择段落', text: '保存文档正文切片后可为指定段落设置受众与外发属性。' }
  }
  if (section.audience === 'redline') {
    return {
      tone: 'danger',
      title: '红线约束（必带伴随规则）',
      text: '检索命中同文档/同类目时将自动置顶注入 Agent 上下文，不可跳过。',
    }
  }
  if (section.audience === 'internal') {
    return {
      tone: 'neutral',
      title: '仅内部可见',
      text: '仅限内部工作台与团队查阅，不会进入 WhatsApp 自动回复或对客扩展一键复制。',
    }
  }
  if (section.disclosure_status === 'active') {
    return {
      tone: 'success',
      title: '外发口径已核准',
      text: section.disclosure_is_shareable
        ? '已允许对客引用，且授权扩展端一键复制英文标准原话。'
        : '已允许 AI 参考该口径；如需一键复制原话，请先核验英文并申请外发核准。',
    }
  }
  if (section.disclosure_status === 'returned') {
    return {
      tone: 'danger',
      title: '外发口径已退回修改',
      text: section.disclosure_return_note || '请补充英文标准译文或适用条件后重新提交文档。',
    }
  }
  if (section.disclosure_status === 'blocked') {
    return {
      tone: 'danger',
      title: '外发口径已屏蔽',
      text: section.disclosure_return_note || '该段落已被外发审核屏蔽，不向客户渠道输出。',
    }
  }
  return {
    tone: 'warning',
    title: '待外发口径审核',
    text: '保存并提交文档审批后，须在「外发口径审核」核准，方可对外生效。',
  }
}

export function buildMetaUpdatePayload(form, sectionStates) {
  return {
    knowledge_type: form.knowledge_type || 'general',
    unit_kind: form.unit_kind || 'rule',
    authority_level: form.authority_level || 'standard',
    applicability: {
      markets: [...(form.markets || [])],
      customer_types: [...(form.customer_types || [])],
      product_lines: [...(form.product_lines || [])],
    },
    review_due_at: form.review_due_at || null,
    valid_from: form.valid_from || null,
    valid_until: form.valid_until || null,
    owner_user_id: form.owner_user_id || null,
    sections: sectionStates.map(sec => ({
      section_index: sec.section_index,
      audience: sec.audience || 'internal',
      aliases: parseAliasList(sec.aliasesText),
      en_text: sec.en_text || null,
      is_en_verified: Boolean(sec.is_en_verified),
      valid_from: sec.valid_from || null,
      valid_until: sec.valid_until || null,
    })),
  }
}
