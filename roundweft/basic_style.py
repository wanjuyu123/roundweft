"""Stylesheet for the Basic-mode mechanical observation report.

Basic is the same printed-paper family as the Roundweft audit offprint
(cool paper, near-black ink, serif display, folio numerals, hairline rules)
but its own product: a field ledger of measured differences.  It uses an
instrument-green accent for structure and a rust signal only for large
numeric table movements.  No external fonts, images or scripts are loaded;
the report is a single offline HTML file.
"""

CSS = r"""
:root {
  color-scheme: light;
  --desk: #dfe3de;
  --paper: #fbfbf7;
  --paper-tint: #f4f5f0;
  --panel: #f7f8f4;
  --line: #d2d7d2;
  --line-strong: #919b95;
  --ink: #101518;
  --text: #1d2428;
  --muted: #56616a;
  --faint: #7a858d;
  --basic: #1e5a52;
  --basic-strong: #123f39;
  --basic-ink: #f7fbf9;
  --basic-soft: #eaf1ee;
  --basic-line: #a9c1bb;
  --signal: #a84328;
  --signal-strong: #7f2f1b;
  --signal-soft: #faeee8;
  --signal-line: #ddb3a2;
  --ochre: #7e5b12;
  --ochre-soft: #f8f2e4;
  --ochre-line: #d2bd8c;
  --font-sans: "Segoe UI", "Noto Sans SC", "Microsoft YaHei", "PingFang SC", system-ui, sans-serif;
  --font-serif: "Iowan Old Style", "Palatino Linotype", "Book Antiqua", Palatino, Georgia, "Noto Serif SC", "Source Han Serif SC", "Songti SC", "SimSun", serif;
  --font-mono: "Cascadia Mono", "IBM Plex Mono", Consolas, ui-monospace, SFMono-Regular, monospace;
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
code, .mono, .micro { font-family: var(--font-mono); }
::selection { background: var(--basic); color: var(--basic-ink); }
:focus-visible { outline: 2px solid var(--basic); outline-offset: 2px; }
.sr-only {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0;
}
.skip-link {
  position: absolute; left: 16px; top: -70px; z-index: 100; padding: 9px 13px;
  background: var(--ink); color: var(--paper); text-decoration: none;
  font-weight: 650;
}
.skip-link:focus { top: 12px; }

/* ------------------------------------------------------------------
   Masthead: running head for the Basic ledger
   ------------------------------------------------------------------ */
.topbar {
  position: sticky; top: 0; z-index: 50;
  background: var(--desk);
  border-bottom: 1px solid var(--line-strong);
}
.topbar-inner {
  max-width: 1320px; height: 62px; margin: 0 auto; padding: 0 40px;
  display: flex; align-items: center; gap: 14px;
  background: var(--paper);
  border-left: 1px solid var(--line);
  border-right: 1px solid var(--line);
}
.brand { display: inline-flex; align-items: center; gap: 10px; text-decoration: none; flex: none; }
.brand-name {
  color: var(--ink); font-family: var(--font-serif); font-size: 1.24rem;
  font-weight: 600; letter-spacing: -.02em;
}
.brand-mode {
  display: inline-flex; align-items: center; padding: 1px 7px;
  border: 1px solid var(--basic-line); color: var(--basic-strong);
  font-family: var(--font-mono); font-size: .55rem; letter-spacing: .12em;
  text-transform: uppercase; background: var(--basic-soft);
}
.topbar-context {
  color: var(--faint); font-family: var(--font-serif); font-style: italic;
  font-size: .82rem; border-left: 1px solid var(--line); padding-left: 14px;
}
.topbar-actions { margin-left: auto; display: flex; align-items: center; gap: 8px; }
.boundary-badge {
  display: inline-flex; align-items: center; gap: 6px; padding: 2px 8px;
  border: 1px solid var(--basic-line); color: var(--basic-strong);
  font-family: var(--font-mono); font-size: .55rem; letter-spacing: .03em;
  white-space: nowrap; background: var(--basic-soft);
}
.boundary-dot { width: 5px; height: 5px; background: currentColor; }
.topbar-chip {
  padding: 2px 8px; border: 1px solid var(--line); color: var(--muted);
  font-family: var(--font-mono); font-size: .55rem; letter-spacing: .06em;
  white-space: nowrap;
}

/* ------------------------------------------------------------------
   Paper sheet and contents rail
   ------------------------------------------------------------------ */
.app-shell {
  display: grid; grid-template-columns: 212px minmax(0, 1fr); gap: 46px;
  max-width: 1320px; margin: 0 auto; padding: 0 40px 64px;
  background: var(--paper);
  border-left: 1px solid var(--line);
  border-right: 1px solid var(--line);
  min-height: calc(100vh - 62px);
}
.sidebar { position: sticky; top: 86px; align-self: start; padding-top: 44px; }
.toc-title {
  margin: 0 0 8px; padding-bottom: 6px; border-bottom: 2px solid var(--ink);
  color: var(--ink); font-family: var(--font-mono); font-size: .58rem;
  font-weight: 600; letter-spacing: .14em; text-transform: uppercase;
}
.toc { display: grid; }
.toc-link {
  display: grid; grid-template-columns: 26px minmax(0, 1fr); gap: 0 6px;
  align-items: baseline; margin: 0 0 0 -10px; padding: 8px 0 9px 8px;
  border-left: 2px solid transparent; border-bottom: 1px solid var(--line);
  color: var(--muted); text-decoration: none; font-size: .8rem;
}
.toc-link:hover { color: var(--ink); border-left-color: var(--line-strong); }
.toc-link:focus-visible { outline: 2px solid var(--basic); outline-offset: -2px; }
.toc-num {
  color: var(--faint); font-family: var(--font-serif); font-size: .8rem;
  font-style: italic; font-variant-numeric: tabular-nums;
}
.toc-cn { font-family: var(--font-serif); font-weight: 600; font-size: .86rem; }
.toc-en {
  grid-column: 2; color: var(--faint); font-family: var(--font-mono);
  font-size: .5rem; letter-spacing: .08em; text-transform: uppercase;
}
.sidebar-foot {
  margin-top: 28px; padding-top: 12px; border-top: 1px solid var(--line-strong);
  color: var(--faint); font-family: var(--font-serif); font-size: .76rem;
  font-style: italic; line-height: 1.6;
}
.sidebar-foot strong {
  display: block; margin-bottom: 4px; color: var(--muted);
  font-family: var(--font-mono); font-size: .54rem; font-style: normal;
  font-weight: 600; letter-spacing: .12em; text-transform: uppercase;
}
.main { min-width: 0; padding-top: 44px; }

/* ------------------------------------------------------------------
   Cover: title block, boundary callout, observation record
   ------------------------------------------------------------------ */
.hero {
  display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 52px;
  align-items: start; padding-bottom: 34px;
}
.hero-copy { min-width: 0; }
.eyebrow-row { display: flex; flex-wrap: wrap; align-items: center; margin-bottom: 20px; }
.chip {
  display: inline-flex; align-items: center; padding: 1px 10px 1px 0;
  color: var(--muted); font-family: var(--font-mono); font-size: .58rem;
  letter-spacing: .09em; text-transform: uppercase; white-space: nowrap;
}
.chip + .chip { margin-left: 9px; padding-left: 10px; border-left: 1px solid var(--line-strong); }
.chip.accent { color: var(--basic-strong); font-weight: 600; }
h1 {
  margin: 0; max-width: 820px; color: var(--ink); font-family: var(--font-serif);
  font-size: clamp(2.8rem, 5vw, 4.5rem); line-height: 1;
  letter-spacing: -.035em; font-weight: 600; text-wrap: balance;
}
.lede {
  max-width: 610px; margin: 20px 0 0; color: var(--muted);
  font-family: var(--font-serif); font-size: 1.04rem; line-height: 1.72;
}
.boundary-callout {
  max-width: 680px; margin-top: 26px; padding: 12px 0 12px 16px;
  border-left: 3px solid var(--basic); background: var(--basic-soft);
}
.boundary-callout strong {
  display: block; color: var(--ink); font-family: var(--font-serif);
  font-size: 1.12rem; font-weight: 650; letter-spacing: -.005em;
}
.boundary-callout p {
  max-width: 620px; margin: 4px 0 0; color: var(--muted);
  font-size: .78rem; line-height: 1.65;
}
.semantic-layer {
  display: inline-flex; align-items: center; gap: 7px; margin: 12px 0 0;
  padding: 3px 9px; border: 1px dashed var(--basic-line);
  color: var(--basic-strong); font-family: var(--font-mono);
  font-size: .63rem; letter-spacing: .02em;
}
.semantic-layer::before { content: ""; width: 5px; height: 5px; background: currentColor; }
.snapshot-card {
  align-self: start; border-top: 2px solid var(--ink);
  border-bottom: 1px solid var(--line-strong); padding: 11px 0 10px;
}
.snapshot-kicker {
  margin-bottom: 11px; color: var(--faint); font-family: var(--font-mono);
  font-size: .54rem; letter-spacing: .12em; text-transform: uppercase;
}
.snapshot-lead { display: flex; align-items: flex-end; gap: 12px; }
.snapshot-number {
  color: var(--basic); font-family: var(--font-serif); font-size: 4.7rem;
  line-height: .84; font-weight: 500; letter-spacing: -.06em;
  font-variant-numeric: tabular-nums;
}
.snapshot-label {
  color: var(--muted); font-size: .68rem; font-weight: 600;
  line-height: 1.35; padding-bottom: 3px;
}
.snapshot-label small {
  display: block; margin-top: 3px; color: var(--faint);
  font-family: var(--font-mono); font-size: .5rem; font-weight: 400;
  letter-spacing: .1em; text-transform: uppercase;
}
.snapshot-facts { margin: 14px 0 0; }
.snapshot-fact {
  display: flex; justify-content: space-between; align-items: baseline; gap: 12px;
  padding: 6px 0; border-top: 1px solid var(--line); font-size: .7rem;
}
.snapshot-fact dt { flex: none; color: var(--faint); }
.snapshot-fact dd {
  margin: 0; color: var(--text); font-family: var(--font-mono);
  font-size: .62rem; text-align: right; overflow-wrap: anywhere;
}
.snapshot-fact.is-boundary dd { color: var(--basic-strong); }
.boundary-strip {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
  margin-top: 30px; border-top: 2px solid var(--ink);
  border-bottom: 1px solid var(--line-strong);
}
.boundary-strip > div {
  display: flex; align-items: baseline; flex-wrap: wrap; gap: 8px;
  padding: 11px 16px; border-left: 1px solid var(--line);
}
.boundary-strip > div:first-child { padding-left: 0; border-left: 0; }
.strip-index { color: var(--basic); font-family: var(--font-serif); font-style: italic; font-size: .78rem; }
.boundary-strip strong { color: var(--ink); font-family: var(--font-serif); font-size: .88rem; font-weight: 600; }
.boundary-strip .strip-en {
  color: var(--faint); font-family: var(--font-mono); font-size: .54rem;
  letter-spacing: .06em; text-transform: uppercase;
}

/* ------------------------------------------------------------------
   Sections: folio numerals, double rule, marginal note
   ------------------------------------------------------------------ */
.section { margin-top: 64px; }
.section-head {
  display: grid; grid-template-columns: minmax(0, 1fr) minmax(140px, 220px);
  gap: 24px; align-items: start; margin-bottom: 20px; padding-top: 11px;
  border-top: 2px solid var(--ink);
}
.section-title {
  display: grid; grid-template-columns: 84px minmax(0, 1fr); gap: 16px;
  align-items: start; min-width: 0;
}
.section-number {
  color: var(--basic); font-family: var(--font-serif);
  font-size: clamp(3rem, 5vw, 4.3rem); line-height: .8; font-weight: 500;
  letter-spacing: -.055em; font-variant-numeric: tabular-nums;
}
.section h2 {
  margin: 0; color: var(--ink); font-family: var(--font-serif);
  font-size: clamp(1.65rem, 2.4vw, 2.1rem); line-height: 1.12;
  font-weight: 600; letter-spacing: -.015em;
}
.section-sub {
  margin: 6px 0 0; color: var(--muted); font-family: var(--font-serif);
  font-size: .9rem; font-style: italic; line-height: 1.5;
}
.section-note {
  max-width: 220px; padding-left: 13px; border-left: 1px solid var(--line);
  color: var(--faint); font-family: var(--font-mono); font-size: .6rem;
  line-height: 1.62;
}
.empty-state {
  margin: 0; padding: 15px 0 15px 12px; border-left: 2px solid var(--line-strong);
  border-top: 1px solid var(--line); border-bottom: 1px solid var(--line);
  color: var(--muted); font-size: .82rem; line-height: 1.65;
}
.empty-inline {
  margin: 8px 0 0; color: var(--faint); font-family: var(--font-serif);
  font-size: .8rem; font-style: italic;
}

/* ------------------------------------------------------------------
   Summary: ruled metric strip and round coverage
   ------------------------------------------------------------------ */
.summary-lead {
  max-width: 850px; margin: 0; color: var(--text);
  font-family: var(--font-serif); font-size: 1.05rem; line-height: 1.78;
}
.summary-lead strong { color: var(--ink); font-weight: 650; font-variant-numeric: tabular-nums; }
.metric-strip {
  display: grid; grid-template-columns: repeat(6, minmax(0, 1fr));
  margin-top: 22px; border-top: 1px solid var(--line-strong);
  border-bottom: 1px solid var(--line-strong);
}
.metric { min-width: 0; padding: 13px 14px 12px; border-left: 1px solid var(--line); }
.metric:first-child { border-left: 0; padding-left: 0; }
.metric-label {
  display: block; color: var(--faint); font-family: var(--font-mono);
  font-size: .54rem; letter-spacing: .08em; text-transform: uppercase;
}
.metric-en { margin-left: 3px; color: var(--faint); font-size: .46rem; letter-spacing: .06em; }
.metric-value {
  display: block; margin: 4px 0 2px; color: var(--ink);
  font-family: var(--font-serif); font-size: 1.85rem; line-height: 1;
  font-weight: 600; letter-spacing: -.02em; font-variant-numeric: tabular-nums;
}
.metric-value small { color: var(--muted); font-size: .7rem; font-weight: 400; letter-spacing: 0; }
.metric-detail {
  display: block; color: var(--muted); font-family: var(--font-mono);
  font-size: .56rem; line-height: 1.5; overflow-wrap: anywhere;
}
.metric.is-signal .metric-value { color: var(--signal-strong); }
.coverage { margin-top: 20px; border-top: 1px solid var(--line); }
.coverage-row {
  display: grid; grid-template-columns: 180px minmax(0, 1fr); gap: 14px;
  align-items: baseline; padding: 8px 0; border-bottom: 1px solid var(--line);
}
.coverage-label { color: var(--muted); font-family: var(--font-serif); font-size: .82rem; font-weight: 600; }
.coverage-label small {
  display: block; color: var(--faint); font-family: var(--font-mono);
  font-size: .5rem; font-weight: 400; letter-spacing: .08em; text-transform: uppercase;
}
.coverage-value { min-width: 0; color: var(--muted); font-size: .76rem; line-height: 1.85; }
.coverage-value strong {
  color: var(--ink); font-family: var(--font-serif); font-size: .95rem;
  font-weight: 600; font-variant-numeric: tabular-nums;
}
.coverage-none { color: var(--faint); font-family: var(--font-serif); font-style: italic; }
.summary-footnote {
  margin: 12px 0 0; color: var(--faint); font-family: var(--font-serif);
  font-size: .74rem; font-style: italic; line-height: 1.6;
}
.round-link {
  color: var(--basic-strong); font-family: var(--font-mono); font-size: .68rem;
  font-weight: 600; text-decoration: underline; text-decoration-thickness: 1px;
  text-underline-offset: 2px; white-space: nowrap;
}
.round-link:hover, .round-link:focus-visible { text-decoration-thickness: 2px; }
.round-link.is-plain { color: var(--muted); text-decoration: none; }
.round-link-sep { color: var(--faint); margin: 0 3px; }

/* ------------------------------------------------------------------
   Numeric history: movement figures, highlighted table changes
   ------------------------------------------------------------------ */
.movement-key {
  margin: 0 0 16px; color: var(--faint); font-family: var(--font-mono);
  font-size: .6rem; line-height: 1.7;
}
.movement-key strong { color: var(--muted); font-weight: 600; }
.numeric-ledger { list-style: none; margin: 0; padding: 0; }
.numeric-entry { padding: 16px 0 18px; border-bottom: 1px solid var(--line-strong); }
.numeric-entry:first-child { border-top: 1px solid var(--line-strong); }
.numeric-entry.is-notable {
  padding-left: 18px; padding-right: 14px;
  border-left: 3px solid var(--signal); background: var(--signal-soft);
}
.entry-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 10px; margin-bottom: 8px; }
.entry-path {
  color: var(--ink); font-family: var(--font-mono); font-size: .78rem;
  font-weight: 600; overflow-wrap: anywhere;
}
.badge {
  display: inline-block; padding: 0 6px; border: 1px solid var(--line-strong);
  color: var(--muted); font-family: var(--font-mono); font-size: .54rem;
  letter-spacing: .04em; white-space: nowrap;
}
.badge-change-added { color: var(--basic-strong); border-color: var(--basic-line); }
.badge-change-removed { color: var(--ochre); border-color: var(--ochre-line); }
.badge-change-modified { color: var(--ink); }
.badge-change-structural { color: var(--ochre); border-color: var(--ochre-line); }
.badge-change-renamed { color: var(--basic-strong); border-color: var(--basic-line); }
.badge-format { color: var(--faint); border-color: var(--line); }
.notable-marker {
  display: inline-flex; align-items: center; gap: 5px; margin-left: auto;
  color: var(--signal-strong); font-family: var(--font-mono); font-size: .53rem;
  font-weight: 600; letter-spacing: .08em; text-transform: uppercase; white-space: nowrap;
}
.notable-marker::before { content: ""; width: 6px; height: 6px; background: currentColor; }
.movement-line {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 18px;
  margin: 8px 0 4px;
}
.movement-figure {
  color: var(--text); font-family: var(--font-serif); font-size: 1.06rem;
  line-height: 1.3; white-space: nowrap; font-variant-numeric: tabular-nums;
}
.movement-figure strong { color: var(--ink); font-size: 1.62rem; font-weight: 600; letter-spacing: -.02em; }
.movement-figure small { margin-left: 2px; color: var(--faint); font-family: var(--font-mono); font-size: .58rem; font-weight: 400; }
.movement-arrow { color: var(--faint); margin: 0 3px; }
.movement-change { color: var(--text); font-family: var(--font-serif); font-size: .92rem; font-variant-numeric: tabular-nums; }
.movement-change strong { color: var(--ink); font-size: 1.24rem; font-weight: 600; }
.movement-ratio {
  display: inline-block; margin-left: 4px; padding: 1px 7px;
  border: 1px solid var(--line-strong); color: var(--text);
  font-family: var(--font-mono); font-size: .66rem; font-weight: 600;
  background: var(--paper);
}
.is-notable .movement-ratio { color: var(--signal-strong); border-color: var(--signal-line); }
.movement-meta { display: flex; flex-wrap: wrap; gap: 3px 16px; color: var(--muted); font-size: .72rem; line-height: 1.65; }
.movement-meta .meta-item { display: inline-flex; flex-wrap: wrap; align-items: baseline; gap: 4px; }
.meta-label {
  color: var(--faint); font-family: var(--font-mono); font-size: .54rem;
  letter-spacing: .06em; text-transform: uppercase;
}
.meta-item code { color: var(--text); font-size: .68rem; overflow-wrap: anywhere; }
.table-note {
  margin: 7px 0 0; color: var(--muted); font-family: var(--font-serif);
  font-size: .78rem; font-style: italic; line-height: 1.6;
}
.table-scroll {
  overflow-x: auto; -webkit-overflow-scrolling: touch; margin-top: 10px;
  border-top: 1px solid var(--line); border-bottom: 1px solid var(--line);
}
.fields-table { width: 100%; min-width: 680px; border-collapse: collapse; }
.fields-table caption {
  caption-side: top; padding: 8px 0 6px; color: var(--faint);
  font-family: var(--font-mono); font-size: .54rem; letter-spacing: .08em;
  text-transform: uppercase; text-align: left;
}
.fields-table thead th {
  padding: 0 12px 7px 0; border-bottom: 1px solid var(--ink);
  color: var(--faint); font-family: var(--font-mono); font-size: .53rem;
  font-weight: 500; letter-spacing: .07em; text-align: left;
  text-transform: uppercase; white-space: nowrap;
}
.fields-table tbody th, .fields-table tbody td {
  padding: 8px 12px 8px 0; border-bottom: 1px solid var(--line);
  text-align: left; vertical-align: top; font-size: .75rem;
}
.fields-table tbody tr:last-child th, .fields-table tbody tr:last-child td { border-bottom: 0; }
.fields-table tbody th { font-weight: 500; white-space: nowrap; }
.fields-table tbody th code { color: var(--ink); font-size: .72rem; font-weight: 600; }
.field-tag {
  display: inline-block; margin-left: 5px; padding: 0 4px;
  border: 1px solid var(--line); color: var(--faint);
  font-family: var(--font-mono); font-size: .5rem; font-weight: 400;
}
.num-pair {
  font-family: var(--font-mono); font-size: .68rem;
  font-variant-numeric: tabular-nums; white-space: nowrap;
}
.num-pair .before { color: var(--muted); }
.num-pair .arrow { color: var(--faint); margin: 0 3px; }
.num-pair .after { color: var(--ink); font-weight: 600; }
.num-pair.is-same .after { font-weight: 500; }
.num-none { color: var(--faint); }
.dir { display: inline-flex; align-items: center; gap: 4px; font-family: var(--font-mono); font-size: .64rem; white-space: nowrap; }
.dir-arrow { font-family: var(--font-serif); font-size: .8rem; font-weight: 700; }
.dir-up { color: var(--basic-strong); }
.dir-down { color: var(--ochre); }
.dir-mixed { color: var(--text); }
.dir-same, .dir-none { color: var(--faint); }
.value-counts {
  display: flex; flex-wrap: wrap; gap: 2px 8px; font-family: var(--font-mono);
  font-size: .64rem; font-variant-numeric: tabular-nums; white-space: nowrap;
}
.value-up { color: var(--basic-strong); }
.value-down { color: var(--ochre); }
.value-none { color: var(--faint); }
.delta-range { color: var(--muted); font-family: var(--font-mono); font-size: .63rem; font-variant-numeric: tabular-nums; white-space: nowrap; }

/* ------------------------------------------------------------------
   Timeline: round folios and observed changes
   ------------------------------------------------------------------ */
.chronology { margin: 0 0 28px; }
.chronology-label {
  display: block; margin-bottom: 7px; color: var(--faint);
  font-family: var(--font-mono); font-size: .54rem; letter-spacing: .1em;
  text-transform: uppercase;
}
.chronology-strip { display: flex; flex-wrap: wrap; gap: 5px; }
.chrono-link {
  display: inline-grid; gap: 1px; min-width: 52px; padding: 6px 9px;
  border: 1px solid var(--line); border-bottom: 3px solid var(--basic-line);
  color: var(--text); text-decoration: none; font-family: var(--font-mono);
  font-size: .68rem; font-weight: 600;
}
.chrono-link:hover, .chrono-link:focus-visible { border-color: var(--basic); color: var(--basic-strong); border-bottom-color: var(--basic); }
.chrono-date { color: var(--faint); font-size: .48rem; font-weight: 400; letter-spacing: .02em; }
.round-entry { margin-top: 34px; padding-top: 16px; border-top: 2px solid var(--ink); scroll-margin-top: 84px; }
.round-entry:first-of-type { margin-top: 0; }
.round-head { display: grid; grid-template-columns: 82px minmax(0, 1fr); gap: 0 18px; align-items: start; }
.round-folio {
  color: var(--basic); font-family: var(--font-serif); font-size: 3.3rem;
  line-height: .82; font-weight: 500; letter-spacing: -.055em;
  font-variant-numeric: tabular-nums;
}
.round-heading { min-width: 0; padding-top: 2px; }
.round-kicker {
  display: block; color: var(--faint); font-family: var(--font-mono);
  font-size: .53rem; letter-spacing: .12em; text-transform: uppercase;
}
.round-title {
  margin: 3px 0 0; color: var(--ink); font-family: var(--font-serif);
  font-size: clamp(1.35rem, 2vw, 1.75rem); line-height: 1.22;
  font-weight: 600; letter-spacing: -.015em; text-wrap: balance;
}
.round-meta { display: flex; flex-wrap: wrap; gap: 3px 16px; margin: 8px 0 0; color: var(--muted); font-size: .7rem; }
.round-meta .meta-item { display: inline-flex; flex-wrap: wrap; align-items: baseline; gap: 4px; }
.round-meta code {
  padding: 1px 5px; border: 1px solid var(--line); background: var(--paper-tint);
  color: var(--text); font-size: .66rem; overflow-wrap: anywhere;
}
.round-counts {
  display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 11px 0 0;
  color: var(--muted); font-family: var(--font-mono); font-size: .62rem;
}
.round-counts strong { color: var(--ink); font-weight: 600; }
.round-body { margin-top: 14px; padding-left: 100px; }
.block { margin-top: 16px; padding-top: 11px; border-top: 1px solid var(--line); }
.block:first-child { margin-top: 0; }
.block-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; margin-bottom: 8px; }
.block-head h4 { margin: 0; color: var(--ink); font-family: var(--font-serif); font-size: 1rem; font-weight: 600; line-height: 1.3; }
.block-en { color: var(--faint); font-family: var(--font-mono); font-size: .52rem; letter-spacing: .1em; text-transform: uppercase; }
.block-count { margin-left: auto; color: var(--faint); font-family: var(--font-mono); font-size: .56rem; }
.back-top {
  display: inline-block; margin-top: 14px; color: var(--faint);
  font-family: var(--font-mono); font-size: .56rem; letter-spacing: .06em;
  text-decoration: none; text-transform: uppercase;
}
.back-top:hover, .back-top:focus-visible { color: var(--basic-strong); text-decoration: underline; text-underline-offset: 3px; }

/* Files by category or by change kind */
.kind-strip {
  display: flex; flex-wrap: wrap; gap: 4px 14px; margin-bottom: 8px;
  color: var(--muted); font-family: var(--font-mono); font-size: .62rem;
}
.kind-stat strong { color: var(--ink); font-weight: 600; }
.kind-stat.kind-added strong { color: var(--basic-strong); }
.kind-stat.kind-removed strong { color: var(--ochre); }
.category-group { padding: 9px 0 10px; border-top: 1px solid var(--line); }
.category-group:first-child { border-top: 0; }
.category-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 9px; margin-bottom: 4px; }
.category-name { color: var(--ink); font-family: var(--font-serif); font-size: .88rem; font-weight: 600; }
.category-key { color: var(--faint); font-family: var(--font-mono); font-size: .52rem; letter-spacing: .04em; }
.category-count { margin-left: auto; color: var(--faint); font-family: var(--font-mono); font-size: .56rem; }
.file-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
.file-item { display: grid; grid-template-columns: 64px minmax(0, 1fr); gap: 8px; align-items: baseline; padding: 2px 0; }
.file-item.is-plain { grid-template-columns: minmax(0, 1fr); }
.file-kind-tag { color: var(--faint); font-family: var(--font-mono); font-size: .54rem; white-space: nowrap; }
.file-kind-tag.kind-added { color: var(--basic-strong); }
.file-kind-tag.kind-removed { color: var(--ochre); }
.file-kind-tag.kind-renamed { color: var(--muted); }
.file-path { color: var(--text); font-size: .72rem; overflow-wrap: anywhere; line-height: 1.55; }
.file-none { margin: 3px 0 0; color: var(--faint); font-family: var(--font-serif); font-size: .76rem; font-style: italic; }
.file-kind-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 26px; }
.file-kind { min-width: 0; padding: 8px 0 10px; border-top: 1px solid var(--line); }
.file-kind-head { display: flex; align-items: baseline; gap: 7px; margin-bottom: 3px; }
.file-kind-title { color: var(--muted); font-family: var(--font-serif); font-size: .82rem; font-weight: 600; }
.file-kind-mark { font-family: var(--font-mono); font-size: .7rem; }
.file-kind-count { margin-left: auto; color: var(--faint); font-family: var(--font-mono); font-size: .56rem; }
.file-kind-added .file-kind-mark { color: var(--basic-strong); }
.file-kind-removed .file-kind-mark { color: var(--ochre); }
.file-kind-renamed .file-kind-mark { color: var(--muted); }
.category-counts { display: flex; flex-wrap: wrap; gap: 4px 12px; margin: 4px 0 8px; color: var(--muted); font-family: var(--font-mono); font-size: .6rem; }

/* Code and configuration line totals */
.code-stats { display: flex; flex-wrap: wrap; gap: 8px 28px; align-items: flex-end; padding: 4px 0 2px; }
.code-stat { display: grid; gap: 2px; }
.code-label { color: var(--faint); font-family: var(--font-mono); font-size: .53rem; letter-spacing: .08em; text-transform: uppercase; }
.code-stat strong {
  color: var(--ink); font-family: var(--font-serif); font-size: 1.5rem;
  line-height: 1; font-weight: 600; font-variant-numeric: tabular-nums;
}
.code-stat .code-plus { color: var(--basic-strong); }
.code-stat .code-minus { color: var(--ochre); }

/* Table entries inside a round */
.table-entry { padding: 12px 0 13px; border-top: 1px solid var(--line); }
.table-entry:first-of-type { border-top: 0; padding-top: 4px; }
.table-entry.is-notable {
  padding-left: 14px; padding-right: 12px;
  border-left: 3px solid var(--signal); background: var(--signal-soft);
}
.table-entry.is-unchanged .entry-path { color: var(--muted); }
.table-entry.is-order-only { padding-left: 14px; border-left: 3px solid var(--ochre-line); }
.table-entry.is-unmatched { padding-left: 14px; border-left: 3px solid var(--signal-line); }

/* Row matching reliability: keys, order-only and unmatched warnings */
.badge-match-matched { color: var(--basic-strong); border-color: var(--basic-line); }
.badge-match-order { color: var(--ochre); border-color: var(--ochre-line); }
.badge-match-unmatched { color: var(--signal-strong); border-color: var(--signal-line); background: var(--signal-soft); }
.badge-match-na { color: var(--faint); border-color: var(--line); }
.badge-order { color: var(--ochre); border-color: var(--ochre-line); background: var(--ochre-soft); }
.match-line {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px;
  margin: 0 0 7px; color: var(--muted); font-size: .7rem; line-height: 1.6;
}
.match-mode { color: var(--text); font-family: var(--font-serif); font-size: .78rem; }
.match-mode code { margin-left: 3px; color: var(--faint); font-family: var(--font-mono); font-size: .56rem; }
.match-key { display: inline-flex; flex-wrap: wrap; align-items: baseline; gap: 4px; }
.match-key code { color: var(--text); font-family: var(--font-mono); font-size: .66rem; overflow-wrap: anywhere; }
.match-key-none { color: var(--signal-strong); font-family: var(--font-serif); font-style: italic; }
.match-item {
  display: inline-flex; flex-wrap: wrap; align-items: baseline; gap: 4px;
  color: var(--muted); font-family: var(--font-mono); font-size: .62rem;
}
.match-note { margin: 4px 0 0; color: var(--muted); font-family: var(--font-serif); font-size: .78rem; line-height: 1.6; }
.match-order-note {
  margin: 5px 0 0; padding-left: 9px; border-left: 2px solid var(--ochre-line);
  color: var(--muted); font-family: var(--font-serif); font-size: .78rem; line-height: 1.62;
}
.match-warning {
  margin: 9px 0 0; padding: 10px 12px; border-left: 3px solid var(--signal);
  background: var(--signal-soft); color: var(--signal-strong);
  font-size: .78rem; line-height: 1.65; break-inside: avoid;
}
.match-warning > strong {
  display: block; margin-bottom: 3px; color: var(--signal-strong);
  font-family: var(--font-mono); font-size: .56rem; letter-spacing: .08em;
  text-transform: uppercase;
}
.match-warning p { margin: 3px 0 0; }
.match-warning-lead { font-family: var(--font-serif); font-size: .9rem; font-weight: 600; }
.match-warning-list { margin: 6px 0 0; padding-left: 18px; color: var(--text); font-size: .75rem; }
.match-warning-list li { margin: 2px 0; }
.match-warning-note { color: var(--signal-strong); font-family: var(--font-serif); font-style: italic; }
.match-warning-note .meta-label { font-style: normal; }

/* Top-of-report row-matching strip and summary panel */
.match-alert {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 16px;
  margin-top: 16px; padding: 10px 14px; border: 1px solid var(--line-strong);
  border-left: 3px solid var(--basic); background: var(--panel);
  color: var(--muted); font-size: .74rem; line-height: 1.65; break-inside: avoid;
}
.match-alert > strong {
  color: var(--ink); font-family: var(--font-mono); font-size: .56rem;
  letter-spacing: .1em; text-transform: uppercase;
}
.match-alert.is-order { border-left-color: var(--ochre); background: var(--ochre-soft); }
.match-alert.is-warning { border-left-color: var(--signal); background: var(--signal-soft); color: var(--signal-strong); }
.match-alert.is-warning > strong { color: var(--signal-strong); }
.match-alert-stat { color: var(--muted); font-family: var(--font-mono); font-size: .64rem; }
.match-alert.is-warning .match-alert-stat { color: var(--signal-strong); }
.match-alert-stat b { color: var(--ink); font-family: var(--font-serif); font-size: .92rem; font-weight: 600; font-variant-numeric: tabular-nums; }
.match-alert.is-warning .match-alert-stat b { color: var(--signal-strong); }
.match-alert-source, .match-alert-link {
  color: var(--basic-strong); font-family: var(--font-mono); font-size: .6rem;
  text-decoration: underline; text-underline-offset: 2px;
}
.match-alert-note { color: var(--muted); font-family: var(--font-serif); font-size: .72rem; font-style: italic; }
.match-alert-warning {
  flex-basis: 100%; margin: 0; color: var(--signal-strong);
  font-family: var(--font-serif); font-size: .86rem; font-weight: 600;
}
.match-panel { margin-top: 22px; padding-top: 10px; border-top: 2px solid var(--ink); }
.match-panel-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 10px; margin-bottom: 8px; }
.match-panel-head h3 { margin: 0; color: var(--ink); font-family: var(--font-serif); font-size: 1rem; font-weight: 600; }
.match-panel-tag { margin-left: auto; color: var(--faint); font-family: var(--font-mono); font-size: .54rem; letter-spacing: .06em; }
.match-grid {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
  border-top: 1px solid var(--line); border-bottom: 1px solid var(--line);
}
.match-cell { min-width: 0; padding: 10px 14px 11px; border-left: 1px solid var(--line); }
.match-cell:first-child { border-left: 0; padding-left: 0; }
.match-cell.is-warning { border-left: 3px solid var(--signal); background: var(--signal-soft); }
.match-cell-label { display: block; color: var(--faint); font-family: var(--font-mono); font-size: .54rem; letter-spacing: .08em; text-transform: uppercase; }
.match-cell-value {
  display: block; margin: 4px 0 2px; color: var(--ink); font-family: var(--font-serif);
  font-size: 1.7rem; line-height: 1; font-weight: 600; font-variant-numeric: tabular-nums;
}
.match-cell.is-warning .match-cell-value { color: var(--signal-strong); }
.match-cell-detail { display: block; color: var(--muted); font-size: .72rem; line-height: 1.68; }
.match-panel-foot { margin: 8px 0 0; color: var(--faint); font-family: var(--font-mono); font-size: .56rem; line-height: 1.7; }
.numeric-entry.is-order-only { padding-left: 16px; border-left: 3px solid var(--ochre-line); }
.numeric-entry.is-unmatched { padding-left: 16px; border-left: 3px solid var(--signal-line); }
.movement-order { color: var(--muted); }

/* Repetition candidates and caveats */
.repetition-block { padding: 9px 0 9px 12px; border-left: 3px solid var(--line-strong); }
.repetition-block.is-candidate { padding-right: 10px; border-left-color: var(--ochre); background: var(--ochre-soft); }
.candidate-stamp {
  display: inline-flex; align-items: center; gap: 6px; margin-bottom: 6px;
  padding: 1px 7px; border: 1px solid var(--ochre); color: var(--ochre);
  font-family: var(--font-mono); font-size: .55rem; font-weight: 600;
  letter-spacing: .08em; text-transform: uppercase;
}
.candidate-stamp::before { content: ""; width: 5px; height: 5px; background: currentColor; }
.repetition-status { margin: 0; color: var(--muted); font-family: var(--font-serif); font-size: .82rem; }
.signal-list { margin: 6px 0 0; padding-left: 18px; color: var(--text); font-size: .78rem; line-height: 1.65; }
.signal-list li { margin: 2px 0; }
.signal-code { color: var(--muted); font-family: var(--font-mono); font-size: .64rem; overflow-wrap: anywhere; }
.rep-files { margin: 7px 0 0; }
.rep-files-label { color: var(--faint); font-family: var(--font-mono); font-size: .54rem; letter-spacing: .06em; text-transform: uppercase; }
.rep-files code {
  display: inline-block; margin: 2px 4px 2px 0; padding: 1px 5px;
  border: 1px solid var(--line); background: var(--paper); color: var(--text);
  font-size: .66rem; overflow-wrap: anywhere;
}
.rep-note { margin: 7px 0 0; color: var(--muted); font-family: var(--font-serif); font-size: .78rem; line-height: 1.6; }
.caveat {
  margin: 9px 0 0; padding: 7px 0 7px 10px; border-left: 2px solid var(--ochre);
  color: var(--muted); font-family: var(--font-serif); font-size: .75rem;
  font-style: italic; line-height: 1.62;
}
.caveat strong {
  display: block; margin-bottom: 2px; color: var(--ochre);
  font-family: var(--font-mono); font-size: .55rem; font-style: normal;
  letter-spacing: .08em; text-transform: uppercase;
}
.standing-caveat {
  margin: 0 0 18px; padding: 10px 0 10px 12px; border-left: 3px solid var(--ochre);
  background: var(--ochre-soft); color: var(--muted);
  font-family: var(--font-serif); font-size: .8rem; line-height: 1.68;
}
.standing-caveat strong {
  display: block; margin-bottom: 2px; color: var(--ochre);
  font-family: var(--font-mono); font-size: .56rem; letter-spacing: .08em;
  text-transform: uppercase;
}
.note-list { margin: 0; padding-left: 17px; color: var(--muted); font-size: .78rem; line-height: 1.65; }

/* Repetition section */
.rep-list { list-style: none; margin: 0; padding: 0; }
.rep-entry { padding: 14px 0 16px; border-bottom: 1px solid var(--line-strong); }
.rep-entry:first-child { border-top: 1px solid var(--line-strong); }
.rep-entry.is-candidate { padding-left: 16px; padding-right: 12px; border-left: 3px solid var(--ochre); background: var(--ochre-soft); }
.rep-entry-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 10px; margin-bottom: 6px; }
.rep-entry-title { color: var(--ink); font-family: var(--font-serif); font-size: .98rem; font-weight: 600; }

/* Working tree and previous local baseline views */
.changeset-card {
  margin-bottom: 12px; padding: 12px 0 11px;
  border-top: 1px solid var(--line-strong); border-bottom: 1px solid var(--line-strong);
}
.changeset-status { display: flex; flex-wrap: wrap; align-items: center; gap: 5px 12px; margin-bottom: 8px; }
.status-badge {
  display: inline-flex; align-items: center; gap: 6px; padding: 2px 9px;
  border: 1px solid var(--line-strong); font-family: var(--font-mono);
  font-size: .58rem; font-weight: 600; letter-spacing: .06em;
}
.status-badge::before { content: ""; width: 6px; height: 6px; background: currentColor; }
.status-en { color: var(--faint); font-size: .52rem; font-weight: 400; letter-spacing: .04em; }
.status-badge.status-clean { color: var(--basic-strong); border-color: var(--basic-line); background: var(--basic-soft); }
.status-badge.status-changed { color: var(--ochre); border-color: var(--ochre-line); background: var(--ochre-soft); }
.status-badge.status-baseline { color: var(--basic-strong); border-color: var(--basic-line); background: var(--basic-soft); }
.status-badge.status-unavailable { color: var(--muted); border-color: var(--line-strong); background: var(--panel); }
.changeset-kind { color: var(--muted); font-family: var(--font-serif); font-size: .86rem; font-weight: 600; }
.changeset-base { display: flex; flex-wrap: wrap; gap: 3px 16px; color: var(--muted); font-size: .7rem; line-height: 1.65; }
.changeset-base .meta-item { display: inline-flex; flex-wrap: wrap; align-items: baseline; gap: 4px; }
.changeset-base code { color: var(--text); font-family: var(--font-mono); font-size: .64rem; overflow-wrap: anywhere; }
.changeset-counts {
  display: flex; flex-wrap: wrap; gap: 4px 14px; margin-top: 8px;
  color: var(--muted); font-family: var(--font-mono); font-size: .62rem; line-height: 1.7;
}
.changeset-counts strong { color: var(--ink); font-weight: 600; }
.changeset-message {
  margin: 0 0 12px; padding: 9px 0 9px 12px; border-left: 3px solid var(--line-strong);
  background: var(--panel); color: var(--text); font-family: var(--font-serif);
  font-size: .86rem; line-height: 1.65;
}
.changeset-message.is-clean, .changeset-message.is-baseline { border-left-color: var(--basic); background: var(--basic-soft); }
.changeset-message.is-changed { border-left-color: var(--ochre); background: var(--panel); }
.changeset-message.is-unavailable { border-left-color: var(--ochre); background: var(--ochre-soft); color: var(--muted); }
.changeset-notes { margin: 10px 0 12px; }
.changeset-details .block:first-child { margin-top: 4px; }

/* Method and limits */
.method-grid { display: grid; grid-template-columns: minmax(0, .85fr) minmax(0, 1.15fr); gap: 38px; align-items: start; }
.method-panel { border-top: 1px solid var(--line-strong); padding-top: 12px; }
.method-panel h3 { margin: 0 0 8px; color: var(--ink); font-family: var(--font-serif); font-size: 1.05rem; font-weight: 600; }
.kv { display: grid; margin: 0; }
.kv-row {
  display: grid; grid-template-columns: 120px minmax(0, 1fr); gap: 12px;
  align-items: baseline; padding: 7px 0; border-top: 1px solid var(--line);
  font-size: .74rem;
}
.kv-row:first-child { border-top: 0; padding-top: 0; }
.kv-row dt { margin: 0; color: var(--faint); }
.kv-row dd { margin: 0; color: var(--text); overflow-wrap: anywhere; }
.kv-row dd.mono { font-family: var(--font-mono); font-size: .66rem; }
.limitation-list { margin: 0; padding-left: 18px; color: var(--text); font-size: .8rem; line-height: 1.7; }
.limitation-list li { margin: 3px 0; }
.rule-list { display: grid; gap: 8px; margin: 14px 0 0; padding: 0; list-style: none; }
.rule-list li { position: relative; padding-left: 20px; color: var(--muted); font-size: .78rem; line-height: 1.65; }
.rule-list li::before {
  content: "§"; position: absolute; left: 0; top: 0; color: var(--basic);
  font-family: var(--font-serif); font-size: .8rem;
}
.rule-label { color: var(--ink); font-family: var(--font-serif); font-weight: 600; }
.record-warning {
  margin: 0 0 14px; padding: 9px 0 9px 12px; border-left: 3px solid var(--signal);
  background: var(--signal-soft); color: var(--signal-strong);
  font-size: .76rem; line-height: 1.6;
}

footer {
  display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px 22px;
  margin-top: 60px; padding-top: 13px; border-top: 2px solid var(--ink);
  color: var(--faint); font-family: var(--font-mono); font-size: .58rem; line-height: 1.65;
}
footer strong { color: var(--ink); font-family: var(--font-serif); font-size: .9rem; }

/* ------------------------------------------------------------------
   Responsive layout
   ------------------------------------------------------------------ */
@media (max-width: 1180px) {
  .metric-strip { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .metric:nth-child(3n + 1) { border-left: 0; padding-left: 0; }
  .metric:nth-child(n + 4) { border-top: 1px solid var(--line); }
}
@media (max-width: 1040px) {
  .app-shell { grid-template-columns: 1fr; gap: 0; padding: 0 32px 56px; }
  .sidebar { position: static; padding-top: 26px; }
  .toc-title { display: none; }
  .toc {
    grid-template-columns: repeat(4, minmax(0, 1fr));
    border-top: 1px solid var(--line); border-bottom: 1px solid var(--line);
  }
  .toc-link {
    display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 6px;
    margin: 0; padding: 9px 8px; border-left: 0; border-bottom: 0;
    border-right: 1px solid var(--line);
  }
  .toc-link:last-child { border-right: 0; }
  .toc-en { flex-basis: 100%; }
  .sidebar-foot { display: none; }
  .main { padding-top: 30px; }
  .hero { grid-template-columns: 1fr; gap: 28px; }
  .snapshot-card { max-width: 560px; }
  .method-grid { grid-template-columns: 1fr; gap: 24px; }
}
@media (max-width: 820px) {
  .topbar-context { display: none; }
  .topbar-inner { padding: 0 24px; }
  .app-shell { padding: 0 24px 48px; }
  .hero { padding-bottom: 26px; }
  .round-head { grid-template-columns: 58px minmax(0, 1fr); gap: 0 12px; }
  .round-folio { font-size: 2.5rem; }
  .round-body { padding-left: 70px; }
  .section-head { grid-template-columns: 1fr; gap: 10px; }
  .section-note { max-width: none; padding-left: 0; border-left: 0; }
  .section-title { grid-template-columns: 62px minmax(0, 1fr); gap: 12px; }
  .file-kind-grid { grid-template-columns: 1fr; gap: 0; }
  .coverage-row { grid-template-columns: 132px minmax(0, 1fr); }
  .match-grid { grid-template-columns: 1fr; }
  .match-cell { border-left: 0; border-top: 1px solid var(--line); padding-left: 0; }
  .match-cell:first-child { border-top: 0; }
  .match-cell.is-warning { border-left: 3px solid var(--signal); padding-left: 12px; }
  .match-panel-tag { flex-basis: 100%; margin-left: 0; }
}
@media (max-width: 640px) {
  body { font-size: 14px; }
  .topbar-inner { height: 56px; padding: 0 16px; gap: 10px; }
  .boundary-badge { display: none; }
  .app-shell { padding: 0 16px 40px; }
  .toc { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .toc-link { border-bottom: 1px solid var(--line); }
  h1 { font-size: 2.35rem; }
  .lede { font-size: .98rem; }
  .metric-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .metric:nth-child(3n + 1) { border-left: 1px solid var(--line); padding-left: 14px; }
  .metric:nth-child(2n + 1) { border-left: 0; padding-left: 0; }
  .metric:nth-child(n + 3) { border-top: 1px solid var(--line); }
  .boundary-strip { grid-template-columns: 1fr; }
  .boundary-strip > div { padding: 9px 0; border-left: 0; border-top: 1px solid var(--line); }
  .boundary-strip > div:first-child { border-top: 0; }
  .section { margin-top: 48px; }
  .section-title { grid-template-columns: 48px minmax(0, 1fr); gap: 10px; }
  .section-number { font-size: 2.7rem; }
  .round-head { grid-template-columns: 46px minmax(0, 1fr); gap: 0 10px; }
  .round-folio { font-size: 2.1rem; }
  .round-body { margin-top: 12px; padding-left: 0; }
  .coverage-row { grid-template-columns: 1fr; gap: 1px; padding: 8px 0; }
  .file-item { grid-template-columns: 56px minmax(0, 1fr); gap: 6px; }
  .movement-figure strong { font-size: 1.4rem; }
  .entry-head { gap: 4px 8px; }
  .notable-marker { flex-basis: 100%; margin-left: 0; }
  .numeric-entry.is-notable, .table-entry.is-notable { padding-left: 12px; padding-right: 8px; }
  .numeric-entry.is-order-only, .numeric-entry.is-unmatched,
  .table-entry.is-order-only, .table-entry.is-unmatched { padding-left: 12px; }
  .match-line { gap: 3px 8px; }
  .match-alert { padding: 9px 10px; }
  .match-warning { padding: 9px 10px; }
  .changeset-card { padding: 10px 0 9px; }
  .fields-table { min-width: 620px; }
  .kv-row { grid-template-columns: 96px minmax(0, 1fr); }
  footer { margin-top: 44px; }
}
@media (max-width: 400px) {
  .round-head { grid-template-columns: 1fr; }
  .round-folio { margin-bottom: 4px; font-size: 1.8rem; }
  .toc { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (prefers-reduced-motion: reduce) {
  html { scroll-behavior: auto; }
}

/* ------------------------------------------------------------------
   Print: A4 paper, no chrome, keep highlights and table headers
   ------------------------------------------------------------------ */
@media print {
  @page { size: A4; margin: 14mm 12mm; }
  :root {
    color-scheme: light;
    --desk: #ffffff; --paper: #ffffff; --paper-tint: #f6f7f4; --panel: #ffffff;
    --line: #cfd5d0; --line-strong: #7c8781; --ink: #000000; --text: #12171a;
    --muted: #3f4a52; --faint: #5f6b73;
    --basic: #174b45; --basic-strong: #10342f; --basic-ink: #ffffff;
    --basic-soft: #f1f6f4; --basic-line: #a9c1bb;
    --signal: #8c351f; --signal-strong: #6f2917; --signal-soft: #fbf1ec; --signal-line: #d8b3a4;
    --ochre: #6b4c0e; --ochre-soft: #f9f4e9; --ochre-line: #d5c399;
  }
  html, body { background: #ffffff; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  html { scroll-padding-top: 0; }
  .topbar, .sidebar, .skip-link, .back-top { display: none !important; }
  .app-shell { display: block; max-width: none; min-height: 0; padding: 0; border: 0; background: #ffffff; }
  .main { padding-top: 0; }
  .hero { display: block; }
  .snapshot-card { max-width: none; margin-top: 16px; break-inside: avoid; }
  .boundary-strip { break-inside: avoid; }
  .section { margin-top: 28px; }
  .section-head { break-inside: avoid; break-after: avoid; }
  .round-entry { margin-top: 22px; break-inside: auto; }
  .round-head { break-inside: avoid; break-after: avoid; }
  .round-body { padding-left: 100px; }
  .category-group, .table-entry, .numeric-entry, .rep-entry, .rep-entry.is-candidate { break-inside: avoid; }
  .match-warning, .match-alert, .match-panel, .match-cell, .changeset-card,
  .changeset-message, .match-order-note, .changeset-notes { break-inside: avoid; }
  .table-scroll { overflow: visible; contain: none; }
  .fields-table { min-width: 0; width: 100%; }
  thead { display: table-header-group; }
  tr { break-inside: avoid; }
  a { color: inherit; text-decoration: none; }
  .round-link { color: var(--ink); text-decoration: none; }
  .method-grid { grid-template-columns: minmax(0, .85fr) minmax(0, 1.15fr); gap: 22px; }
  footer { margin-top: 26px; }
}

/* Project reading view */
:root { --ink:#182d37; --text:#243943; --desk:#ebefef; --paper:#fffefa; --basic:#126354; --faint:#5f7179; }
.hero {align-items:center;gap:4%;grid-template-columns: 1.65fr 1fr;border-top:3px solid var(--ink);padding:30px 0 20px}
.date-line,.report-index h2 {font:600 .8rem/1.5 var(--font-sans);color:var(--basic);margin:0 0 14px}
.hero h1 {font:600 clamp(1.75rem,3vw,2.75rem)/1.18 var(--font-serif);letter-spacing:-.025em;margin:0 0 18px;overflow-wrap:anywhere}
.hero .lede {font:400 1rem/1.95 var(--font-sans);color:var(--text);margin:0;max-width:36em}
.lede strong {color:var(--basic);font-size:1.25em}
.read-links {display:flex;flex-wrap:wrap;gap:20px;margin:18px 0 0;font-size:.85rem}
.read-links a,.record-meta summary {color:var(--basic);text-underline-offset:5px}
.report-index {min-width:0;padding-left:22px;border-left:1px solid var(--line)}
.report-index a {display:grid;grid-template-columns:2.2em 1fr;align-items:baseline;padding:10px 0;border-top:1px solid var(--line);text-decoration:none;font-size:.86rem;line-height:1.5;overflow-wrap:anywhere}
.report-index a:hover {color:var(--basic);text-decoration:underline}
.report-index b {font-weight:500}
.report-index span {font-family:var(--font-mono);color:var(--basic)}
.scope-line,.record-meta {font-size:.83rem;color:var(--muted);margin:4px 0 10px}
.record-meta summary {cursor:pointer;margin-bottom:12px}
.record-meta .snapshot-card {max-width:520px}
.main .match-alert {background:transparent;border:0;border-top:1px solid var(--line);padding:15px 0;margin:18px 0 0}
.main .match-alert-note {font:normal .82rem/1.6 var(--font-sans)}
.main .match-alert-stat {font:normal .82rem/1.6 var(--font-sans)}
.main .match-alert-warning {font-size:.84rem}
.main .section {margin-top:26px}
@media(max-width:840px) {
 .hero {display:block;padding:20px 0 12px}
 .report-index {border:0;padding:0;margin-top:24px}
 .hero .lede {font-size:.95rem}
}
@media print { .hero {display:block} .read-links,.record-meta:not([open]) {display:none} }

.statement-source { margin: 1.5rem 0 2rem; overflow-wrap:anywhere }
.statement-source h3 { margin-bottom:.6rem }
.statement-summary,.statement-change-meta { display:flex;align-items:baseline;flex-wrap:wrap;gap:.35rem .9rem }
.statement-status,.statement-category { color:var(--basic-strong);font-weight:650 }
.statement-counts,.statement-change-status,.statement-location,.statement-rule-source,.statement-rule {
 color:var(--muted);font-size:.82rem;line-height:1.6
}
.statement-list { margin:1rem 0;padding:0;list-style:none }
.statement-change { border-top:1px solid var(--line-strong);padding:1rem 0 1.35rem;break-inside:avoid;overflow-wrap:anywhere }
.statement-sides { display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem;margin:.7rem 0 }
.statement-side { padding:.8rem 1rem;background:var(--paper-tint);border-left:3px solid var(--line-strong) }
.statement-side + .statement-side { background:var(--basic-soft);border-color:var(--basic) }
.statement-side.is-absent { color:var(--muted);background:transparent }
.statement-version,.statement-rule { margin-inline-start:.6em }
.statement-text { font-size:1.08rem;line-height:1.55;margin-top:.5rem }
.statement-change ul { padding-inline-start:1.2rem;margin:.3rem 0 }
.statement-rule-source { margin-top:.6rem }
@media (max-width:720px){.statement-sides{grid-template-columns:minmax(0,1fr);gap:.5rem}}
"""
