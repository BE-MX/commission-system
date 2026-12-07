// The approved artwork and choreography use composited transforms and opacity.
function seeded(seed) {
  return () => {
    seed = (seed * 9301 + 49297) % 233280
    return seed / 233280
  }
}
const EASE_OUT = 'cubic-bezier(0.23, 1, 0.32, 1)'
const FALL = 'cubic-bezier(0.3, 0.1, 0.6, 1)'   // 下落：起步不拖、略有加速，像有重量
function animate(element, frames, options) {
  element.animate(frames, { fill: 'both', ...options })
}

function particle(box, className, svg = '', inlineStyle = '') {
  const element = document.createElement('div')
  element.className = className
  // Markup comes from the bundled artwork or computed geometry.
  if (svg) element.innerHTML = svg
  if (inlineStyle) element.style.cssText = inlineStyle
  box.append(element)
  return element
}

// 雪：远、中、近三层，越近越大越亮、落得越快；远处的一部分从屏幕中段淡入，看起来是一直在下的雪
function snowfall(screen, W, H, lite) {
  const r = seeded(11)
  const layers = [
    { n: lite ? 8 : 16, size: [3, 4.5], o: .45, dur: [2300, 2500], fall: [.35, .5], near: false },
    { n: lite ? 6 : 14, size: [5.5, 7.5], o: .75, dur: [2000, 2300], fall: [.55, .75], near: false },
    { n: lite ? 4 : 10, size: [12, 17], o: .95, dur: [1600, 1900], fall: [.9, 1.15], near: true },
  ]
  for (const L of layers) for (let i = 0; i < L.n; i++) {
    const s = L.size[0] + r() * (L.size[1] - L.size[0]), x = r() * W, y0 = -20 + r() * H * (L.near ? .2 : .55)
    const dy = H * (L.fall[0] + r() * (L.fall[1] - L.fall[0])), sway = (r() - .5) * 60, rot = L.near ? (r() - .5) * 240 : 0
    const el = L.near
      ? particle(screen, 'sn-near', '<svg viewBox="0 0 24 24" width="100%" height="100%"><use href="#festival-i-flake"/></svg>', `width:${s}px;height:${s}px`)
      : particle(screen, 'sn', '', `width:${s}px;height:${s}px`)
    animate(el, [
      { transform: `translate(${x}px, ${y0}px) rotate(0deg)`, opacity: 0 },
      { opacity: L.o, offset: .12 },
      { transform: `translate(${x + sway}px, ${y0 + dy * .5}px) rotate(${rot / 2}deg)`, offset: .5 },
      { opacity: L.o, offset: .8 },
      { transform: `translate(${x + sway * .4}px, ${y0 + dy}px) rotate(${rot}deg)`, opacity: 0 },
    ], { duration: L.dur[0] + r() * (L.dur[1] - L.dur[0]), delay: r() * 300, easing: 'linear' })
  }
}

// 礼物：边落边转，同时绕竖轴翻面（rotateY）
function giftsFall(screen, W, H, lite) {
  const r = seeded(29), looks = [['var(--festival-gift-red)', 'var(--festival-gold)'], ['var(--festival-green)', 'var(--festival-ribbon-light)'], ['var(--festival-gift-ivory)', 'var(--festival-gift-red)'], ['var(--festival-gift-blue)', 'var(--festival-gold)']]
  const n = lite ? 4 : 9
  for (let i = 0; i < n; i++) {
    const [box, rib] = looks[i % looks.length], s = (lite ? 22 : 28) + r() * 12
    const x = (i + .2 + r() * .6) / n * W, dx = (r() - .5) * 120, r0 = (r() - .5) * 40, dr = (r() > .5 ? 1 : -1) * (160 + r() * 160)
    const el = particle(screen, 'gift', '<svg viewBox="0 0 40 40" width="100%" height="100%"><use href="#festival-i-gift"/></svg>',
      `width:${s}px;height:${s}px;color:${box};--rib:${rib};filter:drop-shadow(0 3px 4px rgba(0,0,0,.35))`)
    animate(el, [
      { transform: `translate(${x}px, -60px) perspective(240px) rotate(${r0}deg) rotateY(0deg)`, opacity: 0 },
      { opacity: 1, offset: .1 },
      { transform: `translate(${x + dx * .5}px, ${H * .48}px) perspective(240px) rotate(${r0 + dr * .5}deg) rotateY(180deg)`, offset: .5 },
      { opacity: 1, offset: .86 },
      { transform: `translate(${x + dx}px, ${H + 40}px) perspective(240px) rotate(${r0 + dr}deg) rotateY(360deg)`, opacity: 0 },
    ], { duration: 1900 + r() * 400, delay: 150 + r() * 350, easing: FALL })
  }
}

