<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
const props = defineProps({ api: { type: Object, required: true } })
const dialog = ref(null), contact = ref(null), busy = ref(false), error = ref('')
const qrExpanded = ref(false), failedImages = ref(new Set())
const channels = computed(() => {
  if (!contact.value) return []
  const { display_name: name, whatsapp, whatsapp_link, email, instagram } = contact.value
  const whatsappUrl = whatsapp_link || (whatsapp && 'https://wa.me/' + whatsapp.slice(1))
  return [
    { kind: 'whatsapp', name: 'WhatsApp', detail: whatsapp || 'Message ' + name + ' directly',
      action: 'Chat', label: 'Chat with ' + name + ' on WhatsApp', href: whatsappUrl },
    { kind: 'email', name: 'Email', detail: email, action: 'Email', label: 'Email ' + name,
      href: email && 'mailto:' + encodeURIComponent(email) },
    { kind: 'instagram', name: 'Instagram', detail: '@' + instagram, action: 'Follow',
      label: 'Follow ' + name + ' on Instagram', href: instagram && 'https://www.instagram.com/' + instagram + '/' },
  ].filter(channel => channel.href)
})
const qrImages = computed(() => channels.value.flatMap(channel => {
  if (channel.kind === 'email') return []
  const url = contact.value[channel.kind + '_qr_url']
  const prefix = '/api/portal/v1/sales-contact/qr/' + channel.kind + '?v='
  if (typeof url !== 'string' || !url.startsWith(prefix) ||
      !/^[a-z0-9-]{1,64}$/.test(url.slice(prefix.length)) || failedImages.value.has(url)) return []
  return [{ ...channel, url, caption: channel.kind === 'whatsapp' ? 'Scan to chat' : 'Scan to follow' }]
}))
let controller, sequence = 0, opener
async function load() {
  const current = ++sequence
  controller?.abort(); controller = new AbortController()
  failedImages.value = new Set()
  contact.value = null; error.value = ''; busy.value = true
  try {
    const result = await props.api.salesContact(controller.signal)
    if (current === sequence) contact.value = result.contact
  } catch (problem) {
    if (current === sequence && !['STALE_SCOPE', 'REQUEST_ABORTED'].includes(problem.code)) error.value = problem.message
  } finally { if (current === sequence) busy.value = false }
}
function open(event) {
  if (dialog.value.open) return
  opener = event.currentTarget
  dialog.value.showModal()
  void load()
}
function clear() {
  sequence++; controller?.abort(); contact.value = null; busy.value = false; error.value = ''
  qrExpanded.value = false
  failedImages.value = new Set()
}
function close() {
  const wasOpen = dialog.value?.open
  clear()
  if (wasOpen) { dialog.value.close(); opener?.focus() }
}
function onClose() {
  // The native close event is queued and may arrive after a quick reopen.
  if (!dialog.value?.open) clear()
}
function focus() { if (dialog.value?.open) load() }
const unsubscribe = props.api.subscribe(() => close())
window.addEventListener('focus', focus)
onBeforeUnmount(() => { clear(); unsubscribe(); window.removeEventListener('focus', focus); dialog.value?.close() })
</script>

<template>
  <button class="text-button" @click="open">Contact your representative</button>
  <dialog ref="dialog" class="contact-dialog" aria-labelledby="contact-title" @cancel.prevent="close" @close="onClose" @click="event => { if (event.target === dialog) close() }">
    <header><p class="eyebrow gold">PERSONAL SUPPORT</p><button class="icon-button" aria-label="Close contact" @click="close">×</button></header>
    <h2 id="contact-title">Your LeShine representative</h2>
    <p v-if="busy" role="status">Finding your current contact…</p>
    <p v-else-if="error" role="alert">{{ error }}</p>
    <template v-else-if="contact">
      <div class="representative">
        <h3>{{ contact.display_name }}</h3>
        <p class="muted">Here to help with your collection and order requests.</p>
      </div>
      <ul class="channels">
        <li v-for="channel in channels" :key="channel.kind">
          <a class="channel-row" :href="channel.href" :aria-label="channel.label"
            :target="channel.kind === 'email' ? undefined : '_blank'"
            :rel="channel.kind === 'email' ? undefined : 'noopener noreferrer'">
            <span class="channel-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
                stroke-linecap="round" stroke-linejoin="round">
                <template v-if="channel.kind === 'whatsapp'">
                  <path d="M20 11.6a8 8 0 0 1-11.8 7L4 20l1.4-4A8 8 0 1 1 20 11.6Z" />
                  <path d="M9 9.2c.3 2.3 2.2 4.4 4.6 5l1.2-1.2 1.7.8" />
                </template>
                <template v-else-if="channel.kind === 'email'">
                  <rect x="3" y="5" width="18" height="14" rx="3" /><path d="m4 7 8 6 8-6" />
                </template>
                <template v-else>
                  <rect x="3.5" y="3.5" width="17" height="17" rx="5" /><circle cx="12" cy="12" r="3.6" />
                  <path d="M17.1 6.9h.01" />
                </template>
              </svg>
            </span>
            <span class="channel-text"><strong>{{ channel.name }}</strong><span>{{ channel.detail }}</span></span>
            <span class="channel-action" :class="{ 'chat-action': channel.kind === 'whatsapp' }">{{ channel.action }}</span>
          </a>
        </li>
      </ul>
      <section v-if="qrImages.length" class="scan" aria-label="Contact QR codes">
        <button type="button" class="scan-toggle" :aria-expanded="qrExpanded" aria-controls="contact-qr-codes"
          @click="qrExpanded = !qrExpanded">
          {{ qrExpanded ? 'Hide QR codes' : 'Show QR codes' }}
          <svg class="chevron" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
            <path d="m4 6 4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.5" />
          </svg>
        </button>
        <div id="contact-qr-codes" class="scan-body" :class="{ 'scan-expanded': qrExpanded }">
          <div class="scan-clip">
            <div class="scan-tiles">
              <figure v-for="image in qrImages" :key="image.url" class="qr-card">
                <div class="qr-plate">
                  <img :src="image.url" :alt="image.name + ' QR code'" referrerpolicy="no-referrer"
                    @error="failedImages.add(image.url)" />
                </div>
                <figcaption><strong>{{ image.name }}</strong><br />{{ image.caption }}</figcaption>
              </figure>
            </div>
          </div>
        </div>
      </section>
    </template>
    <p v-else>Your representative’s contact details are not available here yet. Please use your existing LeShine contact channel.</p>
    <footer><button class="text-button" :disabled="busy" @click="load">Refresh contact</button><button class="button secondary" @click="close">Close</button></footer>
  </dialog>
