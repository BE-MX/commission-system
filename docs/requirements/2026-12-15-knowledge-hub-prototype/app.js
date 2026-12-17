/* 原型渲染与交互：hash 路由，单页静态。v2：按 2026-12-15 Orchestrator 审查修订 */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const tag = (text, tone, icon) => `<span class="tag tag-${tone}">${icon ? ICON[icon] : ''}${text}</span>`;
const toneVars = (tone) => `--mink: var(${TONE[tone][0]}); --mbg: var(${TONE[tone][1]});`;
const ic = (name, size = 13) => ICON[name].replace('<svg', `<svg style="width:${size}px;height:${size}px;vertical-align:-2px"`);

const NAV = [
  { group: '知识中枢' },
  { id: 'home', label: '知识首页', icon: 'home', crumb: '知识首页' },
  { id: 'search', label: '速查', icon: 'search', crumb: '速查结果' },
  { id: 'inbox', label: '知识收件箱', icon: 'inbox', badge: 5, crumb: '知识收件箱' },
  { id: 'board', label: '高频问题榜', icon: 'chart', crumb: '高频问题榜' },
  { id: 'disclosure', label: '对客口径', icon: 'shield', badge: 3, crumb: '对客口径' },
  { group: '知识管理' },
  { id: 'editor', label: '编辑 · 样品政策', icon: 'doc', crumb: '知识管理 / 样品政策' },
  { id: 'diag', label: '覆盖诊断', icon: 'radar', crumb: '知识管理 / 覆盖诊断' },
  { group: '工作现场' },
  { id: 'desk', label: '私海助理 · 速查抽屉', icon: 'user', crumb: '私海助理' },
  { id: 'ext', label: 'WhatsApp 扩展', icon: 'chat', crumb: 'Chrome 扩展 · WhatsApp Web' },
  { id: 'minutes', label: '方舟洞见 · 周会确认', icon: 'meeting', crumb: '方舟洞见 / 周会纪要 / 决策确认' },
];

function toast(msg) {
  const wrap = $('#toasts');
  const el = document.createElement('div');
  el.className = 'toast'; el.innerHTML = `${ICON.check}<span>${msg}</span>`;
  wrap.appendChild(el);
  setTimeout(() => { el.classList.add('is-leaving'); setTimeout(() => el.remove(), 180); }, 1800);
}

function renderNav(active) {
  $('#nav').innerHTML = NAV.map((n) => n.group
    ? `<div class="nav-group">${n.group}</div>`
    : `<button class="nav-item ${n.id === active ? 'is-active' : ''}" data-go="${n.id}" type="button" ${n.id === active ? 'aria-current="page"' : ''}>${ICON[n.icon]}<span>${n.label}</span>${n.badge ? `<span class="badge">${n.badge}</span>` : ''}</button>`).join('');
}

const state = { aud: 'all', ai: 'idle', drafts: {}, inbox: 'k1', picked: {}, discTab: 'review', sec: 2, aud2: {}, extTab: 'kn', extRecommend: false, fromQueue: false, cand: null };

/* ─── ① 首页 ─── */
function pageHome() {
  const cats = CATS.map((c) => `
    <button class="cat ${c.isNew ? 'new' : ''}" style="${toneVars(c.tone)}" data-go="search" data-q="${c.name}" type="button">
      <span class="ico" aria-hidden="true">${ICON[c.icon]}</span><span class="wm" aria-hidden="true">${ICON[c.icon]}</span>
      <span class="name">${c.name}</span><span class="desc">${c.desc}</span>
      <span class="meta"><span><b>${c.n}</b>条</span><span>近 30 天更新 <b>${c.upd}</b></span>${c.due ? `<span class="warn">待复核 ${c.due}</span>` : ''}</span>
    </button>`).join('');
  return `
  <section class="home-hero lg-card is-static">
    <div>
      <h1>客户问什么，这里都有一口径答案</h1>
      <form class="bigsearch" data-search-form>
        ${ICON.search}<label class="sr-only" for="homeQ">搜索知识</label><input id="homeQ" name="q" placeholder="输入客户的问题或关键词，如 sample fee、#613、MOQ" autocomplete="off">
        <button class="btn btn-primary" type="submit">速查</button>
      </form>
      <div class="chips">${['样品费', 'MOQ', '春节交期', '#613', '#1', '双抽比例', '色差', 'DDP'].map((t) => `<button class="chip" data-go="search" data-q="${t}" type="button">${t}</button>`).join('')}</div>
    </div>
    <div class="todo">
      <div class="todo-title">我的待办</div>
      <button class="todo-item" data-go="inbox" type="button"><span class="ic" style="color:var(--tag-danger-text);background:var(--tag-danger-bg)">${ICON.inbox}</span><span>知识收件箱<small>2 条冲突 · 最早 31 小时后升级</small></span><b>5</b></button>
      <button class="todo-item" data-go="disclosure" type="button"><span class="ic" style="color:var(--tag-warning-text);background:var(--tag-warning-bg)">${ICON.shield}</span><span>对客口径待审<small>1 条必带红线待重审 · 自动接管已转人工</small></span><b>3</b></button>
      <button class="todo-item" data-go="editor" type="button"><span class="ic" style="color:var(--tag-info-text);background:var(--tag-info-bg)">${ICON.clock}</span><span>到期待复核<small>本周到期</small></span><b>13</b></button>
    </div>
  </section>
  <div class="cat-grid">${cats}</div>
  <div class="home-bottom">
    <section class="lg-card is-static">
      <h2 class="section-title">最近更新</h2>
      ${[['交易与售后条款 › 样品政策', 'v6', '12-02', '补充 60 天抵扣期限'], ['百问百答 › 交期', 'v4', '11-28', '新增春节临时交期段（1/15 生效）'], ['发质工艺 › 双抽比例', 'v3', '11-20', '补充 18–22 寸比例'], ['红线与禁用口径 › 使用寿命', 'v2', '11-14', '新增禁用表述 3 条']]
        .map(([t, v, d, n]) => `<div class="list-line"><span class="t">${t} <span class="muted">· ${n}</span></span>${tag(v, 'neutral')}<span class="muted num">${d}</span></div>`).join('')}
    </section>
    <section class="lg-card is-static">
      <h2 class="section-title">本周缺口</h2>
      ${BOARD.filter((b) => b.st !== 'ok').slice(0, 4).map((b) => `<div class="list-line"><span class="t">${b.intent}</span><span class="muted num">${b.d7} 次</span><button class="link" data-go="inbox" type="button">${ICON.doc}去补写</button></div>`).join('')}
    </section>
  </div>`;
}