// 雪橇：两头驯鹿拉着雪橇从左侧升起、划一道弧越过屏幕上方、从右侧飞出；四条腿交替摆动，铃铛依次闪光，尾后拖一道金光并撒下光点
const reindeer = (x, far) => `<g class="${far ? 'reindeer-far' : 'reindeer-near'}" transform="translate(${x} ${far ? 6 : 0}) scale(${far ? .92 : 1})">
  <g class="leg" data-p="0"><path d="M14 34 L9 52 L13 53 L18 36Z" fill="var(--festival-hoof-brown)"/><rect x="8" y="51" width="6" height="3" rx="1" fill="var(--festival-hoof)"/></g>
  <g class="leg" data-p="1"><path d="M46 33 L53 49 L57 48 L50 32Z" fill="var(--festival-hoof-brown)"/><rect x="53" y="47" width="6" height="3" rx="1" fill="var(--festival-hoof)"/></g>
  <path d="M8 27 C2 24 2 20 7 21 C9 22 10 24 10 26Z" fill="var(--festival-tail)"/>
  <ellipse cx="30" cy="30" rx="22" ry="11" fill="var(--deer-coat, var(--festival-deer))"/>
  <ellipse cx="32" cy="36" rx="15" ry="4.5" fill="var(--festival-deer-belly)" opacity=".85"/>
  <path d="M14 22 C24 18 38 18 46 24" fill="none" stroke="var(--festival-deer-highlight)" stroke-width="2" stroke-linecap="round" opacity=".7"/>
  <g class="leg" data-p="1"><path d="M17 35 L13 53 L17 54 L22 37Z" fill="var(--festival-deer-dark)"/><rect x="12" y="52" width="6" height="3" rx="1" fill="var(--festival-hoof)"/></g>
  <g class="leg" data-p="0"><path d="M43 34 L48 51 L52 50 L47 33Z" fill="var(--festival-deer-dark)"/><rect x="48" y="49" width="6" height="3" rx="1" fill="var(--festival-hoof)"/></g>
  <path d="M43 25 L53 11 L60 13 L51 31Z" fill="var(--deer-coat, var(--festival-deer))"/>
  <path d="M45 26 Q51 22 54 24" fill="none" stroke="var(--festival-ribbon-red)" stroke-width="3"/><circle cx="52" cy="25.5" r="2.2" fill="var(--festival-gold)"/>
  <ellipse cx="60" cy="11" rx="8.5" ry="5.5" fill="var(--deer-coat, var(--festival-deer))" transform="rotate(-14 60 11)"/>
  <ellipse cx="67.5" cy="13" rx="4" ry="3" fill="var(--festival-deer-highlight)"/><circle cx="70.5" cy="12.2" r="1.7" fill="var(--festival-hoof)"/>
  <circle cx="60.5" cy="9" r="1.1" fill="var(--festival-deer-eye)"/><path d="M55 7 L51 3 L56 5Z" fill="var(--festival-deer-dark)"/>
  <path d="M57 6 C55 -1 51 -5 46 -7 M54 0 L49 -1 M60 5 C62 -2 66 -5 71 -6 M64 -1 L68 -4" fill="none" stroke="var(--festival-antler)" stroke-width="1.8" stroke-linecap="round"/>
</g>`
const GLINT = (x, y) => `<path class="glint" d="M${x} ${y - 8} L${x + 1.4} ${y - 1.4} L${x + 8} ${y} L${x + 1.4} ${y + 1.4} L${x} ${y + 8} L${x - 1.4} ${y + 1.4} L${x - 8} ${y} L${x - 1.4} ${y - 1.4}Z" fill="var(--festival-bell-glint)"/>`
const SLEIGH_SVG = `<svg class="sleigh" viewBox="0 0 340 130"><g transform="translate(0 14)">
  <path d="M130 58 L240 40 M130 58 L306 33" stroke="var(--festival-harness)" stroke-width="1.4" fill="none"/>
  <g fill="var(--festival-gold)" stroke="var(--festival-bell-shadow)" stroke-width=".8"><circle cx="156" cy="54" r="4"/><circle cx="180" cy="50" r="4"/><circle cx="252" cy="40" r="3.4"/></g>
  <g fill="var(--festival-bell-slit)"><rect x="154" y="54.8" width="4" height="1.4" rx=".7"/><rect x="178" y="50.8" width="4" height="1.4" rx=".7"/></g>
  ${reindeer(198, true)}${reindeer(262, false)}
  ${GLINT(156, 54)}${GLINT(180, 50)}${GLINT(252, 40)}
  <path d="M18 54 C8 32 28 16 46 24 C56 28 58 46 54 58Z" fill="var(--festival-sack)"/><path d="M24 30 C30 26 40 26 46 30" stroke="var(--festival-sack-seam)" stroke-width="2" fill="none"/>
  <rect x="22" y="15" width="13" height="11" rx="1.5" fill="var(--festival-green)"/><rect x="27.5" y="15" width="2.4" height="11" fill="var(--festival-gold)"/>
  <rect x="35" y="11" width="11" height="14" rx="1.5" fill="var(--festival-gift-red)"/><rect x="39.3" y="11" width="2.4" height="14" fill="var(--festival-white)"/>
  <path d="M60 64 C57 44 64 30 79 30 C93 30 99 44 97 64Z" fill="var(--festival-gift-red)"/>
  <path d="M60 60 Q78 66 97 60 L97 66 Q78 72 60 66Z" fill="var(--festival-fur)"/>
  <rect x="61" y="50" width="35" height="5" fill="var(--festival-belt)"/><rect x="74" y="49" width="8" height="7" rx="1" fill="none" stroke="var(--festival-gold)" stroke-width="1.6"/>
  <g class="wave"><path d="M90 37 Q100 26 105 15" stroke="var(--festival-gift-red)" stroke-width="7" stroke-linecap="round" fill="none"/>
  <circle cx="105.5" cy="13.5" r="4.4" fill="var(--festival-green)"/></g>
  <circle cx="80" cy="23" r="8.2" fill="var(--festival-skin)"/><circle cx="85.5" cy="25.5" r="2.2" fill="var(--festival-blush)" opacity=".6"/><circle cx="83" cy="21" r="1.1" fill="var(--festival-eye)"/>
  <path d="M71 23 C69 36 78 43 83 40 C89 43 93 34 89.5 24 C86 28 75 28 71 23Z" fill="var(--festival-fur)"/><path d="M78 30 Q82 32 86 30" stroke="var(--festival-fur-shadow)" stroke-width="1" fill="none"/>
  <path d="M71 19 Q78 1 97 9 L91 14 Q85 12 89 19Z" fill="var(--festival-gift-red)"/><rect x="70" y="15.5" width="21" height="5.5" rx="2.7" fill="var(--festival-fur)"/><circle cx="97.5" cy="9.5" r="3.6" fill="var(--festival-white)"/>
  <path d="M8 56 L114 56 Q126 56 128 44 L132 38 Q137 38 134 50 Q129 76 104 78 L26 78 Q8 78 8 62Z" fill="url(#festival-sledGrad)" stroke="var(--festival-sled-edge)" stroke-width="1.2"/>
  <path d="M12 61 L120 61" stroke="var(--festival-gold)" stroke-width="2"/><path d="M30 70 q8 -8 16 0 t16 0 t16 0 t16 0" stroke="var(--festival-gold)" stroke-width="1.4" fill="none" opacity=".85"/>
  <path d="M14 58 L110 58" stroke="var(--festival-white)" stroke-opacity=".25" stroke-width="1.5"/>
  <path d="M30 78 L30 92 M98 78 L98 92" stroke="var(--festival-gold)" stroke-width="2.2"/>
  <path d="M2 92 L118 92 Q138 92 142 80 Q144 72 136 73" stroke="var(--festival-gold)" stroke-width="3.2" fill="none" stroke-linecap="round"/>
</g></svg>`
// 由时间比例求进度（与 CSS 贝塞尔同算法），让光点恰好落在雪橇经过的位置
function bezierProgress(p1x, p1y, p2x, p2y, t) {
  let u = t
  for (let i = 0; i < 8; i++) {
    const x = 3 * (1 - u) ** 2 * u * p1x + 3 * (1 - u) * u * u * p2x + u ** 3 - t
    const d = 3 * (1 - u) ** 2 * p1x + 6 * (1 - u) * u * (p2x - p1x) + 3 * u * u * (1 - p2x)
    if (Math.abs(d) < 1e-6) break
    u -= x / d
  }
  return 3 * (1 - u) ** 2 * u * p1y + 3 * (1 - u) * u * u * p2y + u ** 3
}
function sleigh(screen, W, H, small, lite) {
  const sc = small ? .52 : 1, w = 340 * sc, x0 = -w - 40, x1 = W + 40
  const y0 = H * (small ? .17 : .26), y1 = H * (small ? .07 : .1), A = H * (small ? .06 : .14)
  const pos = q => ({ x: x0 + (x1 - x0) * q, y: y0 + (y1 - y0) * q - A * Math.sin(Math.PI * q) })
  const ang = q => Math.atan2((y1 - y0) - A * Math.PI * Math.cos(Math.PI * q), x1 - x0) * 180 / Math.PI
  const rig = particle(screen, 'sleigh-rig', '<i class="trail soft"></i><i class="trail"></i>' + SLEIGH_SVG)
  const T0 = 380, DUR = 2000, CURVE = [.45, .05, .55, .95]
  const frames = Array.from({ length: 11 }, (_, k) => { const q = k / 10, p = pos(q); return { transform: `translate(${p.x}px, ${p.y}px) rotate(${ang(q) * .8}deg) scale(${sc})`, offset: q } })
  animate(rig, frames, { duration: DUR, delay: T0, easing: `cubic-bezier(${CURVE})` })   // 屏内移动：先加速后减速
  rig.querySelectorAll('.leg').forEach((leg, i) => animate(leg, [{ transform: 'rotate(30deg)' }, { transform: 'rotate(-26deg)' }],
    { duration: 230, iterations: 9, direction: 'alternate', easing: 'ease-in-out', delay: T0 + (leg.dataset.p === '1' ? 115 : 0) + (i > 3 ? 40 : 0) }))
  animate(rig.querySelector('.wave'), [{ transform: 'rotate(-10deg)' }, { transform: 'rotate(12deg)' }], {
    duration: 275, iterations: 7, direction: 'alternate', easing: 'ease-in-out', delay: T0,
  })
  rig.querySelectorAll('.glint').forEach((g, i) => animate(g, [
    { opacity: 0, transform: 'scale(.4) rotate(0deg)' }, { opacity: 1, transform: 'scale(1.15) rotate(45deg)', offset: .4 }, { opacity: 0, transform: 'scale(.5) rotate(90deg)' }],
    { duration: 400, iterations: 4, delay: T0 + 120 + i * 130 }))
  rig.querySelectorAll('.trail').forEach(t => animate(t, [
    { opacity: 0, transform: 'scaleX(.3)' }, { opacity: 1, transform: 'scaleX(1)', offset: .15 }, { opacity: .7, offset: .5 },
    { opacity: 1, transform: 'scaleX(1.1)', offset: .75 }, { opacity: 0, transform: 'scaleX(.8)' }], { duration: DUR, delay: T0, easing: 'linear' }))
  const r = seeded(5), n = lite ? 8 : 16
  for (let i = 0; i < n; i++) {
    const tf = .06 + i / n * .8, p = pos(bezierProgress(...CURVE, tf))
    const d = particle(screen, 'dust', '<svg viewBox="0 0 20 20" width="100%" height="100%"><use href="#festival-i-star"/></svg>', `color:${i % 3 ? 'var(--festival-glint)' : 'var(--festival-white)'}`)
    const bx = p.x + 30 * sc + (r() - .5) * 20, by = p.y + 92 * sc + (r() - .5) * 12
    animate(d, [
      { transform: `translate(${bx}px, ${by}px) scale(.5)`, opacity: 0 },
      { transform: `translate(${bx - 4}px, ${by + 6}px) scale(1.1)`, opacity: 1, offset: .25 },
      { transform: `translate(${bx - 12}px, ${by + 26}px) scale(.3)`, opacity: 0 }], { duration: 700, delay: T0 + tf * DUR, easing: EASE_OUT })
  }
}

