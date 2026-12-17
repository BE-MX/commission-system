/* 原型示例数据：全部为虚构，不代表生产知识内容与真实客户 */
const I = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const ICON = {
  search: I('<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>'),
  home: I('<path d="M3 11 12 4l9 7"/><path d="M5 10v10h14V10"/>'),
  inbox: I('<path d="M3 13h5l1.5 3h5L16 13h5"/><path d="M5 5h14l2 8v6H3v-6z"/>'),
  chart: I('<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>'),
  shield: I('<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6z"/><path d="m9 12 2 2 4-4"/>'),
  doc: I('<path d="M14 3H6v18h12V7z"/><path d="M14 3v4h4M9 13h6M9 17h6"/>'),
  meeting: I('<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M8 3v4M16 3v4M3 10h18"/>'),
  user: I('<circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/>'),
  chat: I('<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/>'),
  radar: I('<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><path d="M12 12 18 6"/>'),
  copy: I('<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h8"/>'),
  lock: I('<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>'),
  alert: I('<path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17h.01"/>'),
  spark: I('<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>'),
  check: I('<path d="m5 12 5 5L20 7"/>'),
  x: I('<path d="M6 6l12 12M18 6 6 18"/>'),
  link: I('<path d="M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1"/><path d="M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1"/>'),
  clock: I('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>'),
  globe: I('<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>'),
  box: I('<path d="M3 7 12 3l9 4-9 4z"/><path d="M3 7v10l9 4 9-4V7M12 11v10"/>'),
  palette: I('<path d="M12 3a9 9 0 1 0 0 18c1.5 0 2-1 2-2s-1-2 0-3 3 0 4-1 3-2 3-5a9 9 0 0 0-9-7z"/><circle cx="7.5" cy="11" r="1"/><circle cx="10" cy="7" r="1"/><circle cx="15" cy="7" r="1"/>'),
  target: I('<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>'),
  persona: I('<circle cx="9" cy="8" r="3.5"/><path d="M3 20c1-3.5 3.3-5 6-5s5 1.5 6 5"/><path d="M16 4.5a3.5 3.5 0 0 1 0 7M18 15c1.6.6 2.6 2.2 3 5"/>'),
  medal: I('<circle cx="12" cy="14" r="6"/><path d="m8 3 4 5 4-5M12 11.5l1 2 2 .3-1.5 1.4.4 2L12 16.2l-1.9 1 .4-2L9 13.8l2-.3z"/>'),
  route: I('<circle cx="6" cy="19" r="2"/><circle cx="18" cy="5" r="2"/><path d="M8 19h8a3 3 0 0 0 0-6H8a3 3 0 0 1 0-6h8"/>'),
  layers: I('<path d="m12 3 9 5-9 5-9-5z"/><path d="m3 13 9 5 9-5"/>'),
  image: I('<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="m21 16-5-5-9 9"/>'),
  qa: I('<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .8-1 1.5v.4M12 17h.01"/>'),
  contract: I('<path d="M14 3H6v18h12V7z"/><path d="M14 3v4h4"/><path d="m9 15 2 2 4-4"/>'),
  ban: I('<circle cx="12" cy="12" r="9"/><path d="m5.6 5.6 12.8 12.8"/>'),
  plug: I('<path d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4"/>'),
  eye: I('<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>'),
};

