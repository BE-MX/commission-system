import assert from 'node:assert/strict'
import test from 'node:test'
import { buildCalculatorDocument } from '../src/views/tracking/shippingCalculatorDocument.js'

function mockDocument(t) {
  const elements = [
    { tagName: 'LINK', attributes: { rel: 'manifest', href: 'manifest.webmanifest' } },
    { tagName: 'LINK', attributes: { rel: 'icon', href: 'icons/icon-16.png' } },
    { tagName: 'LINK', attributes: { rel: 'apple-touch-icon', href: 'icons/icon-180.png' } },
    { tagName: 'LINK', attributes: { rel: 'stylesheet', href: './styles.css' } },
    ...['rates.js', 'app.js', 'quote-bar.js'].map(src => ({ tagName: 'SCRIPT', attributes: { src, defer: '' } })),
  ]
  let prepended
  const parsed = {
    createElement(tagName) {
      assert.equal(tagName, 'meta')
      return {}
    },
    head: { prepend: element => { prepended = element } },
    documentElement: { outerHTML: '<html></html>' },
    querySelectorAll(selector) {
      if (selector === 'link[rel="manifest"], link[rel~="icon"], link[rel="apple-touch-icon"]') {
        return elements.filter(element => ['manifest', 'icon', 'apple-touch-icon'].includes(element.attributes.rel))
      }
      assert.equal(selector, 'link[rel="stylesheet"][href], script[src]')
      return elements.filter(element => element.attributes.rel === 'stylesheet' || element.tagName === 'SCRIPT')
    },
  }
  for (const element of elements) {
    element.remove = () => { element.removed = true }
    element.getAttribute = name => element.attributes[name]
    element.setAttribute = (name, value) => { element.attributes[name] = value }
  }
  const originalParser = globalThis.DOMParser
  t.after(() => { globalThis.DOMParser = originalParser })
  globalThis.DOMParser = class {
    parseFromString(markup, type) {
      assert.equal(markup, '<html></html>')
      assert.equal(type, 'text/html')
      return parsed
    }
  }
  return { elements, policy: () => prepended }
}

const files = {
  'index.html': '<html></html>',
  'styles.css': 'body { margin: 0 }',
  'rates.js': 'const 区域 = 2',
  'app.js': 'calculate()',
  'quote-bar.js': 'displayQuote()',
}

test('builds an isolated document and rewrites local assets in original deferred order', t => {
  const { elements, policy } = mockDocument(t)
  assert.equal(buildCalculatorDocument(files), '<!doctype html>\n<html></html>')
  assert.equal(policy().httpEquiv, 'Content-Security-Policy')
  assert.match(policy().content, /default-src 'none'; script-src data:;/)
  assert.deepEqual(elements.filter(element => element.removed).map(element => element.attributes.rel),
    ['manifest', 'icon', 'apple-touch-icon'])
  const [stylesheet, ...scripts] = elements.filter(element => !element.removed)
  assert.equal(stylesheet.attributes.href, `data:text/css;charset=utf-8,${encodeURIComponent(files['styles.css'])}`)
  assert.deepEqual(scripts.map(({ attributes }) => [attributes.src, attributes.defer]),
    ['rates.js', 'app.js', 'quote-bar.js'].map(name => [`data:text/javascript;charset=utf-8,${encodeURIComponent(files[name])}`, '']))
})

test('rejects a missing index and a required missing script', t => {
  mockDocument(t)
  assert.throws(() => buildCalculatorDocument({}), /缺少入口文件/)
  const missingScript = { ...files }
  delete missingScript['quote-bar.js']
  assert.throws(() => buildCalculatorDocument(missingScript), /缺少资源 quote-bar\.js/)
})