// 烟花：一道光升空，到顶闪一下；外圈长火花、内圈短火花分两层炸开，带拖尾并受重力下坠，最后留下闪烁的余烬
function burst(box, cx, cy, t0, r, colors, n, fromY, rnd) {
  const [c1, c2] = colors
  const rk = particle(box, 'rocket', '', `background:linear-gradient(0deg, transparent, ${c1} 70%, var(--festival-white))`)
  animate(rk, [{ transform: `translate(${cx}px, ${fromY}px)`, opacity: 0 }, { opacity: 1, offset: .15 }, { opacity: 1, offset: .85 },
    { transform: `translate(${cx}px, ${cy - 46}px)`, opacity: 0 }], { duration: 380, delay: t0, easing: EASE_OUT })
  const T = t0 + 380
  const fl = particle(box, 'flash', '', `background:radial-gradient(circle, color-mix(in srgb, ${c2} 80%, transparent), color-mix(in srgb, ${c1} 20%, transparent) 40%, transparent 70%)`)
  animate(fl, [{ transform: `translate(${cx}px, ${cy}px) scale(.4)`, opacity: 0 }, { opacity: .85, offset: .25 },
    { transform: `translate(${cx}px, ${cy}px) scale(1.5)`, opacity: 0 }], { duration: 440, delay: T, easing: EASE_OUT })
  const ring = (count, rad, col, dur, dl, len) => {
    for (let i = 0; i < count; i++) {
      const a = i / count * 360 + rnd() * 10, g = 26 + rnd() * 18
      const sp = particle(box, 'spark', '', `width:${len}px;background:linear-gradient(90deg, transparent, ${col} 55%, var(--festival-white))`)
      animate(sp, [
        // 分段缓动：前 30% 猛地炸开，之后慢慢减速、下坠、熄灭
        { transform: `translate(${cx}px, ${cy}px) rotate(${a}deg) translateX(0px) scaleX(.2)`, opacity: 1, easing: 'cubic-bezier(0.1, 0.8, 0.3, 1)' },
        { transform: `translate(${cx}px, ${cy + g * .1}px) rotate(${a}deg) translateX(${rad * .75}px) scaleX(1.2)`, opacity: 1, offset: .3, easing: 'cubic-bezier(0.2, 0.6, 0.4, 1)' },
        { transform: `translate(${cx}px, ${cy + g * .55}px) rotate(${a}deg) translateX(${rad * .93}px) scaleX(.7)`, opacity: .85, offset: .65 },
        { transform: `translate(${cx}px, ${cy + g}px) rotate(${a}deg) translateX(${rad}px) scaleX(.15)`, opacity: 0 },
      ], { duration: dur, delay: T + dl, easing: 'linear' })
    }
  }
  ring(n, r, c1, 950, 0, 30)
  ring(Math.round(n * .5), r * .55, c2, 820, 70, 18)
  for (let i = 0; i < Math.round(n * .4); i++) {
    const a = rnd() * Math.PI * 2, d = r * (.4 + rnd() * .5), ex = cx + Math.cos(a) * d, ey = cy + Math.sin(a) * d
    const em = particle(box, 'ember', '', `background:${c2};box-shadow:0 0 6px ${c1}`)
    animate(em, [
      { transform: `translate(${cx}px, ${cy}px)`, opacity: 0 }, { transform: `translate(${ex}px, ${ey}px)`, opacity: 1, offset: .25 },
      { opacity: .35, offset: .45 }, { opacity: 1, offset: .6 }, { opacity: .3, offset: .78 },
      { transform: `translate(${ex + (rnd() - .5) * 10}px, ${ey + 46}px)`, opacity: 0 },
    ], { duration: 1100, delay: T + 140, easing: 'cubic-bezier(0.2, 0.7, 0.4, 1)' })
  }
}
const FW = [['var(--festival-gold)', 'var(--festival-cream)'], ['var(--festival-champagne)', 'var(--festival-apricot)'], ['var(--festival-cream)', 'var(--festival-gold)'], ['var(--festival-rose-gold)', 'var(--festival-pale-peach)'], ['var(--festival-gold)', 'var(--festival-white)']]
function fireworks(box, W, H, small, lite) {
  const rnd = seeded(3)
  const spots = small ? [[.24, .11, 0], [.76, .08, 300], [.5, .93, 620]]
    : lite ? [[.17, .22, 0], [.83, .2, 300], [.5, .09, 650]]
    : [[.17, .22, 0], [.83, .2, 260], [.26, .66, 540], [.76, .62, 800], [.5, .09, 1040]]
  spots.forEach(([fx, fy, t], i) => burst(box, fx * W, fy * H, t, (small ? 62 : 96) + rnd() * 24, FW[i % FW.length], lite ? 10 : 12, H + 20, rnd))
}
export function playCardFirework(box) {
  const W = box.clientWidth
  const H = box.clientHeight
  burst(box, W * .5, H * .2, 0, 64, FW[0], 10, H, seeded(9))
}
// 彩带与金色光点：纸片彩带边落边绕横轴翻（rotateX），忽明忽暗；另有几条波浪长彩带
function confettiFall(screen, W, H, lite) {
  const r = seeded(17), cols = ['var(--festival-gold)', 'var(--festival-cream)', 'var(--festival-rose-gold)', 'var(--festival-gift-red)', 'var(--festival-champagne)']
  const n = lite ? 10 : 20
  for (let i = 0; i < n; i++) {
    const x = r() * W, dx = (r() - .5) * 140, r0 = r() * 360, dr = (r() - .5) * 540
    const el = particle(screen, 'confetti', '', `background:linear-gradient(90deg, ${cols[i % cols.length]}, ${cols[(i + 1) % cols.length]})`)
    animate(el, [
      { transform: `translate(${x}px, -30px) perspective(300px) rotate(${r0}deg) rotateX(0deg)`, opacity: 0 }, { opacity: 1, offset: .08 },
      { transform: `translate(${x + dx * .5}px, ${H * .5}px) perspective(300px) rotate(${r0 + dr * .5}deg) rotateX(540deg)`, offset: .5 },
      { opacity: 1, offset: .85 },
      { transform: `translate(${x + dx}px, ${H + 30}px) perspective(300px) rotate(${r0 + dr}deg) rotateX(1080deg)`, opacity: 0 },
    ], { duration: 1600 + r() * 250, delay: 450 + r() * 500, easing: FALL })
  }
  const m = lite ? 3 : 6
  for (let i = 0; i < m; i++) {
    const x = (i + .5) / m * W + (r() - .5) * 80, c = cols[i % 3]
    const el = particle(screen, 'streamer', `<svg viewBox="0 0 12 62" width="100%" height="100%"><path d="M6 2 q6 7.5 0 15 t0 15 t0 15 t0 13" fill="none" stroke="${c}" stroke-width="2.6" stroke-linecap="round"/></svg>`)
    animate(el, [
      { transform: `translate(${x}px, -70px) rotate(${(r() - .5) * 40}deg)`, opacity: 0 }, { opacity: 1, offset: .1 },
      { transform: `translate(${x + 30}px, ${H * .5}px) rotate(${(r() - .5) * 120}deg)`, offset: .5 }, { opacity: 1, offset: .85 },
      { transform: `translate(${x - 10}px, ${H + 60}px) rotate(${(r() - .5) * 200}deg)`, opacity: 0 },
    ], { duration: 1700 + r() * 200, delay: 500 + r() * 450, easing: FALL })
  }
  for (let i = 0; i < (lite ? 6 : 12); i++) {
    const x = r() * W, y0 = r() * H * .3
    const el = particle(screen, 'gold-dot')
    animate(el, [
      { transform: `translate(${x}px, ${y0}px) scale(.6)`, opacity: 0 }, { opacity: 1, transform: `translate(${x}px, ${y0 + H * .08}px) scale(1)`, offset: .15 },
      { opacity: .3, offset: .4 }, { opacity: 1, offset: .6 }, { opacity: .4, offset: .8 },
      { transform: `translate(${x + (r() - .5) * 30}px, ${y0 + H * .55}px) scale(.7)`, opacity: 0 },
    ], { duration: 1800 + r() * 200, delay: 300 + r() * 500, easing: 'linear' })
  }
}

export function playFestivalScreen(screen, theme, { small, lite }) {
  const width = screen.clientWidth
  const height = screen.clientHeight
  if (theme === 'xmas') {
    snowfall(screen, width, height, lite)
    giftsFall(screen, width, height, lite)
    sleigh(screen, width, height, small, lite)
  } else {
    fireworks(screen, width, height, small, lite)
    confettiFall(screen, width, height, lite)
  }
}