/* ─── ② 速查 ─── */
function enBlock(r) {
  if (r.hasEn) return `<div class="kcard-en"><span class="lab">STANDARD ENGLISH · 已审核</span>${r.en}</div>`;
  if (state.drafts[r.id]) return `<div class="kcard-en draft"><span class="lab">AI 临时翻译 · 发送前核对数字与限定条件</span>${r.draft}</div>`;
  return '';
}
function kcardCustomer(r, { compact = false, fill = false } = {}) {
  if (!r.approved) {
    return `<article class="kcard lg-card is-static">
      <div class="kcard-head">${tag('对客口径待核准', 'warning', 'clock')}<h3>${r.title}</h3></div>
      <div class="kcard-body">${r.zh}</div>
      <div class="kcard-foot"><span class="lock-note">${ICON.lock}管理员核准前不能直接发给客户</span><span class="grow"></span><span class="cite">${ICON.link}${r.path} · ${r.ver}</span></div>
    </article>`;
  }
  const enAction = r.hasEn
    ? `<button class="btn ${fill ? 'btn-secondary' : 'btn-primary'} btn-xs" data-copy="英文" type="button">${ICON.copy}复制英文</button>`
    : state.drafts[r.id]
      ? `<button class="btn btn-soft btn-xs" data-copy="AI 草译（发送前请核对）" type="button">${ICON.copy}复制草译</button>`
      : `<button class="btn btn-soft btn-xs" data-draft="${r.id}" type="button">${ICON.spark}生成 AI 草译</button>`;
  return `<article class="kcard lg-card is-static">
    <div class="kcard-head">${tag('已核准对客', 'success', 'check')}<h3>${r.title}</h3>${compact ? '' : `<span class="muted num" style="font-size:12px">相关度 ${Math.round(r.score * 100)}</span>`}</div>
    <div class="kcard-body">${r.zh}</div>
    ${enBlock(r)}
    <div class="kcard-foot">
      ${fill && r.hasEn ? `<button class="btn btn-primary btn-xs" data-fill type="button">${ICON.chat}填入输入框</button>` : ''}
      ${enAction}
      <button class="btn btn-secondary btn-xs" data-copy="中文" type="button">${ICON.copy}复制中文</button>
      <span class="grow"></span>
      ${compact ? '' : r.tags.map((t) => tag(t, 'neutral')).join('')}
      <span class="cite">${ICON.link}${r.path} · ${r.ver}</span>
    </div>
  </article>`;
}
function kcardInternal(r) {
  return `<article class="kcard lg-card is-static internal">
    <div class="kcard-head">${tag('内部策略', 'info', 'lock')}<h3>${r.title}</h3></div>
    <div class="kcard-body">${r.zh}</div>
    <div class="kcard-foot"><span class="lock-note">${ICON.lock}仅内部阅读</span><span class="grow"></span><span class="cite">${ICON.link}${r.path} · ${r.ver}</span></div>
  </article>`;
}
function redlineBox() {
  return `<div class="redline" role="note">${ICON.alert}<div><b>红线提醒 · ${RESULTS.redline.title}</b><p>${RESULTS.redline.text}</p><span class="cite" style="color:inherit">${RESULTS.redline.cite}</span></div></div>`;
}
function pageSearch(q) {
  q = q || 'sample fee';
  const nothing = /^(xyz|无结果)/i.test(q);
  const showC = state.aud !== 'internal', showI = state.aud !== 'customer';
  const ai = state.ai === 'idle'
    ? `<button class="btn btn-secondary" data-ai type="button" style="width:100%">${ICON.spark}生成综合回答</button>`
    : state.ai === 'loading'
      ? `<div class="ai-answer" aria-busy="true"><div class="skeleton" style="width:92%"></div><div class="skeleton" style="width:78%"></div><div class="skeleton" style="width:60%"></div></div>`
      : `<div class="ai-answer">${RESULTS.ai}</div><p class="ai-note">${ic('lock')} 仅供内部速读；对客发送请用左侧已核准卡片</p>`;
  const results = nothing
    ? `<div class="empty lg-card is-static">${ICON.search}<b>没有找到已发布知识</b>换个说法或用英文试试；这个问题已记入本周高频问题榜。<div class="row" style="justify-content:center;margin-top:12px"><button class="btn btn-secondary btn-sm" data-go="search" data-q="sample fee" type="button">示例：sample fee</button><button class="btn btn-soft btn-sm" data-go="board" type="button">${ICON.chart}查看问题榜</button></div></div>`
    : `<div class="result-meta"><span>5 段 · 38ms</span><span>已同义扩展：sample → 样品</span></div>
      ${redlineBox()}
      ${showC ? `<div class="group-label" style="color:var(--tag-success-text)">${ICON.check}对客口径</div>${RESULTS.customer.map((r) => kcardCustomer(r)).join('')}` : ''}
      ${showI ? `<div class="group-label" style="color:var(--tag-info-text)">${ICON.lock}内部策略</div>${RESULTS.internal.map(kcardInternal).join('')}` : ''}`;
  return `
  <section class="search-top lg-card is-static">
    <form class="bigsearch" data-search-form style="height:44px">${ICON.search}<label class="sr-only" for="q">搜索知识</label><input id="q" name="q" value="${q}" autocomplete="off"><button class="btn btn-primary btn-sm" type="submit">速查</button></form>
    <div class="filter-row">
      <div class="seg" role="tablist" aria-label="受众">${[['all', '全部'], ['customer', '对客口径'], ['internal', '内部策略']].map(([k, l]) => `<button role="tab" aria-selected="${state.aud === k}" class="${state.aud === k ? 'is-on' : ''}" data-aud="${k}" type="button">${l}</button>`).join('')}</div>
      ${['全部分类', '交易与售后条款', '百问百答', '发质工艺', '销售 SOP'].map((t, i) => `<button class="chip ${i === 0 ? 'is-on' : ''}" type="button" data-chip aria-pressed="${i === 0}">${t}</button>`).join('')}
    </div>
  </section>
  <div class="search-shell">
    <div>${results}</div>
    <aside class="ai-box lg-card is-static">
      <h3>${ICON.spark}AI 综合回答</h3>
      ${ai}
      <div class="feedback"><button class="btn btn-ghost btn-xs" data-fb="已记为「没找到」，进入本周高频问题榜" type="button">没找到</button><button class="btn btn-ghost btn-xs" data-fb="已反馈「答错了」，负责人会收到候选" type="button">答错了</button><button class="btn btn-ghost btn-xs" data-fb="已记为「过时了」，已提醒负责人复核" type="button">过时了</button></div>
    </aside>
  </div>`;
}