const CATS = [
  { code: 'market', name: '市场与竞品洞察', desc: '赛道趋势、竞品格局、国别需求', icon: 'globe', tone: 'info', n: 18, upd: 3, due: 0 },
  { code: 'product', name: '产品讲解', desc: '卖点与分层逻辑；规格价格走实时工具', icon: 'box', tone: 'gold', n: 42, upd: 6, due: 2 },
  { code: 'craft', name: '发质工艺、色彩与洗护', desc: '供体、双抽、慢染、色样与批次色差', icon: 'palette', tone: 'violet', n: 27, upd: 4, due: 1, isNew: true },
  { code: 'segment', name: '目标市场与客群定位', desc: '主攻国别、采购场景、定制/现货划分', icon: 'target', tone: 'success', n: 11, upd: 1, due: 0 },
  { code: 'persona', name: '客户画像', desc: '角色、痛点、决策链、预算特征', icon: 'persona', tone: 'info', n: 14, upd: 0, due: 3 },
  { code: 'proof', name: '核心优势与证据', desc: '差异化卖点、资质、案例与背书', icon: 'medal', tone: 'gold', n: 23, upd: 2, due: 0 },
  { code: 'sop', name: '销售 SOP', desc: '询盘到成交各阶段动作与话术', icon: 'route', tone: 'success', n: 31, upd: 5, due: 0 },
  { code: 'tier', name: '分层跟进策略', desc: 'SABC 判定标准、节奏与资源投入', icon: 'layers', tone: 'violet', n: 9, upd: 0, due: 1 },
  { code: 'asset', name: '素材匹配规则', desc: '什么客群配什么素材（引用素材库分类）', icon: 'image', tone: 'info', n: 7, upd: 1, due: 0 },
  { code: 'faq', name: '百问百答', desc: '买家最常问的问题与一口径标准答案', icon: 'qa', tone: 'gold', n: 96, upd: 12, due: 4 },
  { code: 'terms', name: '交易与售后条款', desc: 'MOQ、交期、付款、样品、运输、退换', icon: 'contract', tone: 'warning', n: 19, upd: 3, due: 2, isNew: true },
  { code: 'redline', name: '红线与禁用口径', desc: '不能承诺、不能说的内容', icon: 'ban', tone: 'danger', n: 12, upd: 1, due: 0, isNew: true },
];

const TONE = {
  gold: ['--tag-gold-text', '--tag-gold-bg'], success: ['--tag-success-text', '--tag-success-bg'], info: ['--tag-info-text', '--tag-info-bg'],
  warning: ['--tag-warning-text', '--tag-warning-bg'], danger: ['--tag-danger-text', '--tag-danger-bg'], violet: ['--metric-violet-ink', '--metric-violet-bg'],
  neutral: ['--tag-neutral-text', '--tag-neutral-bg'],
};

