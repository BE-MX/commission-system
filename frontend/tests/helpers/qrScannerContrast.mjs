import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import postcss from 'postcss'

const readCss = path => postcss.parse(readFileSync(new URL(path, import.meta.url), 'utf8'))
const scanner = readCss('../../src/views/qr_inventory/styles/qr-scanner.css')
const tokens = readCss('../../src/styles/tokens.css')
const colorProperties = ['color', 'background', 'background-color', 'opacity']

// Each path walks from the painted surface to the text/icon. Rules joined by
// " + " style the same element in that state. Include layered translucent fills.
const cases = [
  '.qr-topbar | .qr-wh-select + .qr-app :where(button, input, select)',
  '.qr-topbar | .qr-app :where(button, input, select) + .qr-scan-pill',
  '.qr-topbar | .qr-app :where(button, input, select) + .qr-scan-pill + .qr-scan-pill.active',
  '.qr-topbar | .qr-segmented | .qr-app :where(button, input, select) + .qr-seg-btn',
  '.qr-topbar | .qr-segmented | .qr-seg-indicator | .qr-app :where(button, input, select) + .qr-seg-btn + .qr-seg-btn.on',
  '.qr-topbar | .qr-segmented | .qr-seg-badge',
  '.qr-topbar | .qr-app :where(button, input, select) + .qr-tool-btn',
  '.qr-topbar | .qr-app :where(button, input, select) + .qr-tool-btn + .qr-tool-btn:hover',
  '.qr-collapse + .qr-collapse.open | .qr-banner',
  '.qr-collapse + .qr-collapse.open | .qr-banner + .qr-banner.is-ok',
  '.qr-collapse + .qr-collapse.open | .qr-banner + .qr-banner.is-warn',
  '.qr-collapse + .qr-collapse.open | .qr-manual-bar | .qr-app :where(button, input, select) + .qr-manual-input',
  '.qr-manual-bar | .qr-app :where(button, input, select) + .qr-manual-input + .qr-manual-input:focus',
  '.qr-manual-bar | .qr-app :where(button, input, select) + .qr-manual-input | .qr-manual-input::placeholder',
  '.qr-manual-bar | .qr-app :where(button, input, select) + .qr-manual-input + .qr-manual-input:focus | .qr-manual-input::placeholder',
  '.qr-manual-bar | .qr-app :where(button, input, select) + .qr-btn-sm',
  '.qr-manual-bar | .qr-app :where(button, input, select) + .qr-btn-sm + .qr-btn-sm.ghost',
  ...['idle', 'ok', 'warn', 'bad'].flatMap(state => [
    `.qr-hero + .qr-hero.${state} | .qr-hero-title`,
    `.qr-hero + .qr-hero.${state} | .qr-hero-sub`,
    `.qr-hero + .qr-hero.${state} | .qr-hero-icon${state === 'idle' ? '' : ` + .qr-hero.${state} .qr-hero-icon`}`,
  ]),
  '.qr-panel | .qr-panel-title',
  '.qr-panel | .qr-panel-meta',
  '.qr-panel | .qr-empty',
  '.qr-panel | .qr-empty | .qr-empty b',
  ...[
    ['.qr-row', false, false],
    ['.qr-row + .qr-row.flagged', true, true],
    ['.qr-row + @qrRowIn 65%', false, false],
    ['.qr-row + .qr-row.flagged + @qrRowIn 65%', true, true],
    ['.qr-row + @qrDupRow 0%', true, false],
    ['.qr-row + .qr-row.flagged + @qrDupRow 0%', true, true],
  ].flatMap(([row, warning, badge]) => {
    const ink = warning ? ' + .qr-row:where(.flagged, .row-dup) :is(.qr-row-code, .qr-row-del)' : ''
    return [
      `.qr-panel | ${row} | .qr-row-name`,
      `.qr-panel | ${row} | .qr-row-code${ink}`,
      `.qr-panel | ${row} | .qr-app :where(button, input, select) + .qr-row-del${ink}`,
      `.qr-panel | ${row} | .qr-app :where(button, input, select) + .qr-row-del${ink} + .qr-row-del:hover`,
      `.qr-panel | ${row} | .qr-qty-chip`,
      ...(badge ? [`.qr-panel | ${row} | .qr-row-name | .qr-pill-tag + .qr-pill-tag.warn`] : []),
    ]
  }),
  ...['', ' + .qr-pill-tag.ok', ' + .qr-pill-tag.warn', ' + .qr-pill-tag.bad', ' + .qr-pill-tag.gold']
    .map(state => `.qr-panel | .qr-pill-tag${state}`),
  '.qr-panel | .qr-prog-card | .qr-prog-name',
  '.qr-panel | .qr-prog-card | .qr-prog-num',
  '.qr-panel | .qr-prog-card + .qr-prog-card.done | .qr-prog-name',
  '.qr-panel | .qr-prog-card + .qr-prog-card.done | .qr-prog-num + .qr-prog-card.done .qr-prog-num',
  '.qr-panel | .qr-place-pill | .qr-place-pill .lbl',
  '.qr-panel | .qr-place-pill | .qr-place-pill .val',
  '.qr-panel | .qr-place-pill | .qr-pill-tag',
  '.qr-panel | .qr-place-pill + .qr-place-pill.set | .qr-place-pill .lbl + .qr-place-pill.set .lbl',
  '.qr-panel | .qr-place-pill + .qr-place-pill.set | .qr-place-pill .val',
  '.qr-panel | .qr-place-pill + .qr-place-pill.set | .qr-pill-tag + .qr-pill-tag.ok',
  '.qr-panel | .qr-route-box | .qr-route-node | .qr-route-node small',
  '.qr-panel | .qr-route-box | .qr-route-node | .qr-route-node strong',
  '.qr-panel | .qr-route-box | .qr-route-node + .qr-route-node.ready | .qr-route-node small',
  '.qr-panel | .qr-route-box | .qr-route-node + .qr-route-node.ready | .qr-route-node strong',
  '.qr-panel | .qr-route-box | .qr-route-arrow',
  '.qr-panel | .qr-app :where(button, input, select) + .qr-sku-pick',
  '.qr-panel | .qr-app :where(button, input, select) + .qr-sku-pick | .qr-row-code',
  '.qr-panel | .qr-app :where(button, input, select) + .qr-sku-pick | .qr-pill-tag + .qr-pill-tag.gold',
  ...['', ' + .qr-cta.success', ' + .qr-cta:disabled', ' + .qr-cta.success + .qr-cta:disabled']
    .map(state => `.qr-panel-foot | .qr-app :where(button, input, select) + .qr-cta${state}`),
  '.qr-toast-wrap + .qr-toast-wrap.show | .qr-toast',
  '.qr-toast-wrap + .qr-toast-wrap.show | .qr-toast | .qr-app :where(button, input, select) + .qr-toast-undo',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-modal-title',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-modal-sub',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-inline-err',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-prog-card | .qr-inline-err',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-prog-card | .qr-row-code',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-prog-card | .qr-modal-sub',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-prog-card | .qr-pill-tag + .qr-pill-tag.ok',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-qty-box',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-qty-box | .qr-qty-box .unit',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-app :where(button, input, select) + .qr-chip-btn',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-app :where(button, input, select) + .qr-chip-btn + .qr-chip-btn.on',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-app :where(button, input, select) + .qr-numpad button',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-app :where(button, input, select) + .qr-numpad button + .qr-numpad button:active',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-app :where(button, input, select) + .qr-numpad button + .qr-numpad button.fn',
  '.qr-modal-backdrop | .qr-modal-sheet | .qr-app :where(button, input, select) + .qr-numpad button + .qr-numpad button.fn + .qr-numpad button:active',
  ...['cancel', 'ok', 'primary', 'danger'].map(tone =>
    `.qr-modal-backdrop | .qr-modal-sheet | .qr-app :where(button, input, select) + .qr-modal-actions button + .qr-modal-actions .btn-${tone}`),
  ...['cancel', 'ok', 'danger'].map(tone =>
    `.qr-modal-backdrop | .qr-modal-sheet | .qr-app :where(button, input, select) + .qr-modal-actions button + .qr-modal-actions .btn-${tone} + .qr-modal-actions button:disabled`),
  ...['idle', 'ok', 'bad'].flatMap(state => {
    const gate = state === 'idle' ? '.qr-gate' : `.qr-gate + .qr-gate.state-${state}`
    return [
      `${gate} | .qr-gate-big`,
      `${gate} | .qr-gate-detail`,
      `${gate} | .qr-pill-tag`,
      `${gate} | .qr-app :where(button, input, select) + .qr-gate-btn`,
      `${gate} | .qr-gate-circle${state === 'idle' ? ' + .qr-gate.state-idle .qr-gate-circle' : ''}`,
    ]
  }),
]