/* ─── ③ 收件箱 ─── */
function pageInbox() {
  const cur = INBOX.find((x) => x.id === state.inbox);
  const groups = {};
  INBOX.forEach((x) => { (groups[x.group] ||= []).push(x); });
  const list = Object.entries(groups).map(([g, xs]) => `<div class="ib-group">${ic('doc', 12)}${g}${xs.length > 1 ? `<span class="muted" style="margin-left:auto">同一文档 ${xs.length} 条 · 可合并处理</span>` : ''}</div>${xs.map((x) => `
    <div class="ib-row">
      ${xs.length > 1 ? `<input type="checkbox" class="ib-check" data-pick="${x.id}" aria-label="合并处理：${x.title}" ${state.picked[x.id] ? 'checked' : ''}>` : ''}
      <button class="ib-item ${x.id === state.inbox ? 'is-on' : ''}" data-ib="${x.id}" type="button">
        <div class="row">${tag(VERDICT[x.verdict][0], VERDICT[x.verdict][1])}${x.sla ? `<span class="sla" style="margin-left:auto;font-size:11.5px">${x.sla} 小时后升级</span>` : ''}</div>
        <div class="t">${x.title}</div>
        <div class="s"><span>${x.source}</span><span>证据 ${x.ev}</span></div>
      </button>
    </div>`).join('')}`).join('');
  const isNew = cur.verdict === 'new';
  const picked = INBOX.filter((x) => x.group === cur.group && state.picked[x.id]).map((x) => x.id);
  const diff = isNew
    ? `<div class="banner info" style="margin-top:16px">${ICON.qa}<span class="grow">库内没有相近知识。打开编辑器时会预填买家问法变体，由你补写标准答案。</span></div>`
    : `<div class="diff"><div class="diff-col diff-old"><div class="lab"><span>线上版本</span><span>v6</span></div>${cur.old}</div><div class="diff-col diff-new"><div class="lab"><span>建议</span><span>在编辑器中确认排版</span></div>${cur.neu}</div></div>`;
  return `
  <div class="page-head"><div><h1>知识收件箱</h1><p>新来源已和已有知识比对好；在编辑器里确认后进入审批。</p></div></div>
  <div class="inbox">
    <section class="inbox-list lg-card is-static" aria-label="候选列表">
      <div class="seg" style="margin:4px 4px 6px">${['全部 5', '冲突 1', '临时 1', '新增 1', '补充 1'].map((t, i) => `<button class="${i === 0 ? 'is-on' : ''}" type="button" data-chip aria-pressed="${i === 0}">${t}</button>`).join('')}</div>
      ${list}
    </section>
    <section class="ib-detail lg-card is-static">
      <div class="row">${tag(VERDICT[cur.verdict][0], VERDICT[cur.verdict][1])}${tag(cur.authority, 'gold')}<span class="muted" style="font-size:12px">${cur.source}</span></div>
      <h2>${cur.title}</h2>
      ${diff}
      <dl class="kv"><dt>适用范围</dt><dd>${cur.apply}</dd><dt>有效期</dt><dd>${cur.valid}</dd>
        ${cur.affects.length ? `<dt>同时影响</dt><dd>${cur.affects.map((a) => `<div>${ic('link')} ${a} <span class="muted">· 另起一份草稿</span></div>`).join('')}</dd>` : ''}</dl>
      <h3 class="section-title" style="font-size:13px">证据（已脱敏）</h3>
      ${cur.evidence.map((e) => `<div class="evi"><div class="h">${ic('eye')}${e.h}</div><q>${e.q}</q></div>`).join('')}
      <div class="action-bar">
        <button class="btn btn-primary" data-open-editor type="button">${ICON.doc}${picked.length > 1 ? `合并 ${picked.length} 条，去编辑器处理` : isNew ? '去编辑器补写' : '去编辑器处理'}</button>
        <div class="menu"><button class="btn btn-ghost" data-ignore type="button" aria-haspopup="menu">忽略</button></div>
        <span class="grow"></span>
        ${cur.sla ? `<span class="muted" style="font-size:12px">${ic('clock')} 未处理将在 <b class="sla">${cur.sla} 小时</b>后升级给管理员</span>` : ''}
      </div>
    </section>
  </div>`;
}

/* ─── ④ 问题榜 ─── */
function pageBoard() {
  const st = { ok: ['已覆盖', 'success', 'var(--button-success-bg)'], low: ['命中弱', 'warning', 'var(--button-warning-bg)'], none: ['无标准答案', 'danger', 'var(--button-danger-bg)'] };
  const metric = (lab, val, unit, tone, icon) => `<div class="metric" style="${toneVars(tone)}"><span class="ico" aria-hidden="true">${ICON[icon]}</span><span class="wm" aria-hidden="true">${ICON[icon]}</span><span class="lab">${lab}</span><span class="val">${val}<small>${unit}</small></span></div>`;
  return `
  <div class="page-head"><div><h1>高频问题榜</h1><p>已纳入账号的买家问题，脱敏并按意图聚类。</p></div></div>
  <div class="banner warn">${ICON.alert}<span class="grow">2 个 WhatsApp 账号未纳入：持有人尚未开启 AI 分析授权。</span><button class="link" data-go="diag" type="button">${ICON.radar}查看并提醒</button></div>
  <div class="metrics">${metric('本周买家问题', '312', '条', 'gold', 'chat')}${metric('有标准答案', '78', '%', 'success', 'check')}${metric('无标准答案', '9', '类', 'danger', 'qa')}${metric('新出现的问题', '14', '类', 'violet', 'spark')}</div>
  <section class="panel lg-card is-static">
    <div class="panel-bar">
      <label class="sr-only" for="week">统计周</label><select id="week" class="input" style="min-width:230px"><option>2026-12-08 ~ 12-14（本周）</option><option>2026-12-01 ~ 12-07</option></select>
      <div class="seg">${['全部', '无标准答案', '命中弱'].map((t, i) => `<button class="${i === 0 ? 'is-on' : ''}" type="button" data-chip aria-pressed="${i === 0}">${t}</button>`).join('')}</div>
      <span class="grow"></span><span class="muted" style="font-size:12px">例句仅在 ≥3 个独立会话出现后展示</span>
    </div>
    <table class="tbl"><thead><tr><th>排名</th><th>问题（规范意图）</th><th>7 天</th><th>30 天</th><th>最佳命中段</th><th>命中度</th><th>状态</th><th>操作</th></tr></thead>
    <tbody>${BOARD.map((b, i) => `<tr><td class="muted num">${i + 1}</td><td><b style="font-weight:600">${b.intent}</b><div class="variants">${b.d30 >= 15 ? `“${b.v}”` : '例句待累积'}</div></td><td class="num">${b.d7}</td><td class="num muted">${b.d30}</td><td style="font-size:12.5px">${b.best}</td>
      <td><span class="score" style="--w:${Math.round(b.score * 100)}%;--c:${st[b.st][2]}"><i></i><span class="num muted" style="font-size:12px">${Math.round(b.score * 100)}</span></span></td>
      <td>${tag(st[b.st][0], st[b.st][1])}</td><td>${b.st === 'ok' ? `<button class="link" data-go="search" data-q="${b.intent}" type="button">${ICON.eye}查看</button>` : `<button class="link" data-go="inbox" type="button">${ICON.doc}去补写</button>`}</td></tr>`).join('')}</tbody></table>
    <div class="pager"><span class="muted">共 46 类</span><span class="grow"></span><button class="btn btn-secondary btn-xs" type="button" disabled>上一页</button><span class="num">1 / 5</span><button class="btn btn-secondary btn-xs" type="button">下一页</button></div>
  </section>`;
}

