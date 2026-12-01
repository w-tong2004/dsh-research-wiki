import { lineageStyles } from './lineage.mjs'

export const wikiStyles = lineageStyles + `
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
.rw-view.rw-v1 {box-sizing:border-box;padding:clamp(14px,3vw,36px);max-width:1320px;margin-inline:auto}
.rw-v1 .rw-tabs {display:flex;gap:24px}
.rw-v1 .rw-main {width:100%;min-width:0}
.rw-v1-section {margin-block:18px}
.rw-v1-section h3 {margin-block-end:8px}
.rw-v1-section > .rw-btn {margin:8px 6px 0 0}
.rw-v1 .rw-v1-row {display:grid;grid-template-columns:3em minmax(0,1fr) 1em}
.rw-v1-row strong,.rw-v1-detail {display:block}
.rw-v1-detail {max-height:3.2em;overflow:hidden}
.rw-v1-select-row {display:grid;grid-template-columns:24px minmax(0,1fr);align-items:center}
.rw-v1-form {flex-wrap:wrap;margin:10px 0 18px}
.rw-v1-form input {flex:1 1 180px}
.rw-v1 .rw-export pre {white-space:pre-wrap;word-break:break-word}
.rw-v1 .rw-list {margin-block:8px}
.rw-v1 .rw-tabs {flex-wrap:wrap;column-gap:clamp(12px,3cqw,24px);row-gap:0}
.rw-atlas {min-width:0}
.rw-atlas-count {font-variant-numeric:tabular-nums;color:var(--rw-muted)}
.rw-atlas-toolbar,.rw-atlas-zoom,.rw-atlas-panel header {display:flex;gap:8px;align-items:center}
.rw-atlas-toolbar {flex-wrap:wrap;justify-content:space-between;margin:12px 0}
.rw-atlas-search {position:relative;flex:1 1 190px;max-width:420px;min-width:0}
.rw-atlas-search input {width:100%}
.rw-atlas-matches {position:absolute;z-index:3;top:100%;left:0;right:0;max-height:200px;overflow:auto;overscroll-behavior:contain;padding:6px;background:var(--rw-paper);border:1px solid var(--rw-line);border-radius:6px;box-shadow:0 4px 10px #2222}
.rw-atlas-matches .rw-link {display:block;width:100%;padding:5px;font-size:13px}
.rw-atlas-columns {display:grid;grid-template-columns:minmax(0,1fr) minmax(190px,24%);gap:12px;align-items:start}
.rw-atlas-board {border:1px solid var(--rw-line);border-radius:10px;min-width:0;overflow:hidden}
.rw-atlas-canvas {display:block;width:100%;height:clamp(300px,55vh,590px);touch-action:none;user-select:none;cursor:grab;background:var(--rw-paper)}
.rw-atlas-canvas:active {cursor:grabbing}
.rw-atlas-canvas:focus-visible {outline:2px solid var(--rw-accent);outline-offset:-2px}
.rw-atlas-canvas [data-from],.rw-atlas-canvas [data-paper] {cursor:pointer}
.rw-atlas-canvas [data-style=normal] {--edge:color-mix(in srgb,var(--rw-accent) 40%,var(--rw-paper));--edge-width:.72px;--edge-opacity:.67}
.rw-atlas-canvas [data-style=dim] {--edge:var(--rw-line);--edge-opacity:.20;--edge-width:.62px}
.rw-atlas-canvas [data-style=out] {--edge:light-dark(#9a5b1f,#e7ae79);--edge-width:1.65px}
.rw-atlas-canvas [data-style=in],.rw-atlas-canvas [data-style=selected] {--edge:var(--rw-accent);--edge-width:1.85px}
.rw-atlas-canvas [data-from]:hover,.rw-atlas-canvas [data-from]:focus-visible {--edge:var(--rw-ink);--edge-width:2.5px;--edge-opacity:1}
.rw-atlas-line,.rw-atlas-hit {fill:none;vector-effect:non-scaling-stroke}
.rw-atlas-line {stroke:var(--edge);stroke-width:var(--edge-width);opacity:var(--edge-opacity,1)}
.rw-atlas-arrow {fill:var(--edge)}
.rw-atlas-hit {pointer-events:stroke;stroke:transparent;stroke-width:7px}
.rw-atlas-node {fill:var(--rw-node);stroke:var(--rw-paper);stroke-width:.9}
.rw-atlas-canvas [data-muted=true] .rw-atlas-node {opacity:.24}
.rw-atlas-canvas [data-focus=true] .rw-atlas-node,.rw-atlas-canvas [data-paper]:hover .rw-atlas-node {stroke:var(--rw-ink);stroke-width:2}
.rw-atlas-label {paint-order:stroke;stroke:var(--rw-paper);fill:var(--rw-ink);pointer-events:none;stroke-linejoin:round;font-weight:600}
.rw-timeline-axis-bg,.rw-timeline-card {fill:var(--rw-paper)}
.rw-timeline-axis {fill:var(--rw-muted);user-select:none}
.rw-timeline-axis [data-year-group] {cursor:pointer}
.rw-timeline-axis [data-year-group]:hover .rw-timeline-year {fill:var(--rw-accent)}
.rw-timeline-year {font-weight:700;fill:var(--rw-ink);font-variant-numeric:tabular-nums}
.rw-timeline-rule {stroke:var(--rw-accent);stroke-width:1}
.rw-timeline-guides {pointer-events:none}
.rw-timeline-guides line {stroke:var(--rw-line);stroke-dasharray:2 5;stroke-width:.65;vector-effect:non-scaling-stroke}
.rw-timeline-plain {fill:var(--rw-paper)}
.rw-timeline-stripe {fill:color-mix(in srgb,var(--rw-wash) 57%,var(--rw-paper))}
.rw-timeline-undated {fill:var(--rw-wash);stroke:var(--rw-muted);stroke-dasharray:4 4}
.rw-timeline-card {stroke:color-mix(in srgb,var(--rw-accent) 49%,var(--rw-paper));stroke-width:.9;vector-effect:non-scaling-stroke}
.rw-timeline-title {font-weight:600;fill:var(--rw-ink);pointer-events:none}
.rw-atlas-canvas [data-focus=true] .rw-timeline-card,.rw-atlas-canvas [data-paper]:hover .rw-timeline-card {stroke:var(--rw-accent);stroke-width:2;fill:var(--rw-tint)}
.rw-atlas-canvas [data-muted=true] .rw-timeline-card {stroke:var(--rw-line)}
.rw-atlas-canvas [data-muted=true] .rw-timeline-title {fill:var(--rw-muted)}
.rw-atlas-canvas [data-style=hidden] {display:none}
.rw-atlas-canvas [data-style=chain] {--edge:var(--rw-accent);--edge-width:1.9px}
.rw-atlas-canvas [data-style=context] {--edge:color-mix(in srgb,var(--rw-accent) 64%,var(--rw-paper));--edge-width:1.15px}
.rw-atlas-canvas [data-style=dim] {--edge-opacity:.11;pointer-events:none}
.rw-atlas-canvas [data-style=dim] .rw-atlas-hit {pointer-events:none}
.rw-timeline-index {margin:0;padding:0;list-style:none}
.rw-timeline-index small {color:var(--rw-muted);font-variant-numeric:tabular-nums}
.rw-timeline-all {display:flex;align-items:center;gap:4px;font-size:12px;white-space:nowrap}
.rw-atlas-toolbar select {max-width:100%}
.rw-atlas-legend {border-top:1px solid var(--rw-line);padding:7px 10px;color:var(--rw-muted);font-size:12px}
.rw-atlas-panel {display:grid;gap:7px;min-width:0;max-height:clamp(300px,62vh,650px);overflow:auto;padding:12px;border:1px solid var(--rw-line);border-radius:10px}
.rw-atlas-panel header {justify-content:space-between}
.rw-atlas-panel h3,.rw-atlas-panel h4 {font-size:14px;line-height:1.5}
.rw-atlas-panel ul {margin:0;padding:0;list-style:none}
.rw-atlas-panel li {display:grid;gap:2px;padding:6px 0}
.rw-atlas-panel li+li,.rw-atlas-panel section {border-top:1px solid var(--rw-line)}
.rw-atlas-panel section {padding-top:8px}
.rw-atlas-panel .rw-link {font-size:13px;line-height:1.45;overflow-wrap:anywhere;text-align:start}
.rw-atlas-panel .rw-atlas-evidence {color:var(--rw-muted)!important;font-size:12px}
.rw-atlas-panel blockquote {font-size:13px;margin:0}
.rw-atlas-columns[data-overview=true] {grid-template-columns:minmax(0,1fr)}
.rw-atlas-columns[data-overview=true] .rw-atlas-canvas {height:clamp(320px,47vh,490px)}
.rw-atlas-columns[data-overview=true] .rw-atlas-panel {max-height:none}
.rw-atlas-columns[data-overview=true] .rw-timeline-index {display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}
.rw-atlas-columns[data-overview=true] .rw-timeline-index li {border-top:1px solid var(--rw-line);align-content:start}
@container (max-width:740px) {
  .rw-atlas-columns {grid-template-columns:minmax(0,1fr)}
  .rw-atlas-canvas {height:clamp(250px,48vh,430px)}
  .rw-atlas-panel {max-height:325px}
}
`
