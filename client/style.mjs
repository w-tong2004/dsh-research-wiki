export const wikiStyles = `
.rw-view {
  --rw-paper: var(--color-background-primary, var(--color-background, Canvas));
  --rw-ink: var(--color-text-primary, var(--color-foreground, CanvasText));
  --rw-muted: var(--color-text-secondary, color-mix(in srgb, var(--rw-ink) 67%, var(--rw-paper)));
  --rw-line: var(--color-border-primary, color-mix(in srgb, var(--rw-ink) 16%, var(--rw-paper)));
  --rw-wash: var(--color-background-secondary, color-mix(in srgb, var(--rw-ink) 4%, var(--rw-paper)));
  --rw-tint: color-mix(in srgb, var(--rw-accent) 9%, var(--rw-paper));
  --rw-accent: light-dark(#176356, #8bd4c4);
  width: 100%; height: 100%; min-height: 0; min-width: 0; overflow: auto;
  color: var(--rw-ink); background: var(--rw-paper);
  font: 14px/1.65 var(--font-sans, "Instrument Sans", "Segoe UI", "Microsoft YaHei", "PingFang SC", sans-serif);
  overflow-wrap: anywhere; text-align: left; container-type: inline-size;
}
.rw-view *, .rw-view *::before, .rw-view *::after {box-sizing: border-box}
.rw-view h1, .rw-view h2, .rw-view h3, .rw-view h4, .rw-view p, .rw-view blockquote, .rw-view dl, .rw-view dd {margin: 0}
.rw-view button, .rw-view input, .rw-view select, .rw-view textarea {font: inherit; color: inherit}
.rw-view button {cursor: pointer}
.rw-view button:disabled {cursor: default; opacity: .45}
.rw-view :where(button,input,select,textarea,summary,[role="separator"]):focus-visible {outline: 2px solid var(--rw-accent); outline-offset: -2px}
.rw-header, .rw-brand, .rw-heading, .rw-search, .rw-tabs, .rw-counts, .rw-article-head, .rw-chips, .rw-pages {
  display: flex; align-items: center; gap: 12px;
}
.rw-header {justify-content: space-between; flex-wrap: wrap; gap: 18px}
.rw-brand {gap: 13px}
.rw-brand h1 {font-size: clamp(24px, 4cqw, 34px); font-weight: 650; letter-spacing: -.04em; line-height: 1.25}
.rw-mark {position: relative; width: 23px; height: 29px; flex: 0 0 auto; border: 2px solid var(--rw-accent); border-left-width: 5px; border-radius: 3px}
.rw-mark::after, .rw-mark::before {content: ''; position: absolute; left: 3px; height: 1px; width: 9px; background: var(--rw-accent)}
.rw-mark::before {top: 8px} .rw-mark::after {top: 12px}
.rw-search {gap: 7px; max-width: 100%}
.rw-view input, .rw-view select {min-width: 0; border: 1px solid var(--rw-line); border-radius: 7px; background: var(--rw-paper); padding: 6px 10px}
.rw-search input {width: clamp(145px, 27cqw, 265px)}
.rw-view input::placeholder {color: var(--rw-muted)}
.rw-btn, .rw-chip {background: var(--rw-paper); border: 1px solid var(--rw-line); border-radius: 7px; padding: 6px 12px; line-height: 1.55}
.rw-btn:hover:not(:disabled), .rw-chip:hover, .rw-row:hover {background: var(--rw-wash)}
.rw-tabs {border-bottom: 1px solid var(--rw-line); gap: 24px; margin-top: 20px}
.rw-tab {position: relative; padding: 9px 0 11px; border: 0; background: none; color: var(--rw-muted)!important}
.rw-tab[aria-current] {color: var(--rw-ink)!important; font-weight: 630}
.rw-tab[aria-current]::after {content: ''; position: absolute; left: 0; right: 0; bottom: -1px; height: 3px; border-radius: 2px; background: var(--rw-accent)}
.rw-main {margin-top: 23px}
.rw-heading {justify-content: space-between; align-items: baseline; margin-bottom: 14px}
.rw-heading > button {flex: none; white-space: nowrap}
.rw-heading h2 {font-size: clamp(20px, 3cqw, 26px); line-height: 1.4; letter-spacing: -.025em}
.rw-link {color: var(--rw-accent)!important; padding: 2px 0; border: none; background: none; font-weight: 580; text-align: left}
.rw-link:hover {text-decoration: underline}
.rw-back {margin: 0 0 10px}
.rw-counts, .rw-meta, .rw-view small, .rw-kicker, .rw-type {font-size: 12px; color: var(--rw-muted); line-height: 1.5}
.rw-counts {gap: 20px; margin: -5px 0 17px}
.rw-counts b {color: var(--rw-ink); font-variant-numeric: tabular-nums}
.rw-list {border-block: 1px solid var(--rw-line)}
.rw-row {width: 100%; display: grid; grid-template-columns: 42px minmax(0,1fr) auto 10px; align-items: center; text-align: left; gap: 11px; padding: 12px 6px; background: transparent; border: none}
:is(.rw-row,.rw-zotero-row) + :is(.rw-row,.rw-zotero-row) {border-top: 1px solid var(--rw-line)}
.rw-zotero-row {display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:8px}
.rw-zotero-row > .rw-evidence-actions {padding-inline:6px}
.rw-zotero-action {white-space:nowrap}
.rw-row-title {display: block; font-weight: 590; line-height: 1.5}
.rw-row-title small {font-weight: 400; margin-top: 2px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; white-space: pre-line}
.rw-row .rw-arrow {grid-column: 4; color: var(--rw-muted); font-size: 19px}
.rw-type {color: var(--rw-accent)}
.rw-badge {display: inline-block; font-size: 11px; padding: 2px 7px; border-radius: 5px; line-height: 1.6; background: var(--rw-wash); white-space: nowrap; color: var(--rw-muted)}
.rw-badge[data-state="ready"], .rw-badge[data-state="supported"] {color: var(--rw-accent); background: color-mix(in srgb, var(--rw-accent) 9%, var(--rw-paper))}
.rw-badge:is([data-state="needs_review"],[data-state="contradicted"],[data-state="pending_update"]) {color: light-dark(#913f29,#f3ac94); background: light-dark(#fbede8,#402c28)}
.rw-pages {justify-content: center; margin-top: 20px}
.rw-notice, .rw-empty {padding: 26px 16px; background: var(--rw-wash); border-radius: 10px; color: var(--rw-muted)}
.rw-index-note {background: var(--rw-wash); border-inline-start: 3px solid var(--rw-accent); padding: 9px 13px; margin: 12px 0; font-size: 13px}
.rw-index-note .rw-link {margin-top: 4px}
.rw-view mark {background: color-mix(in srgb, var(--rw-accent) 22%, var(--rw-paper)); color: inherit}
.rw-empty h3 {font-size: 16px; color: var(--rw-ink); font-weight: 600}
.rw-empty p {margin: 5px 0 0}
.rw-empty button {margin-top: 10px}
.rw-article-head, .rw-chips {flex-wrap: wrap; gap: 7px 12px}
.rw-section-title {font-size: 17px; line-height: 1.5; font-weight: 640; margin: 23px 0 9px!important}
.rw-section-title small {padding-left: 8px; font-variant-numeric: tabular-nums}
.rw-evidence p, .rw-reason {margin: 5px 0; line-height: 1.8; white-space: pre-line}
.rw-view blockquote {white-space: pre-wrap; color: var(--rw-ink); border-inline-start: 3px solid color-mix(in srgb, var(--rw-accent) 60%, transparent); background: var(--rw-wash); padding: 8px 12px; margin: 8px 0}
.rw-evidence {padding: 13px 0; border-bottom: 1px solid var(--rw-line)}
.rw-evidence h4 {font-size: 15px; margin-top: 6px}
.rw-evidence small {display: block; margin: 4px 0}
.rw-evidence .rw-chips {margin: 6px 0; gap: 5px}
.rw-evidence details {margin: 8px 0; font-size: 12px; color: var(--rw-muted)}
.rw-evidence summary {cursor: pointer}
.rw-chip {font-size: 12px!important; text-align: left; padding: 4px 9px; border-radius: 5px}
.rw-view progress {width: min(100%,440px); display: block; accent-color: var(--rw-accent); margin: 12px 0 20px}
@container (max-width: 540px) {
  .rw-row {grid-template-columns: 28px minmax(0,1fr) auto 7px; gap:7px; padding-inline:0}
  .rw-zotero-row {grid-template-columns:minmax(0,1fr);gap:0}
  .rw-zotero-row > .rw-evidence-actions {padding-block-end:8px}
}
/* Workbench layout. The host owns the viewport, each pane owns its scroll. */
.rw-view {position:relative; display:grid; grid-template-rows:auto minmax(0,1fr); overflow:hidden}
.rw-view > .rw-header {gap:10px 18px; min-width:0; padding:12px clamp(14px,2cqw,30px); border-bottom:1px solid var(--rw-line)}
.rw-brand {gap:10px; flex:0 1 auto}
.rw-brand h1 {font-size:clamp(19px,2.4cqw,24px); line-height:1.3; font-weight:700}
.rw-mark {width:18px;height:23px;border-left-width:4px}
.rw-mark::after,.rw-mark::before {left:2px;width:7px}
.rw-mark::before {top:6px}
.rw-mark::after {top:10px}
.rw-header-actions {display:flex;align-items:center;gap:10px;flex:0 1 510px;min-width:0}
.rw-toolbar-search {display:flex;align-items:center;gap:8px;flex:1;min-width:0}
.rw-toolbar-search .rw-search {flex:1;min-width:0}
.rw-toolbar-search .rw-search input {width:100%;min-width:0}
.rw-toolbar-search .rw-search button {white-space:nowrap}
.rw-shortcut {flex:none;padding:4px 7px;color:var(--rw-muted)!important;background:var(--rw-wash);border:1px solid var(--rw-line);border-radius:5px;line-height:1.35}
.rw-shortcut kbd {font:11px/1.4 var(--font-mono, monospace)}
.rw-header-task {display:inline-flex;align-items:center;gap:5px;flex:none;white-space:nowrap}
.rw-header-task[aria-current] {color:var(--rw-accent);border-color:var(--rw-accent);background:var(--rw-tint)}
.rw-task-failures {min-width:1.35em;padding-inline:3px;border-radius:12px;text-align:center;color:light-dark(#933523,#ffab9b);background:color-mix(in srgb,currentColor 10%,var(--rw-paper));font-size:11px;font-variant-numeric:tabular-nums}
.rw-nav-toggle {font-size:0!important;border:0;background:transparent;padding:3px;color:var(--rw-muted)!important}
.rw-nav-toggle::before {content:'';display:block;width:18px;height:14px;border:1.5px solid currentColor;border-radius:3px;background:linear-gradient(to right,transparent 30%,currentColor 30% 39%,transparent 39%)}
.rw-workspace {display:grid;grid-template-columns:clamp(145px, 16cqw, 186px) minmax(0,1fr);min-width:0;min-height:0}
.rw-view[data-collapsed="true"] .rw-workspace {grid-template-columns:48px minmax(0,1fr)}
.rw-view[data-collapsed="true"] .rw-tab > span {position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.rw-view[data-collapsed="true"] .rw-tab {justify-content:center;padding-inline:4px}
.rw-view .rw-tabs {display:flex;flex-direction:column;align-items:stretch;border:0;border-inline-end:1px solid var(--rw-line);background:var(--rw-wash);padding:14px 8px;margin:0;gap:3px;overflow:auto}
.rw-tab {display:flex;align-items:center;text-align:left;gap:8px;min-width:0;padding:8px 9px;border-radius:6px;white-space:normal}
.rw-tab:hover {background:var(--rw-paper)}
.rw-tab[aria-current],.rw-tab[data-active=true] {color:var(--rw-accent)!important;background:var(--rw-tint);font-weight:670}
.rw-tab[aria-current]::after {inset:8px auto 8px 0;width:2px;height:auto}
.rw-nav-extra:not([hidden]) {display:flex;flex-direction:column;gap:3px}
.rw-nav-extra .rw-tab {padding-inline-start:14px}
.rw-nav-icon {flex:none}
.rw-content {display:grid;grid-template-columns:minmax(0,1fr);min-width:0;min-height:0}
.rw-content[data-split="true"] {grid-template-columns:minmax(0,1fr) 7px minmax(0,var(--rw-inspector-width))}
.rw-content .rw-pane {min-width:0;min-height:0;overflow:auto;overscroll-behavior:contain}
.rw-pane .rw-main {width:min(100%,1350px);margin:0 auto;padding:22px clamp(14px,2.5cqw,35px) 42px}
.rw-pane .rw-main[data-screen="passage"],.rw-pane .rw-main[data-screen="graph"],.rw-pane .rw-main[data-screen="paths"] {width:100%}
.rw-master {border-inline-end:1px solid var(--rw-line);background:var(--rw-paper)}
.rw-master .rw-main,.rw-inspector .rw-main {padding-inline:clamp(12px,1.6cqw,24px)}
.rw-master-title {font-size:17px;margin-bottom:12px!important}
.rw-master .rw-row {grid-template-columns:minmax(0,1fr) auto;padding-inline:6px}
.rw-master .rw-type,.rw-master .rw-arrow {display:none}
.rw-resize {cursor:col-resize;touch-action:none;min-width:0;background:var(--rw-wash);position:relative}
.rw-resize::before {content:'';position:absolute;inset:calc(50% - 60px) 2px;background:var(--rw-line);border-radius:3px}
.rw-resize:where(:hover,:focus-visible)::before {background:var(--rw-accent)}
.rw-heading {align-items:flex-start}
.rw-heading h2 {font-size:clamp(18px,2.1cqw,24px)}
.rw-crumbs {display:flex;flex-wrap:wrap;gap:2px 6px;align-items:baseline;font-size:12px;color:var(--rw-muted);margin-bottom:10px}
.rw-crumbs > * {min-width:0}
.rw-crumbs > span:last-child {overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%}
.rw-crumbs .rw-back {margin:0 4px 0 0}
.rw-filters {display:grid;gap:7px;padding:11px;margin-bottom:14px;border:1px solid var(--rw-line);border-radius:8px;background:var(--rw-wash)}
.rw-filter-group,.rw-filter-head,.rw-chat-action,.rw-evidence-actions {display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.rw-filter-group [aria-pressed="true"] {border-color:var(--rw-accent);color:var(--rw-accent);background:var(--rw-tint)}
.rw-search-results-tools {display:flex;align-items:center;flex-wrap:wrap;gap:6px 14px;margin-bottom:12px}
.rw-discussions {display:grid;gap:6px;margin:0 0 14px;padding:10px 12px;border:1px solid var(--rw-line);border-radius:8px}
.rw-discussions h3 {font-size:14px}
.rw-discussions ul {display:grid;gap:5px;list-style:none;margin:0;padding:0}
.rw-discussions li {display:grid;gap:1px}
.rw-discussion-preview {display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
.rw-discussion-pages {display:flex;flex-wrap:wrap;gap:6px 10px}
.rw-reader-evidence .rw-discussions {margin:0;padding:0 0 9px;border:0;border-bottom:1px solid var(--rw-line);border-radius:0}
.rw-filter-head input {flex:1 1 120px;font-size:12px;padding:4px 8px}
.rw-filter-head select {flex:none;font-size:12px;padding:4px 7px;max-width:100%}
.rw-row[aria-current="true"] {background:var(--rw-tint);box-shadow:inset 2px 0 0 var(--rw-accent)}
.rw-chat-action {margin:7px 0}
.rw-chat-action details {margin:0}
.rw-chat-action details[open] {flex:1 1 100%}
.rw-overlay {position:absolute;z-index:20;inset:0;background:color-mix(in srgb,var(--rw-ink) 20%,transparent);padding:clamp(12px,5cqw,64px) 12px;display:grid;place-items:start center}
.rw-palette {display:grid;gap:10px;width:min(100%,560px);max-height:calc(100% - 6px);overflow:auto;background:var(--rw-paper);border:1px solid var(--rw-line);border-radius:12px;box-shadow:0 10px 40px color-mix(in srgb,var(--rw-ink) 22%,transparent);padding:14px}
.rw-palette header {display:flex;align-items:center;justify-content:space-between}
.rw-palette h3 {font-size:16px}
.rw-palette textarea {width:100%;min-height:130px;resize:vertical;padding:10px;border:1px solid var(--rw-line);border-radius:7px;background:var(--rw-wash)}
.rw-toast {position:absolute;z-index:21;inset:auto 18px 18px auto;max-width:calc(100% - 36px);padding:8px 12px;background:var(--rw-paper);color:var(--rw-accent);border:1px solid var(--rw-line);border-radius:8px;box-shadow:0 8px 28px #0002}
.rw-skeleton {display:grid;gap:8px}
.rw-skeleton > div {display:grid;gap:7px;border:1px solid var(--rw-line);padding:13px;border-radius:8px}
.rw-skeleton > div > span {display:block;height:9px;width:62%;border-radius:4px;background:var(--rw-wash)}
.rw-skeleton > div > span + span {width:88%;height:7px}
.rw-skeleton[data-shape="difference"] > div,.rw-skeleton[data-shape="page"] > div {padding-block:22px}
.rw-sr-only {position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap;border:0}
@container (max-width: 940px) {
  .rw-content[data-split="true"] {grid-template-columns:minmax(0,1fr)}
  .rw-content[data-split="true"] :is(.rw-master,.rw-resize) {display:none}
  .rw-inspector {border-inline-start:2px solid var(--rw-tint);animation:rw-inspector-in 180ms ease-out}
}
@keyframes rw-inspector-in { from {transform:translateX(12px);opacity:.75} to {transform:translateX(0);opacity:1} }
@media (prefers-reduced-motion:reduce) {.rw-inspector {animation:none}}
@container (max-width: 680px) {
  .rw-view > .rw-header {padding:9px 12px}
  .rw-workspace,.rw-view[data-collapsed="true"] .rw-workspace {grid-template-columns:minmax(0,1fr);grid-template-rows:auto minmax(0,1fr)}
  .rw-view .rw-tabs {flex-direction:row;flex-wrap:wrap;gap:3px;white-space:nowrap;border:0;border-block-end:1px solid var(--rw-line);padding:4px 7px}
  .rw-tab {flex:none;font-size:12px!important;white-space:nowrap;gap:4px;padding:6px}
  .rw-tab[aria-current]::after {inset:auto 5px 0;height:2px;width:auto}
  .rw-tab .rw-nav-icon {width:16px;height:16px}
  .rw-view[data-collapsed="true"] .rw-tab {padding-inline:8px}
  .rw-header-actions {flex:1 1 235px}
  .rw-nav-extra:not([hidden]) {flex-direction:row;flex-wrap:wrap;flex-basis:100%}
  .rw-nav-extra .rw-tab {padding-inline-start:6px}
  .rw-shortcut {padding-inline:4px}
  .rw-pane .rw-main {padding:13px 12px 28px}
}
@container (max-width: 380px) {
  .rw-view > .rw-header {gap:6px}
  .rw-header-actions {flex-basis:100%}
}
`