const excluded = new Set([
  // Decorative fills and hidden content. Row backgrounds are checked at full
  // visibility, including during the duplicate and entry highlights.
  '.qr-scan-dot', '.qr-scan-dot::after', '.qr-app.is-offline .qr-scan-dot',
  '.qr-seg-badge.zero', '.qr-bar-track', '.qr-bar-fill', '.qr-prog-card.done .qr-bar-fill',
  '.qr-toast-timer', '@qrRowIn 0%', '@qrRowIn 100%', '@qrDupRow 25%', '@qrDupRow 55%',
])

function declarations(rule) {
  return Object.fromEntries(rule.nodes.filter(node => node.type === 'decl').map(node => [node.prop, node.value]))
}

function parseColors() {
  const rules = new Map()
  scanner.walkRules(rule => {
    const declaration = declarations(rule)
    const colors = Object.fromEntries(Object.entries(declaration).filter(([key]) => colorProperties.includes(key)))
    const keyframes = rule.parent.name === 'keyframes' ? rule.parent.params : null
    if (keyframes && !['qrRowIn', 'qrDupRow'].includes(keyframes)) return
    for (const selector of rule.selectors) {
      const key = keyframes ? `@${keyframes} ${selector}` : selector
      rules.set(key, { ...rules.get(key), ...colors })
    }
  })
  return rules
}