</template>

<style scoped>
.contact-dialog { width: min(540px, calc(100vw - 32px)); box-sizing: border-box; max-height: calc(100dvh - 32px); overflow: auto; padding: 26px; border: 1px solid var(--portal-border); border-radius: 18px; background: var(--portal-white); color: var(--portal-ink); box-shadow: var(--portal-shadow); }
.contact-dialog[open] { transition: opacity 200ms var(--portal-ease-out), transform 200ms var(--portal-ease-out); }
@starting-style { .contact-dialog[open] { opacity: 0; transform: scale(.96); } }
.contact-dialog::backdrop { background: var(--portal-backdrop); }
header, footer { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
h2 { margin: 4px 0 14px; font-size: 24px; line-height: 1.2; }
.representative { margin-bottom: 12px; }
.representative h3 { margin: 0; font-size: 20px; }
.representative p { margin: 2px 0 0; font-size: 14px; }
p, h3, .channel-text { overflow-wrap: anywhere; }
.channels { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--portal-border); }
.channels li { border-bottom: 1px solid var(--portal-border); }
.channel-row { display: grid; grid-template-columns: 36px minmax(0, 1fr) auto; gap: 12px; align-items: center; padding: 12px 6px; border-radius: 10px; text-decoration: none; color: inherit; transition: background-color 160ms ease, transform 160ms var(--portal-ease-out); }
.channel-icon { display: grid; place-items: center; width: 36px; height: 36px; border-radius: 50%; background: var(--portal-soft); }
.channel-icon svg { width: 18px; height: 18px; }
.channel-text strong, .channel-text span { display: block; }
.channel-text strong { font-size: 15px; font-weight: 600; }
.channel-text span { color: var(--portal-muted); font-size: 13px; }
.channel-action { padding: 5px 12px; border: 1px solid var(--portal-border); border-radius: 7px; font-size: 14px; font-weight: 600; }
.chat-action { background: var(--portal-ink); border-color: var(--portal-ink); color: var(--portal-white); }
.scan { margin-top: 16px; }
.scan-toggle { display: none; width: 100%; min-height: 44px; align-items: center; justify-content: space-between; border: 1px solid var(--portal-border); border-radius: 10px; padding: 8px 14px; background: transparent; color: var(--portal-ink); font-weight: 600; cursor: pointer; }
.chevron { transition: transform 200ms var(--portal-ease-out); }
.scan-toggle[aria-expanded="true"] .chevron { transform: rotate(180deg); }
.scan-body { display: grid; grid-template-rows: 1fr; }
.scan-clip { min-height: 0; overflow: hidden; }
.scan-tiles { display: flex; flex-wrap: wrap; gap: 16px; padding-top: 8px; }
.qr-card { margin: 0; width: 148px; text-align: center; }
.qr-plate { display: grid; place-items: center; width: 100%; aspect-ratio: 1; padding: 9px; border: 1px solid var(--portal-border); border-radius: 12px; background: var(--portal-qr-plate); }
.qr-plate img { display: block; width: 100%; height: 100%; object-fit: contain; }
.qr-card figcaption { margin-top: 6px; color: var(--portal-muted); font-size: 13px; line-height: 1.4; }
.qr-card figcaption strong { color: var(--portal-ink); font-weight: 600; }
footer { margin-top: 22px; }
.channel-row:active, .scan-toggle:active { transform: scale(.985); }
footer .button:active, header .icon-button:active { transform: scale(.97); }
@media (hover: hover) and (pointer: fine) { .channel-row:hover { background: var(--portal-page); } }
@media (max-width: 560px) {
  .contact-dialog { padding: 18px; }
  h2 { font-size: 21px; }
  .scan-toggle { display: flex; transition: transform 160ms var(--portal-ease-out); }
  .scan-body { grid-template-rows: 0fr; visibility: hidden; transition: grid-template-rows 220ms var(--portal-ease-out), visibility 220ms; }
  .scan-body.scan-expanded { grid-template-rows: 1fr; visibility: visible; }
  .scan-tiles { justify-content: center; gap: 12px; }
  .qr-card { width: 124px; }
}
@media (max-width: 340px) {
  .channel-row { grid-template-columns: 32px minmax(0, 1fr) auto; gap: 8px; padding: 11px 2px; }
  .channel-icon { width: 32px; height: 32px; }
  .channel-action { padding: 4px 8px; font-size: 13px; }
  .qr-card { width: 112px; }
}
@media (prefers-reduced-motion: reduce) {
  .contact-dialog[open], .channel-row, .scan-toggle, .chevron, .scan-body { transition: none; }
  .channel-row:active, .scan-toggle:active, footer .button:active, header .icon-button:active { transform: none; }
  @starting-style { .contact-dialog[open] { opacity: 1; transform: none; } }
}
</style>
