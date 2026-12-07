import assert from 'node:assert/strict'
import test from 'node:test'
import { festivalDensity } from '../src/components/festival/festivalCalendar.js'
import { playCardFirework, playFestivalScreen } from '../src/components/festival/festivalEffects.js'

function element() {
  return {
    clientWidth: 1440, clientHeight: 900, children: [], style: {},
    append(child) { this.children.push(child) },
    animate() {},
    querySelector() { return element() },
    querySelectorAll() { return [] },
  }
}

test('approved desktop, mobile, and low-spec full-screen particle counts', t => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, 'document')
  Object.defineProperty(globalThis, 'document', { value: { createElement: element }, configurable: true })
  t.after(() => {
    if (originalDocument) Object.defineProperty(globalThis, 'document', originalDocument)
    else delete globalThis.document
  })

  for (const [width, cores, memory, christmas, newYear] of [
    [1440, 8, 8, 66, 163],
    [390, 8, 8, 31, 82],
    [1440, 4, undefined, 31, 82],
    [1440, 8, 4, 31, 82],
  ]) {
    for (const [id, count] of [['xmas', christmas], ['newyear', newYear]]) {
      const frame = element()
      frame.clientWidth = width
      playFestivalScreen(frame, id, festivalDensity(width, cores, memory))
      assert.equal(frame.children.length, count, `${id}: ${width}px, ${cores} cores, ${memory} GB`)
    }
  }
  const card = element()
  playCardFirework(card)
  assert.equal(card.children.length, 21)
})
