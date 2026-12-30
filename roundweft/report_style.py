"""Research-offprint / referee-dossier stylesheet for the audit report.

The report is a printed research offprint, not a dashboard: cool paper and
ink on a darker reading desk, oversized folio numerals, hairline rules,
marginalia, tabular numerals, a stamped verification verdict and numbered
exhibits for failed evidence checks.  There are no soft cards, rounded pills,
gradients, glows or external fonts.  The dark theme is an "archive at night"
reading mode, not the default.
"""

CSS = r"""
/* ------------------------------------------------------------------
   Tokens: cool paper, near-black ink, one vermilion signal, cobalt secondary
   ------------------------------------------------------------------ */
:root {
  color-scheme: light;
  --desk: #e2e5e0;
  --bg: #e2e5e0;
  --paper: #fbfbf7;
  --panel: #fbfbf7;
  --panel-2: #f3f4ef;
  --panel-3: #e8eae5;
  --line: #d2d7d2;
  --line-strong: #919b95;
  --rule: #c2c9c4;
  --ink: #101518;
  --text: #1d2428;
  --text-strong: #0d1215;
  --muted: #56616a;
  --faint: #7a858d;
  --accent: #1d3f74;
  --accent-strong: #122c55;
  --accent-ink: #f7f9fc;
  --accent-soft: rgba(29, 63, 116, .07);
  --accent-line: rgba(29, 63, 116, .42);
  --signal: #bd3a22;
  --signal-strong: #912811;
  --signal-ink: #fffaf6;
  --signal-soft: #f9ede8;
  --signal-line: #d9a696;
  --ochre: #876216;
  --ochre-soft: #f7f0df;
  --ochre-line: #d5be88;
  --slate: #59646c;
  --slate-soft: #eef0ed;
  --slate-line: #b8c0bd;
  --review-draft: #876216;
  --review-draft-bg: #f7f0df;
  --review-draft-line: #d5be88;
  --review-human: #225c47;
  --review-human-bg: #eaf1ec;
  --review-human-line: #a7c0b3;
  --deepen: #225c47;
  --correct: #bd3a22;
  --expand: #1d3f74;
  --maintain: #5f6a71;
  --spin: #876216;
  --unclear: #564777;
  --soft-deepen: #eaf1ec;
  --soft-correct: #f9ede8;
  --soft-expand: #e9eef6;
  --soft-maintain: #eff0ed;
  --soft-spin: #f7f0df;
  --soft-unclear: #efecf4;
  --verify-pass: #1d3f74;
  --verify-pass-line: rgba(29, 63, 116, .45);
  --verify-pass-bg: #edf1f7;
  --verify-fail: #bd3a22;
  --verify-fail-line: #d9a696;
  --verify-fail-bg: #f9ede8;
  --verify-warn: #876216;
  --verify-warn-line: #d5be88;
  --verify-warn-bg: #f7f0df;
  --font-sans: "Segoe UI", "Noto Sans SC", "Microsoft YaHei", "PingFang SC", system-ui, sans-serif;
  --font-serif: "Iowan Old Style", "Palatino Linotype", "Book Antiqua", Palatino, Georgia, "Noto Serif SC", "Source Han Serif SC", "Songti SC", "SimSun", serif;
  --font-mono: "Cascadia Mono", "IBM Plex Mono", Consolas, ui-monospace, SFMono-Regular, monospace;
}
:root[data-theme="dark"] {
  color-scheme: dark;
  --desk: #060a0d;
  --bg: #060a0d;
  --paper: #0e1418;
  --panel: #0e1418;
  --panel-2: #131b20;
  --panel-3: #1a242b;
  --line: #26323a;
  --line-strong: #50606b;
  --rule: #34434d;
  --ink: #f1efe8;
  --text: #d7d8d2;
  --text-strong: #f3f1ea;
  --muted: #a0a9ae;
  --faint: #77838b;
  --accent: #93abd8;
  --accent-strong: #c0cee9;
  --accent-ink: #0b1424;
  --accent-soft: rgba(147, 171, 216, .10);
  --accent-line: rgba(147, 171, 216, .42);
  --signal: #ef7154;
  --signal-strong: #ff9176;
  --signal-ink: #1a0a05;
  --signal-soft: rgba(239, 113, 84, .11);
  --signal-line: rgba(239, 113, 84, .44);
  --ochre: #d2ad63;
  --ochre-soft: rgba(210, 173, 99, .11);
  --ochre-line: rgba(210, 173, 99, .40);
  --slate: #9aa5ac;
  --slate-soft: #161e24;
  --slate-line: #46545e;
  --review-draft: #d2ad63;
  --review-draft-bg: rgba(210, 173, 99, .11);
  --review-draft-line: rgba(210, 173, 99, .40);
  --review-human: #8cc4a8;
  --review-human-bg: rgba(140, 196, 168, .10);
  --review-human-line: rgba(140, 196, 168, .36);
  --deepen: #82c4a6;
  --correct: #ef7154;
  --expand: #93abd8;
  --maintain: #a9b1b4;
  --spin: #d2ad63;
  --unclear: #b3a3d6;
  --soft-deepen: rgba(130, 196, 166, .11);
  --soft-correct: rgba(239, 113, 84, .11);
  --soft-expand: rgba(147, 171, 216, .11);
  --soft-maintain: rgba(169, 177, 180, .10);
  --soft-spin: rgba(210, 173, 99, .11);
  --soft-unclear: rgba(179, 163, 214, .11);
  --verify-pass: #93abd8;
  --verify-pass-line: rgba(147, 171, 216, .48);
  --verify-pass-bg: rgba(147, 171, 216, .10);
  --verify-fail: #ef7154;
  --verify-fail-line: rgba(239, 113, 84, .46);
  --verify-fail-bg: rgba(239, 113, 84, .09);
  --verify-warn: #d2ad63;
  --verify-warn-line: rgba(210, 173, 99, .42);
  --verify-warn-bg: rgba(210, 173, 99, .10);
}
* { box-sizing: border-box; }
html {
  scroll-behavior: smooth;
  scroll-padding-top: 84px;
  background: var(--desk);
}
body {
  margin: 0;
  min-height: 100vh;
  color: var(--text);
  background: var(--desk);
  font-family: var(--font-sans);
  font-size: 15px;
  line-height: 1.62;
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}
a { color: inherit; }
button, input { font: inherit; }
::selection { background: var(--accent); color: var(--accent-ink); }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
[hidden] { display: none !important; }
code, .mono, .micro { font-family: var(--font-mono); }
.sr-only {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0;
}
.skip-link {
  position: absolute; left: 16px; top: -70px; z-index: 100; padding: 9px 13px;
  background: var(--ink); color: var(--paper); text-decoration: none;
  border-radius: 0; font-weight: 650;
}
.skip-link:focus { top: 12px; }
.icon {
  width: 18px; height: 18px; fill: none; stroke: currentColor;
  stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round;
}

/* ------------------------------------------------------------------
   Masthead: a slim editorial running head on the paper sheet
   ------------------------------------------------------------------ */
.topbar {
  position: sticky; top: 0; z-index: 50;
  background: var(--desk);
  border-bottom: 1px solid var(--line-strong);
}
.topbar-inner {
  max-width: 1360px; height: 64px; margin: 0 auto; padding: 0 38px;
  display: flex; align-items: center; gap: 16px;
  background: var(--paper);
  border-left: 1px solid var(--line);
  border-right: 1px solid var(--line);
}
.brand { display: inline-flex; align-items: center; gap: 11px; text-decoration: none; flex: none; }
.brand-name {
  color: var(--ink); font-family: var(--font-serif); font-size: 1.3rem;
  font-weight: 600; letter-spacing: -.02em;
}
.topbar-context {
  color: var(--faint); font-family: var(--font-serif); font-style: italic;
  font-size: .82rem; border-left: 1px solid var(--line-strong); padding-left: 16px;
}
.topbar-actions { margin-left: auto; display: flex; align-items: center; gap: 9px; }
.topbar-chip {
  display: inline-flex; align-items: center; padding: 2px 8px;
  border: 1px solid var(--line); color: var(--muted);
  font-family: var(--font-mono); font-size: .58rem; letter-spacing: .06em;
  text-transform: uppercase; white-space: nowrap;
}
.review-badge {
  display: inline-flex; align-items: center; gap: 6px; padding: 2px 8px;
  border: 1px solid var(--line); border-left-width: 3px; border-radius: 0;
  white-space: nowrap; font-family: var(--font-mono); font-size: .58rem;
  letter-spacing: .02em;
}
.review-badge .review-dot { width: 5px; height: 5px; border-radius: 0; background: currentColor; }
.review-badge.draft { color: var(--review-draft); border-color: var(--review-draft-line); border-left-color: var(--review-draft); background: var(--review-draft-bg); }
.review-badge.human { color: var(--review-human); border-color: var(--review-human-line); border-left-color: var(--review-human); background: var(--review-human-bg); }
.theme-toggle {
  display: none; align-items: center; gap: 6px; padding: 4px 8px;
  border: 1px solid var(--line); border-radius: 0;
  background: transparent; color: var(--muted); font-size: .66rem; cursor: pointer;
}
html.js .theme-toggle { display: inline-flex; }
.theme-toggle:hover { color: var(--ink); border-color: var(--line-strong); background: var(--panel-2); }
.theme-toggle svg { width: 14px; height: 14px; }
.theme-toggle .icon-sun { display: none; }
.theme-toggle .icon-moon { display: inline-block; }
:root[data-theme="dark"] .theme-toggle .icon-sun { display: inline-block; }
:root[data-theme="dark"] .theme-toggle .icon-moon { display: none; }

/* ------------------------------------------------------------------
   Paper sheet, contents rail and main column
   ------------------------------------------------------------------ */
.app-shell {
  display: grid; grid-template-columns: 236px minmax(0, 1fr); gap: 48px;
  max-width: 1360px; margin: 0 auto; padding: 0 38px 72px;
  background: var(--paper);
  border-left: 1px solid var(--line);
  border-right: 1px solid var(--line);
  min-height: calc(100vh - 64px);
}
.sidebar { position: sticky; top: 88px; align-self: start; padding-top: 46px; }
.toc-title {
  margin: 0 0 8px; padding-bottom: 6px; border-bottom: 2px solid var(--ink);
  color: var(--ink); font-family: var(--font-mono); font-size: .6rem;
  font-weight: 600; letter-spacing: .14em; text-transform: uppercase;
}
.toc { display: grid; gap: 0; border-left: 0; }
.toc-link {
  display: grid; grid-template-columns: 28px minmax(0, 1fr); gap: 0 7px;
  align-items: baseline; margin: 0 0 0 -11px; padding: 9px 0 9px 9px;
  border-left: 2px solid transparent; border-bottom: 1px solid var(--line);
  color: var(--muted); text-decoration: none; font-size: .82rem;
}
.toc-link:hover { color: var(--ink); border-left-color: var(--line-strong); }
.toc-link.is-active { color: var(--accent-strong); border-left-color: var(--accent); }
.toc-num {
  color: var(--faint); font-family: var(--font-serif); font-size: .82rem;
  font-variant-numeric: tabular-nums; font-style: italic;
}
.toc-link.is-active .toc-num { color: var(--accent); }
.toc-cn { font-family: var(--font-serif); font-weight: 600; font-size: .88rem; }
.toc-en {
  grid-column: 2; color: var(--faint); font-family: var(--font-mono);
  font-size: .53rem; letter-spacing: .08em; text-transform: uppercase;
}
.toc-link.is-active .toc-en { color: var(--accent); }
.sidebar-foot {
  margin-top: 30px; padding: 13px 0 0; border-top: 1px solid var(--line-strong);
  color: var(--faint); font-family: var(--font-serif); font-size: .78rem;
  font-style: italic; line-height: 1.6;
}
.sidebar-foot strong {
  display: block; margin-bottom: 5px; color: var(--muted);
  font-family: var(--font-mono); font-size: .56rem; font-style: normal;
  font-weight: 600; letter-spacing: .12em; text-transform: uppercase;
}
.main { min-width: 0; padding-top: 46px; }

/* ------------------------------------------------------------------
   Cover: title block + ruled colophon (snapshot)
   ------------------------------------------------------------------ */
.hero {
  display: grid; grid-template-columns: minmax(0, 1fr) 292px; gap: 56px;
  align-items: start; padding: 0 0 8px;
}
.hero-copy { min-width: 0; }
.eyebrow-row { display: flex; flex-wrap: wrap; align-items: center; gap: 0; margin-bottom: 22px; }
.chip {
  display: inline-flex; align-items: center; padding: 1px 10px 1px 0;
  color: var(--muted); font-family: var(--font-mono); font-size: .6rem;
  letter-spacing: .08em; text-transform: uppercase;
}
.chip + .chip { margin-left: 10px; padding-left: 11px; border-left: 1px solid var(--line-strong); }
.chip.accent { color: var(--signal); font-weight: 600; }
h1, h2, h3 { color: var(--ink); }
h1 {
  margin: 0; max-width: 900px; font-family: var(--font-serif);
  font-size: clamp(2.7rem, 4.7vw, 4.4rem); line-height: 1.02;
  letter-spacing: -.03em; font-weight: 600; text-wrap: balance;
}
.lede {
  max-width: 640px; margin: 22px 0 0; color: var(--muted);
  font-family: var(--font-serif); font-size: 1.06rem; line-height: 1.72;
}
.status-callout {
  display: flex; align-items: flex-start; gap: 10px; margin-top: 26px;
  max-width: 720px; padding: 9px 0 9px 13px; border: 0;
  border-left: 3px solid var(--line-strong); border-radius: 0;
  background: transparent; font-size: .78rem; line-height: 1.62;
}
.status-callout.draft { color: var(--review-draft); border-left-color: var(--review-draft); background: transparent; }
.status-callout.human { color: var(--review-human); border-left-color: var(--review-human); background: transparent; }
.status-callout .callout-dot {
  flex: none; width: 6px; height: 6px; margin-top: 7px; border-radius: 0;
  background: currentColor;
}
.status-callout strong { margin-right: 7px; font-weight: 700; color: var(--ink); }
.snapshot-card {
  border: 0; border-top: 2px solid var(--ink);
  border-bottom: 1px solid var(--line-strong);
  border-radius: 0; padding: 11px 0 10px; background: transparent;
  box-shadow: none;
}
.snapshot-kicker {
  margin-bottom: 11px; color: var(--faint); font-family: var(--font-mono);
  font-size: .56rem; letter-spacing: .13em; text-transform: uppercase;
}
.snapshot-lead { display: flex; align-items: flex-end; gap: 13px; }
.snapshot-number {
  color: var(--accent); font-family: var(--font-serif); font-size: 4.9rem;
  line-height: .84; font-weight: 500; letter-spacing: -.06em;
  font-variant-numeric: tabular-nums;
}
.snapshot-label {
  color: var(--muted); font-family: var(--font-sans); font-size: .68rem;
  font-weight: 600; line-height: 1.35; padding-bottom: 3px;
}
.snapshot-label small {
  display: block; margin-top: 3px; color: var(--faint);
  font-family: var(--font-mono); font-size: .5rem; font-weight: 400;
  letter-spacing: .1em; text-transform: uppercase;
}
.snapshot-facts { margin: 15px 0 0; }
.snapshot-fact {
  display: flex; justify-content: space-between; align-items: baseline; gap: 14px;
  padding: 7px 0; border-top: 1px solid var(--line); font-size: .7rem;
}
.snapshot-fact dt { color: var(--faint); }
.snapshot-fact dd {
  margin: 0; color: var(--text); font-family: var(--font-mono); font-size: .64rem;
  text-align: right; word-break: break-word;
}
.snapshot-verification dd a { text-decoration: underline; text-underline-offset: 3px; }
.snapshot-verification.is-failed dd,
.snapshot-verification.is-failed dd a { color: var(--verify-fail); }
.snapshot-verification.is-partial dd,
.snapshot-verification.is-partial dd a,
.snapshot-verification.is-not_run dd,
.snapshot-verification.is-not_run dd a { color: var(--verify-warn); }
.snapshot-verification.is-verified dd,
.snapshot-verification.is-verified dd a { color: var(--verify-pass); }

/* ------------------------------------------------------------------
   Sections: folio numerals, double rule, right-hand marginal note
   ------------------------------------------------------------------ */
.section { margin-top: 76px; }
.section-head {
  display: grid; grid-template-columns: minmax(0, 1fr) minmax(150px, 230px);
  gap: 24px; align-items: start; margin-bottom: 22px; padding-top: 12px;
  border-top: 2px solid var(--ink);
}
.section-title { display: grid; grid-template-columns: 96px minmax(0, 1fr); gap: 18px; align-items: start; min-width: 0; }
.section-number {
  color: var(--accent); font-family: var(--font-serif);
  font-size: clamp(3.1rem, 5.2vw, 4.5rem); line-height: .8; font-weight: 500;
  letter-spacing: -.055em; font-variant-numeric: tabular-nums;
}
.section h2 {
  margin: 0; font-family: var(--font-serif);
  font-size: clamp(1.7rem, 2.4vw, 2.15rem); line-height: 1.12;
  font-weight: 600; letter-spacing: -.015em;
}
.section-sub {
  margin: 7px 0 0; color: var(--muted); font-family: var(--font-serif);
  font-size: .92rem; font-style: italic; line-height: 1.55;
}
.section-note {
  max-width: 230px; padding-left: 14px; border-left: 1px solid var(--line);
  color: var(--faint); font-family: var(--font-mono); font-size: .62rem;
  line-height: 1.6; text-align: left;
}
.layout { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, .9fr); gap: 40px; align-items: start; }
.card, .panel, .protocol-panel, .round-card { border-radius: 0; box-shadow: none; }
.card { padding: 16px 0 0; border-top: 1px solid var(--line-strong); background: transparent; }
.card-head {
  display: flex; align-items: baseline; justify-content: space-between; gap: 14px;
  margin-bottom: 14px; padding-bottom: 9px; border-bottom: 1px solid var(--line);
}
.card h3 { margin: 0; font-family: var(--font-serif); font-size: 1.16rem; line-height: 1.3; font-weight: 600; }
.micro { color: var(--faint); font-size: .58rem; letter-spacing: .1em; text-transform: uppercase; white-space: nowrap; }
.envelope-name { margin: 0 0 6px; color: var(--ink); font-family: var(--font-serif); font-size: 1rem; font-weight: 600; }
.envelope-note { color: var(--muted); font-size: .78rem; }
.kv { display: grid; margin-top: 15px; }
.kv-row {
  display: flex; justify-content: space-between; gap: 14px; padding: 8px 0;
  border-top: 1px solid var(--line); font-size: .76rem;
}
.kv-row span { color: var(--faint); }
.kv-row strong { color: var(--ink); font-weight: 600; }
.round-sources { margin-top: 14px; padding-top: 10px; border-top: 1px solid var(--line); }
.round-sources > summary { cursor: pointer; color: var(--muted); font-family: var(--font-serif); font-style: italic; font-size: .82rem; list-style: none; }
.round-sources > summary::-webkit-details-marker { display: none; }
.round-sources > summary::before { content: "+"; margin-right: 6px; color: var(--accent); font-family: var(--font-mono); font-size: .72rem; font-style: normal; }
.round-sources[open] > summary::before { content: "−"; }
.round-sources > summary .micro { margin-left: 5px; font-style: normal; }
.round-sources ul { margin: 10px 0 0; padding: 0; list-style: none; display: grid; gap: 7px; font-size: .73rem; }
.round-sources li { display: flex; flex-wrap: wrap; gap: 5px 8px; align-items: baseline; }
.round-sources strong { color: var(--accent); font-family: var(--font-mono); font-size: .68rem; font-weight: 600; }
.round-sources code { font-size: .68rem; color: var(--ink); background: var(--panel-2); padding: 1px 5px; border: 1px solid var(--line); }
.goal-list { display: grid; gap: 14px; margin: 0; padding: 0; list-style: none; }
.goal-item { padding-left: 13px; border-left: 2px solid var(--line-strong); }
.goal-head { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; font-size: .78rem; }
.goal-head strong { color: var(--ink); font-weight: 650; }
.status {
  display: inline-block; padding: 0 6px; border: 1px solid var(--line);
  border-radius: 0; color: var(--muted); font-family: var(--font-mono); font-size: .56rem;
}
.status.pending { background: transparent; border-style: dashed; }
.goal-text { margin: 6px 0 0; font-size: .86rem; color: var(--text); font-family: var(--font-serif); }
.goal-text.pending { color: var(--faint); font-style: italic; }
.target-axis {
  margin: 17px 0 0; padding: 8px 0 8px 12px; border: 0;
  border-left: 2px solid var(--ochre); background: transparent;
  color: var(--muted); font-size: .76rem; line-height: 1.65;
}
.target-axis strong { color: var(--ink); }

/* ------------------------------------------------------------------
   Protocol reference
   ------------------------------------------------------------------ */
.protocol-panel { border-top: 1px solid var(--line-strong); border-bottom: 1px solid var(--line); background: transparent; }
.protocol-panel > summary {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 12px;
  padding: 14px 0; cursor: pointer; list-style: none;
}
.protocol-panel > summary::-webkit-details-marker { display: none; }
.protocol-panel > summary::after {
  content: "+"; margin-left: auto; color: var(--accent);
  font-family: var(--font-mono); font-size: .82rem;
}
.protocol-panel[open] > summary::after { content: "−"; }
.protocol-kicker { color: var(--faint); font-family: var(--font-mono); font-size: .56rem; letter-spacing: .12em; text-transform: uppercase; }
.protocol-panel > summary strong { color: var(--ink); font-family: var(--font-serif); font-size: 1.04rem; font-weight: 600; }
.protocol-version { color: var(--faint); font-family: var(--font-mono); font-size: .62rem; font-weight: 400; }
.protocol-id { color: var(--faint); font-family: var(--font-mono); font-size: .61rem; }
.protocol-body { border-top: 1px solid var(--line); padding: 17px 0 18px; }
.protocol-intro { margin: 0 0 15px; color: var(--muted); font-family: var(--font-serif); font-size: .88rem; font-style: italic; }
.protocol-grid { display: grid; grid-template-columns: 1.1fr 1fr; gap: 32px; }
.protocol-grid h3 {
  margin: 0 0 10px; padding-bottom: 6px; border-bottom: 1px solid var(--line);
  color: var(--muted); font-family: var(--font-mono); font-size: .58rem;
  font-weight: 600; letter-spacing: .1em; text-transform: uppercase;
}
.protocol-effects { display: grid; gap: 8px; margin: 0; }
.protocol-effect {
  display: grid; grid-template-columns: 122px minmax(0, 1fr); gap: 10px;
  align-items: baseline; border-left: 2px solid var(--tone); padding-left: 9px;
}
.protocol-effect dt { color: var(--text); font-size: .76rem; font-weight: 650; }
.protocol-effect dt small { color: var(--faint); font-family: var(--font-mono); font-size: .55rem; font-weight: 400; }
.protocol-glyph {
  display: inline-grid; place-items: center; width: 17px; height: 17px; margin-right: 5px;
  border: 1px solid var(--tone); color: var(--tone);
  font-family: var(--font-serif); font-size: .62rem; font-weight: 700;
}
.protocol-effect dd { margin: 0; color: var(--muted); font-size: .72rem; }
.protocol-gates { margin: 0; padding-left: 19px; display: grid; gap: 8px; font-size: .75rem; }
.protocol-gates strong { color: var(--text); font-weight: 650; }
.protocol-gates .muted { color: var(--faint); font-family: var(--font-serif); font-size: .72rem; font-style: italic; }
.protocol-gates p { margin: 2px 0 0; color: var(--muted); font-size: .70rem; }
.muted { color: var(--muted); }

/* ------------------------------------------------------------------
   Effect tally, chronology strip
   ------------------------------------------------------------------ */
.effects-grid { display: grid; grid-template-columns: minmax(0, 1.12fr) minmax(0, .88fr); gap: 40px; }
.panel {
  padding: 18px 0 20px; border-top: 1px solid var(--line-strong);
  border-bottom: 1px solid var(--line); background: transparent;
}
.panel-head { display: flex; align-items: baseline; justify-content: space-between; gap: 14px; margin-bottom: 15px; }
.panel-head h3 { margin: 0; color: var(--ink); font-family: var(--font-serif); font-size: 1.14rem; font-weight: 600; }
.panel-kicker { color: var(--faint); font-family: var(--font-mono); font-size: .6rem; letter-spacing: .04em; text-align: right; }
.effect-table { width: 100%; border-collapse: collapse; }
.effect-table thead th {
  padding: 0 0 8px; border-bottom: 1px solid var(--ink);
  color: var(--faint); font-family: var(--font-mono); font-size: .57rem;
  font-weight: 500; letter-spacing: .08em; text-align: left; text-transform: uppercase;
}
.effect-table thead th:nth-child(2), .effect-table thead th:nth-child(3) { text-align: right; }
.effect-row { border-bottom: 1px solid var(--line); }
.effect-row:last-child { border-bottom: 0; }
.effect-cell { padding: 10px 0; text-align: left; font-weight: 400; }
.effect-swatch {
  display: inline-block; width: 8px; height: 8px; margin-right: 9px;
  background: var(--tone); vertical-align: 1px;
}
.effect-name { color: var(--text); font-size: .85rem; font-weight: 600; }
.effect-name small {
  margin-left: 5px; color: var(--faint); font-family: var(--font-mono);
  font-size: .58rem; font-weight: 400;
}
.effect-count { width: 64px; padding: 10px 0; text-align: right; font-family: var(--font-serif); font-size: 1.02rem; font-variant-numeric: tabular-nums; }
.effect-count strong { color: var(--ink); font-weight: 600; }
.effect-share { width: 58px; padding: 10px 0; text-align: right; color: var(--faint); font-family: var(--font-mono); font-size: .66rem; }
.effect-row.is-zero .effect-name, .effect-row.is-zero .effect-count strong { color: var(--faint); }
.effect-row.is-zero .effect-swatch { opacity: .35; }
.timeline-panel { margin-top: 24px; padding: 16px 0 14px; }
.timeline-panel .panel-head { margin-bottom: 11px; }
.strip { display: flex; flex-wrap: wrap; gap: 5px; }
.strip-cell {
  display: inline-flex; align-items: center; gap: 6px; min-width: 44px;
  padding: 5px 7px; border: 1px solid var(--line);
  border-bottom: 3px solid var(--tone); background: transparent;
  color: var(--text); text-decoration: none; font-family: var(--font-mono);
  font-size: .65rem; font-weight: 600;
}
.strip-cell:hover, .strip-cell:focus-visible { border-color: var(--tone); color: var(--tone); }
.strip-id { color: var(--text); }
.strip-cell:hover .strip-id, .strip-cell:focus-visible .strip-id { color: inherit; }
.strip-glyph { color: var(--tone); font-family: var(--font-serif); font-size: .68rem; }
.legend { display: flex; flex-wrap: wrap; gap: 8px 17px; margin-top: 12px; color: var(--muted); font-size: .68rem; }
.legend-item { display: inline-flex; align-items: center; gap: 6px; }
.legend-dot { width: 7px; height: 7px; border-radius: 0; background: var(--tone, var(--faint)); }
.legend-en { color: var(--faint); font-family: var(--font-mono); font-size: .57rem; letter-spacing: .02em; margin-left: 2px; }

/* ------------------------------------------------------------------
   Thread matrix (neutral square nodes)
   ------------------------------------------------------------------ */
.matrix-scroll { overflow-x: auto; contain: paint; border-top: 2px solid var(--ink); border-bottom: 1px solid var(--line); background: transparent; }
.matrix-scroll.compact { display: inline-block; max-width: 100%; }
.thread-matrix { width: 100%; min-width: 800px; border-collapse: collapse; table-layout: fixed; }
.thread-matrix.compact { width: auto; min-width: 0; table-layout: auto; }
.thread-matrix.compact thead th:not(.thread-head), .thread-matrix.compact td { width: 64px; }
.thread-matrix th, .thread-matrix td { height: 44px; border-bottom: 1px solid var(--line); text-align: center; }
.thread-matrix tbody tr:last-child th, .thread-matrix tbody tr:last-child td { border-bottom: 0; }
.thread-matrix thead th { color: var(--faint); font-family: var(--font-mono); font-size: .59rem; font-weight: 500; }
.thread-matrix thead th a { color: inherit; text-decoration: none; }
.thread-matrix thead th a:hover { color: var(--accent); }
.thread-matrix .thread-head {
  width: 228px; padding: 7px 14px 7px 0; text-align: left; color: var(--text);
  font-family: var(--font-serif); font-size: .84rem; font-weight: 600; line-height: 1.3;
}
.thread-name { display: block; overflow-wrap: anywhere; }
.thread-count { display: block; margin-top: 2px; color: var(--faint); font-family: var(--font-mono); font-size: .58rem; font-weight: 400; }
.thread-matrix td { width: 44px; }
.matrix-node {
  display: inline-grid; place-items: center; width: 25px; height: 25px;
  border: 1px solid var(--line-strong); border-radius: 0; background: transparent;
  color: var(--muted); text-decoration: none; font-family: var(--font-serif);
  font-size: .7rem; font-weight: 700;
}
.matrix-node:hover, .matrix-node:focus-visible { background: var(--accent); border-color: var(--accent); color: var(--accent-ink); outline: 2px solid var(--accent); outline-offset: 2px; }
.matrix-node.is-involved { border-color: var(--line-strong); background: transparent; color: var(--muted); font-size: .95rem; }
.matrix-node.is-involved:hover, .matrix-node.is-involved:focus-visible {
  border-color: var(--accent); background: var(--accent); color: var(--accent-ink);
  outline: 2px solid var(--accent); outline-offset: 2px;
}
.matrix-empty { background-image: linear-gradient(135deg, transparent 49%, var(--line) 49% 51%, transparent 51%); }

/* ------------------------------------------------------------------
   Ledger controls and case-file round rows
   ------------------------------------------------------------------ */
.ledger-controls {
  display: none; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: 8px 12px; margin-bottom: 8px; padding: 0;
  border-top: 1px solid var(--line-strong); border-bottom: 1px solid var(--line);
}
html.js .ledger-controls { display: flex; }
.filter-row { display: flex; flex-wrap: wrap; gap: 0 18px; }
.filter-pill {
  display: inline-flex; align-items: center; gap: 5px; margin-bottom: -1px;
  padding: 8px 0 7px; border: 0; border-bottom: 2px solid transparent;
  border-radius: 0; background: transparent; color: var(--muted);
  font-size: .7rem; cursor: pointer; flex: none; white-space: nowrap;
}
.filter-pill:hover { color: var(--ink); border-bottom-color: var(--line-strong); }
.filter-pill.is-active { color: var(--accent-strong); border-bottom-color: var(--accent); font-weight: 650; }
.filter-count { color: var(--faint); font-family: var(--font-mono); font-size: .55rem; }
.filter-pill.is-active .filter-count { color: var(--accent); }
.ledger-tools { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; padding-bottom: 6px; }
.search-box {
  display: flex; align-items: center; gap: 6px; min-width: 210px; padding: 5px 8px;
  border: 1px solid var(--line-strong); border-radius: 0; background: transparent;
}
.search-box:focus-within { border-color: var(--accent); outline: 2px solid var(--accent-soft); outline-offset: 0; }
.search-box svg { width: 13px; height: 13px; flex: none; color: var(--faint); }
.search-box input {
  width: 100%; min-width: 0; border: 0; outline: none; background: transparent;
  color: var(--text); font-size: .70rem;
}
.search-box input::placeholder { color: var(--faint); }
.text-button {
  padding: 5px 7px; border: 1px solid transparent; border-radius: 0;
  background: transparent; color: var(--muted); font-size: .66rem; cursor: pointer;
}
.text-button:hover { color: var(--ink); border-color: var(--line); }
.ledger-status {
  display: none; margin: 8px 0 12px; color: var(--faint);
  font-family: var(--font-mono); font-size: .58rem;
}
html.js .ledger-status { display: block; }
.ledger-empty { display: none; }
html.js .ledger-empty { display: block; }
html.js .ledger-empty[hidden] { display: none; }
.ledger { display: grid; gap: 14px; }
.round-card {
  border: 1px solid var(--line); border-left: 4px solid var(--tone);
  background: var(--panel); box-shadow: none;
}
.round-card > summary {
  display: grid; grid-template-columns: 50px minmax(0, 1fr) auto 18px; gap: 12px;
  align-items: start; padding: 14px 16px; cursor: pointer; list-style: none;
}
.round-card > summary::-webkit-details-marker { display: none; }
.round-card > summary::after {
  content: "+"; grid-column: 4; grid-row: 1; padding-top: 2px; color: var(--faint);
  font-family: var(--font-mono); font-size: .95rem; line-height: 1;
}
.round-card[open] > summary::after { content: "−"; color: var(--accent); }
.round-seq {
  color: var(--tone); font-family: var(--font-serif); font-size: 1.9rem;
  line-height: .9; font-weight: 500; letter-spacing: -.04em;
  font-variant-numeric: tabular-nums;
}
.round-heading { min-width: 0; }
.round-title { display: block; color: var(--ink); font-family: var(--font-serif); font-size: 1.08rem; font-weight: 600; line-height: 1.38; }
.round-overline { display: block; margin-top: 4px; color: var(--faint); font-family: var(--font-mono); font-size: .55rem; letter-spacing: .1em; text-transform: uppercase; }
.pill {
  display: inline-flex; align-items: center; gap: 6px; white-space: nowrap;
  padding: 2px 8px; border: 1px solid var(--tone); border-radius: 0;
  background: transparent; color: var(--tone); font-size: .66rem; font-weight: 650;
}
.pill small { color: var(--tone); font-family: var(--font-mono); font-size: .52rem; font-weight: 400; letter-spacing: .02em; opacity: .72; }
.round-body { padding: 0 16px 18px 78px; }
.round-summary { margin: 0 0 12px; color: var(--text); font-family: var(--font-serif); font-size: .9rem; line-height: 1.7; }
.round-facts {
  display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 12px 28px; margin: 0; padding-top: 12px; border-top: 1px solid var(--line);
}
.round-facts dt { margin-bottom: 5px; color: var(--faint); font-family: var(--font-mono); font-size: .54rem; letter-spacing: .08em; text-transform: uppercase; }
.round-facts dd { margin: 0; }
.chips { display: flex; flex-wrap: wrap; gap: 5px; }
.tag {
  display: inline-block; padding: 1px 7px; border: 1px solid var(--line);
  border-radius: 0; color: var(--muted); font-size: .66rem; background: transparent;
}
.tag.tone-deepen, .tag.tone-correct, .tag.tone-expand, .tag.tone-maintain, .tag.tone-spin, .tag.tone-unclear {
  border-color: var(--tone); background: transparent; color: var(--tone);
}
.refs { margin: 12px 0 0; padding: 0; list-style: none; display: grid; gap: 3px; }
.refs li {
  display: flex; flex-wrap: wrap; gap: 7px; align-items: baseline; padding: 4px 0 4px 9px;
  border-left: 2px solid var(--line); background: transparent;
  color: var(--muted); font-size: .70rem;
}
.refs code { color: var(--text); font-size: .68rem; }
.refs .locator { color: var(--faint); }
.locator { color: var(--faint); }
.flags {
  margin: 12px 0 0; padding: 9px 0 9px 12px; border: 0;
  border-left: 3px solid var(--ochre); background: var(--ochre-soft);
}
.flags h3 { margin: 0 0 5px; color: var(--ochre); font-family: var(--font-mono); font-size: .56rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; }
.flags ul { margin: 0; padding-left: 18px; color: var(--text); font-size: .75rem; }
.round-gates { margin-top: 12px; padding-top: 11px; border-top: 1px solid var(--line); }
.round-gates h3 { margin: 0 0 8px; color: var(--faint); font-family: var(--font-mono); font-size: .56rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; }
.round-gates ul { margin: 0; padding: 0; list-style: none; display: grid; gap: 5px; font-size: .73rem; }
.round-gates li { display: flex; flex-wrap: wrap; align-items: baseline; gap: 7px; }
.gate-status { display: inline-block; padding: 0 6px; border: 1px solid var(--line); border-radius: 0; font-family: var(--font-mono); font-size: .55rem; }
.gate-status.passed { color: var(--deepen); border-color: var(--verify-pass-line); }
.gate-status.not_met { color: var(--correct); border-color: var(--verify-fail-line); }
.gate-status.not_assessed { color: var(--faint); border-style: dashed; }
.round-calibration {
  margin-top: 12px; padding: 9px 0 9px 12px; border-left: 3px solid var(--accent);
  background: var(--accent-soft);
}
.round-calibration h3 { margin: 0 0 5px; color: var(--accent-strong); font-family: var(--font-mono); font-size: .56rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; }
.round-calibration p { margin: 0; color: var(--text); font-size: .74rem; }
.round-calibration p + p { margin-top: 4px; color: var(--muted); }

/* ------------------------------------------------------------------
   Claims: dossier entries with ruled timelines
   ------------------------------------------------------------------ */
.overview-claims { margin-top: 22px; }
.claim-coverage {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 12px;
  padding: 10px 0; border: 0; border-top: 2px solid var(--ink);
  border-bottom: 1px solid var(--line-strong); background: transparent;
  color: var(--muted); font-size: .75rem; line-height: 1.6;
}
.claim-coverage strong { color: var(--ink); font-weight: 650; font-family: var(--font-mono); font-size: .68rem; letter-spacing: .04em; }
.claim-coverage.is-empty {
  border-top-color: var(--ochre); border-left: 3px solid var(--ochre);
  padding-left: 12px; background: var(--ochre-soft); color: var(--ochre);
}
.claim-coverage.is-empty strong { color: var(--ochre); }
.claim-summary {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 15px;
  margin-bottom: 0; padding: 10px 0 8px; border-bottom: 1px solid var(--line);
  color: var(--faint); font-size: .67rem;
}
.claim-summary strong {
  color: var(--ink); font-family: var(--font-mono); font-size: .64rem;
  letter-spacing: .06em; text-transform: uppercase;
}
.claim-summary span:last-child { color: var(--ochre); }
.claim-list { display: grid; gap: 0; }
.claim-empty { margin-top: 4px; }
.claim-card { border: 0; border-bottom: 1px solid var(--line-strong); background: transparent; }
.claim-card > summary { list-style: none; }
.claim-card > summary::-webkit-details-marker { display: none; }
.claim-head {
  display: grid; grid-template-columns: 92px minmax(0, 1fr) auto;
  gap: 4px 12px; align-items: start; padding: 16px 0 14px; cursor: pointer;
}
.claim-head:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.claim-id {
  padding-top: 4px; color: var(--accent); font-family: var(--font-mono);
  font-size: .63rem; font-weight: 600; letter-spacing: .04em; white-space: nowrap;
}
.claim-heading { min-width: 0; }
.claim-statement {
  display: block; color: var(--ink); font-family: var(--font-serif);
  font-size: 1.08rem; font-weight: 600; line-height: 1.42;
}
.claim-thread {
  display: block; margin-top: 5px; color: var(--faint);
  font-family: var(--font-mono); font-size: .57rem; letter-spacing: .02em;
}
.claim-pills { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 4px 0; max-width: 340px; }
.claim-pill {
  display: inline-flex; align-items: baseline; gap: 4px; padding: 1px 8px;
  border: 0; border-left: 2px solid var(--line); color: var(--muted);
  font-family: var(--font-mono); font-size: .56rem; white-space: nowrap;
  background: transparent;
}
.claim-pill.state-evidence-supported { color: var(--deepen); border-left-color: var(--deepen); }
.claim-pill.state-evidence-suggestive { color: var(--accent); border-left-color: var(--accent); }
.claim-pill.state-evidence-mixed { color: var(--ochre); border-left-color: var(--ochre); }
.claim-pill.state-evidence-contested, .claim-pill.state-evidence-insufficient { color: var(--signal); border-left-color: var(--signal); }
.claim-pill.state-disposition-active { color: var(--deepen); border-left-color: var(--deepen); }
.claim-pill.state-disposition-retired, .claim-pill.state-disposition-disputed { color: var(--signal); border-left-color: var(--signal); }
.claim-pill.state-disposition-narrowed { color: var(--accent); border-left-color: var(--accent); }
.claim-pill.state-maturity-tested, .claim-pill.state-maturity-replicated { color: var(--deepen); border-left-color: var(--deepen); }
.claim-pill.state-maturity-provisional { color: var(--ochre); border-left-color: var(--ochre); }
.claim-pill.state-evidence-untested, .claim-pill.state-maturity-unassessed, .claim-pill.state-disposition-proposed { color: var(--faint); }
.claim-body { padding: 0 0 18px 104px; border-top: 1px solid var(--line); }
.claim-current { display: grid; gap: 5px; padding: 11px 0; }
.claim-current-round {
  color: var(--faint); font-family: var(--font-mono); font-size: .55rem;
  letter-spacing: .08em; text-transform: uppercase;
}
.claim-scope { margin: 0; color: var(--text); font-size: .79rem; line-height: 1.6; }
.claim-scope span {
  display: inline-block; margin-right: 8px; color: var(--faint);
  font-family: var(--font-mono); font-size: .55rem; letter-spacing: .06em;
  text-transform: uppercase;
}
.claim-timeline {
  display: grid; gap: 0; margin: 0; padding: 0; list-style: none;
  border-top: 1px solid var(--line);
}
.claim-change { padding: 12px 0; border-bottom: 1px solid var(--line); }
.claim-change:last-child { border-bottom: 0; padding-bottom: 0; }
.claim-change-head {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 9px;
  margin-bottom: 6px;
}
.claim-round {
  color: var(--accent); font-family: var(--font-mono); font-size: .62rem;
  font-weight: 600; text-decoration: underline; text-underline-offset: 2px;
}
.claim-round:hover, .claim-round:focus-visible { text-decoration-thickness: 2px; }
.claim-change-head .claim-statement {
  color: var(--muted); font-family: var(--font-serif); font-size: .78rem;
  font-weight: 400; line-height: 1.4;
}
.claim-change-label {
  padding: 0 6px; border: 1px solid var(--line); color: var(--muted);
  font-family: var(--font-mono); font-size: .55rem; white-space: nowrap;
}
.change-strengthened { color: var(--deepen); border-color: var(--deepen); }
.change-weakened, .change-withdrawn { color: var(--signal); border-color: var(--signal); }
.change-introduced { color: var(--accent); border-color: var(--accent); }
.change-narrowed { color: var(--ochre); border-color: var(--ochre); }
.change-unchanged { color: var(--faint); border-color: var(--line); }
.claim-diff { display: grid; gap: 4px; margin: 3px 0 6px; }
.claim-diff-row {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 7px;
  color: var(--text); font-size: .74rem; line-height: 1.5;
}
.claim-diff-label {
  flex: none; min-width: 54px; color: var(--faint); font-family: var(--font-mono);
  font-size: .55rem; letter-spacing: .06em; text-transform: uppercase;
}
.claim-diff-before { color: var(--muted); }
.claim-diff-arrow { color: var(--faint); }
.claim-diff-after { color: var(--ink); font-weight: 600; }
.claim-diff-scope .claim-diff-before, .claim-diff-scope .claim-diff-after { flex: 1 1 190px; min-width: 0; }
.claim-diff-row.is-same { color: var(--faint); font-style: italic; }
.claim-note { margin: 5px 0; color: var(--text); font-size: .77rem; line-height: 1.62; }
.claim-refs { margin-top: 6px; }
.round-claims { margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--line); }
.round-claims h3 {
  margin: 0 0 6px; color: var(--faint); font-family: var(--font-mono);
  font-size: .55rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase;
}
.round-claims .claim-change-head .claim-statement { display: inline; }
.thread-claims { margin-top: 18px; padding: 14px 0 0; border: 0; border-top: 1px solid var(--line-strong); background: transparent; }
.thread-claims .panel-head { margin-bottom: 8px; }
.thread-claim-row {
  display: grid; grid-template-columns: minmax(0, 1fr) auto auto;
  gap: 6px 12px; align-items: baseline; padding: 8px 0;
  border-bottom: 1px solid var(--line);
}
.thread-claim-row:last-child { border-bottom: 0; padding-bottom: 0; }
.thread-claim-row strong { font-family: var(--font-serif); font-size: .84rem; font-weight: 600; }
.thread-claim-meta { color: var(--faint); font-family: var(--font-mono); font-size: .58rem; }
.thread-claim-links a { margin-left: 7px; color: var(--accent); font-family: var(--font-mono); font-size: .61rem; }
.thread-claim-none { color: var(--ochre); font-family: var(--font-mono); font-size: .58rem; }
.effect-panel { width: 100%; }
.panel-note { margin: 12px 0 0; color: var(--muted); font-size: .69rem; font-style: italic; }
.claim-warning-summary {
  margin-bottom: 10px; padding: 8px 0 8px 11px; border: 0; border-left: 3px solid var(--ochre);
  background: var(--ochre-soft); color: var(--ochre); font-size: .72rem; line-height: 1.55;
}
.claim-warning-summary strong { margin-right: 8px; font-family: var(--font-mono); font-size: .58rem; letter-spacing: .08em; text-transform: uppercase; }
.claim-warning {
  margin: 6px 0 7px; padding: 7px 0 7px 9px; border: 0; border-left: 3px solid var(--ochre);
  background: var(--ochre-soft); color: var(--ochre); font-size: .70rem; line-height: 1.55;
}
.claim-warning strong { display: block; margin-bottom: 2px; font-family: var(--font-mono); font-size: .57rem; letter-spacing: .08em; text-transform: uppercase; }
.claim-warning ul { margin: 0; padding-left: 16px; }
.claim-warning-note { margin: 4px 0 0; color: var(--muted); font-size: .68rem; }
.round-basis { margin-top: 13px; padding-top: 11px; border-top: 1px solid var(--line); }
.round-basis h3 {
  margin: 0 0 6px; color: var(--faint); font-family: var(--font-mono);
  font-size: .55rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase;
}
.basis-list { display: grid; gap: 7px; margin: 0; padding: 0; list-style: none; }
.basis-item { padding-left: 9px; border-left: 2px solid var(--line-strong); }
.basis-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 8px; }
.basis-effect {
  display: inline-block; padding: 0 5px; border: 1px solid var(--tone);
  color: var(--tone); font-family: var(--font-mono); font-size: .55rem;
}
.basis-kind { color: var(--text); font-size: .73rem; font-weight: 600; }
.basis-target { color: var(--accent); font-size: .70rem; text-decoration: underline; text-underline-offset: 2px; }
.basis-target:hover, .basis-target:focus-visible { text-decoration-thickness: 2px; }
.basis-note { margin: 3px 0 0; color: var(--muted); font-size: .72rem; line-height: 1.55; }

/* ------------------------------------------------------------------
   Blind comparison
   ------------------------------------------------------------------ */
.blind-summary {
  margin-bottom: 18px; padding: 14px 0; border: 0; border-top: 2px solid var(--ink);
  border-bottom: 1px solid var(--line-strong); background: transparent;
}
.blind-metrics { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0; }
.blind-metric { padding: 0 14px; border-left: 1px solid var(--line); }
.blind-metric:first-child { padding-left: 0; border-left: 0; }
.blind-metric span {
  display: block; color: var(--faint); font-family: var(--font-mono);
  font-size: .55rem; letter-spacing: .08em; text-transform: uppercase;
}
.blind-metric strong {
  display: block; margin: 4px 0 2px; color: var(--ink);
  font-family: var(--font-serif); font-size: 1.16rem; font-weight: 600;
}
.blind-metric small { color: var(--faint); font-family: var(--font-mono); font-size: .58rem; }
.blind-caveat { margin: 11px 0 0; color: var(--muted); font-family: var(--font-serif); font-size: .74rem; font-style: italic; line-height: 1.6; }
.blind-list { display: grid; gap: 0; }
.blind-card { padding: 16px 0 18px; border: 0; border-bottom: 1px solid var(--line-strong); background: transparent; }
.blind-card:last-child { border-bottom: 0; }
.blind-card-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 10px; margin-bottom: 10px; }
.blind-round { color: var(--accent); font-family: var(--font-mono); font-size: .64rem; font-weight: 600; text-decoration: underline; text-underline-offset: 2px; }
.blind-round:hover, .blind-round:focus-visible { text-decoration-thickness: 2px; }
.blind-reviewer { color: var(--faint); font-family: var(--font-mono); font-size: .6rem; }
.blind-badges { display: flex; flex-wrap: wrap; gap: 4px; margin-left: auto; }
.blind-badge { padding: 0 6px; border: 1px solid var(--line); font-family: var(--font-mono); font-size: .54rem; }
.blind-badge.is-match { color: var(--deepen); border-color: var(--verify-pass-line); }
.blind-badge.is-mismatch { color: var(--signal); border-color: var(--verify-fail-line); background: var(--verify-fail-bg); }
.blind-pair { display: grid; grid-template-columns: 1fr 1fr; border: 1px solid var(--line); }
.blind-side { padding: 11px 13px; }
.blind-side + .blind-side { border-left: 1px solid var(--line); background: var(--panel-2); }
.blind-side h4 {
  margin: 0 0 6px; color: var(--faint); font-family: var(--font-mono);
  font-size: .55rem; letter-spacing: .08em; text-transform: uppercase;
}
.blind-primary strong { color: var(--ink); font-family: var(--font-serif); font-size: .9rem; font-weight: 600; }
.blind-primary small { margin-left: 5px; color: var(--faint); font-family: var(--font-mono); font-size: .55rem; }
.blind-label-facts { display: grid; gap: 5px; margin: 8px 0 0; }
.blind-label-facts > div { display: flex; flex-wrap: wrap; align-items: baseline; gap: 7px; }
.blind-label-facts dt { min-width: 42px; color: var(--faint); font-family: var(--font-mono); font-size: .53rem; text-transform: uppercase; }
.blind-label-facts dd { margin: 0; }
.blind-human-note { margin: 9px 0 0; color: var(--text); font-size: .75rem; line-height: 1.6; }
.blind-human-note span {
  display: inline-block; margin-right: 7px; color: var(--faint);
  font-family: var(--font-mono); font-size: .54rem; text-transform: uppercase;
}
.blind-empty code { color: var(--ink); }
.empty-state {
  margin: 0; padding: 16px 0 16px 12px; border: 0; border-left: 2px solid var(--line-strong);
  border-top: 1px solid var(--line); border-bottom: 1px solid var(--line);
  background: transparent; color: var(--muted); font-size: .82rem; line-height: 1.65;
}
footer {
  display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px 22px;
  margin-top: 64px; padding-top: 14px; border-top: 2px solid var(--ink);
  color: var(--faint); font-family: var(--font-mono); font-size: .6rem; line-height: 1.6;
}
footer strong { color: var(--ink); font-family: var(--font-serif); font-size: .92rem; }
.tone-deepen { --tone: var(--deepen); --soft: var(--soft-deepen); }
.tone-correct { --tone: var(--correct); --soft: var(--soft-correct); }
.tone-expand { --tone: var(--expand); --soft: var(--soft-expand); }
.tone-maintain { --tone: var(--maintain); --soft: var(--soft-maintain); }
.tone-spin { --tone: var(--spin); --soft: var(--soft-spin); }
.tone-unclear { --tone: var(--unclear); --soft: var(--soft-unclear); }

/* ------------------------------------------------------------------
   Homepage front matter
   ------------------------------------------------------------------ */
.home-dashboard { margin-top: 34px; }
.home-overview {
  padding: 18px 0 22px; border-top: 2px solid var(--ink);
  border-bottom: 1px solid var(--line-strong); background: transparent;
}
.home-dashboard .panel {
  padding: 20px 0 22px; border-top: 1px solid var(--line-strong);
  border-bottom: 1px solid var(--line); background: transparent; box-shadow: none;
}
.home-kicker {
  display: block; margin-bottom: 4px; color: var(--signal);
  font-family: var(--font-mono); font-size: .57rem; font-weight: 600;
  letter-spacing: .14em; text-transform: uppercase;
}
.verification-panel .home-kicker, .home-direction .home-kicker, .home-evolution .home-kicker { color: var(--accent); }
.home-head { align-items: flex-start; }
.home-head h3 { font-size: 1.24rem; }
.home-attention .panel-head, .home-direction .panel-head { flex-wrap: wrap; align-items: flex-start; gap: 2px 12px; }
.home-attention .panel-kicker, .home-direction .panel-kicker { flex-basis: 100%; text-align: left; }
.home-headline {
  max-width: 430px; color: var(--faint); font-family: var(--font-mono);
  font-size: .61rem; line-height: 1.7; text-align: right;
}
.research-abstract {
  position: relative; margin: 6px 0 22px; padding: 16px 0 16px 26px;
  border-left: 3px solid var(--signal);
}
.research-abstract::before {
  content: ""; position: absolute; left: -3px; top: 0; width: 3px; height: 30px;
  background: var(--ink);
}
.abstract-head {
  display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between;
  gap: 8px 16px; margin-bottom: 12px;
}
.abstract-label {
  color: var(--signal); font-family: var(--font-mono); font-size: .62rem;
  font-weight: 600; letter-spacing: .14em; text-transform: uppercase;
}
.abstract-label-en { margin-left: 9px; color: var(--faint); font-weight: 400; letter-spacing: .1em; }
.abstract-stamp {
  display: inline-block; padding: 2px 8px; border: 1px solid var(--line-strong);
  color: var(--muted); font-family: var(--font-mono); font-size: .54rem;
  letter-spacing: .08em; white-space: nowrap;
}
.abstract-goal {
  margin: 0 0 11px; color: var(--muted); font-family: var(--font-serif);
  font-size: .88rem; font-style: italic; line-height: 1.62;
}
.abstract-goal-tag {
  display: inline-block; margin-right: 9px; padding-right: 9px;
  border-right: 1px solid var(--line-strong); color: var(--faint);
  font-family: var(--font-mono); font-size: .55rem; font-style: normal;
  letter-spacing: .09em; text-transform: uppercase; vertical-align: 1px; white-space: nowrap;
}
.abstract-text {
  margin: 0; color: var(--text-strong); font-family: var(--font-serif);
  font-size: clamp(1.08rem, 1.5vw, 1.3rem); line-height: 1.82;
  letter-spacing: .004em; overflow-wrap: anywhere; text-wrap: pretty;
}
.change-points {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0;
  margin-top: 18px; border-top: 1px solid var(--line-strong);
  border-bottom: 1px solid var(--line);
}
.change-point {
  min-width: 0; padding: 12px 18px; border-left: 1px solid var(--line);
}
.change-point:first-child { padding-left: 0; border-left: 0; }
.change-point:last-child { padding-right: 0; }
.change-point-head { display: flex; align-items: baseline; gap: 9px; margin-bottom: 5px; }
.change-point-num {
  color: var(--accent); font-family: var(--font-serif); font-size: 1.35rem;
  line-height: 1; font-style: italic; font-variant-numeric: tabular-nums;
}
.change-point-label {
  color: var(--muted); font-family: var(--font-mono); font-size: .56rem;
  font-weight: 600; letter-spacing: .08em; text-transform: uppercase;
}
.change-point-text {
  margin: 0; color: var(--text); font-family: var(--font-serif);
  font-size: .86rem; line-height: 1.68; overflow-wrap: anywhere;
}
.change-point-links {
  display: flex; flex-wrap: wrap; gap: 4px 13px; margin-top: 7px;
  font-family: var(--font-mono); font-size: .57rem; line-height: 1.7;
}
.change-point-link-group { display: inline-flex; flex-wrap: wrap; align-items: baseline; gap: 4px 7px; }
.change-point-link-label { color: var(--faint); letter-spacing: .08em; text-transform: uppercase; }
.change-link { color: var(--accent-strong); text-decoration: underline; text-decoration-thickness: 1px; text-underline-offset: 3px; }
.change-link.is-plain { color: var(--muted); text-decoration: none; }
.abstract-disclaimer {
  margin: 14px 0 0; padding-top: 9px; border-top: 1px solid var(--line);
  color: var(--faint); font-family: var(--font-sans); font-size: .68rem; line-height: 1.65;
}
.abstract-disclaimer span {
  margin-right: 8px; color: var(--muted); font-family: var(--font-mono);
  font-size: .54rem; letter-spacing: .1em; text-transform: uppercase;
}
.overview-copy {
  display: grid; gap: 5px; margin: 0 0 15px; padding: 12px 0 0;
  border-top: 1px solid var(--line);
}
.overview-copy-label {
  display: block; color: var(--faint); font-family: var(--font-mono);
  font-size: .54rem; letter-spacing: .1em; text-transform: uppercase;
}
.overview-copy p {
  margin: 0; color: var(--muted); font-family: var(--font-serif);
  font-size: .86rem; line-height: 1.72;
}
.monitor-strip {
  margin: 0 0 18px; padding: 10px 0 10px 14px;
  border: 0; border-left: 3px solid var(--accent);
  border-top: 1px solid var(--line); border-bottom: 1px solid var(--line);
  background: transparent;
}
.monitor-strip-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 10px; margin-bottom: 5px; }
.monitor-badge {
  display: inline-block; padding: 1px 7px; border: 1px solid var(--accent-line);
  background: transparent; color: var(--accent-strong);
  font-family: var(--font-mono); font-size: .57rem; letter-spacing: .04em;
}
.monitor-lines {
  margin: 0; padding-left: 16px; display: grid; gap: 3px;
  color: var(--muted); font-size: .75rem; line-height: 1.6;
}
.monitor-empty {
  margin: 0 0 16px; padding: 8px 0 8px 14px; border-left: 3px solid var(--line-strong);
  color: var(--faint); font-family: var(--font-serif); font-size: .82rem; font-style: italic;
}
.stat-grid {
  display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 0;
  margin: 0 0 18px; border-top: 2px solid var(--ink);
  border-bottom: 1px solid var(--line-strong);
}
.stat-card { min-width: 0; padding: 11px 13px 10px; border-left: 1px solid var(--line); background: transparent; }
.stat-card:first-child { border-left: 0; padding-left: 0; }
.stat-card.is-warn .stat-value { color: var(--signal); }
.stat-value {
  display: block; color: var(--accent); font-family: var(--font-serif);
  font-size: 2.15rem; font-weight: 500; line-height: 1; letter-spacing: -.03em;
  font-variant-numeric: tabular-nums;
}
.stat-label {
  display: block; margin-top: 5px; color: var(--ink); font-family: var(--font-sans);
  font-size: .68rem; font-weight: 600; line-height: 1.35;
}
.stat-detail { display: block; margin-top: 2px; color: var(--faint); font-family: var(--font-mono); font-size: .55rem; line-height: 1.55; }
.recent-rounds { border-top: 1px solid var(--line-strong); padding-top: 12px; }
.recent-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; margin-bottom: 3px; }
.recent-head h4 { margin: 0; color: var(--ink); font-family: var(--font-serif); font-size: 1rem; font-weight: 600; }
.recent-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 0; }
.recent-item {
  display: grid; grid-template-columns: 34px minmax(0, 1.55fr) 104px minmax(0, .78fr);
  gap: 5px 16px; align-items: start; padding: 10px 0 10px 11px;
  border-bottom: 1px solid var(--line); border-left: 2px solid var(--tone, var(--line-strong));
  background: transparent; font-size: .76rem;
}
.recent-item:last-child { border-bottom: 0; }
.recent-id {
  color: var(--accent-strong); font-family: var(--font-mono); font-size: .68rem;
  font-weight: 600; text-decoration: underline; text-underline-offset: 3px; line-height: 1.85;
}
.recent-main { min-width: 0; }
.recent-title { display: block; color: var(--ink); font-family: var(--font-serif); font-size: .95rem; font-weight: 600; line-height: 1.42; overflow-wrap: anywhere; }
.recent-summary { display: block; margin-top: 3px; color: var(--muted); font-family: var(--font-serif); font-size: .78rem; line-height: 1.58; overflow-wrap: anywhere; }
.recent-effect { color: var(--tone, var(--muted)); font-family: var(--font-mono); font-size: .63rem; font-weight: 600; line-height: 1.9; white-space: nowrap; }
.recent-effect::before { content: ""; display: inline-block; width: 6px; height: 6px; margin-right: 5px; background: var(--tone, var(--line-strong)); vertical-align: 1px; }
.recent-effect small { color: var(--faint); font-family: var(--font-mono); font-size: .52rem; font-weight: 400; }
.recent-claims { color: var(--muted); font-family: var(--font-mono); font-size: .61rem; line-height: 1.7; text-align: right; overflow-wrap: anywhere; }
.recent-empty { padding: 12px 0; }

/* ------------------------------------------------------------------
   Verification: stamped verdict, ruled scoreline, numbered exhibits
   ------------------------------------------------------------------ */
.home-dashboard .verification-panel {
  position: relative; margin: 0; padding: 20px 22px 18px;
  border: 1px solid var(--line-strong); border-top: 3px solid var(--line-strong);
  background: var(--panel);
}
.home-dashboard .verification-panel.is-not_run {
  border: 1px dashed var(--slate-line); border-left: 4px dashed var(--slate);
  border-top: 3px dashed var(--slate); background: var(--panel-2);
}
.home-dashboard .verification-panel.is-partial {
  border-color: var(--line-strong); border-top-color: var(--ochre);
  border-left: 4px solid var(--ochre); background: var(--panel);
}
.home-dashboard .verification-panel.is-failed {
  border-color: var(--verify-fail-line); border-top-color: var(--verify-fail);
  border-left: 4px solid var(--verify-fail); background: var(--verify-fail-bg);
}
.home-dashboard .verification-panel.is-verified {
  border-color: var(--line-strong); border-top-color: var(--accent);
  border-left: 4px solid var(--accent); background: var(--panel);
}
.verification-head { align-items: flex-start; gap: 18px; margin-bottom: 14px; padding-bottom: 0; border-bottom: 0; }
.verification-head h3 { font-size: 1.24rem; }
.verification-badge {
  display: inline-flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 1px; padding: 8px 15px 7px; border: 2px solid currentColor; outline: 1px solid currentColor;
  outline-offset: 2px; border-radius: 0; background: transparent; color: var(--muted);
  font-family: var(--font-serif); font-weight: 700; line-height: 1.15; white-space: nowrap;
  transform: rotate(-2deg); flex: none;
}
.verification-badge .verify-dot { display: none; }
.verification-badge .stamp-label { font-size: 1.02rem; letter-spacing: .08em; }
.verification-badge .stamp-en { font-family: var(--font-mono); font-size: .5rem; font-weight: 600; letter-spacing: .2em; }
.verification-panel.is-not_run .verification-badge { color: var(--slate); border-style: dashed; outline: 0; }
.verification-panel.is-partial .verification-badge { color: var(--ochre); }
.verification-panel.is-failed .verification-badge { color: var(--signal-ink); background: var(--signal); border-color: var(--signal); outline-color: var(--signal); }
.verification-panel.is-verified .verification-badge { color: var(--accent-ink); background: var(--accent); border-color: var(--accent); outline-color: var(--accent); }
.verification-status {
  display: flex; flex-direction: column; gap: 5px; margin: 0 0 14px;
  padding: 12px 0 12px 15px; border: 0; border-left: 3px solid var(--line-strong);
  background: transparent;
}
.is-not_run .verification-status { border-left-color: var(--slate); }
.is-partial .verification-status { border-left-color: var(--ochre); }
.is-failed .verification-status { border-left-color: var(--verify-fail); }
.is-verified .verification-status { border-left-color: var(--verify-pass); }
.verification-status-label {
  color: var(--ink); font-family: var(--font-serif); font-size: 1.55rem;
  font-weight: 700; line-height: 1.2; letter-spacing: -.01em;
}
.is-failed .verification-status-label { color: var(--verify-fail); }
.is-partial .verification-status-label,
.is-not_run .verification-status-label { color: var(--verify-warn); }
.is-verified .verification-status-label { color: var(--verify-pass); }
.verification-status-line { margin: 0; color: var(--text); font-size: .82rem; line-height: 1.7; }
.verification-status-line code { padding: 1px 5px; border: 1px solid var(--line); background: var(--panel-2); color: var(--text); font-size: .68rem; }
.verification-alert {
  margin: 0 0 14px; padding: 10px 0 10px 14px; border: 0;
  border-left: 4px solid var(--line-strong); background: transparent;
}
.verification-alert.is-failed { border-left-color: var(--signal); background: var(--signal-soft); }
.verification-alert.is-reaudit { border-left-color: var(--ochre); background: var(--ochre-soft); }
.verification-alert h4 { margin: 0 0 5px; font-family: var(--font-mono); font-size: .6rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; }
.verification-alert.is-failed h4 { color: var(--signal); }
.verification-alert.is-reaudit h4 { color: var(--ochre); }
.verification-alert ul { margin: 0; padding-left: 17px; color: var(--text); font-size: .77rem; line-height: 1.65; }
.verification-alert li + li { margin-top: 3px; }
.verification-alert code { color: var(--text); font-size: .68rem; overflow-wrap: anywhere; }
.verify-cards {
  display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0;
  margin: 0 0 14px; border-top: 2px solid var(--ink);
  border-bottom: 1px solid var(--line-strong);
}
.verify-card { min-width: 0; padding: 10px 14px 9px; border: 0; border-left: 1px solid var(--line); background: transparent; }
.verify-card:first-child { border-left: 0; padding-left: 0; }
.verify-label { display: block; color: var(--muted); font-family: var(--font-sans); font-size: .66rem; font-weight: 600; line-height: 1.4; }
.verify-value {
  display: block; margin: 3px 0 2px; color: var(--ink); font-family: var(--font-serif);
  font-size: 1.9rem; font-weight: 500; line-height: 1.05; letter-spacing: -.02em;
  font-variant-numeric: tabular-nums;
}
.verify-detail { display: block; color: var(--faint); font-family: var(--font-mono); font-size: .56rem; line-height: 1.55; }
.verify-card.is-pass .verify-value { color: var(--verify-pass); }
.verify-card.is-fail .verify-value { color: var(--verify-fail); }
.verify-card.is-warn .verify-value { color: var(--verify-warn); }
.verify-card.is-urgent { background: var(--verify-fail-bg); }
.verify-card.is-urgent .verify-value { color: var(--verify-fail); }
.verify-card.is-muted .verify-value { color: var(--faint); }
.verify-coverage {
  margin: 0 0 12px; padding: 10px 0; border: 0;
  border-top: 1px solid var(--line); border-bottom: 1px solid var(--line);
  background: transparent;
}
.verify-coverage-head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 5px 12px; font-size: .73rem; }
.verify-coverage-head strong { color: var(--ink); font-weight: 600; }
.verify-coverage-head > span { color: var(--muted); font-family: var(--font-mono); font-size: .64rem; }
.verify-coverage-tag { color: var(--verify-warn) !important; }
.verify-bar { height: 8px; margin: 7px 0 6px; border: 0; background: var(--panel-3); overflow: hidden; }
.verify-bar span { display: block; height: 100%; background: var(--accent); }
.is-not_run .verify-bar span { background: repeating-linear-gradient(90deg, var(--slate) 0 5px, transparent 5px 9px); }
.is-partial .verify-bar span { background: var(--ochre); }
.is-failed .verify-bar span { background: var(--signal); }
.is-verified .verify-bar span { background: var(--verify-pass); }
.verify-coverage-note {
  margin: 0; display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px;
  color: var(--faint); font-size: .66rem; line-height: 1.65;
}
.round-chip {
  display: inline-block; padding: 0 5px; border: 1px solid var(--line);
  background: transparent; color: var(--muted);
  font-family: var(--font-mono); font-size: .60rem; text-decoration: none;
}
a.round-chip:hover { color: var(--accent); border-color: var(--accent); }
.verify-l2-line {
  margin: 0 0 10px; padding-left: 10px; border-left: 2px solid var(--line);
  color: var(--muted); font-size: .72rem; line-height: 1.65;
}
.verify-l2-line strong { color: var(--ink); font-weight: 650; }
.verify-section { margin-top: 16px; padding-top: 12px; border-top: 1px solid var(--line-strong); }
.verify-failures, .verify-coarse { margin-top: 16px; }
.verify-section > h4 {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 7px;
  margin: 0 0 9px; color: var(--ink); font-family: var(--font-mono);
  font-size: .61rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase;
}
.verify-section > h4 .count {
  display: inline-block; min-width: 18px; padding: 0 5px; border: 1px solid var(--line-strong);
  color: var(--muted); font-weight: 400; text-align: center; letter-spacing: 0;
}
.verify-failure-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 14px; }
.verify-failure {
  padding: 12px 14px 12px 16px; border: 1px solid var(--line);
  border-left: 4px solid var(--line-strong); background: var(--panel);
}
.verify-failure.is-failed { border-left-color: var(--verify-fail); }
.verify-failure.is-warning { border-left-color: var(--verify-warn); }
.verify-failure.is-coarse { border-left-color: var(--line-strong); }
.verify-failure-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; margin-bottom: 7px; }
.exhibit-no {
  color: var(--signal); font-family: var(--font-mono); font-size: .58rem;
  font-weight: 700; letter-spacing: .1em; text-transform: uppercase;
  padding-right: 9px; margin-right: 1px; border-right: 1px solid var(--line-strong);
}
.exhibit-no.is-coarse { color: var(--muted); }
.verify-round-link {
  color: var(--accent-strong); font-family: var(--font-mono);
  font-size: .66rem; font-weight: 600; text-decoration: underline;
  text-underline-offset: 2px; white-space: nowrap;
}
.verify-round-link.is-plain { color: var(--muted); text-decoration: none; }
.verify-badge {
  display: inline-block; padding: 0 6px; border: 1px solid var(--line);
  color: var(--muted); font-family: var(--font-mono); font-size: .55rem;
  line-height: 1.55; white-space: nowrap;
}
.verify-badge.is-failed { color: var(--verify-fail); border-color: var(--verify-fail-line); background: transparent; }
.verify-badge.is-warning { color: var(--verify-warn); border-color: var(--verify-warn-line); background: transparent; }
.verify-badge.is-coarse { color: var(--muted); background: transparent; }
.verify-check-id { color: var(--accent-strong); font-family: var(--font-mono); font-size: .63rem; font-weight: 600; }
.verify-source { color: var(--muted); font-size: .66rem; }
.verify-statement {
  margin: 0 0 8px; color: var(--ink); font-family: var(--font-serif);
  font-size: .99rem; font-weight: 600; line-height: 1.5; overflow-wrap: anywhere;
}
.verify-assertions { list-style: none; margin: 0; padding: 0; display: grid; gap: 0; border-top: 1px solid var(--line); }
.verify-assertion { padding: 9px 0 8px; border: 0; border-bottom: 1px solid var(--line); background: transparent; }
.verify-assertion:last-child { border-bottom: 0; padding-bottom: 0; }
.verify-assertion-head {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 9px;
  color: var(--muted); font-size: .68rem; line-height: 1.5;
}
.verify-assertion-head code { color: var(--ink); font-size: .66rem; }
.verify-path { color: var(--ink); font-size: .66rem; overflow-wrap: anywhere; }
.verify-assertion-head .locator { font-size: .66rem; overflow-wrap: anywhere; }
.verify-field { color: var(--muted); font-size: .65rem; }
.verify-field code { color: var(--ink); }
.verify-assertion-facts { display: flex; flex-wrap: wrap; gap: 4px 18px; margin: 6px 0 0; font-size: .67rem; }
.verify-assertion-facts > div { display: flex; align-items: baseline; gap: 5px; min-width: 0; }
.verify-assertion-facts dt { color: var(--faint); font-family: var(--font-mono); font-size: .53rem; letter-spacing: .06em; text-transform: uppercase; }
.verify-assertion-facts dd { margin: 0; color: var(--ink); font-family: var(--font-mono); font-size: .68rem; overflow-wrap: anywhere; }
.verify-reason { margin: 5px 0 0; color: var(--muted); font-size: .70rem; line-height: 1.6; overflow-wrap: anywhere; }
.verify-ref-line { margin: 0 0 4px; color: var(--muted); font-size: .70rem; line-height: 1.6; overflow-wrap: anywhere; }
.verify-ref-line code { color: var(--ink); font-size: .66rem; }
.verify-error-message { margin: 0; color: var(--text); font-size: .72rem; line-height: 1.6; overflow-wrap: anywhere; }
.verify-meta {
  display: flex; flex-wrap: wrap; gap: 3px 14px; margin-top: 12px;
  padding-top: 9px; border-top: 1px solid var(--line); color: var(--faint);
  font-family: var(--font-mono); font-size: .6rem; line-height: 1.6;
}
.verify-meta code { color: var(--muted); font-size: .6rem; overflow-wrap: anywhere; }

/* ------------------------------------------------------------------
   Attention and direction: ruled marginal columns
   ------------------------------------------------------------------ */
.dashboard-split { display: grid; grid-template-columns: minmax(0, 1.16fr) minmax(0, .84fr); gap: 0; align-items: start; }
.home-attention { padding-right: 30px; border-right: 1px solid var(--line); }
.home-direction { padding-left: 30px; }
.attention-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 0; border-top: 1px solid var(--line); }
.attention-item {
  display: grid; grid-template-columns: 126px minmax(0, 1fr); gap: 12px;
  padding: 12px 0 12px 11px; border: 0; border-bottom: 1px solid var(--line);
  border-left: 3px solid var(--line-strong); background: transparent;
}
.attention-item.severity-critical { border-left-color: var(--verify-fail); }
.attention-item.severity-warning { border-left-color: var(--verify-warn); }
.attention-item.severity-info { border-left-color: var(--accent); }
.attention-side { display: flex; flex-direction: column; gap: 2px; align-items: flex-start; }
.attention-index { color: var(--faint); font-family: var(--font-serif); font-size: 1.3rem; line-height: 1.05; font-style: italic; font-variant-numeric: tabular-nums; }
.attention-badge {
  display: inline-block; padding: 0; border: 0; background: transparent;
  color: var(--muted); font-family: var(--font-sans); font-size: .66rem;
  font-weight: 600; line-height: 1.4; white-space: normal;
}
.severity-critical .attention-badge, .severity-critical .attention-index { color: var(--verify-fail); }
.severity-warning .attention-badge, .severity-warning .attention-index { color: var(--verify-warn); }
.severity-info .attention-badge, .severity-info .attention-index { color: var(--accent); }
.attention-severity { color: var(--faint); font-family: var(--font-mono); font-size: .53rem; letter-spacing: .08em; text-transform: uppercase; }
.attention-main { min-width: 0; }
.attention-text { margin: 0; color: var(--text); font-size: .79rem; line-height: 1.68; overflow-wrap: anywhere; }
.attention-links { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; margin-top: 6px; font-family: var(--font-mono); font-size: .61rem; }
.attention-links a { color: var(--accent-strong); text-decoration: underline; text-underline-offset: 3px; }
.attention-more { margin: 8px 0 0; color: var(--faint); font-size: .66rem; line-height: 1.6; }
.attention-empty { padding: 12px 0; border: 0; border-top: 1px solid var(--line); }
.attention-scope-note {
  margin: 0 0 10px; padding: 7px 0 7px 11px; border-left: 2px solid var(--line-strong);
  color: var(--faint); font-size: .67rem; line-height: 1.62;
}
.direction-disclaimer {
  margin: 0 0 12px; padding: 0 0 0 12px; border-left: 2px solid var(--line-strong);
  background: transparent; color: var(--muted); font-family: var(--font-serif);
  font-size: .8rem; font-style: italic; line-height: 1.68;
}
.direction-block { margin-bottom: 14px; }
.direction-block:last-of-type { margin-bottom: 0; }
.direction-block h4 {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 7px;
  margin: 0 0 0; padding-top: 8px; border-top: 1px solid var(--line-strong);
  color: var(--faint); font-family: var(--font-mono); font-size: .57rem;
  font-weight: 600; letter-spacing: .08em; text-transform: uppercase;
}
.direction-block h4 .count { color: var(--faint); }
.direction-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 0; }
.direction-row { padding: 10px 0; border: 0; border-bottom: 1px solid var(--line); background: transparent; }
.direction-row-head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 4px 12px; }
.direction-row-head strong { color: var(--ink); font-family: var(--font-serif); font-size: .93rem; font-weight: 600; }
.direction-count { color: var(--muted); font-family: var(--font-mono); font-size: .6rem; }
.direction-links { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; margin-top: 4px; color: var(--faint); font-family: var(--font-mono); font-size: .61rem; line-height: 1.65; }
.direction-links > span { display: inline-flex; flex-wrap: wrap; gap: 4px 6px; align-items: baseline; }
.direction-links a { color: var(--accent-strong); text-decoration: underline; text-underline-offset: 3px; }
.direction-link.is-plain { color: var(--muted); text-decoration: none; }
.direction-signals { list-style: none; margin: 0; padding: 0; display: grid; gap: 0; }
.direction-signal {
  padding: 9px 0 9px 12px; border-left: 2px solid var(--accent-line);
  border-bottom: 1px solid var(--line); background: transparent; color: var(--text);
  font-size: .79rem; line-height: 1.65; overflow-wrap: anywhere;
}
.direction-empty { padding: 12px 0; }
.direction-note {
  margin: 10px 0 0; padding-top: 8px; border-top: 1px solid var(--line);
  color: var(--faint); font-size: .63rem; line-height: 1.6;
}

/* ------------------------------------------------------------------
   Monitor change impact / material scope blocks
   ------------------------------------------------------------------ */
.monitor-blocks { margin: 0 0 18px; display: grid; gap: 0; }
.monitor-block {
  padding: 11px 0 12px 14px; border: 0; border-left: 3px solid var(--line-strong);
  border-top: 1px solid var(--line); border-bottom: 1px solid var(--line);
  background: transparent;
}
.monitor-block + .monitor-block { border-top: 0; }
.monitor-block-head {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 12px;
  margin-bottom: 6px;
}
.monitor-block-head h4 {
  margin: 0; color: var(--ink); font-family: var(--font-serif);
  font-size: .92rem; font-weight: 600;
}
.monitor-block-head h4 .micro { margin-left: 7px; font-family: var(--font-mono); }
.monitor-block-head > .micro { margin-left: auto; color: var(--faint); }
.monitor-block-lines {
  margin: 0; padding-left: 16px; display: grid; gap: 3px;
  color: var(--muted); font-size: .73rem; line-height: 1.62;
}
.monitor-block-facts { margin: 5px 0 0; color: var(--muted); font-size: .71rem; line-height: 1.6; }
.monitor-block-links {
  display: flex; flex-wrap: wrap; gap: 4px 14px; margin-top: 6px;
  font-family: var(--font-mono); font-size: .6rem; line-height: 1.7;
}
.monitor-link-group { display: inline-flex; flex-wrap: wrap; align-items: baseline; gap: 4px 6px; }
.monitor-link-group > span:first-child { color: var(--faint); letter-spacing: .06em; }
.monitor-block a { color: var(--accent-strong); text-decoration: underline; text-underline-offset: 3px; }
.monitor-change-details { margin-top: 8px; }
.monitor-change-details > summary {
  cursor: pointer; color: var(--muted); font-family: var(--font-mono);
  font-size: .61rem; list-style: none;
}
.monitor-change-details > summary::-webkit-details-marker { display: none; }
.monitor-change-details > summary::before { content: "+"; margin-right: 6px; color: var(--accent); }
.monitor-change-details[open] > summary::before { content: "−"; }
.monitor-change-group { margin-top: 9px; }
.monitor-change-group h5 {
  margin: 0 0 4px; color: var(--faint); font-family: var(--font-mono);
  font-size: .57rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase;
}
.monitor-change-group h5 .count { margin-left: 4px; color: var(--muted); }
.monitor-change-list { margin: 0; padding: 0; list-style: none; display: grid; gap: 3px; font-size: .69rem; line-height: 1.6; }
.monitor-change-list li { overflow-wrap: anywhere; }
.monitor-change-list code { color: var(--ink); font-size: .64rem; }
.monitor-change-kind {
  display: inline-block; margin: 0 5px; padding: 0 5px; border: 1px solid var(--line);
  color: var(--muted); font-family: var(--font-mono); font-size: .54rem;
}
.monitor-change-reason { color: var(--muted); }
.monitor-change-more { color: var(--faint); font-style: italic; }
.monitor-cats { margin: 7px 0 0; display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 6px; }
.monitor-cats-label { color: var(--faint); font-family: var(--font-mono); font-size: .55rem; letter-spacing: .06em; margin-right: 3px; }
.monitor-chip {
  display: inline-flex; align-items: baseline; gap: 4px; padding: 0 6px;
  border: 1px solid var(--line); color: var(--muted);
  font-family: var(--font-mono); font-size: .57rem;
}
.monitor-chip strong { color: var(--ink); font-weight: 600; }
.monitor-chip small { color: var(--faint); font-size: .5rem; }
.monitor-preview { margin-top: 8px; }

/* ------------------------------------------------------------------
   Research evolution: homepage summary and dossier timelines
   ------------------------------------------------------------------ */
.evo-jump { color: var(--accent-strong); text-decoration: underline; text-underline-offset: 3px; }
.home-evolution .panel-head { flex-wrap: wrap; align-items: flex-start; gap: 2px 12px; }
.home-evolution .panel-kicker { flex-basis: 100%; text-align: left; }
.evo-summary-lines { margin: 0 0 12px; padding: 0; list-style: none; display: grid; gap: 0; border-top: 1px solid var(--line); }
.evo-summary-line {
  display: grid; grid-template-columns: 88px minmax(0, 1fr); gap: 4px 14px;
  padding: 7px 0; border-bottom: 1px solid var(--line); align-items: baseline;
}
.evo-summary-key {
  color: var(--faint); font-family: var(--font-mono); font-size: .56rem;
  font-weight: 600; letter-spacing: .08em; text-transform: uppercase;
}
.evo-summary-text { color: var(--text); font-size: .78rem; line-height: 1.68; overflow-wrap: anywhere; }
.evo-summary-caveat { margin: 9px 0 0; color: var(--faint); font-size: .64rem; line-height: 1.6; }
.evo-metrics {
  display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 0;
  border-top: 2px solid var(--ink); border-bottom: 1px solid var(--line-strong);
  margin: 0 0 14px;
}
.evo-metric { min-width: 0; padding: 9px 11px 8px; border-left: 1px solid var(--line); }
.evo-metric:first-child { border-left: 0; padding-left: 0; }
.evo-metric-value {
  display: block; color: var(--accent); font-family: var(--font-serif);
  font-size: 1.55rem; font-weight: 500; line-height: 1; font-variant-numeric: tabular-nums;
}
.evo-metric-label { display: block; margin-top: 4px; color: var(--ink); font-size: .63rem; font-weight: 600; line-height: 1.35; }
.evo-metric-detail { display: block; margin-top: 2px; color: var(--faint); font-family: var(--font-mono); font-size: .52rem; line-height: 1.5; }
.evolution { display: grid; gap: 0; }
.evo-disclaimer {
  margin: 0 0 4px; padding: 10px 0 10px 13px; border-left: 3px solid var(--signal);
  border-top: 1px solid var(--line); border-bottom: 1px solid var(--line);
  color: var(--muted); font-family: var(--font-serif); font-size: .82rem;
  font-style: italic; line-height: 1.68;
}
.evo-block { padding: 18px 0 18px; border-bottom: 1px solid var(--line-strong); }
.evo-block:last-of-type { border-bottom: 0; }
.evo-block-head {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px;
  margin-bottom: 6px;
}
.evo-block-head h4 {
  margin: 0; color: var(--ink); font-family: var(--font-serif);
  font-size: 1.05rem; font-weight: 600;
}
.evo-block-head h4 .micro { margin-left: 8px; font-family: var(--font-mono); }
.evo-block-kicker { margin-left: auto; color: var(--faint); font-family: var(--font-mono); font-size: .57rem; }
.evo-block-note { margin: 0 0 10px; color: var(--muted); font-size: .72rem; line-height: 1.64; }
.evo-block a { color: var(--accent-strong); text-decoration: underline; text-underline-offset: 3px; }
.evo-block a.claim-round, .evo-block a.direction-link, .evo-block a.evo-link { text-decoration: underline; }
.evo-link { color: var(--accent-strong); font-family: var(--font-mono); font-size: .62rem; margin-right: 8px; }
.evo-pair-row > .claim-round, .evo-event-row > .claim-round { margin-right: 7px; }
.evo-pair-row > .claim-round + .evo-link, .evo-event-row > .claim-round + .evo-link { margin-left: 0; }
.evo-none { color: var(--faint); font-style: italic; }
.evo-bold { color: var(--ink); font-weight: 600; }
.evo-empty { padding: 12px 0; }

/* Convergence series */
.evo-series {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(138px, 1fr));
  gap: 1px; margin: 12px 0 4px; border-top: 2px solid var(--ink);
  border-bottom: 1px solid var(--line-strong); background: transparent;
}
.evo-series-cell {
  min-width: 0; padding: 9px 11px 9px; border: 0;
  border-top: 1px solid var(--line); border-left: 1px solid var(--line);
  background: transparent;
}
.evo-series-cell.is-quiet { background: var(--panel-2); }
.evo-series-round {
  display: inline-block; color: var(--accent-strong); font-family: var(--font-mono);
  font-size: .66rem; font-weight: 700; text-decoration: none;
}
a.evo-series-round:hover { text-decoration: underline; }
.evo-series-title {
  display: block; margin: 2px 0 5px; color: var(--ink); font-family: var(--font-serif);
  font-size: .76rem; font-weight: 600; line-height: 1.38; overflow-wrap: anywhere;
}
.evo-series-marks { display: grid; grid-template-columns: 1fr 1fr; gap: 1px 8px; margin: 0; }
.evo-mark { display: flex; align-items: baseline; justify-content: space-between; gap: 4px; }
.evo-mark dt { color: var(--faint); font-family: var(--font-mono); font-size: .5rem; letter-spacing: .03em; }
.evo-mark dd { margin: 0; color: var(--ink); font-family: var(--font-mono); font-size: .64rem; font-weight: 600; font-variant-numeric: tabular-nums; }
.evo-mark.is-zero dd { color: var(--faint); font-weight: 400; }
.evo-drill { margin-top: 9px; border-top: 1px solid var(--line); padding-top: 7px; }
.evo-drill > summary {
  cursor: pointer; color: var(--muted); font-family: var(--font-mono);
  font-size: .61rem; list-style: none;
}
.evo-drill > summary::-webkit-details-marker { display: none; }
.evo-drill > summary::before { content: "+"; margin-right: 6px; color: var(--accent); }
.evo-drill[open] > summary::before { content: "−"; }
.evo-drill-note { margin: 6px 0 0; color: var(--faint); font-size: .64rem; line-height: 1.6; }
.evo-id-list, .evo-event-list, .evo-pair-list, .evo-definition-list, .evo-goal-list,
.evo-candidate-list, .evo-thread-list, .evo-alternatives, .evo-note-list, .evo-caveat-list {
  margin: 6px 0 0; padding: 0; list-style: none;
}
.evo-id-list li, .evo-event-list li, .evo-pair-list li { padding: 5px 0; border-bottom: 1px solid var(--line); }
.evo-id-list li:last-child, .evo-event-list li:last-child, .evo-pair-list li:last-child { border-bottom: 0; }
.evo-id-row, .evo-event-row { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; font-size: .72rem; line-height: 1.6; }
.evo-id-evidence {
  display: inline-block; padding: 0 5px; border: 1px solid var(--line);
  color: var(--muted); font-family: var(--font-mono); font-size: .55rem;
}
.evo-id-meta { color: var(--faint); font-family: var(--font-mono); font-size: .58rem; }
.evo-event-change {
  color: var(--muted); font-family: var(--font-mono); font-size: .57rem;
  padding: 0 5px; border: 1px solid var(--line);
}
.evo-event-transition { color: var(--text); font-family: var(--font-mono); font-size: .62rem; }
.evo-event-meta { color: var(--faint); font-family: var(--font-mono); font-size: .56rem; }
.evo-dormant-line { margin: 8px 0 0; color: var(--muted); font-size: .67rem; line-height: 1.6; }
.evo-definition-list { margin-top: 6px; display: grid; gap: 5px; font-size: .68rem; line-height: 1.6; color: var(--muted); }
.evo-definition-list strong { margin-right: 7px; color: var(--ink); font-family: var(--font-mono); font-size: .58rem; }

/* Claim timelines */
.evo-claim-list { display: grid; gap: 0; border-top: 1px solid var(--line-strong); }
.evo-claim { border: 0; border-bottom: 1px solid var(--line); background: transparent; }
.evo-claim > summary { list-style: none; }
.evo-claim > summary::-webkit-details-marker { display: none; }
.evo-claim-head {
  display: grid; grid-template-columns: 86px minmax(0, 1fr) auto 16px;
  gap: 4px 11px; align-items: start; padding: 12px 0 11px; cursor: pointer;
}
.evo-claim-head:hover .evo-claim-statement { color: var(--accent-strong); }
.evo-claim-head:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.evo-claim-head::after { content: "+"; color: var(--accent); font-family: var(--font-mono); font-size: .72rem; line-height: 1.9; text-align: right; }
.evo-claim[open] > .evo-claim-head::after { content: "−"; }
.evo-claim-id {
  padding-top: 3px; color: var(--accent); font-family: var(--font-mono);
  font-size: .63rem; font-weight: 600; letter-spacing: .03em; white-space: nowrap;
}
.evo-claim-heading { min-width: 0; }
.evo-claim-statement {
  display: block; color: var(--ink); font-family: var(--font-serif);
  font-size: .92rem; font-weight: 600; line-height: 1.42; overflow-wrap: anywhere;
}
.evo-claim-meta { display: block; margin-top: 4px; color: var(--faint); font-family: var(--font-mono); font-size: .56rem; line-height: 1.6; }
.evo-claim-head .claim-pills { justify-content: flex-end; max-width: 300px; }
.evo-claim-body { padding: 0 0 14px 97px; border-top: 1px solid var(--line); }
.evo-dormant-note { margin: 8px 0 8px; color: var(--muted); font-size: .68rem; line-height: 1.6; }
.evo-timeline { list-style: none; margin: 0; padding: 0; display: grid; gap: 0; }
.evo-change { padding: 10px 0 11px; border-bottom: 1px solid var(--line); }
.evo-change:last-child { border-bottom: 0; padding-bottom: 0; }
.evo-change-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 9px; margin-bottom: 5px; }
.evo-change-title { color: var(--muted); font-family: var(--font-serif); font-size: .78rem; line-height: 1.4; }
.evo-change-refs { margin-left: auto; color: var(--faint); font-family: var(--font-mono); font-size: .53rem; }
.evo-state-grid { display: grid; gap: 2px; margin: 0 0 4px; }
.evo-state-row { display: grid; grid-template-columns: 60px minmax(0, 1fr); gap: 4px 8px; align-items: baseline; font-size: .69rem; line-height: 1.52; }
.evo-state-row dt { color: var(--faint); font-family: var(--font-mono); font-size: .53rem; letter-spacing: .05em; text-transform: uppercase; }
.evo-state-row dd { margin: 0; display: flex; flex-wrap: wrap; align-items: baseline; gap: 3px 6px; overflow-wrap: anywhere; }
.evo-state-before { color: var(--muted); }
.evo-state-arrow { color: var(--faint); }
.evo-state-after { color: var(--ink); font-weight: 600; }
.evo-state-row.is-same dd { color: var(--faint); }
.evo-state-row.is-same .evo-state-after { color: var(--faint); font-weight: 400; }
.evo-change-note { margin: 4px 0 0; color: var(--text); font-size: .71rem; line-height: 1.6; overflow-wrap: anywhere; }

/* Thread evolution */
.evo-thread-list { border-top: 1px solid var(--line-strong); }
.evo-thread-item { border-bottom: 1px solid var(--line); }
.evo-thread > summary { list-style: none; }
.evo-thread > summary::-webkit-details-marker { display: none; }
.evo-thread-head {
  display: grid; grid-template-columns: minmax(0, 1fr) auto 16px;
  gap: 3px 12px; align-items: baseline; padding: 10px 0 9px; cursor: pointer;
}
.evo-thread-head::after { content: "+"; color: var(--accent); font-family: var(--font-mono); font-size: .72rem; text-align: right; }
.evo-thread[open] > .evo-thread-head::after { content: "−"; }
.evo-thread-name { color: var(--ink); font-family: var(--font-serif); font-size: .9rem; font-weight: 600; overflow-wrap: anywhere; }
.evo-thread-meta { grid-column: 1 / 2; color: var(--faint); font-family: var(--font-mono); font-size: .56rem; line-height: 1.55; }
.evo-thread-counts { grid-column: 2 / 3; grid-row: 1 / 3; align-self: center; color: var(--muted); font-family: var(--font-mono); font-size: .56rem; text-align: right; white-space: nowrap; }
.evo-thread-body { padding: 0 0 10px; border-top: 1px solid var(--line); }
.evo-line { margin: 7px 0 0; color: var(--text); font-size: .71rem; line-height: 1.65; overflow-wrap: anywhere; }
.evo-line > span:first-child {
  display: inline-block; min-width: 86px; margin-right: 7px; color: var(--faint);
  font-family: var(--font-mono); font-size: .54rem; letter-spacing: .05em; text-transform: uppercase;
}
.evo-thread-claim { display: inline-flex; flex-wrap: wrap; align-items: baseline; gap: 3px 5px; margin-right: 8px; }
.evo-cooccurrence { display: inline-block; margin-right: 9px; }
.evo-inline-note { display: inline-block; margin-left: 9px; color: var(--faint); font-size: .62rem; font-style: italic; }
.evo-pair-row { font-size: .7rem; line-height: 1.6; overflow-wrap: anywhere; }
.evo-pair-row .change-note, .evo-pair-row .evo-change-note { display: block; margin: 2px 0 0; color: var(--muted); }

/* Goal association */
.evo-unavailable {
  margin: 0 0 12px; padding: 10px 0 10px 13px; border-left: 3px solid var(--ochre);
  background: var(--ochre-soft); color: var(--text);
}
.evo-unavailable strong { display: block; margin-bottom: 3px; color: var(--ochre); font-family: var(--font-serif); font-size: .85rem; }
.evo-unavailable p { margin: 0; font-size: .72rem; line-height: 1.64; }
.evo-review-note { margin: 0 0 8px; color: var(--ochre); font-size: .68rem; line-height: 1.6; }
.evo-note-list { margin: 6px 0 0; display: grid; gap: 4px; font-size: .68rem; line-height: 1.6; color: var(--muted); }
.evo-note-list li { padding-left: 11px; border-left: 2px solid var(--line); }
.evo-goal-summary { margin: 9px 0 8px; padding: 8px 0 8px 11px; border-left: 2px solid var(--line-strong); color: var(--text); font-size: .72rem; line-height: 1.66; overflow-wrap: anywhere; }
.evo-goal-list { display: grid; gap: 0; border-top: 1px solid var(--line); }
.evo-goal { padding: 9px 0 10px; border-bottom: 1px solid var(--line); }
.evo-goal-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 8px; margin-bottom: 4px; }
.evo-goal-head strong { color: var(--ink); font-family: var(--font-serif); font-size: .86rem; font-weight: 600; }
.evo-goal-tag {
  display: inline-block; padding: 0 6px; border: 1px solid var(--line);
  color: var(--muted); font-family: var(--font-mono); font-size: .54rem; white-space: nowrap;
}
.evo-goal-tag.is-direct { color: var(--accent-strong); border-color: var(--accent-line); }
.evo-goal-line { margin: 3px 0 0; color: var(--text); font-size: .71rem; line-height: 1.62; overflow-wrap: anywhere; }
.evo-goal-line > span:first-child {
  display: inline-block; min-width: 62px; margin-right: 7px; color: var(--faint);
  font-family: var(--font-mono); font-size: .54rem; letter-spacing: .05em; text-transform: uppercase;
}
.evo-split-list { margin: 6px 0 0; padding: 0; list-style: none; display: grid; gap: 0; }
.evo-split-row {
  display: grid; grid-template-columns: 56px minmax(0, 1fr) auto;
  gap: 3px 10px; align-items: baseline; padding: 5px 0; border-bottom: 1px solid var(--line);
  font-size: .69rem; line-height: 1.55;
}
.evo-split-row:last-child { border-bottom: 0; }
.evo-split-title { color: var(--muted); font-family: var(--font-serif); overflow-wrap: anywhere; }
.evo-split-counts { color: var(--faint); font-family: var(--font-mono); font-size: .56rem; white-space: nowrap; }
.evo-split-quiet { grid-column: 2 / 4; color: var(--ochre); font-family: var(--font-mono); font-size: .54rem; }

/* Repetition candidates */
.evo-candidate-list { border-top: 1px solid var(--line); }
.evo-candidate { padding: 9px 0 10px; border-bottom: 1px solid var(--line); }
.evo-candidate-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 9px; }
.evo-candidate-title { color: var(--ink); font-family: var(--font-serif); font-size: .86rem; font-weight: 600; }
.evo-candidate-tags { display: inline-flex; flex-wrap: wrap; gap: 4px; margin-left: auto; }
.evo-candidate-tag {
  display: inline-block; padding: 0 6px; border: 1px solid var(--line);
  color: var(--muted); font-family: var(--font-mono); font-size: .53rem; white-space: nowrap;
}
.evo-candidate-meta { margin: 4px 0 0; color: var(--faint); font-family: var(--font-mono); font-size: .57rem; line-height: 1.6; overflow-wrap: anywhere; }
.evo-candidate-note { margin: 4px 0 0; color: var(--text); font-size: .71rem; line-height: 1.62; }
.evo-caveat-box {
  margin: 12px 0 0; padding: 11px 0 11px 13px; border: 0; border-left: 3px solid var(--line-strong);
  border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); background: var(--panel-2);
}
.evo-caveat-box h5 {
  margin: 0 0 6px; color: var(--muted); font-family: var(--font-mono);
  font-size: .57rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase;
}
.evo-alternatives { margin: 0 0 7px; padding-left: 16px; list-style: disc; display: grid; gap: 2px; }
.evo-alternatives li { color: var(--text); font-size: .70rem; line-height: 1.58; }
.evo-nonjudgment { margin: 0 0 5px; color: var(--text); font-family: var(--font-serif); font-size: .74rem; font-style: italic; line-height: 1.62; }
.evo-caveat-list { display: grid; gap: 3px; font-size: .65rem; line-height: 1.58; color: var(--muted); }
.evo-caveat-list li { padding-left: 10px; border-left: 2px solid var(--line); }
.evo-foot-note { margin: 14px 0 0; color: var(--faint); font-size: .63rem; line-height: 1.6; }

/* ------------------------------------------------------------------
   Responsive: the sheet loses its desk, columns fold into one ribbon
   ------------------------------------------------------------------ */
@media (max-width: 1400px) {
  .topbar-inner, .app-shell { max-width: 100%; border-left: 0; border-right: 0; }
  .topbar { border-bottom: 1px solid var(--line-strong); }
}
@media (max-width: 1100px) {
  .app-shell { display: block; padding: 0 22px 52px; min-height: 0; }
  .topbar-inner { padding: 0 22px; }
  .sidebar { position: static; padding-top: 0; margin-top: 14px; }
  .toc-title { display: none; }
  .toc { display: flex; gap: 0 18px; overflow-x: auto; border-left: 0; border-bottom: 1px solid var(--line-strong); }
  .toc-link {
    flex: none; display: inline-flex; gap: 5px; align-items: baseline; margin-left: 0;
    padding: 7px 0 8px; border-left: 0; border-bottom: 2px solid transparent; white-space: nowrap;
  }
  .toc-link.is-active { border-bottom-color: var(--accent); border-left-color: transparent; }
  .toc-en { display: none; }
  .sidebar-foot { display: none; }
  .main { padding-top: 24px; }
}
@media (max-width: 900px) {
  .topbar-context { display: none; }
  .hero { grid-template-columns: 1fr; gap: 26px; }
  .snapshot-card { max-width: 430px; }
  .layout, .effects-grid, .protocol-grid { grid-template-columns: 1fr; gap: 26px; }
  .section { margin-top: 54px; }
  .section-head { grid-template-columns: 1fr; gap: 8px; }
  .section-title { grid-template-columns: 72px minmax(0, 1fr); gap: 14px; }
  .section-note { max-width: none; padding-left: 0; border-left: 0; }
  .dashboard-split { grid-template-columns: 1fr; }
  .home-attention { padding-right: 0; border-right: 0; }
  .home-direction { padding-left: 0; }
  .change-points { grid-template-columns: 1fr; }
  .change-point, .change-point:first-child { padding: 10px 0; border-left: 0; border-top: 1px solid var(--line); }
  .change-point:first-child { border-top: 0; }
  .stat-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .stat-card:nth-child(4) { border-left: 0; padding-left: 0; }
  .verify-cards { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .verify-card:nth-child(3) { border-left: 0; padding-left: 0; }
  .recent-item { grid-template-columns: 32px minmax(0, 1fr) auto 126px; }
  .recent-claims { grid-column: auto; }
  .evo-metrics { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .evo-metric:nth-child(4) { border-left: 0; padding-left: 0; }
  .evo-metric:nth-child(n + 4) { border-top: 1px solid var(--line); }
}
@media (max-width: 680px) {
  .topbar-inner { height: 56px; padding: 0 14px; gap: 10px; }
  .topbar-chip { display: none; }
  .brand-name { font-size: 1.16rem; }
  .review-badge { padding: 2px 6px; font-size: .55rem; }
  .theme-toggle { padding: 3px 6px; }
  .theme-label { display: none; }
  .app-shell { padding: 0 15px 42px; }
  .main { padding-top: 20px; }
  h1 { font-size: 2.32rem; }
  .lede { font-size: .98rem; }
  .status-callout { font-size: .75rem; }
  .snapshot-card { max-width: none; }
  .snapshot-number { font-size: 4.2rem; }
  .card, .panel, .home-dashboard .panel { padding: 16px 0; }
  .home-dashboard .verification-panel { padding: 15px 13px 14px; }
  .section h2 { font-size: 1.56rem; }
  .section-title { grid-template-columns: 62px minmax(0, 1fr); gap: 10px; }
  .section-number { font-size: 2.9rem; }
  .research-abstract { padding: 13px 0 13px 16px; }
  .abstract-text { font-size: 1.07rem; line-height: 1.78; }
  .abstract-stamp { white-space: normal; }
  .stat-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .stat-card { padding: 10px 11px 9px; }
  .stat-card:nth-child(odd) { border-left: 0; padding-left: 0; }
  .stat-card:nth-child(4) { border-left: 1px solid var(--line); padding-left: 11px; }
  .stat-value { font-size: 1.85rem; }
  .recent-item { grid-template-columns: 30px minmax(0, 1fr); gap: 3px 10px; }
  .recent-effect { grid-column: 2; line-height: 1.6; white-space: normal; }
  .recent-claims { grid-column: 2; text-align: left; }
  .verification-head { flex-wrap: wrap; gap: 12px; }
  .verification-badge { padding: 6px 12px 5px; }
  .verification-badge .stamp-label { font-size: .9rem; }
  .verification-status { padding: 10px 0 10px 11px; }
  .verification-status-label { font-size: 1.28rem; }
  .verify-cards { grid-template-columns: 1fr 1fr; }
  .verify-card { padding: 9px 10px 8px; }
  .verify-card:nth-child(3) { border-left: 0; padding-left: 0; }
  .verify-value { font-size: 1.6rem; }
  .verify-failure { padding: 10px 10px 10px 12px; }
  .attention-item { grid-template-columns: 1fr; gap: 5px; padding-left: 10px; }
  .attention-side { flex-direction: row; align-items: baseline; gap: 7px; }
  .attention-index { font-size: 1.05rem; }
  .round-card > summary { grid-template-columns: 38px minmax(0, 1fr) auto 14px; gap: 8px; padding: 12px 12px; }
  .round-seq { font-size: 1.55rem; }
  .round-title { font-size: 1rem; }
  .pill { grid-column: 2; justify-self: start; }
  .round-body { padding: 0 12px 15px; }
  .round-facts { grid-template-columns: 1fr; gap: 10px; }
  .claim-head { grid-template-columns: 74px minmax(0, 1fr); gap: 4px 9px; padding: 13px 0 12px; }
  .claim-id { white-space: normal; overflow-wrap: anywhere; }
  .claim-pills { grid-column: 2; justify-content: flex-start; max-width: none; }
  .claim-body { padding: 0 0 14px 0; }
  .claim-diff-label { flex-basis: 100%; }
  .thread-claim-row { grid-template-columns: 1fr; gap: 3px; }
  .thread-claim-links a { margin-left: 0; margin-right: 8px; }
  .blind-metrics { grid-template-columns: 1fr 1fr; gap: 12px 0; }
  .blind-metric:nth-child(3) { padding-left: 0; border-left: 0; }
  .blind-pair { grid-template-columns: 1fr; }
  .blind-side + .blind-side { border-left: 0; border-top: 1px solid var(--line); }
  .blind-badges { margin-left: 0; }
  .filter-row { flex-wrap: nowrap; overflow-x: auto; padding-bottom: 2px; }
  .ledger-controls { align-items: flex-start; }
  .ledger-tools { flex-wrap: wrap; }
  .search-box { flex: 1 1 100%; min-width: 0; }
  .home-head { flex-wrap: wrap; gap: 6px 12px; }
  .home-headline { text-align: left; max-width: none; }
  .abstract-label-en { display: none; }
  .overview-copy p { font-size: .84rem; }
  .direction-row-head { flex-direction: column; gap: 2px; }
  .evo-summary-line { grid-template-columns: 1fr; gap: 2px; }
  .evo-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .evo-metric { padding: 9px 10px 8px; border-left: 1px solid var(--line); border-top: 1px solid var(--line); }
  .evo-metric:nth-child(odd) { border-left: 0; padding-left: 0; }
  .evo-metric:nth-child(even) { border-left: 1px solid var(--line); padding-left: 10px; }
  .evo-metric:nth-child(-n + 2) { border-top: 0; }
  .evo-block-head { align-items: baseline; }
  .evo-block-kicker { flex-basis: 100%; margin-left: 0; }
  .evo-series { grid-template-columns: repeat(auto-fit, minmax(126px, 1fr)); }
  .evo-series-cell { padding: 8px 9px; }
  .evo-claim-head { grid-template-columns: minmax(0, 1fr) auto 16px; gap: 3px 9px; }
  .evo-claim-id { grid-column: 1 / 2; grid-row: 1; }
  .evo-claim-head .claim-pills { grid-column: 2 / 3; grid-row: 1; max-width: 190px; }
  .evo-claim-heading { grid-column: 1 / 4; grid-row: 2; }
  .evo-claim-head::after { grid-column: 3 / 4; grid-row: 1; }
  .evo-claim-body { padding-left: 0; }
  .evo-state-row { grid-template-columns: 56px minmax(0, 1fr); }
  .evo-thread-head { grid-template-columns: minmax(0, 1fr) 16px; gap: 2px 8px; }
  .evo-thread-head::after { grid-column: 2 / 3; grid-row: 1; }
  .evo-thread-name { grid-column: 1 / 2; grid-row: 1; }
  .evo-thread-meta { grid-column: 1 / 2; grid-row: 2; }
  .evo-thread-counts { grid-column: 1 / 2; grid-row: 3; text-align: left; white-space: normal; }
  .evo-split-row { grid-template-columns: 50px minmax(0, 1fr); gap: 2px 8px; }
  .evo-split-counts { grid-column: 1 / 3; white-space: normal; }
  .evo-split-quiet { grid-column: 1 / 3; }
  .evo-candidate-tags { margin-left: 0; }
  .evo-change-refs { margin-left: 0; }
  .evo-line > span:first-child { min-width: 0; margin-right: 6px; }
  .evo-goal-line > span:first-child { min-width: 0; margin-right: 6px; }
  .monitor-block-head > .micro { flex-basis: 100%; margin-left: 0; }
  .monitor-block { padding-left: 10px; }
  footer { margin-top: 46px; }
}
@media (max-width: 420px) {
  .topbar-actions { gap: 6px; }
  h1 { font-size: 2.08rem; }
  .eyebrow-row .chip + .chip { margin-left: 6px; padding-left: 7px; }
  .stat-grid { grid-template-columns: 1fr 1fr; }
  .verify-cards { grid-template-columns: 1fr 1fr; }
  .change-point { padding: 10px 0; }
}
@media print {
  @page { size: A4; margin: 14mm 12mm; }
  :root, :root[data-theme="dark"] {
    color-scheme: light;
    --desk: #ffffff;
    --bg: #ffffff;
    --paper: #ffffff;
    --panel: #ffffff;
    --panel-2: #f8f8f5;
    --panel-3: #eef0ec;
    --line: #d5dad5;
    --line-strong: #89948d;
    --rule: #bfc7c1;
    --ink: #000000;
    --text: #141a1d;
    --text-strong: #000000;
    --muted: #46525a;
    --faint: #66727a;
    --accent: #1d3f74;
    --accent-strong: #122c55;
    --accent-ink: #ffffff;
    --accent-soft: #eef2f8;
    --accent-line: #b6c3d8;
    --signal: #ad321b;
    --signal-strong: #8c2511;
    --signal-ink: #ffffff;
    --signal-soft: #faf0ec;
    --signal-line: #d4a191;
    --ochre: #7e5b12;
    --ochre-soft: #f8f2e4;
    --ochre-line: #d2bd8c;
    --slate: #4e5a62;
    --slate-soft: #f0f2f0;
    --slate-line: #b7c0bc;
    --review-draft: #7e5b12;
    --review-draft-bg: #f8f2e4;
    --review-draft-line: #d2bd8c;
    --review-human: #1f5642;
    --review-human-bg: #ecf3ef;
    --review-human-line: #a4beb1;
    --deepen: #1f5642;
    --correct: #ad321b;
    --expand: #1d3f74;
    --maintain: #515c63;
    --spin: #7e5b12;
    --unclear: #4d3f6c;
    --soft-deepen: #ecf3ef;
    --soft-correct: #faf0ec;
    --soft-expand: #eef2f8;
    --soft-maintain: #f0f2f0;
    --soft-spin: #f8f2e4;
    --soft-unclear: #f0eef5;
    --verify-pass: #1d3f74;
    --verify-pass-line: #aab9cf;
    --verify-pass-bg: #eef2f8;
    --verify-fail: #ad321b;
    --verify-fail-line: #d4a191;
    --verify-fail-bg: #faf0ec;
    --verify-warn: #7e5b12;
    --verify-warn-line: #d2bd8c;
    --verify-warn-bg: #f8f2e4;
  }
  html, body { background: #ffffff; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  html { scroll-padding-top: 0; }
  .topbar, .sidebar, .theme-toggle, .skip-link, .ledger-controls, .ledger-status, .ledger-empty, .round-sources { display: none !important; }
  .app-shell { display: block; max-width: none; padding: 0; border: 0; background: #ffffff; }
  .main { padding-top: 0; }
  .hero { display: block; padding-top: 0; }
  .snapshot-card { max-width: none; margin-top: 16px; break-inside: avoid; }
  .section { margin-top: 30px; }
  .layout { grid-template-columns: minmax(0, 1.1fr) minmax(0, .9fr); gap: 26px; }
  .effects-grid { grid-template-columns: minmax(0, 1.12fr) minmax(0, .88fr); gap: 26px; }
  .protocol-grid { grid-template-columns: 1.1fr 1fr; gap: 22px; }
  .section-head, .panel-head { break-after: avoid; break-inside: avoid; }
  .section-head { margin-bottom: 12px; }
  .card, .panel, .protocol-panel, .round-card, .snapshot-card, .matrix-scroll { box-shadow: none; break-inside: avoid; }
  .claim-card, .thread-claims, .blind-summary, .blind-card { break-inside: avoid; }
  .home-dashboard { gap: 0; margin-top: 18px; }
  .home-dashboard .panel, .home-dashboard .verification-panel { padding: 14px 16px; box-shadow: none; break-inside: auto; }
  .home-overview { padding: 14px 0; }
  .dashboard-split { grid-template-columns: 1fr; gap: 0; }
  .home-attention { padding-right: 0; border-right: 0; }
  .home-direction { padding-left: 0; }
  .stat-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .stat-card:nth-child(3n + 1) { border-left: 0; padding-left: 0; }
  .stat-grid { break-inside: avoid; }
  .verify-cards { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .change-points { grid-template-columns: 1fr; }
  .change-point, .change-point:first-child { padding: 8px 0; border-left: 0; border-top: 1px solid var(--line); }
  .change-point:first-child { border-top: 0; }
  .recent-item, .verify-failure, .verify-assertion, .attention-item,
  .direction-row, .direction-signal, .stat-card, .verify-card, .change-point,
  .evo-claim, .evo-change, .evo-thread-item, .evo-candidate, .evo-goal,
  .evo-series-cell, .evo-metric, .evo-pair-row, .monitor-block { break-inside: avoid; }
  .evo-block { break-inside: auto; }
  .evo-claim-head, .evo-thread-head, .evo-candidate-head { cursor: default; }
  .evo-claim-head::after, .evo-thread-head::after,
  .evo-drill > summary::before, .monitor-change-details > summary::before { display: none; }
  .verification-panel { break-inside: auto; }
  .research-abstract { break-inside: auto; }
  .claim-head { cursor: default; }
  .round-card { break-inside: avoid-page; }
  .round-card[hidden] { display: block !important; }
  .round-card > summary::after, .protocol-panel > summary::after, .round-sources > summary::before { display: none; }
  .round-card > summary { cursor: default; }
  .thread-matrix { min-width: 0; width: 100%; table-layout: fixed; }
  .thread-matrix .thread-head { width: 150px; }
  .thread-matrix td { width: auto; }
  .matrix-scroll { overflow: visible; contain: none; }
  a { text-decoration: none; color: inherit; }
  .change-link, .recent-id, .claim-round, .blind-round, .attention-links a,
  .direction-links a, .verify-round-link { text-decoration: none; }
}
"""