/* ─── ⑤ 对客口径 ─── */
function pageDisclosure() {
  let body;
  if (state.discTab === 'active') {
    body = `<section class="panel lg-card is-static"><div class="panel-bar"><label class="sr-only" for="dq">搜索</label><input id="dq" class="input" placeholder="搜索文档或段落" style="min-width:260px"><span class="grow"></span><span class="muted" style="font-size:12px">内容未变的段在文档修订后自动继承授权</span></div>
      <table class="tbl"><thead><tr><th>文档</th><th>段落</th><th>用途</th><th>每次必带</th><th>操作</th></tr></thead><tbody>
      ${DISC_ACTIVE.map(([d, s, p, m]) => `<tr><td>${d}</td><td>${s}</td><td>${tag(PURPOSE[p][0], PURPOSE[p][1])}</td><td>${m ? tag('必带', 'danger') : '<span class="muted">—</span>'}</td><td><button class="link" type="button">${ICON.eye}查看</button><button class="link danger" data-block type="button">${ICON.ban}熔断</button></td></tr>`).join('')}
      </tbody></table><div class="pager"><span class="muted">共 21 段</span><span class="grow"></span><span class="num">1 / 5</span></div></section>`;
  } else {
    const items = DISC.filter((d) => (state.discTab === 'review' ? d.state === 'review' : state.discTab === 'new' ? d.state === 'new' : false));
    body = items.length ? items.map((d) => `
    <article class="dcard lg-card is-static" data-disc="${d.id}">
      <div>
        <div class="row">${tag(PURPOSE[d.purpose][0], PURPOSE[d.purpose][1])}${d.mandatory ? tag('每次必带', 'danger', 'alert') : ''}<span class="muted" style="font-size:12px">${d.sec}</span></div>
        <h3>${d.doc}</h3>
        <div class="reason">${ICON.alert}${d.reason}</div>
        ${d.old ? `<div class="diff" style="margin:0 0 10px"><div class="diff-col diff-old"><div class="lab"><span>已授权版本</span></div>${d.old}</div><div class="diff-col diff-new"><div class="lab"><span>待授权版本</span></div>${d.neu}</div></div>` : `<div class="diff-col diff-new" style="margin-bottom:10px"><div class="lab"><span>申请对客引用</span></div>${d.neu}</div>`}
        <div class="row" style="flex-wrap:wrap"><span class="muted" style="font-size:12px">问法别名</span><div class="alias-chips">${d.aliases.map((a) => `<span class="alias">${a}</span>`).join('')}<button class="alias add" type="button">+ 添加</button></div></div>
      </div>
      <div class="side-actions">
        ${d.purpose === 'public_fact' ? `<div class="toggle"><span>金额可由此段背书</span><button class="switch" role="switch" aria-checked="${d.price}" data-switch type="button" aria-label="金额可由此段背书"></button></div>
        <div class="toggle"><span>可作为复用素材</span><button class="switch" role="switch" aria-checked="true" data-switch type="button" aria-label="可作为复用素材"></button></div>
        <label class="field" style="margin:4px 0 0">有效期至<input class="input" type="date"></label>` : `<div class="muted" style="font-size:12px;line-height:1.6">每次自动回复都会附上；不参与金额背书。</div>`}
        <button class="btn btn-success" data-approve type="button">${ICON.check}批准生效</button>
        <button class="btn btn-secondary" data-return type="button">退回修改</button>
        <button class="link danger" data-block type="button" style="align-self:flex-start">${ICON.ban}熔断此段</button>
      </div>
    </article>`).join('')
      : `<div class="empty lg-card is-static">${ICON.shield}<b>没有已熔断的段落</b>熔断的段会立即退出自动回复和对客复制。</div>`;
  }
  return `
  <div class="page-head"><div><h1>对客口径</h1><p>哪些段落可被自动回复引用、可被业务员直接发给客户。仅管理员可批准。</p></div></div>
  <div class="banner danger">${ICON.alert}<span class="grow"><b>必带红线「色差」待重审</b>：批准前自动接管一律转人工，不会外发。</span></div>
  <div class="tabs-line" role="tablist">${[['review', '待重审', 2], ['new', '新申请', 1], ['active', '生效中', 21], ['blocked', '已熔断', 0]].map(([k, l, c]) => `<button class="${state.discTab === k ? 'is-on' : ''}" data-dtab="${k}" type="button" role="tab" aria-selected="${state.discTab === k}">${l}<span class="cnt num">${c}</span></button>`).join('')}</div>
  ${body}`;
}

