// Start the default page during route resolution. A navigation owns its read
// until the mounted list takes it or the navigation is discarded.
const pending = new WeakMap()
export const firstRecordPage = Object.freeze({ linked: 'unlinked', keyword: '', page: 1, page_size: 20 })

function authority(auth, epoch) {
  return JSON.stringify([epoch, auth.user?.id, auth.permissions, auth.roles])
}

export function startRecordList(meta, auth, epoch, read) {
  cancelRecordList(meta)
  if (!auth.hasPermission('client_desk:read') || auth.hasPermission('alibaba_feed:admin')) return
  const controller = new AbortController()
  const result = read(firstRecordPage, controller.signal)
  // Navigation may fail before a component observes the error.
  result.catch(() => {})
  pending.set(meta, { authority: authority(auth, epoch), controller, result })
}

export function cancelRecordList(meta) {
  pending.get(meta)?.controller.abort()
  pending.delete(meta)
}

export function installRecordListCleanup(router) {
  router.afterEach((to, from, failure) => {
    if (failure) cancelRecordList(to.meta)
    else if (from.meta !== to.meta) cancelRecordList(from.meta)
  })
  router.onError((error, to) => {
    cancelRecordList(to.meta)
    console.error(error)
  })
}

export function takeRecordList(meta, auth, epoch, params, signal) {
  const entry = pending.get(meta)
  if (!entry) return
  pending.delete(meta)
  if (signal.aborted || entry.authority !== authority(auth, epoch)
      || !Object.entries(firstRecordPage).every(([key, value]) => params[key] === value)) {
    entry.controller.abort()
    return
  }
  const abort = () => entry.controller.abort()
  signal.addEventListener('abort', abort, { once: true })
  return entry.result.finally(() => signal.removeEventListener('abort', abort))
}