const RESULTS = {
  redline: { title: '不承诺免费样品、不承诺零色差', text: '样品一律按《样品政策》收费，首单达到条件后可抵扣；色样以封样为准，批次色差在可接受范围内，不使用"完全一致""零色差"等表述。', cite: '红线与禁用口径 · 样品与色差承诺 §2 · v5' },
  customer: [
    { id: 'c1', title: '样品费与首单抵扣', cat: '交易与售后条款', unit: 'policy', path: '样品政策 › 收费与抵扣', ver: 'v6', date: '2026-12-02',
      zh: '常规色现货发帘样品按标准价收费，运费由客户承担；客户在 60 天内下首单且金额达到首单门槛时，<mark>样品费</mark>可在首单货款中抵扣。定制色样品需先确认色卡。',
      en: 'Samples of in-stock natural-color wefts are charged at the standard price, with shipping paid by the buyer. If the first order is placed within 60 days and meets the first-order threshold, the <mark>sample fee</mark> is credited against that order. Custom-color samples require color-card confirmation first.',
      tags: ['全部市场', '批发 / 沙龙'], hasEn: true, approved: true, score: 0.92 },
    { id: 'c2', title: 'Sample lead time', cat: '百问百答', unit: 'faq', path: '百问百答 › 样品 › 多久能发出', ver: 'v3', date: '2026-11-18',
      zh: '现货常规色<mark>样品</mark>确认付款后 2–3 个工作日发出；定制色样品 7–10 个工作日。实际时效以订单确认为准。',
      en: '', draft: 'In-stock natural-color samples ship within 2–3 business days after payment; custom-color samples within 7–10 business days. Actual timing is confirmed with your order.', tags: ['全部市场'], hasEn: false, approved: true, score: 0.81 },
    { id: 'c3', title: '#613 金发样品为什么价格更高', cat: '发质工艺、色彩与洗护', unit: 'faq', path: '色彩 › 漂染工艺 › #613', ver: 'v2', date: '2026-10-30',
      zh: '#613 需要多轮漂浅与护理，损耗率高于自然色，因此<mark>样品</mark>和大货单价都高于自然色；我们采用慢漂工艺以保护毛鳞片。',
      en: '#613 requires multiple lightening and conditioning steps with higher material loss than natural colors, so both <mark>sample</mark> and bulk prices are higher. We use a slow-lift process to protect the cuticle.',
      tags: ['欧美线', '#613'], hasEn: true, approved: false, score: 0.74 },
  ],
  internal: [
    { id: 'i1', title: '样品阶段如何判断客户诚意', cat: '销售 SOP', unit: 'sop_step', path: '销售 SOP › 样品阶段 › 判断诚意', ver: 'v4', date: '2026-11-05',
      zh: '先问清目标市场、月采购量与现有供应商痛点，再报样品价；对只要免费样品、不愿透露采购量的询盘，按 C 类节奏跟进，不主动让价。' },
    { id: 'i2', title: '客户坚持免费样品时的应对', cat: '销售 SOP', unit: 'objection', path: '异议应对 › 免费样品', ver: 'v2', date: '2026-09-21',
      zh: '强调"样品费可抵扣首单"而不是直接让免；如客户是已验证的沙龙连锁，可申请主管特批，不得在聊天中先承诺。' },
  ],
  ai: '样品按标准价收费、运费由买家承担；60 天内下首单且达到门槛时，样品费可在首单抵扣<sup>[1]</sup>。现货常规色样品付款后 2–3 个工作日发出，定制色 7–10 个工作日<sup>[2]</sup>。注意：不能对客户承诺免费样品或零色差<sup>[红线]</sup>。',
};