/* ─── ⑥ 周会决策确认 ─── */
function pageMinutes() {
  const blocks = [];
  MINUTES.md.forEach(([t, a, b]) => {
    if (t === 'h') blocks.push({ h: a, parts: [] });
    else blocks[blocks.length - 1].parts.push(t === 'p' ? a : `<mark data-mk="${a}">${b}</mark>`);
  });
  const md = blocks.map((x) => `<h4>${x.h}</h4><p>${x.parts.join('')}</p>`).join('');
  const decs = MINUTES.decisions.map((d, i) => `
    <article class="dec lg-card is-static ${d.on ? '' : 'is-off'}" data-dec="${d.id}">
      <div class="dec-head"><label class="row" style="gap:6px;font:700 13px var(--font-display)"><input type="checkbox" ${d.on ? 'checked' : ''} data-dec-on style="accent-color:var(--color-primary)">决策 ${i + 1}</label>
        ${d.trial ? tag('待定 · 不进入知识', 'neutral') : tag('确认后为最高权威', 'gold')}<span class="grow"></span><button class="link" data-focus="${d.id}" type="button">${ICON.eye}定位原文</button></div>
      <label class="sr-only" for="dt${i}">决策内容</label><textarea id="dt${i}" class="input">${d.text}</textarea>
      <div class="dec-grid"><label>适用市场<select class="input"><option>${d.market}</option></select></label><label>产品线<select class="input"><option>${d.product}</option></select></label><label>性质<select class="input"><option>${d.trial ? '待定' : d.to ? '临时（到期回退）' : '长期'}</option></select></label>
        <label>生效日<input class="input" type="date" value="${d.from}"></label><label>截止日<input class="input" type="date" value="${d.to}"></label><span class="muted dec-hint">${d.to ? '截止后只下线这一段，原口径自动恢复' : ''}</span></div>
      <div class="affected"><div class="h">要修订的知识</div>${d.affects.map(([a, on]) => `<label><input type="checkbox" ${on ? 'checked' : ''}>${a}</label>`).join('')}</div>
    </article>`).join('');
  return `
  <div class="page-head"><div><h1>确认本次周会的决策</h1><p>${MINUTES.title} · 上传人：亮哥</p></div></div>
  <div class="steps"><span class="step done"><i>✓</i>上传 MD</span><span class="step-line"></span><span class="step done"><i>✓</i>AI 提取决策</span><span class="step-line"></span><span class="step cur"><i>3</i>核对原文与决策</span><span class="step-line"></span><span class="step"><i>4</i>逐篇修订知识</span></div>
  <div class="banner info">${ICON.lock}<span class="grow">确认前，这份纪要只有上传人和管理员能看到。</span></div>
  <div class="confirm">
    <section class="md-view lg-card is-static" aria-label="转写原文">${md}</section>
    <div>${decs}
      <div class="sticky-foot lg-card is-static"><span class="muted" style="font-size:12.5px">确认后打开 <b class="num" style="color:var(--text-primary)">${MINUTES.queue}</b> 篇知识的修订队列，改完逐篇提交审批</span><span class="grow"></span><button class="btn btn-ghost" type="button">稍后再确认</button><button class="btn btn-primary" data-confirm-min type="button">${ICON.check}确认并开始修订</button></div>
    </div>
  </div>`;
}

/* ─── ⑦ 编辑器 ─── */
function pageEditor() {
  const cur = DOC.sections[state.sec];
  const aud = state.aud2[state.sec] || cur.aud;
  const audTag = (s, a) => a === 'internal' ? tag('内部', 'info') : a === 'redline' ? tag('红线', 'danger')
    : s.disc === 'active' ? tag('对客 · 已核准', 'success', 'shield') : tag('对客 · 待核准', 'warning', 'clock');
  const dotC = { customer: 'var(--button-success-bg)', internal: 'var(--tag-info-text)', redline: 'var(--button-danger-bg)' };
  const queue = state.fromQueue ? `<div class="banner info" style="margin-bottom:12px">${ICON.meeting}<span class="grow">周会修订队列 1 / ${MINUTES.queue}：常规交期 · 春节临时交期</span><button class="link" type="button">${ICON.route}下一篇</button></div>` : '';
  const cand = state.cand ? INBOX.find((x) => x.id === state.cand) : null;
  const candPanel = cand ? `<div class="mp-sec cand"><h4>收件箱建议 ${tag(VERDICT[cand.verdict][0], VERDICT[cand.verdict][1])}</h4>
      <p class="muted" style="font-size:11.5px;margin:0 0 8px">目标：${cand.group}（原型统一以《样品政策》示意编辑器）</p>
      <div class="evi" style="background:var(--surface)">${cand.neu || '补写标准答案；买家问法已预填到别名。'}</div>
      <div class="row" style="flex-wrap:wrap"><button class="btn btn-primary btn-xs" data-insert="替换当前段" type="button">替换当前段</button><button class="btn btn-secondary btn-xs" data-insert="已在下方插入新段" type="button">在下方插入</button></div>
      <p class="muted" style="font-size:11.5px;margin:8px 0 0">提交审批通过后，这条建议自动标为已处理。</p></div>` : '';
  return `
  ${queue}
  <div class="editor">
    <nav class="outline lg-card is-static" aria-label="大纲"><div class="outline-title">大纲</div>${DOC.sections.map((s, i) => `<a href="#editor" class="${i === state.sec ? 'is-on' : ''}" data-sec="${i}"><span class="dot" style="background:${dotC[state.aud2[i] || s.aud]}"></span>${s.h}</a>`).join('')}</nav>
    <article class="doc lg-card is-static">
      <div class="doc-status">${tag('草稿 v7', 'gold')}<span>线上 v6 · 2026-12-02 发布</span><span class="grow"></span><span>已自动保存</span><button class="btn btn-primary btn-sm" data-submit type="button">提交审批</button></div>
      <h1>${DOC.title}</h1>
      ${DOC.sections.map((s, i) => `<section class="sec ${i === state.sec ? 'is-on' : ''}" data-sec="${i}"><div class="sec-tags">${audTag(s, state.aud2[i] || s.aud)}</div><h2>${s.h}</h2>${s.body}</section>`).join('')}
    </article>
    <aside class="meta-panel lg-card is-static">
      ${candPanel}
      <div class="mp-sec"><h4>文档属性 <span class="muted" style="font:500 11px var(--font-body)">随审批生效</span></h4>
        <div class="field"><span>知识分类</span><select class="input" aria-label="知识分类"><option>交易与售后条款</option>${CATS.map((c) => `<option>${c.name}</option>`).join('')}</select></div>
        <div class="field"><span>单元类型</span><select class="input" aria-label="单元类型"><option>政策条款</option><option>问答</option><option>异议应对</option><option>SOP 步骤</option></select></div>
        <div class="field"><span>适用市场</span><div class="pick">${['全部', '欧美线', '非洲线', '中东', '东南亚'].map((t, i) => `<button class="${i === 0 ? 'is-on' : ''}" data-pick-opt aria-pressed="${i === 0}" type="button">${t}</button>`).join('')}</div></div>
        <div class="field"><span>客群</span><div class="pick">${['批发', '沙龙', '零售', '品牌商'].map((t, i) => `<button class="${i < 2 ? 'is-on' : ''}" data-pick-opt aria-pressed="${i < 2}" type="button">${t}</button>`).join('')}</div></div>
        <div class="field-row"><label class="field">复核日期<input class="input" type="date" value="2027-03-01"></label><label class="field">负责人<select class="input"><option>管理员</option></select></label></div>
      </div>
      <div class="mp-sec"><h4>本段：${cur.h}</h4>
        <div class="field"><span>这段给谁看</span></div>
        <div class="aud-seg" role="radiogroup" aria-label="受众">${[['customer', 'c', '对客', '需管理员核准'], ['internal', 'i', '内部', '只读'], ['redline', 'r', '红线', '检索时置顶']].map(([k, c, b, s]) => `<button class="${c} ${aud === k ? 'is-on' : ''}" data-aud2="${k}" role="radio" aria-checked="${aud === k}" type="button"><b>${b}</b><small>${s}</small></button>`).join('')}</div>
        <div class="field" style="margin-top:12px"><span>问法别名</span><div class="alias-chips">${['sample fee', 'free sample', '样品收费', '样品能退吗'].map((a) => `<span class="alias">${a}</span>`).join('')}<button class="alias add" type="button">+ 添加</button></div></div>
        <div class="field-row"><label class="field">本段生效日<input class="input" type="date"></label><label class="field">本段截止日<input class="input" type="date"></label></div>
        ${aud === 'customer' ? `<label class="field">标准英文<textarea class="input" rows="4">Samples of in-stock natural-color wefts are charged at the standard price, with shipping paid by the buyer...</textarea></label>` : ''}
        ${aud === 'customer' && cur.disc === 'active' ? `<div class="disc-state">${ic('shield')} 已核准对客（v6）。本段内容不变则发布后自动沿用；内容改了需重新核准，期间不对客展示。</div>`
          : aud === 'customer' ? `<div class="disc-state warn">提交后进入审批；管理员可在同一页一并核准对客口径。核准前按内部只读展示。</div>`
          : aud === 'redline' && cur.disc === 'active' ? `<div class="disc-state">${ic('shield')} 自动回复每次必带。若内容改动，核准前自动接管一律转人工。</div>` : ''}
      </div>
    </aside>
  </div>`;
}

