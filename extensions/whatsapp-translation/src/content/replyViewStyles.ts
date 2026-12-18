export const REPLY_PANEL_STYLES = `
.reply-panel { --bg:#ffffff; --surface:#f0f2f5; --fg:#111b21; --muted:#667781; --brand:#FDD956; --brand-fg:#080303; --link:#147A3D; --danger:#b3261e; --border:rgba(17,27,33,.08); --ease-out:cubic-bezier(.23,1,.32,1); color:var(--fg); font-family:system-ui,-apple-system,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif; font-size:13px; line-height:1.4; }
:host([data-ark-theme="dark"]) .reply-panel { --bg:#202c33; --surface:#2a3942; --fg:#e9edef; --muted:#8696a0; --link:#25D366; --danger:#f28b82; --border:rgba(233,237,239,.1); }
.reply-panel[hidden], .reply-panel [hidden] { display:none !important; }
.reply-panel .card { display:flex; flex-direction:column; gap:12px; max-height:min(560px,65vh); overflow:hidden; padding:16px; }
.reply-panel .reply-head { display:flex; align-items:center; justify-content:space-between; gap:12px; }
.reply-panel .reply-head strong { font-size:15px; }
.reply-panel .reply-tabs { display:flex; gap:4px; border-bottom:1px solid var(--border); flex-shrink:0; }
.reply-panel .reply-tabs button { padding:8px 12px; border-radius:6px 6px 0 0; color:var(--muted); border-bottom:2px solid transparent; }
.reply-panel .reply-tabs button[aria-selected="true"] { color:var(--fg); border-bottom-color:var(--link); background:var(--surface); font-weight:600; }
.reply-panel .reply-pane { min-height:100px; overflow-y:auto; overscroll-behavior:contain; padding:0 2px; }
.reply-panel .reply-footer { border-top:1px solid var(--border); padding-top:12px; flex-shrink:0; }
.reply-panel .actions { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
.reply-panel .reply-footer > .actions { margin-right:auto; }
.reply-panel p { margin:8px 0; }
.reply-panel h3 { font-size:13px; margin:4px 0 12px; }
.reply-panel .text { overflow-wrap:anywhere; white-space:pre-wrap; }
.reply-panel .reply-caption, .reply-panel .reply-meaning, .reply-panel .disclosure { color:var(--muted); font-size:12px; line-height:1.6; }
.reply-panel .reply-draft { font-size:15px; line-height:1.65; padding:14px; border:1px solid var(--border); border-radius:10px; background:var(--surface); }
.reply-panel .reply-meaning { padding:0 2px; }
.reply-panel .reply-empty { color:var(--muted); padding:20px 4px; }
.reply-panel summary { cursor:pointer; color:var(--muted); padding:8px 0; }
.reply-panel .reply-preferences { border-top:1px solid var(--border); margin-top:12px; }
.reply-panel .reply-settings { display:flex; align-items:center; gap:12px; flex-wrap:wrap; margin:4px 0 10px; }
.reply-panel .reply-field { display:flex; align-items:center; gap:12px; }
.reply-panel .knowledge { display:flex; flex-direction:column; gap:10px; }
.reply-panel .knowledge-search { display:flex; gap:8px; }
.reply-panel .knowledge-search input { flex:1; min-width:0; }
.reply-panel .knowledge-shortcuts, .reply-panel .knowledge-restore { display:flex; gap:6px; flex-wrap:wrap; }
.reply-panel .knowledge-consent { border:1px solid var(--border); border-radius:8px; padding:0 10px; }
.reply-panel .knowledge-submit-form { display:flex; flex-direction:column; gap:8px; padding:12px; border:1px solid var(--border); border-radius:8px; background:var(--surface); }
.reply-panel .knowledge-submit-form label { color:var(--fg); font-size:12px; font-weight:600; }
.reply-panel .knowledge-update-status { margin:0; }
.reply-panel .knowledge-card { display:flex; flex-direction:column; gap:6px; padding:12px; border:1px solid var(--border); border-radius:10px; background:var(--surface); }
.reply-panel .knowledge-card h3 { margin:0; font-size:14px; }
.reply-panel .knowledge-card small { color:var(--muted); overflow-wrap:anywhere; }
.reply-panel .knowledge-redline { border-left:4px solid var(--danger); }
.reply-panel .knowledge-approved { border-left:4px solid var(--link); }
.reply-panel .knowledge-approved select { background:var(--surface); color:var(--fg); border:1px solid var(--border); border-radius:6px; padding:4px 6px; align-self:flex-start; }
.reply-panel .knowledge button[disabled] { cursor:not-allowed; opacity:.55; }
.reply-panel .must-ask-list { list-style:none; margin:8px 0; padding:0; display:flex; flex-direction:column; gap:6px; }
.reply-panel .must-ask-item { display:flex; align-items:center; justify-content:space-between; gap:10px; padding:8px 10px; border:1px solid var(--border); border-left:3px solid var(--border); border-radius:8px; background:var(--surface); }
.reply-panel .must-ask-item.collected { border-left-color:var(--link); }
.reply-panel .must-ask-item.declined { border-left-color:var(--muted); }
.reply-panel .must-ask-item.next { border-left-color:var(--brand); }
.reply-panel .must-ask-label { overflow-wrap:anywhere; }
.reply-panel .must-ask-status { flex-shrink:0; color:var(--muted); font-size:12px; }
.reply-panel .must-ask-item.next .must-ask-status { color:var(--fg); font-weight:600; }
.reply-panel textarea, .reply-panel select, .reply-panel input[type="text"] { box-sizing:border-box; background:var(--surface); color:var(--fg); border:1px solid var(--border); border-radius:8px; font:inherit; padding:8px; max-width:100%; }
.reply-panel textarea { width:100%; min-height:60px; resize:vertical; }
.reply-panel .status { margin:0; padding:8px 10px; border-radius:8px; background:var(--surface); color:var(--muted); font-size:12px; }
.reply-panel button { min-height:32px; }
.reply-panel .btn, .reply-panel .link { align-items:center; border:1px solid var(--border); border-radius:15px; cursor:pointer; display:inline-flex; font:inherit; gap:4px; min-height:28px; padding:0 10px; transition:transform 120ms var(--ease-out); user-select:none; }
.reply-panel .btn { background:var(--brand); border-color:transparent; color:var(--brand-fg); font-weight:600; }
.reply-panel .link { background:transparent; border-color:transparent; color:var(--link); padding:0 4px; }
.reply-panel .btn:active:not([disabled]), .reply-panel .link:active:not([disabled]) { transform:scale(.97); }
.reply-panel button:focus-visible, .reply-panel select:focus-visible, .reply-panel textarea:focus-visible, .reply-panel summary:focus-visible { outline:2px solid var(--link); outline-offset:2px; }
@media(prefers-reduced-motion:reduce) { .reply-panel .btn, .reply-panel .link { transition:none; } .reply-panel .btn:active:not([disabled]), .reply-panel .link:active:not([disabled]) { transform:none; } }
@media(max-width:520px) { .reply-panel .card { padding:12px; gap:8px; } .reply-panel .reply-tabs button { padding:8px; } }
`
