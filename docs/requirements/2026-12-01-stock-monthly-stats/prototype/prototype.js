(() => {
  const DATA = window.STOCK_MONTHLY_DATA
  const TODAY_MONTH = '2026-12' // 原型固定「今天」= 2026-12-01
  const SELF_ID = 7 // 潘康衡
  const $ = id => document.getElementById(id)
  const state = { role: 'all', month: lastMonth(TODAY_MONTH), team: '', open: new Set() }
  const money = n => n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  const chevron = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>'
  const KEYS = [['hair', '库存销售总额', '纯头发'], ['freight', '运费总额'], ['acc', '配件总额'], ['fee', '手续费总额']]

  function lastMonth(m) { const [y, mo] = m.split('-').map(Number); const d = new Date(y, mo - 2, 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}` }
  function nextMonth(m) { const [y, mo] = m.split('-').map(Number); const d = new Date(y, mo, 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}` }
  function sum(orders) { const t = { hair: 0, freight: 0, acc: 0, fee: 0, count: orders.length }; orders.forEach(o => KEYS.forEach(([k]) => { t[k] += o[k] })); return t }
  function addTo(a, b) { KEYS.forEach(([k]) => { a[k] += b[k] }); a.count += b.count; return a }

  function visibleUsers() {
    const users = DATA.users.map(u => ({ ...u, orders: state.month === DATA.month ? u.orders : [] }))
    return state.role === 'self' ? users.filter(u => u.id === SELF_ID) : users
  }
  function teams() {
    const map = new Map()
    visibleUsers().forEach(u => { if (!map.has(u.team)) map.set(u.team, []); map.get(u.team).push({ ...u, total: sum(u.orders) }) })
    return [...map.entries()].sort((a, b) => a[0].localeCompare(b[0], 'zh-CN'))
      .map(([name, members]) => ({ name, members: members.sort((a, b) => b.total.hair - a.total.hair) }))
  }

  function renderTeamSelect() {
    const list = teams()
    const sel = $('team')
    sel.disabled = state.role === 'self'
    if (state.role === 'self') { sel.innerHTML = `<option>${list[0]?.name || ''}（仅本人）</option>`; return }
    if (state.team && !list.some(t => t.name === state.team)) state.team = ''
    sel.innerHTML = `<option value="">全部团队（${list.length}）</option>` + list.map(t => `<option value="${t.name}" ${t.name === state.team ? 'selected' : ''}>${t.name}</option>`).join('')
  }

  function cells(t, empty) {
    return KEYS.map(([k]) => empty ? '<td>—</td>' : `<td class="${t[k] === 0 ? 'zero' : ''}">${money(t[k])}</td>`).join('')
  }
  function detailRow(u) {
    const rows = u.orders.map(o => `<tr><td><a href="#" onclick="return false">${o.no}</a></td><td>${o.date}</td><td>${o.customer}</td>${KEYS.map(([k]) => `<td>${money(o[k])}</td>`).join('')}</tr>`).join('')
    return `<tr class="detail"><td colspan="5"><div class="inner"><table>
      <thead><tr><th>发票号</th><th>下单日期</th><th>客户</th><th>头发</th><th>运费</th><th>配件</th><th>手续费</th></tr></thead>
      <tbody>${rows}</tbody></table></div></td></tr>`
  }

  // ── 和小满核对：只列当前可见业务员的单 ──
  function reconHtml(shown) {
    const R = window.STOCK_MONTHLY_RECON
    if (!R || state.month !== DATA.month) return ''
    const names = new Set(shown.flatMap(t => t.members.map(m => m.name)))
    const missing = R.missing.filter(o => names.has(o.sales))
    const diff = R.diff.filter(o => names.has(o.sales))
    const type = R.type.filter(o => names.has(o.sales))
    if (!missing.length && !diff.length && !type.length) return ''
    const gap = diff.reduce((a, o) => a + o.okki - o.ark, 0)
    const parts = []
    if (missing.length) parts.push(`<b>${missing.length}</b> 张只在小满里`)
    if (diff.length) parts.push(`<b>${diff.length}</b> 张金额和小满不一致`)
    if (type.length) parts.push(`<b>${type.length}</b> 张订单类型和小满不一致`)
    const list = (title, hint, head, rows) => rows.length ? `<h4>${title}<span>${hint}</span></h4>
      <div class="recon-table"><table><thead><tr>${head.map(h => `<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>` : ''
    const detail = !state.reconOpen ? '' : `<div class="recon-detail">
      ${list('只在小满里的库存单', '没进月报，补录到方舟后自动计入', ['小满订单', '下单日期', '业务员', '小满金额'],
        missing.map(o => `<tr><td>${o.name}</td><td>${o.date}</td><td>${o.sales}</td><td>${money(o.okki)}</td></tr>`))}
      ${list('金额和小满不一致', '月报按方舟的数算；差额 = 小满 − 方舟（不含手续费）', ['发票号', '业务员', '小满金额', '方舟金额', '差额'],
        diff.map(o => `<tr><td><a href="#" onclick="return false">${o.no}</a></td><td>${o.sales}</td><td>${money(o.okki)}</td><td>${money(o.ark)}</td><td class="${o.okki - o.ark < 0 ? 'neg' : ''}">${money(o.okki - o.ark)}</td></tr>`))}
      ${list('订单类型和小满不一致', '方舟是库存单，小满标的不是规格品', ['发票号', '业务员', '小满订单类型'],
        type.map(o => `<tr><td><a href="#" onclick="return false">${o.no}</a></td><td>${o.sales}</td><td>${o.okki_type}</td></tr>`))}
    </div>`
    return `<section class="recon" aria-label="和小满核对">
      <div class="recon-head">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 9v4M12 17h.01M10.3 3.9L1.8 18a2 2 0 001.7 3h17a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z" /></svg>
        <p>和小满对不上：${parts.join('，')}${diff.length ? `，金额差 ${money(gap)}` : ''}。</p>
        <button type="button" class="link-btn" id="reconToggle" aria-expanded="${!!state.reconOpen}">${state.reconOpen ? '收起' : '查看清单'}</button>
      </div>${detail}</section>`
  }

  function render() {
    $('month').value = state.month
    $('nextMonth').disabled = nextMonth(state.month) > TODAY_MONTH
    renderTeamSelect()
    const all = teams()
    const shown = state.team ? all.filter(t => t.name === state.team) : all
    const grand = { hair: 0, freight: 0, acc: 0, fee: 0, count: 0 }
    shown.forEach(t => t.members.forEach(m => addTo(grand, m.total)))
    const body = $('body')

    if (grand.count === 0) {
      body.innerHTML = `<div class="empty-state"><strong>${state.month.replace('-', ' 年 ')} 月暂无库存单</strong>该月没有已同步到小满的库存单。还没推送的订单推送后会自动计入。<p class="note">（原型只载入了 2026 年 11 月的真实数据，其他月份都显示为空）</p></div>`
      $('grand').hidden = true
      $('exportBtn').disabled = true
      return
    }
    $('exportBtn').disabled = false
    body.innerHTML = reconHtml(shown) + shown.map(t => {
      const tt = t.members.reduce((a, m) => addTo(a, m.total), { hair: 0, freight: 0, acc: 0, fee: 0, count: 0 })
      const rows = t.members.map(m => {
        const empty = m.total.count === 0
        const key = String(m.id)
        const open = state.open.has(key) && !empty
        const main = `<tr class="row-main ${empty ? 'empty' : ''}" ${empty ? '' : `tabindex="0" data-id="${key}" aria-expanded="${open}"`}>
          <td><span class="name">${empty ? '<span style="width:14px"></span>' : chevron}${m.name}<span class="en">${m.en}</span></span></td>${cells(m.total, empty)}</tr>`
        return main + (open ? detailRow(m) : '')
      }).join('')
      const subtotal = state.role === 'self' ? '' : `<tr class="subtotal"><td>汇总</td>${cells(tt, false)}</tr>`
      return `<section class="team"><div class="team-head"><h3>${t.name}</h3><span>${t.members.length} 人 · ${tt.count} 张库存单</span></div>
        <div class="table-wrap"><table>
        <thead><tr><th>业务员</th>${KEYS.map(([, a, b]) => `<th>${a}${b ? `<small>${b}</small>` : ''}</th>`).join('')}</tr></thead>
        <tbody>${rows}${subtotal}</tbody></table></div></section>`
    }).join('')

    const showGrand = state.role === 'all' && !state.team
    $('grand').hidden = !showGrand
    if (showGrand) {
      $('grand').innerHTML = `<strong>全部团队合计 · ${grand.count} 张</strong><dl>${KEYS.map(([k, a]) => `<div><dt>${a}</dt><dd>${money(grand[k])}</dd></div>`).join('')}</dl>`
    }
  }

  // ── 抽屉开关 ──
  let lastFocus = null
  function openDrawer() {
    lastFocus = document.activeElement
    const d = $('drawer'), s = $('scrim')
    d.hidden = false; s.hidden = false
    document.body.classList.add('drawer-open')
    render()
    requestAnimationFrame(() => { d.classList.add('open'); s.classList.add('open'); $('closeReport').focus() })
  }
  function closeDrawer() {
    const d = $('drawer'), s = $('scrim')
    d.classList.remove('open'); s.classList.remove('open')
    document.body.classList.remove('drawer-open')
    setTimeout(() => { d.hidden = true; s.hidden = true }, 240)
    lastFocus?.focus()
  }
  $('openReport').addEventListener('click', openDrawer)
  $('closeReport').addEventListener('click', closeDrawer)
  $('scrim').addEventListener('click', closeDrawer)
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('drawer').hidden) closeDrawer() })

  // ── 控件 ──
  $('prevMonth').addEventListener('click', () => { state.month = lastMonth(state.month); state.open.clear(); render() })
  $('nextMonth').addEventListener('click', () => { state.month = nextMonth(state.month); state.open.clear(); render() })
  $('month').addEventListener('change', e => { if (e.target.value && e.target.value <= TODAY_MONTH) { state.month = e.target.value; state.open.clear() } render() })
  $('team').addEventListener('change', e => { state.team = e.target.value; render() })
  $('body').addEventListener('click', e => {
    if (e.target.closest('#reconToggle')) { state.reconOpen = !state.reconOpen; render(); $('reconToggle')?.focus(); return }
    toggle(e.target.closest('tr.row-main[data-id]'))
  })
  $('body').addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { const r = e.target.closest('tr.row-main[data-id]'); if (r) { e.preventDefault(); toggle(r) } } })
  function toggle(row) {
    if (!row) return
    const id = row.dataset.id
    state.open.has(id) ? state.open.delete(id) : state.open.add(id)
    render()
    document.querySelector(`tr.row-main[data-id="${id}"]`)?.focus()
  }
  document.querySelectorAll('input[name=role]').forEach(r => r.addEventListener('change', e => { state.role = e.target.value; state.team = ''; state.open.clear(); if (!$('drawer').hidden) render() }))

  let toastTimer
  $('exportBtn').addEventListener('click', () => {
    const t = $('toast')
    t.textContent = `已导出「库存单月度统计_${state.month}.xlsx」（原型不生成文件）`
    t.classList.add('show')
    clearTimeout(toastTimer)
    toastTimer = setTimeout(() => t.classList.remove('show'), 2400)
  })

  if (location.hash === '#open') openDrawer()
})()