/* ─── ⑧ 私海助理 + 抽屉 ─── */
function pageDesk() {
  return `
  <div class="page-head"><div><h1>私海助理</h1><p>客户工作现场</p></div></div>
  <div class="desk">
    <nav class="desk-list lg-card is-static">${DESK.map((d) => `<div class="desk-row ${d.on ? 'is-on' : ''}">${d.n}<small>${d.s}</small></div>`).join('')}</nav>
    <section class="desk-main lg-card is-static">
      <div class="action-row"><h2 class="section-title" style="margin:0">Glam Hair Studio</h2>${tag('沙龙连锁', 'violet')}${tag('美国', 'neutral')}<span class="grow"></span><button class="btn btn-primary btn-sm" data-drawer type="button">${ICON.search}查知识</button></div>
      <div class="timeline">
        <div class="ev"><small>今天 10:07 · WhatsApp</small>客户询问能否先寄免费样品，并问到亚特兰大的时效。</div>
        <div class="ev"><small>12-10 · 邮件</small>发送 #613 双抽发帘报价单。</div>
        <div class="ev"><small>12-03 · 背调</small>门店 6 家，主营接发与头套定制。</div>
      </div>
    </section>
  </div>`;
}
function openDrawer() {
  const host = $('#overlay');
  host.innerHTML = `<div class="scrim" data-close></div>
  <aside class="drawer" role="dialog" aria-modal="true" aria-label="知识速查">
    <div class="drawer-head"><h3>知识速查<button class="btn btn-ghost btn-xs" data-close type="button" aria-label="关闭">${ICON.x}</button></h3>
      <form class="bigsearch" style="height:40px" data-noop>${ICON.search}<label class="sr-only" for="dq2">搜索知识</label><input id="dq2" value="free sample" autocomplete="off"></form>
      <p class="ctx-hint">按当前客户筛选：${tag('沙龙连锁', 'violet')}${tag('欧美线', 'neutral')}</p></div>
    <div class="drawer-body">${redlineBox()}<div class="group-label" style="color:var(--tag-success-text)">${ICON.check}对客口径</div>${RESULTS.customer.slice(0, 2).map((r) => kcardCustomer(r, { compact: true })).join('')}<div class="group-label" style="color:var(--tag-info-text)">${ICON.lock}内部策略</div>${kcardInternal(RESULTS.internal[1])}</div>
  </aside>`;
  setTimeout(() => $('.drawer input', host)?.focus(), 30);
}
function closeOverlay() {
  const host = $('#overlay');
  const d = $('.drawer', host), s = $('.scrim', host);
  if (d) { d.classList.add('is-leaving'); s.classList.add('is-leaving'); setTimeout(() => { host.innerHTML = ''; }, 200); }
  else host.innerHTML = '';
}