const INBOX = [
  { id: 'k1', group: '交易与售后条款 · 常规交期', verdict: 'temporary', title: '春节前后常规色现货交期临时延长至 15–20 个工作日', source: '周会决策 · 2026-12-12 销售周会', authority: '已确认决策', sla: 31, ev: 2,
    old: '常规色现货发帘：付款后 <del>3–5 个工作日</del> 发货。', neu: '常规色现货发帘：付款后 3–5 个工作日发货。<br><ins>【临时】2027-01-15 至 2027-02-20 期间，交期延长至 15–20 个工作日。</ins>',
    valid: '2027-01-15 → 2027-02-20（段级有效期，到期只下线这一段）', apply: '全部市场 · 现货发帘', affects: ['百问百答 › 交期 › 多久能发货', '销售 SOP › 报价阶段 › 交期说明'],
    evidence: [ { h: '周会纪要 · 决策 3 · 上传人已确认', q: '春节放假期间工厂排产停 3 周，1 月 15 日到 2 月 20 日下的单，交期统一按 15 到 20 个工作日对外说。' } ] },
  { id: 'k2', group: '交易与售后条款 · MOQ', verdict: 'replace', title: '定制色 MOQ 由 5kg 调整为 3kg（2027-01-01 起）', source: '正式公告 · 2026-12-10', authority: '正式公告', sla: 44, ev: 1,
    old: '定制色起订量 <del>5kg</del>，同色同长度可拼单。', neu: '定制色起订量 <ins>3kg</ins>，同色同长度可拼单。<ins>2027-01-01 起执行。</ins>',
    valid: '2027-01-01 起长期有效', apply: '全部市场 · 定制色', affects: ['百问百答 › MOQ › 定制色最少订多少', '产品讲解 › 定制服务 › 起订说明', '红线与禁用口径 › 不承诺低于 MOQ'],
    evidence: [ { h: '公告《2027 定制服务调整》· 审批发布', q: '自 2027 年 1 月 1 日起，定制色最低起订量调整为 3kg。' } ] },
  { id: 'k2b', group: '交易与售后条款 · MOQ', verdict: 'supplement', title: '补充买家问法：「Can I mix colors to reach MOQ?」', source: '高频问题榜 · 本周被问 6 次', authority: '买家问题', sla: null, ev: 6,
    old: '定制色起订量 5kg，同色同长度可拼单。', neu: '定制色起订量 5kg，同色同长度可拼单。<br><ins>问法别名：mix colors MOQ / combine lengths</ins>',
    valid: '长期', apply: '全部市场', affects: [],
    evidence: [ { h: '买家问题 · 已脱敏 · 4 个会话', q: 'Can I mix colors to reach the MOQ?' } ] },
  { id: 'k3', group: '缺口 · 来自高频问题榜', verdict: 'new', title: '是否提供尼日利亚 DDP 双清包税？', source: 'WhatsApp 问题聚类 · 本周被问 17 次', authority: '买家问题（待补答案）', sla: null, ev: 17,
    old: '', neu: '', valid: '—', apply: '非洲线', affects: [],
    evidence: [ { h: '买家问题 · 已脱敏 · 3 个账号', q: 'Do you do DDP to Lagos? I don\'t want to handle customs.' }, { h: '买家问题 · 已脱敏', q: 'Can you ship door to door Nigeria with tax included?' } ] },
  { id: 'k4', group: '交易与售后条款 · 样品', verdict: 'branch', title: '沙龙连锁客户样品政策（条件分叉）', source: '案例库 · 业务员案例已发布', authority: '已发布案例', sla: null, ev: 3,
    old: '样品按标准价收费，首单达到门槛可抵扣。', neu: '样品按标准价收费，首单达到门槛可抵扣。<br><ins>【沙龙连锁】已验证门店数 ≥ 5 的沙龙连锁，可申请主管特批样品费减半。</ins>',
    valid: '长期', apply: '欧美线 · 沙龙连锁', affects: ['销售 SOP › 样品阶段'],
    evidence: [ { h: '案例 · 美国沙龙连锁 <span class="mask">[客户A]</span>', q: '主管特批样品费减半后，客户两周内下了首单。' } ] },
];
const VERDICT = { temporary: ['临时覆盖', 'warning'], replace: ['冲突替换', 'danger'], new: ['新增', 'info'], branch: ['条件分叉', 'violet'], supplement: ['补充', 'success'], confirm: ['待确认', 'neutral'] };

const BOARD = [
  { intent: '是否提供尼日利亚 DDP 双清包税', v: 'Do you do DDP to Lagos?', d7: 17, d30: 41, best: '运输与清关 › 支持的贸易术语', score: 0.31, st: 'none' },
  { intent: '#1B 和 #1 有什么区别', v: 'difference between 1b and 1', d7: 15, d30: 52, best: '色彩 › 色号体系 › 黑色系', score: 0.88, st: 'ok' },
  { intent: '双抽和单抽的长度比例', v: 'how many % full length in double drawn', d7: 14, d30: 47, best: '发质工艺 › 双抽比例', score: 0.84, st: 'ok' },
  { intent: '能否贴牌（私标包装）', v: 'can you put my logo on package', d7: 12, d30: 33, best: '产品讲解 › 定制服务', score: 0.57, st: 'low' },
  { intent: '多久能发货', v: 'how long to ship', d7: 11, d30: 58, best: '百问百答 › 交期', score: 0.91, st: 'ok' },
  { intent: '是否支持 PayPal 分期', v: 'can I pay with paypal in installments', d7: 9, d30: 18, best: '交易条款 › 付款方式', score: 0.42, st: 'low' },
  { intent: '头发能用多久', v: 'how long does the hair last', d7: 8, d30: 29, best: '红线 › 不承诺使用寿命', score: 0.79, st: 'ok' },
  { intent: '慢染发帘能否再漂浅', v: 'can I bleach the wefts again', d7: 7, d30: 15, best: '—', score: 0.12, st: 'none' },
  { intent: '有没有 Tape-in 胶带替换装', v: 'replacement tape for tape ins', d7: 6, d30: 12, best: '产品讲解 › 胶带接发配件', score: 0.49, st: 'low' },
];

