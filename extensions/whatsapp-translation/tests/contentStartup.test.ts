import { readFileSync } from 'node:fs'
import { JSDOM } from 'jsdom'
import { afterEach, expect, it, vi } from 'vitest'

let page: JSDOM | undefined
const observers: MutationObserver[] = []

afterEach(() => {
  for (const observer of observers.splice(0)) observer.disconnect()
  page?.window.close()
  vi.unstubAllGlobals()
  vi.useRealTimers()
  vi.doUnmock('@/whatsapp/adapter')
  vi.resetModules()
})

it.each([
  ['个人主页详情', null],
  ['个人主页详情', '早上7:14'],
  ['个人主页详情', '7:14 AM'],
  ['Profile details', '7:14 AM'],
])('mounts the toolbar and automatically translates %s with timestamp %s', async (label, localizedTime) => {
  vi.useFakeTimers()
  page = new JSDOM(readFileSync(new URL('./fixtures/direct-nested-text.html', import.meta.url), 'utf8'), {
    url: 'https://web.whatsapp.com/',
  })
  page.window.document.querySelector('[aria-label="个人主页详情"]')!.setAttribute('aria-label', label!)
  if (localizedTime) {
    for (const message of page.window.document.querySelectorAll('[data-testid="msg-container"]')) {
      message.querySelector('[data-testid="msg-meta"]')!.textContent = localizedTime
      const hidden = page.window.document.createElement('span')
      hidden.setAttribute('aria-hidden', 'true')
      hidden.textContent = localizedTime
      message.querySelector('.copyable-text')!.append(hidden)
    }
  }
  Object.defineProperty(page.window.document, 'readyState', { value: 'complete' })
  vi.stubGlobal('document', page.window.document)
  vi.stubGlobal('window', page.window)
  const NativeObserver = page.window.MutationObserver
  vi.stubGlobal('MutationObserver', class extends NativeObserver {
    constructor(callback: MutationCallback) {
      super(callback)
      observers.push(this)
    }
  })
  const sendMessage = vi.fn(async (request: { type: string }) => {
    if (request.type === 'chat-language/get') return { type: request.type, targetLanguage: 'en' }
    if (request.type === 'translation/incoming') {
      return { type: request.type, sourceLanguage: 'en', translation: 'Synthetic translated reply' }
    }
    return { type: request.type }
  })
  vi.stubGlobal('chrome', { runtime: { sendMessage } })

  await import('@/content/index')

  await vi.waitFor(() => {
    const incomingRequests = sendMessage.mock.calls.filter(([request]) => request.type === 'translation/incoming')
    expect(incomingRequests).toHaveLength(2)
    expect(page!.window.document.querySelector('[data-ark-outgoing-control="1"]')).not.toBeNull()
  })
})

it('opens knowledge directly without reply requests or chat context reads', async () => {
  page = new JSDOM(readFileSync(new URL('./fixtures/direct.html', import.meta.url), 'utf8'), {
    url: 'https://web.whatsapp.com/',
  })
  Object.defineProperty(page.window.document, 'readyState', { value: 'complete' })
  vi.stubGlobal('document', page.window.document)
  vi.stubGlobal('window', page.window)
  const NativeObserver = page.window.MutationObserver
  vi.stubGlobal('MutationObserver', class extends NativeObserver {
    constructor(callback: MutationCallback) {
      super(callback)
      observers.push(this)
    }
  })
  let toolbarShadow: ShadowRoot | undefined
  const attachShadow = page.window.Element.prototype.attachShadow
  vi.spyOn(page.window.Element.prototype, 'attachShadow').mockImplementation(function (this: Element, init: ShadowRootInit) {
    const root = attachShadow.call(this, init)
    if (this.getAttribute('data-ark-outgoing-control') === '1') toolbarShadow = root
    return root
  })
  let collectReplyContext: ReturnType<typeof vi.fn> | undefined
  vi.doMock('@/whatsapp/adapter', async importOriginal => {
    const actual = await importOriginal<typeof import('@/whatsapp/adapter')>()
    return {
      ...actual,
      adapterFor: (root: Document) => {
        const adapter = actual.adapterFor(root)
        const collect = adapter.collectReplyContext.bind(adapter)
        collectReplyContext = vi.fn(collect)
        adapter.collectReplyContext = collectReplyContext
        return adapter
      },
    }
  })
  const sendMessage = vi.fn(async (request: { type: string }) => {
    if (request.type === 'chat-language/get') return { type: request.type, targetLanguage: 'en' }
    if (request.type === 'reply/disclosure') return { type: request.type, acknowledged: true }
    if (request.type === 'translation/incoming') return { type: request.type, sourceLanguage: 'en', translation: 'Synthetic translation' }
    return { type: request.type }
  })
  vi.stubGlobal('chrome', { runtime: { sendMessage } })

  await import('@/content/index')
  await vi.waitFor(() => {
    const knowledge = [...(toolbarShadow?.querySelectorAll('button') ?? [])].find(button => button.textContent === '知识')
    expect(knowledge).toBeDefined()
  })
  sendMessage.mockClear()
  const knowledge = [...toolbarShadow!.querySelectorAll('button')].find(button => button.textContent === '知识')!
  knowledge.click()
  await vi.waitFor(() => {
    const panel = toolbarShadow!.querySelector<HTMLElement>('.reply-panel')!
    const selected = toolbarShadow!.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')!
    expect(panel.hidden).toBe(false)
    expect(selected.textContent).toBe('知识')
  })
  await new Promise(resolve => setTimeout(resolve, 0))

  expect(collectReplyContext).not.toHaveBeenCalled()
  expect(sendMessage.mock.calls.some(([request]) => request.type === 'reply/suggest')).toBe(false)
  expect(sendMessage.mock.calls.some(([request]) => request.type === 'reply/capabilities')).toBe(false)
  expect(sendMessage.mock.calls.some(([request]) => request.type === 'reply/disclosure')).toBe(true)

  const replyButton = [...toolbarShadow!.querySelectorAll('button')].find(button => button.textContent === '话术')!
  replyButton.click()
  await vi.waitFor(() => {
    const selected = toolbarShadow!.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')!
    expect(selected.textContent).toBe('建议回复')
  })
})
