const WHATSAPP_HOSTS = new Set(['wa.me', 'www.wa.me', 'api.whatsapp.com'])
const INSTAGRAM_HOSTS = new Set(['instagram.com', 'www.instagram.com', 'm.instagram.com', 'instagr.am', 'www.instagr.am'])
const INSTAGRAM_RESERVED = new Set('p reel reels stories explore accounts share direct tv channel about legal privacy terms directory nametag _n'.split(' '))
const HAS_CONTROL = /[\p{Cc}\p{Cf}]/u
const UUID = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i

function socialUrl(raw, hosts, message) {
  if (HAS_CONTROL.test(raw) || raw.includes('\\')) throw new Error(message)
  const value = raw.trim()
  const input = /^[a-z][a-z0-9+.-]*:/i.test(value) ? value : 'https://' + value
  // URL rewrites dot segments and removes default ports. Validate the original path and authority.
  const [, authority = '', path = ''] = /^https?:\/\/([^/?#]+)([^?#]*)/i.exec(input) || []
  if (!hosts.has(authority.toLowerCase())) throw new Error(message)
  const url = new URL(input)
  return { host: url.hostname, path, params: new URLSearchParams(url.search) }
}

function whatsappLink(raw) {
  if (!raw) return {}
  const invalid = '只接受 WhatsApp 官方链接（wa.me/号码、wa.me/message/…、wa.me/qr/…）。'
  const { host, path, params } = socialUrl(raw, WHATSAPP_HOSTS, invalid)
  const route = path.replace(/\/$/, '')
  let phone
  if (host === 'api.whatsapp.com') {
    if (route.toLowerCase() !== '/send') throw new Error(invalid)
    phone = (params.get('phone') || '').trim()
  } else {
    const short = /^\/(message|qr)\/([A-Za-z0-9]{6,32})$/i.exec(route)
    if (short) return { link: 'https://wa.me/' + short[1].toLowerCase() + '/' + short[2] }
    phone = route.replace(/^\//, '')
  }
  if (!/^\+?[1-9][0-9]{6,14}$/.test(phone)) throw new Error(invalid)
  const number = '+' + phone.replace(/^\+/, '')
  const rawText = params.get('text') || ''
  const text = rawText.trim()
  if (HAS_CONTROL.test(rawText) || [...text].length > 100) throw new Error('预填消息最多 100 字，且不能含换行等控制字符。')
  const link = text ? 'https://wa.me/' + number.slice(1) + '?text=' + encodeURIComponent(text) : null
  if (link?.length > 300) throw new Error('链接最多 300 个字符，请缩短预填消息。')
  return { number, link }
}

export function normalizeWhatsappInput(rawNumber, rawLink) {
  if (HAS_CONTROL.test(rawNumber || '') || HAS_CONTROL.test(rawLink || '')) throw new Error('号码和链接不能含控制字符。')
  const numberInput = rawNumber?.trim() || ''
  const linkInput = rawLink?.trim() || ''
  let linked = whatsappLink(linkInput)
  let number = numberInput.replace(/[\s()-]/g, '') || null
  let notice = ''
  if (/[/:\\]/.test(numberInput)) {
    const pasted = whatsappLink(numberInput)
    if (!pasted.link) {
      number = pasted.number
      notice = '这条链接就是号码，已留在号码框。'
    } else {
      if (linkInput) throw new Error('链接框已有内容，请直接在链接框修改。')
      linked = pasted
      number = null
      notice = '已把链接移到链接框。'
    }
  }
  if (number && !/^\+[1-9][0-9]{6,14}$/.test(number)) throw new Error('号码请写成 + 国家码 + 号码，如 +8613800000000。')
  if (number && linked.number && number !== linked.number) throw new Error('链接里的号码和号码框不一致。')
  if (!notice && linked.number && !linked.link) notice = '这条链接就是号码，已移到号码框。'
  if (!notice && linked.link && linked.link !== linkInput) notice = '已整理 WhatsApp 链接。'
  number ||= linked.number || null
  const link = linked.link || null
  const href = link || (number ? 'https://wa.me/' + number.slice(1) : null)
  return { number, link, href, notice }
}

export function normalizeInstagramInput(raw) {
  if (HAS_CONTROL.test(raw || '')) throw new Error('Instagram 账号或主页链接不能含控制字符。')
  let value = raw?.trim() || ''
  if (!value) return null
  if (INSTAGRAM_HOSTS.has(value.toLowerCase()) || /[/:\\]/.test(value)) {
    const invalid = '只接受 Instagram 账号或官方个人主页链接。'
    const { path } = socialUrl(value, INSTAGRAM_HOSTS, invalid)
    const profile = /^\/(?:_u\/)?([^/]+)\/?$/i.exec(path)
    if (!profile) throw new Error(invalid)
    value = profile[1]
  } else {
    value = value.replace(/^@/, '')
  }
  if (!/^[A-Za-z0-9._]{1,30}$/.test(value) || value.startsWith('.') || value.endsWith('.') || value.includes('..')) throw new Error('Instagram 账号最多 30 位，只能含字母、数字、点和下划线，点不能首尾出现或连续。')
  value = value.toLowerCase()
  if (INSTAGRAM_RESERVED.has(value)) throw new Error('请填写 Instagram 个人主页账号。')
  return value
}

function contactPayload(row) {
  const { number: whatsapp, link: whatsapp_link } = normalizeWhatsappInput(row.whatsapp, row.whatsapp_link)
  const instagram = normalizeInstagramInput(row.instagram)
  const whatsapp_qr = row.whatsapp_qr?.trim().toLowerCase() || null
  const instagram_qr = row.instagram_qr?.trim().toLowerCase() || null
  const user_id = String(row.user_id || ''), display_name = row.display_name.trim()
  const approved = row.approved === true, email = row.email?.trim() || null
  if (!/^[1-9][0-9]{0,19}$/.test(user_id) || !display_name || display_name.length > 100 || /[<>\p{C}]/u.test(display_name)) throw new Error('请选择员工并填写对外称呼。')
  if (approved && !email && !whatsapp && !whatsapp_link && !instagram) throw new Error('请为获准名片至少填写一个联系渠道')
  if ((whatsapp_qr && !whatsapp && !whatsapp_link) || (instagram_qr && !instagram)) throw new Error('上传了二维码，请同时填写对应的号码、链接或账号')
  if ([whatsapp_qr, instagram_qr].some(id => id && !UUID.test(id))) throw new Error('二维码标识无效，请重新上传。')
  return { user_id, display_name, approved, email, whatsapp, whatsapp_link, instagram, whatsapp_qr, instagram_qr }
}

export function sitePolicyPayload(form) {
  const name = form.name.trim(), reason = form.reason.trim()
  if (!name || name.length > 100 || !reason || reason.length > 500) throw new Error('请填写站点名称和 1–500 字的操作原因。')
  if (!['enabled', 'disabled'].includes(form.status)) throw new Error('请选择站点状态。')
  const minutes = form.quote_valid_minutes
  if (!Number.isInteger(minutes) || minutes < 1 || minutes > 30) throw new Error('报价有效期应为 1–30 分钟的整数。')
  const parts = form.proposal_hours.split(',').map(x => x.trim())
  if (!parts.length || parts.length > 8 || parts.some(x => !/^[1-9][0-9]*$/.test(x) || Number(x) > 168) || new Set(parts.map(Number)).size !== parts.length) throw new Error('提案有效期请输入 1–168 小时的整数，用英文逗号分隔，最多 8 项且不重复。')
  if (form.payment_terms.length > 20) throw new Error('付款条件最多 20 项。')
  const terms = form.payment_terms.map(term => {
    const code = term.code.trim(), display_text = term.display_text.trim(), deposit_percent = term.deposit_percent.trim()
    const method_label = (term.method_label || '').trim(), surcharge_percent = (term.surcharge_percent || '0.00').trim()
    if (!/^[a-z][a-z0-9_]{0,63}$/.test(code)) throw new Error('付款条件代码应以小写字母开头，仅含小写字母、数字及下划线。')
    if (!display_text || display_text.length > 256 || /[<>\p{C}]/u.test(display_text)) throw new Error('客户付款说明须为 1–256 字的纯文本。')
    if (!/^(0|[1-9][0-9]?|100)\.[0-9]{2}$/.test(deposit_percent) || Number(deposit_percent) > 100) throw new Error('定金比例请输入 0.00–100.00，保留两位小数。')
    if (method_label.length > 40 || /[<>\p{C}]/u.test(method_label)) throw new Error('付款方式名称须为 40 字以内的纯文本。')
    if (!/^(0|[1-9][0-9]?)\.[0-9]{2}$/.test(surcharge_percent)) throw new Error('付款手续费比例请输入 0.00–99.99，保留两位小数。')
    return { code, display_text, deposit_percent, method_label, surcharge_percent }
  })
  if (new Set(terms.map(x => x.code)).size !== terms.length) throw new Error('付款条件代码不能重复。')
  const defaultCode = form.default_payment_term_code || null
  if (terms.length ? !terms.some(x => x.code === defaultCode) : defaultCode !== null) throw new Error('请选择已配置的默认付款条件。')
  if (form.status === 'enabled' && !terms.length) throw new Error('启用前必须配置并确认付款条件。')
  const contacts = (form.sales_contacts || []).map(contactPayload)
  if (contacts.length > 200 || new Set(contacts.map(row => row.user_id)).size !== contacts.length) throw new Error('员工对外名片不能重复，最多 200 项。')
  const enabled = form.auto_fees_enabled === true
  // Empty tiers are allowed only while disabled; the server then keeps the business default tiers.
  const auto_fees = !enabled && !String(form.shipping_tiers || '').trim() ? { enabled } : { enabled, shipping_tiers: parseTiers(form.shipping_tiers) }
  return { name, status: form.status, reason, policy: { sales_contacts: contacts, quote_valid_minutes: minutes, proposal_valid_hours: parts.map(Number), payment_terms: terms, default_payment_term_code: defaultCode, auto_fees } }
}

/** "300=40.00, 600=48.00" -> [{ max_grams: 300, fee: '40.00' }, ...]; strictly increasing weights. */
export function parseTiers(text) {
  const parts = String(text || '').split(/[,，\n]/).map(x => x.trim()).filter(Boolean)
  if (!parts.length || parts.length > 20) throw new Error('运费阶梯请填写 1–20 档，格式如 300=40.00, 600=48.00。')
  const tiers = parts.map(part => {
    const match = /^([1-9][0-9]{0,6})\s*=\s*((0|[1-9][0-9]{0,11})\.[0-9]{2})$/.exec(part)
    if (!match) throw new Error(`运费阶梯“${part}”格式不正确，应为 克重上限=运费（两位小数）。`)
    return { max_grams: Number(match[1]), fee: match[2] }
  })
  if (tiers.some((tier, index) => index && tier.max_grams <= tiers[index - 1].max_grams)) throw new Error('运费阶梯的克重上限须严格递增。')
  return tiers
}

export function formatTiers(tiers) {
  return (tiers || []).map(tier => `${tier.max_grams}=${tier.fee}`).join(', ')
}