const DISC = [
  { id: 'd1', state: 'review', doc: '红线与禁用口径 › 样品与色差承诺', sec: '§2 色差', purpose: 'constraint', mandatory: true, reason: '内容已修改：新修订 v7 中该段内容变化，授权未自动继承',
    old: '色样以封样为准，<del>批次之间存在轻微色差</del>。', neu: '色样以封样为准，<ins>批次色差控制在色卡容差内，不使用"零色差"表述</ins>。', aliases: ['color match', 'same color as sample', '色差'], price: false },
  { id: 'd2', state: 'review', doc: '交易与售后条款 › 样品政策', sec: '§3 收费与抵扣', purpose: 'public_fact', mandatory: false, reason: '段落位置从 §2 移到 §3 且内容有补充，需重新确认对客口径',
    old: '样品按标准价收费，首单达到门槛可抵扣。', neu: '样品按标准价收费，运费由客户承担；<ins>60 天内</ins>首单达到门槛可抵扣。', aliases: ['sample fee', 'free sample', '样品费'], price: true },
  { id: 'd3', state: 'new', doc: '百问百答 › MOQ', sec: '§1 定制色最少订多少', purpose: 'public_fact', mandatory: false, reason: '来自收件箱采纳（公告 2026-12-10），申请设为可对客引用',
    old: '', neu: '定制色起订量 3kg，同色同长度可拼单（2027-01-01 起）。', aliases: ['MOQ', 'minimum order custom color'], price: false },
];
const DISC_ACTIVE = [
  ['红线与禁用口径 › 样品与色差承诺', '§1 不承诺免费样品', 'constraint', true], ['红线与禁用口径 › 使用寿命', '§1 不承诺使用年限', 'constraint', true],
  ['交易与售后条款 › 样品政策', '§4 发出时效', 'public_fact', false], ['百问百答 › 交期', '§2 多久能发货', 'public_fact', false],
  ['销售 SOP › 报价阶段', '§3 报价顺序', 'method', false],
];
const PURPOSE = { constraint: ['必带约束', 'danger'], public_fact: ['可对客引用', 'success'], method: ['内部方法', 'info'], blocked: ['已熔断', 'neutral'] };

const MINUTES = {
  title: '2026-12-12 销售周会（钉钉 TALK 转写）', queue: 5,
  md: [
    ['h', '一、春节排产'], ['p', '工厂这边确认了，'], ['m', 'd1', '春节放假期间工厂排产停 3 周，1 月 15 日到 2 月 20 日下的单，交期统一按 15 到 20 个工作日对外说。'], ['p', '大家提前跟老客户沟通，鼓励 1 月 10 日前下单。'],
    ['h', '二、定制色'], ['p', '公告已经发了，'], ['m', 'd2', '1 月 1 号开始定制色起订量降到 3 公斤'], ['p', '，同色同长度可以拼。'],
    ['h', '三、硅油问题'], ['p', '有客户问是不是过硅油，'], ['m', 'd3', '我们现在全系列都不过硅油了吧？——这个要跟工厂再确认一下。'],
    ['h', '四、其他'], ['p', '下周二前把展会客户名单整理出来，由各组长负责。'],
  ],
  decisions: [
    { id: 'd1', text: '2027-01-15 至 2027-02-20 期间下单的常规色现货，对外交期统一为 15–20 个工作日。', market: '全部市场', product: '现货发帘', from: '2027-01-15', to: '2027-02-20', trial: false, on: true,
      affects: [ ['百问百答 › 交期 › 多久能发货', true], ['销售 SOP › 报价阶段 › 交期说明', true], ['交易与售后条款 › 常规交期', true] ] },
    { id: 'd2', text: '2027-01-01 起定制色起订量调整为 3kg，同色同长度可拼单。', market: '全部市场', product: '定制色', from: '2027-01-01', to: '', trial: false, on: true,
      affects: [ ['百问百答 › MOQ › 定制色最少订多少', true], ['产品讲解 › 定制服务 › 起订说明', true], ['红线与禁用口径 › 不承诺低于 MOQ', false] ] },
    { id: 'd3', text: '全系列不过硅油（待工厂确认）。', market: '全部市场', product: '全部', from: '', to: '', trial: true, on: false,
      affects: [ ['发质工艺 › 护理工艺 › 是否过硅油', false] ] },
  ],
};