function rgba(value, palette) {
  if (value === 'transparent') return [0, 0, 0, 0]
  const token = /^var\((--[\w-]+)\)$/.exec(value)
  if (token) {
    assert.ok(palette[token[1]], `Unknown scanner color: ${value}`)
    return rgba(palette[token[1]], palette)
  }
  if (/^#[\da-f]{6}$/i.test(value)) {
    return [...value.slice(1).match(/../g).map(channel => Number.parseInt(channel, 16)), 1]
  }
  const rgb = /^rgba?\(([\d.,\s]+)\)$/.exec(value)
  assert.ok(rgb, `Unsupported scanner color: ${value}`)
  const [red, green, blue, alpha = 1] = rgb[1].split(',').map(Number)
  return [red, green, blue, alpha]
}

function composite(front, back) {
  const opacity = front[3] + back[3] * (1 - front[3])
  if (!opacity) return [0, 0, 0, 0]
  const channels = front.slice(0, 3).map((value, i) =>
    (value * front[3] + back[i] * back[3] * (1 - front[3])) / opacity)
  return [...channels, opacity]
}

function luminance(color) {
  return color.slice(0, 3).map(value => value / 255)
    .map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4)
    .reduce((sum, value, i) => sum + value * [0.2126, 0.7152, 0.0722][i], 0)
}

function resolvePair(layers, palette) {
  const insideOut = layers.map(layer => ({
    background: rgba(layer['background-color'] ?? layer.background ?? 'transparent', palette),
    opacity: Number(layer.opacity ?? 1),
  })).reverse()
  const color = layers.reduce((inherited, layer) =>
    !layer.color || layer.color === 'inherit' ? inherited : rgba(layer.color, palette), null)
  function paint(pixel) {
    for (const layer of insideOut) {
      pixel = composite(pixel, layer.background)
      pixel[3] *= layer.opacity
    }
    return composite(pixel, [255, 255, 255, 1])
  }
  const foreground = paint(color)
  const background = paint([0, 0, 0, 0])
  const a = luminance(foreground)
  const b = luminance(background)
  return { foreground: foreground.slice(0, 3), background: background.slice(0, 3),
    ratio: (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) }
}

export function measureQrScannerContrast() {
  const variables = selector => declarations(tokens.nodes.find(rule => rule.selector === selector))
  const light = { ...variables(':root'), ...variables('.qr-app') }
  const dark = { ...light, ...variables('.qr-app[data-theme="dark"]') }
  const rules = parseColors()
  const covered = new Set()
  const pairs = cases.map(path => {
    const layers = ['.qr-app', ...path.split(' | ')].map(layer => {
      const selectors = layer.split(' + ')
      for (const selector of selectors) {
        assert.ok(rules.has(selector), `Unknown scanner contrast selector: ${selector}`)
        covered.add(selector)
      }
      return Object.assign({}, ...selectors.map(selector => rules.get(selector)))
    })
    return { path, light: resolvePair(layers, light), dark: resolvePair(layers, dark) }
  })
  const uncovered = [...rules].filter(([selector, values]) =>
    Object.keys(values).length && !covered.has(selector) && !excluded.has(selector))
  assert.deepEqual(uncovered.map(([selector]) => selector), [], 'Add new scanner colors to the contrast audit')
  return pairs
}