/* ─── ⑨ 扩展：对齐真实形态（输入框上方工具栏 + 展开面板） ─── */
function pageExt() {
  const knBody = `
    <form class="bigsearch" style="height:38px" data-noop>${ICON.search}<label class="sr-only" for="eq">搜索知识</label><input id="eq" placeholder="搜已核准口径：sample、MOQ、#613…" autocomplete="off" ${state.extRecommend ? 'value="free sample"' : ''}></form>
    <div class="chips" style="margin-top:8px">${['样品费', '交期', 'MOQ', '#613'].map((t) => `<button class="chip" type="button">${t}</button>`).join('')}<button class="chip" data-recommend type="button">${ic('spark', 12)} 按当前对话推荐</button></div>
    ${state.extRecommend ? `<div class="ext-results">${redlineBox()}${kcardCustomer(RESULTS.customer[0], { compact: true, fill: true })}</div>`
      : `<p class="muted" style="font-size:12px;margin:12px 2px 0">只显示管理员已核准的对客口径。点「按当前对话推荐」才会读取最近消息。</p>`}`;
  const panels = { kn: knBody, rp: '<div class="empty" style="padding:30px">现有「建议回复」，本次不改</div>', cx: '<div class="empty" style="padding:30px">现有「聊天上下文」，本次不改</div>', iq: '<div class="empty" style="padding:30px">现有「询盘与接管」，本次不改</div>' };
  return `
  <div class="page-head"><div><h1>WhatsApp Web · 方舟扩展</h1><p>在现有回复面板中新增「知识」页签</p></div></div>
  <div class="wa">
    <div class="wa-list"><div class="hd">Chats</div>${[['Glam Hair Studio', 'And how long to ship to Atlanta?', 'var(--color-primary)', true], ['Lagos Luxe Hair', 'Do you do DDP?', 'var(--tag-info-text)'], ['Bella Extensions', 'Thanks!', 'var(--metric-violet-ink)']].map(([n, m, c, on]) => `<div class="wa-chat-row ${on ? 'is-on' : ''}"><span class="wa-av" style="background:${c}">${n[0]}</span><div style="min-width:0">${n}<small>${m}</small></div></div>`).join('')}</div>
    <div class="wa-main"><div class="hd"><span class="wa-av" style="background:var(--color-primary);width:36px;height:36px">G</span>Glam Hair Studio</div>
      <div class="wa-msgs">${WA_MSGS.map(([d, t, tm]) => `<div class="bub ${d}">${t}<small>${tm}</small></div>`).join('')}</div>
      <div class="ext-panel" role="region" aria-label="方舟回复面板">
        <div class="ext-tabs" role="tablist">${[['rp', '建议回复'], ['cx', '聊天上下文'], ['iq', '询盘与接管'], ['kn', '知识']].map(([k, l]) => `<button class="${state.extTab === k ? 'is-on' : ''}" data-ext="${k}" type="button" role="tab" aria-selected="${state.extTab === k}">${l}</button>`).join('')}<span class="grow"></span><button class="btn btn-ghost btn-xs" data-distill type="button">${ICON.spark}提炼为 FAQ</button></div>
        <div class="ext-body">${panels[state.extTab]}</div>
      </div>
      <div class="ext-toolbar"><span class="logo-mark">L</span><span>方舟</span>${tag('自动接管：关', 'neutral')}<span class="grow"></span><span class="muted" style="font-size:12px">译成 English</span></div>
      <div class="wa-input"><span id="waInput">${state.filled ? state.filled : 'Type a message'}</span></div>
    </div>
  </div>`;
}
function openDistill() {
  $('#overlay').innerHTML = `<div class="dialog-scrim" data-close-bg><div class="dialog" role="dialog" aria-modal="true" aria-labelledby="dlgT">
    <div class="dialog-hd"><span id="dlgT">提炼为 FAQ</span><button class="btn btn-ghost btn-xs" data-close type="button" aria-label="关闭">${ICON.x}</button></div>
    <div class="dialog-bd">
      <p style="margin:0 0 10px;color:var(--text-secondary)">以下是脱敏后会提交的内容：</p>
      <div class="evi"><div class="h">买家问题</div><q>Can I get a free sample first? If quality is good I will order <span class="mask">[数量]</span>.</q></div>
      <div class="evi"><div class="h">你的回复</div><q>We charge the sample at standard price, and the fee is credited to your first order within 60 days.</q></div>
      <label class="field" style="margin-top:10px">建议归类<select class="input"><option>百问百答 › 样品</option></select></label>
      <label class="consent"><input type="checkbox" data-consent>这段回复是我本人写的（不是自动回复生成），同意把脱敏片段共享给知识负责人。</label>
    </div>
    <div class="dialog-ft"><button class="btn btn-ghost" data-close type="button">取消</button><button class="btn btn-primary" data-distill-ok type="button" disabled>提交到知识收件箱</button></div>
  </div></div>`;
}

/* ─── ⑩ 覆盖诊断 ─── */
function pageDiag() {
  const roleTag = { all: tag('可读', 'success'), member: tag('可读', 'success'), none: tag('不可读', 'danger'), managed: tag('不检索', 'neutral') };
  return `
  <div class="page-head"><div><h1>覆盖诊断</h1><p>Agent 没查到时，先看是库里没有，还是账号没权限。</p></div></div>
  <div class="diag">
    <section class="lg-card is-static">
      <div class="action-row"><h2 class="section-title" style="margin:0">账号可读范围</h2><span class="grow"></span><label class="sr-only" for="acc">账号</label><select id="acc" class="input" style="min-width:280px"><option>OpenClaw 销售 Agent（agent-sales）</option><option>客户订单助手 v4</option><option>王敏（个人 MCP token）</option></select></div>
      ${LIBS.map((l) => `<div class="lib-line">${roleTag[l.role]}<span class="grow"><b style="font-weight:600">${l.n}</b><span class="muted"> · ${l.docs} 篇</span><div class="muted" style="font-size:12px">${l.why}</div></span>${l.role === 'none' ? `<button class="link" type="button">${ICON.user}加为成员</button>` : ''}</div>`).join('')}
      <h3 class="section-title" style="font-size:13px;margin-top:16px">知识工具</h3>
      ${[['list_knowledge_catalog', '外部 MCP · 内置 Agent'], ['search_knowledge', '外部 MCP · 内置 Agent'], ['get_knowledge_section', '外部 MCP · 内置 Agent'], ['get_knowledge_document', '仅外部 MCP'], ['list_product_catalog_specs', '外部 MCP · OpenClaw']].map(([t, w]) => `<div class="tool-line"><code>${t}</code><span class="muted" style="font-size:12px">${w}</span>${tag('已启用', 'success')}</div>`).join('')}
    </section>
    <section class="panel lg-card is-static">
      <div class="panel-bar"><b style="font:700 14px var(--font-display)">WhatsApp 账号纳入情况</b><span class="grow"></span><button class="btn btn-secondary btn-sm" data-remind type="button">${ICON.chat}提醒未开启的持有人</button></div>
      <table class="tbl"><thead><tr><th>账号</th><th>持有人</th><th>状态</th><th>最近处理</th><th>本周问题</th></tr></thead>
      <tbody>${ACCOUNTS.map((a) => `<tr><td class="num">${a.n}</td><td>${a.o}</td><td>${a.egress ? tag(a.st, 'success') : tag('未授权 AI 分析', 'warning')}</td><td class="muted">${a.last}</td><td class="num">${a.cnt || '—'}</td></tr>`).join('')}</tbody></table>
      <p class="muted" style="font-size:12px;padding:10px 16px;margin:0">纳入条件：持有人在职、账号授权有效、开启 AI 分析；未关联客户的单聊还需开启「未关联会话初筛」。群聊、自聊、同事号、非客户会话始终排除，只读买家消息。</p>
    </section>
  </div>`;
}

