export const wikiStyles = `
.rw-view {
  --rw-paper: var(--color-background, Canvas);
  --rw-ink: var(--color-foreground, CanvasText);
  --rw-muted: color-mix(in srgb, var(--rw-ink) 65%, var(--rw-paper));
  --rw-line: color-mix(in srgb, var(--rw-ink) 17%, var(--rw-paper));
  --rw-wash: color-mix(in srgb, var(--rw-ink) 4%, var(--rw-paper));
  --rw-accent: light-dark(#176356, #8bd4c4);
  width: 100%; height: 100%; min-height: 0; min-width: 0; overflow: auto;
  color: var(--rw-ink); background: var(--rw-paper);
  font: 14px/1.65 Inter, "Segoe UI", "Microsoft YaHei", "PingFang SC", sans-serif;
  overflow-wrap: anywhere; text-align: left; container-type: inline-size;
}
.rw-view *, .rw-view *::before, .rw-view *::after {box-sizing: border-box}
.rw-view h1, .rw-view h2, .rw-view h3, .rw-view h4, .rw-view p, .rw-view blockquote, .rw-view dl, .rw-view dd {margin: 0}
.rw-view button, .rw-view input, .rw-view select {font: inherit; color: inherit}
.rw-view button {cursor: pointer}
.rw-view button:disabled {cursor: default; opacity: .45}
.rw-view :where(button,input,select):focus-visible {outline: 2px solid var(--rw-accent); outline-offset: 3px}
.rw-wrap {width: min(1080px, 100%); margin: 0 auto; padding: clamp(18px, 4.8cqw, 54px) clamp(16px, 5cqw, 58px) 64px}
.rw-header, .rw-brand, .rw-heading, .rw-search, .rw-tabs, .rw-counts, .rw-article-head, .rw-chips, .rw-pages, .rw-inline-form, .rw-node-select {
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
.rw-btn:hover:not(:disabled), .rw-chip:hover, .rw-neighbor:hover, .rw-row:hover {background: var(--rw-wash)}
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
.rw-row + .rw-row {border-top: 1px solid var(--rw-line)}
.rw-row-title {display: block; font-weight: 590; line-height: 1.5}
.rw-row-title small {font-weight: 400; margin-top: 2px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; white-space: pre-line}
.rw-row .rw-arrow {grid-column: 4; color: var(--rw-muted); font-size: 19px}
.rw-type {color: var(--rw-accent)}
.rw-badge {display: inline-block; font-size: 11px; padding: 2px 7px; border-radius: 5px; line-height: 1.6; background: var(--rw-wash); white-space: nowrap; color: var(--rw-muted)}
.rw-badge[data-state="ready"], .rw-badge[data-state="supported"] {color: var(--rw-accent); background: color-mix(in srgb, var(--rw-accent) 9%, var(--rw-paper))}
.rw-badge:is([data-state="needs_review"],[data-state="contradicted"],[data-state="pending_update"]) {color: light-dark(#913f29,#f3ac94); background: light-dark(#fbede8,#402c28)}
.rw-pages {justify-content: center; margin-top: 20px}
.rw-notice, .rw-empty {padding: 26px 16px; background: var(--rw-wash); border-radius: 10px; color: var(--rw-muted)}
.rw-discovery-form {display: flex; align-items: flex-end; flex-wrap: wrap; gap: 8px; margin: 8px 0 20px}
.rw-discovery-form label {flex: 1 1 250px; min-width: 0; display: grid; gap: 6px; color: var(--rw-muted)}
.rw-discovery-form input {width: 100%; color: var(--rw-ink)}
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
.rw-conditions > div {display: grid; grid-template-columns: minmax(76px, 18%) 1fr; gap: 12px; border-block-start: 1px solid var(--rw-line); padding: 7px 0}
.rw-conditions dt {color: var(--rw-muted)}
.rw-reference {padding-top: 10px}
.rw-inline-form {margin-bottom: 16px; gap: 7px}
.rw-inline-form input {width: min(340px, 66%)}
.rw-node-select {font-size: 12px; color: var(--rw-muted); flex-wrap: wrap}
.rw-node-select select {max-width: 85%; color: var(--rw-ink)}
.rw-graph {display: grid; grid-template-columns: minmax(110px, .82fr) minmax(130px,1.3fr); align-items: center; gap: 28px; padding: 18px 0}
.rw-origin {border: 1px solid var(--rw-accent); border-radius: 9px; padding: 13px; background: color-mix(in srgb, var(--rw-accent) 6%, var(--rw-paper)); position: relative}
.rw-origin::after {content:''; position:absolute; width:14px; height:1px; left:100%; top:50%; background:var(--rw-line)}
.rw-origin h3 {font-size: 16px; margin: 3px 0 7px}
.rw-neighbors {position:relative; display:grid; gap:5px}
.rw-neighbors::before {content:''; position:absolute; left:-14px; top:0; bottom:0; border-left:1px solid var(--rw-line)}
.rw-neighbor {position: relative; width:100%; display:grid; grid-template-columns: minmax(30px,auto) 1fr auto; gap:8px; text-align:left; align-items:baseline; border:1px solid var(--rw-line); background:var(--rw-paper); padding:6px 9px; border-radius:6px}
.rw-neighbor::before {content:''; width:14px; height:1px; position:absolute; right:100%; top:50%; background:var(--rw-line)}
.rw-graph-mode {display:flex; gap:6px; margin:6px 0 12px}
.rw-graph-mode [aria-pressed="true"] {border-color:var(--rw-accent); color:var(--rw-accent)}
.rw-compact-graph {display:grid; grid-template-columns:minmax(86px,.8fr) minmax(22px,.23fr) minmax(130px,1.25fr); align-items:center; margin:16px 0}
.rw-compact-graph .rw-origin {grid-area:1/1}
.rw-compact-graph .rw-origin::after, .rw-compact-node .rw-neighbor::before {display:none}
.rw-branches {grid-area:1/2; width:100%; height:100%; fill:none; stroke:var(--rw-accent); opacity:.65; overflow:visible}
.rw-compact-neighbors {grid-area:1/3; display:grid; grid-auto-rows:64px; align-items:center}
.rw-compact-node {display:grid; grid-template-columns:minmax(0,1fr) auto; align-items:center; border:1px solid var(--rw-line); border-radius:6px; background:var(--rw-paper)}
.rw-compact-node .rw-neighbor {padding:5px 6px; grid-template-columns:minmax(0,1fr); gap:0; border:0}
.rw-compact-node .rw-neighbor span:nth-child(2) {line-height:1.25; font-size:13px; overflow:hidden; display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:2}
.rw-compact-node .rw-neighbor span:last-child {display:none}
.rw-count-link {color:var(--rw-accent)!important; border:0; border-inline-start:1px solid var(--rw-line); background:transparent; font-size:12px!important; padding:3px 6px}
.rw-count-link[aria-expanded="true"] {text-decoration:underline}
@container (max-width: 540px) {
  .rw-wrap {padding: 20px 15px 44px}
  .rw-header {gap:12px}
  .rw-search {width:100%}
  .rw-search input {flex:1; width:auto}
  .rw-tabs {flex-wrap: wrap; column-gap: 18px; row-gap: 2px}
  .rw-row {grid-template-columns: 28px minmax(0,1fr) auto 7px; gap:7px; padding-inline:0}
  .rw-node-select select {width:100%; max-width:100%}
  .rw-graph {gap:18px; grid-template-columns:minmax(92px,.75fr) minmax(105px,1.25fr)}
  .rw-origin::after, .rw-neighbor::before {width:9px}
  .rw-neighbors::before {left:-9px}
  .rw-origin {padding:8px}
}
`