const DOC = {
  title: '样品政策', lib: '公司知识库', status: '草稿 v7 · 线上 v6', sections: [
    { h: '适用范围', aud: 'internal', body: '<p>本政策适用于全部外贸线的样品申请；内贸展会样品不在本政策范围。</p>' },
    { h: '样品类型', aud: 'customer', body: '<ul><li>现货常规色发帘、头套样品</li><li>定制色样品（需先确认色卡）</li></ul>' },
    { h: '收费与抵扣', aud: 'customer', disc: 'active', body: '<p>常规色现货样品按标准价收费，运费由客户承担；客户在 60 天内下首单且达到首单门槛时，样品费可在首单货款中抵扣。</p>' },
    { h: '发出时效', aud: 'customer', disc: 'pending', body: '<p>现货常规色样品付款后 2–3 个工作日发出；定制色样品 7–10 个工作日。</p>' },
    { h: '不得承诺的内容', aud: 'redline', disc: 'active', body: '<p>不得承诺免费样品；不得承诺样品与大货"零色差"；特殊减免须主管特批后再告知客户。</p>' },
  ],
};

const DESK = [
  { n: 'Glam Hair Studio', s: '美国 · 沙龙连锁 · 跟进中', on: true }, { n: 'Lagos Luxe Hair', s: '尼日利亚 · 批发 · 新询盘' },
  { n: 'Bella Extensions', s: '英国 · 零售 · 复购窗口' }, { n: 'Mia Beauty Supply', s: '加拿大 · 批发 · 待报价' },
];

const WA_MSGS = [
  ['in', 'Hi, I saw your double drawn wefts on Alibaba. Do you have #613 in 20 inch?', '10:02'],
  ['out', 'Hi! Yes, we have #613 double drawn wefts in 20 inch in stock 😊', '10:05'],
  ['in', 'Can I get a free sample first? If quality is good I will order 5kg.', '10:07'],
  ['in', 'And how long to ship to Atlanta?', '10:07'],
];

const ACCOUNTS = [
  { n: '+1 ••• 4410', o: '王敏', egress: true, st: '已纳入', last: '今天 03:31', cnt: 46 },
  { n: '+86 ••• 2207', o: '李晨', egress: true, st: '已纳入', last: '今天 03:32', cnt: 38 },
  { n: '+234 ••• 9031', o: '周颖', egress: false, st: '未开启 AI 外发', last: '—', cnt: 0 },
  { n: '+44 ••• 6618', o: '陈立', egress: true, st: '已纳入', last: '今天 03:33', cnt: 21 },
  { n: '+1 ••• 7702', o: '赵琳', egress: false, st: '未开启 AI 外发', last: '—', cnt: 0 },
];
const LIBS = [
  { n: '公司知识库', why: '全员只读（具备 knowledge:read）', role: 'all', docs: 186 },
  { n: '外贸销售部知识库', why: '成员 · viewer', role: 'member', docs: 64 },
  { n: '财务制度库', why: '未授权 — 该账号不可读', role: 'none', docs: 38 },
  { n: '公告库', why: '托管库 · 不进入知识检索', role: 'managed', docs: 52 },
];