/* ─── 路由 ─── */
const PAGES = { home: pageHome, search: pageSearch, inbox: pageInbox, board: pageBoard, disclosure: pageDisclosure, editor: pageEditor, desk: pageDesk, ext: pageExt, minutes: pageMinutes, diag: pageDiag };
let lastQ = '';
function render() {
  const [id, q] = (location.hash.slice(1) || 'home').split('?q=');
  const page = PAGES[id] ? id : 'home';
  if (q) lastQ = decodeURIComponent(q);
  renderNav(page);
  const n = NAV.find((x) => x.id === page);
  $('#crumb').textContent = n.crumb;
  $('#ptab').textContent = n.label;
  $('#page').innerHTML = PAGES[page](lastQ);
}
function go(id, q) {
  if (id === 'search' && q !== undefined) { state.ai = 'idle'; state.drafts = {}; }
  if (id !== 'editor') { state.fromQueue = false; state.cand = null; }
  location.hash = q ? `${id}?q=${encodeURIComponent(q)}` : id;
  $('#content').scrollTop = 0;
}

document.addEventListener('click', (e) => {
  const t = e.target.closest('button, a, [data-close], [data-close-bg]');
  if (!t) return;
  const d = t.dataset;
  if (t.tagName === 'A' && d.sec !== undefined) { e.preventDefault(); state.sec = +d.sec; return render(); }
  if (d.go) return go(d.go, d.q);
  if (d.copy) return toast(`已复制${d.copy}`);
  if (d.draft) { state.drafts[d.draft] = true; return render(); }
  if (d.aud) { state.aud = d.aud; return render(); }
  if ('ai' in d) { state.ai = 'loading'; render(); setTimeout(() => { state.ai = 'done'; render(); }, 900); return; }
  if (d.fb) return toast(d.fb);
  if ('chip' in d) { $$('[data-chip]', t.parentElement).forEach((c) => { c.classList.remove('is-on'); c.setAttribute('aria-pressed', 'false'); }); t.classList.add('is-on'); t.setAttribute('aria-pressed', 'true'); return; }
  if (d.ib) { state.inbox = d.ib; return render(); }
  if ('openEditor' in d) { state.cand = state.inbox; state.fromQueue = false; location.hash = 'editor'; return; }
  if ('ignore' in d) {
    const m = t.parentElement;
    if ($('.menu-pop', m)) { $('.menu-pop', m).remove(); return; }
    m.insertAdjacentHTML('beforeend', `<div class="menu-pop" role="menu">
      <button data-ig="noise" type="button" role="menuitem">不是知识<small>长期不再提示同类内容</small></button>
      <button data-ig="one_off" type="button" role="menuitem">个案特批<small>只忽略这一条来源</small></button>
      <button data-ig="unsupported" type="button" role="menuitem">暂不支持<small>45 天内不再提示</small></button></div>`);
    return;
  }
  if (d.ig) { t.closest('.menu-pop').remove(); return toast('已忽略，原因已记录'); }
  if (d.dtab) { state.discTab = d.dtab; return render(); }
  if ('switch' in d) { t.setAttribute('aria-checked', t.getAttribute('aria-checked') !== 'true'); return; }
  if ('approve' in d) { t.closest('.dcard').classList.add('is-done'); return toast('已批准，下一次自动回复请求起生效'); }
  if ('return' in d) return toast('已退回作者，附带修改意见');
  if ('block' in d) return toast('已熔断，此段立即退出自动回复和对客复制');
  if (d.focus) { $$('.md-view mark').forEach((m) => m.classList.toggle('is-focus', m.dataset.mk === d.focus)); $(`.md-view mark[data-mk="${d.focus}"]`)?.scrollIntoView({ block: 'center' }); return; }
  if ('confirmMin' in d) { state.fromQueue = true; state.cand = null; toast('已确认 2 条决策，打开修订队列'); location.hash = 'editor'; return; }
  if (d.sec !== undefined && d.sec !== '') { state.sec = +d.sec; return render(); }
  if (d.aud2) { state.aud2[state.sec] = d.aud2; return render(); }
  if ('pickOpt' in d) { t.classList.toggle('is-on'); t.setAttribute('aria-pressed', t.classList.contains('is-on')); return; }
  if (d.insert) return toast(d.insert);
  if ('submit' in d) return toast('已提交审批 · 含 1 段待核准对客口径，管理员可同屏核准');
  if ('drawer' in d) return openDrawer();
  if ('close' in d || (('closeBg' in d) && e.target === t)) return closeOverlay();
  if (d.ext) { state.extTab = d.ext; return render(); }
  if ('recommend' in d) { state.extRecommend = true; toast('已读取最近 10 条消息的关键词'); return render(); }
  if ('fill' in d) { state.filled = 'Samples of in-stock natural-color wefts are charged at the standard price…'; toast('已填入输入框，可修改后发送'); return render(); }
  if ('distill' in d) return openDistill();
  if ('distillOk' in d) { closeOverlay(); return toast('已提交，负责人会在知识收件箱看到'); }
  if ('remind' in d) return toast('已给 2 位持有人发送钉钉提醒');
});
document.addEventListener('click', (e) => { const s = e.target.closest('.sec'); if (s && !e.target.closest('button')) { state.sec = +s.dataset.sec; render(); } });
document.addEventListener('change', (e) => {
  const d = e.target.dataset;
  if ('consent' in d) $('[data-distill-ok]').disabled = !e.target.checked;
  if ('decOn' in d) e.target.closest('.dec').classList.toggle('is-off', !e.target.checked);
  if (d.pick) { state.picked[d.pick] = e.target.checked; render(); }
});
document.addEventListener('submit', (e) => {
  const f = e.target.closest('[data-search-form]');
  e.preventDefault();
  if (f) go('search', new FormData(f).get('q') || 'sample fee');
});
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && $('#overlay').innerHTML) closeOverlay(); });
window.addEventListener('hashchange', () => { $('#overlay').innerHTML = ''; render(); });
render();
