import { computed, nextTick, onUnmounted, ref, shallowRef, watch } from 'vue'
import { lotInventory as api } from '@/api/lotInventory'

const colorToken = value => /^\d+$/.test(value) ? '=' + value : value

export function useLotLookup({ warehouseId, mode, arrivalMode, activeNote, arrivals, onError }) {
  const voice = ref(null), voiceEnabled = ref(false), searchArea = ref(null)
  const query = ref(''), products = shallowRef([]), chosenSku = ref(null), newBatch = ref('')
  const searched = ref(false), searching = ref(false), spokenResult = ref(null), retained = ref(false)
  const limit = ref(20), results = ref(null)
  const visibleArrivals = computed(() => {
    if (!searched.value || !activeNote.value) return arrivals.value
    const matching = new Map(products.value.map(row => [row.sku_id, row.matched_batch]))
    return arrivals.value.filter(row => matching.has(row.sku_id) &&
      (!matching.get(row.sku_id) || matching.get(row.sku_id) === row.batch_no))
  })
  let request, timer, deadlineTimer
  function interrupt() {
    voice.value?.cancel()
    clearTimeout(timer)
    request?.abort()
    clearTimeout(deadlineTimer)
    searching.value = false
  }
  function clearSearch() {
    interrupt()
    query.value = newBatch.value = ''
    products.value = []
    searched.value = retained.value = false
    chosenSku.value = spokenResult.value = null
  }
  function typeQuery(text) {
    if (!text.trim()) return clearSearch()
    interrupt()
    query.value = text
    spokenResult.value = chosenSku.value = null
    retained.value = false
    newBatch.value = ''
    searching.value = true
    timer = setTimeout(() => search(), 130)
  }
  async function search(utterance = '', extraPending = [], typed = !utterance) {
    interrupt()
    if (!utterance && !retained.value && spokenResult.value?.original) {
      utterance = spokenResult.value.original
      typed = spokenResult.value.typed
    }
    const text = (utterance || query.value).trim()
    if (!text) return clearSearch()
    const structured = !!utterance || /库存|可用量|在库|有货|无货|批次|批号|[和或、|]|\bor\b|\bb[13]\b|double drawn|天才|铁丝|平型|平行|贴发|幅度|棒棒|高级|标准|极致|纳米|扣子发|打孔|机织发帘/i.test(text)
    const current = request = new AbortController()
    searching.value = true
    const deadline = deadlineTimer = utterance && setTimeout(() => {
      if (!current.signal.aborted) {
        current.abort()
        searching.value = false
        onError(new Error('查货超时，请重试或直接输入'))
      }
    }, 2000)
    try {
      const { data } = await (structured ? api.voiceSearch : api.search)(warehouseId.value, text, current.signal, typed)
      if (current.signal.aborted) return
      chosenSku.value = null
      retained.value = !!utterance && !data.terms.length
      spokenResult.value = structured ? { ...data, pending: [...extraPending, ...data.pending],
        original: utterance ? text : '', typed } : null
      if (!retained.value) {
        if (utterance) query.value = data.terms.join(' ')
        products.value = structured ? data.products : data
        searched.value = true
        limit.value = 20
        if (results.value) results.value.scrollTop = 0
      }
      if (utterance) {
        await nextTick()
        const area = searchArea.value
        if (!current.signal.aborted && area && (area.getBoundingClientRect().top < 0 ||
          area.getBoundingClientRect().top > window.innerHeight * .55)) area.scrollIntoView({ block: 'start' })
      }
    } catch (error) {
      if (!current.signal.aborted) {
        if (!utterance) { products.value = []; searched.value = false }
        onError(error)
      }
    } finally {
      clearTimeout(deadline)
      if (!current.signal.aborted) searching.value = false
    }
  }
  function refine(choice, pendingIndex, removeIndex) {
    const result = spokenResult.value
    const parts = result.terms.flatMap((term, i) => i === removeIndex ? [] : [result.replay_terms?.[i] ?? (term === result.color ? colorToken(term) : term)])
    const target = result.pending[pendingIndex]?.union_term
    if (choice && target != null && parts[target]) parts[target] += ' 或 ' + colorToken(choice)
    else if (choice) parts.push(colorToken(choice))
    const pending = result.pending.filter((_, i) => i !== pendingIndex).map(item => {
      if (removeIndex == null || item.union_term == null || item.union_term < removeIndex) return item
      return { ...item, union_term: item.union_term === removeIndex ? null : item.union_term - 1 }
    })
    if (parts.length) return search(parts.join(' '), pending, result.typed)
    clearSearch()
    if (pending.length) spokenResult.value = { terms: [], pending }
  }
  function refreshResults() {
    if (searched.value) search(retained.value ? '' : spokenResult.value?.original, [], spokenResult.value?.typed)
  }
  function moreRows(e) {
    const el = e.target
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 450) limit.value += 20
  }
  watch([mode, arrivalMode, activeNote, warehouseId], clearSearch, { flush: 'sync' })
  window.addEventListener('blur', interrupt)
  onUnmounted(() => {
    window.removeEventListener('blur', interrupt)
    interrupt()
  })
  return { query, products, chosenSku, newBatch, searched, searching, spokenResult, retained, results,
    voice, voiceEnabled, searchArea, limit, visibleArrivals, interrupt, clearSearch, typeQuery, search,
    refine, refreshResults, moreRows }
}
