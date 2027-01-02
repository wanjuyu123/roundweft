"""Offline English Basic view. Read recorded evidence, never infer from the prose."""
from html import escape

from . import __version__


def _means(field):
    before, after = field.get("mean_before"), field.get("mean_after")
    a, b = [format(n, ".15g") if isinstance(n, float) else _text(n) for n in (before, after)]
    if before != after and a == b:
        a, b = _text(before), _text(after)
    return f"{a} \u2192 {b}"


def _text(value):
    return escape(str(value), quote=True) if value is not None else "—"


def _label(value):
    return _text(value or "unknown").replace("_", " ").capitalize()


def _value(item, side):
    text = item.get(side + "_text")
    if text in (None, ""):
        text = item.get(side)
    return "∅" if text in (None, "") else _text(text)


def _round_title(record):
    identifier, title = str(record["id"]), str(record.get("title") or "")
    if title.lower().startswith("round " + identifier + ":"):
        title = title.split(":", 1)[1].strip()
    return _text(title or "Untitled round")


def _source(item):
    parts = [item.get(k) for k in ("path", "row_key", "locator", "pointer")]
    return "<code>" + " · ".join(_text(x) for x in parts if x) + "</code>"


def _event(item):
    kind = item.get("label_en") or item.get("type") or item.get("kind")
    label = _text(item["label_en"]) if item.get("label_en") else _label(kind)
    name = item.get("field") or item.get("parameter") or item.get("column") or ""
    if item.get("matching") == "row_order":
        label += " · position only, check row order"
    if item.get("model"):
        name = item.get("call") or item["model"]
    value = ""
    if any(k in item for k in ("before", "after", "before_text", "after_text")):
        value = f' <b>{_value(item, "before")} → {_value(item, "after")}</b>'
    for param in item.get("changed_params") or []:
        value += (f'<br>{_text(param.get("parameter"))} '
                  f'<b>{_value(param, "before")} → {_value(param, "after")}</b>')
    target = item.get("target_round_id") or item.get("restored_from_round_id")
    if target:
        value += f' · matches round {_text(target)}'
    return f'<li>{label} · {_text(name)}{value}<br>{_source(item)}</li>'


def _evidence(history):
    if not history:
        return "<p>Historical evidence unavailable.</p>"
    out = []
    if not history.get("view_available"):
        out.append('<p class="warning">Historical files unavailable for this round. Coverage is limited.</p>')
    lifecycle = history.get("result_lifecycle") or {}
    events = lifecycle.get("events") or []
    for item in history.get("related_result_groups") or []:
        paths = ", ".join(_text(x) for x in item.get("paths", []))
        out.append(f'<p>Related values · {_text(item.get("field"))} '
                   f'<b>{_value(item, "before")} → {_value(item, "after")}</b><br><code>{paths}</code></p>')
    if events:
        out.append("<h4>Result history</h4><ul>" + "".join(map(_event, events)) + "</ul>")
    if lifecycle.get("events_omitted"):
        out.append(f'<p>Additional events omitted by the limit: {_text(lifecycle["events_omitted"])}</p>')
    for item in history.get("initial_results") or []:
        out.append(f'<p>Baseline · {_text(item.get("field"))} <b>{_text(item.get("value_text", item.get("value")))}</b> {_source(item)}</p>')
    for key, title in (("model_changes", "Model changes in code · execution unconfirmed"),
                       ("parameter_changes", "Parameter changes"),
                       ("restored_files", "Files matching earlier versions")):
        items = history.get(key)
        if items:
            out.append(f"<h4>{title}</h4><ul>" + "".join(map(_event, items)) + "</ul>")
    if history.get("rollback_candidate"):
        ids = ", ".join(_text(r["round_id"]) for r in history.get("rollback_targets", []) if "round_id" in r)
        out.append(f"<p>Possible return to earlier results or methods. Check earlier rounds {ids}.</p>")
    for c in history.get("claims_changes") or []:
        out.append(f'<p>Claim {_text(c.get("claim_id"))} · {_text(c.get("before_status"))} → '
                   f'{_text(c.get("after_status"))}<br>{_text(c.get("before_statement"))} → '
                   f'{_text(c.get("after_statement"))}<br>{_source(c)}</p>')
    for q in history.get("structured_questions") or []:
        notes = " ".join(_text(x) for x in q.get("added_notes", []))
        out.append(f'<p>Question {_text(q.get("question_id"))} · {_text(q.get("status_before"))} → '
                   f'{_text(q.get("status_after"))}<br>{notes} {_source(q)}</p>')
    for change in history.get("narrative_changes") or []:
        out.append(f'<h4>{_label(change.get("kind"))} · check wording</h4>'
                   f'<code>{_text(change.get("path"))} · {_text(change.get("before_locator"))} → '
                   f'{_text(change.get("after_locator"))}</code>'
                   f'<div class="pair"><blockquote>Before<br>{_text(change.get("before"))}</blockquote>'
                   f'<blockquote>After<br>{_text(change.get("after"))}</blockquote></div>')
    for name in ("json_result_unresolved", "markdown_table_unresolved", "structured_unresolved"):
        if history.get(name):
            out.append(f'<p class="warning">{_label(name)} · {_text(len(history[name]))}</p>')
    for item in lifecycle.get("unresolved") or []:
        out.append(f'<p class="warning">Incomplete comparison · {_label(item.get("reason"))} {_source(item)}</p>')
    return "".join(out)


def _changes(record):
    out = []
    if record.get("status"):
        out.append(f'<p>{_label(record["status"])}</p>')
    files = record.get("files") or {}
    for status, names in files.items():
        if names:
            paths = ", ".join(_text(x) for x in names)
            out.append(f'<p>{_label(status)} · <code>{paths}</code></p>')
    code = record.get("code") or {}
    if code.get("changed_files"):
        out.append(f'<p>Code · {_text(code["changed_files"])} files, +{_text(code.get("added_lines"))} / −{_text(code.get("removed_lines"))} lines</p>')
    for table in record.get("tables") or []:
        m = table.get("matching") or {}
        out.append(f'<p><code>{_text(table.get("path"))}</code> · {_label(m.get("status"))}'
                   f' · {_text(table.get("rows_before"))} → {_text(table.get("rows_after"))} rows'
                   f'<br>{_text(m.get("note") or "")} {_text(table.get("note") or "")}</p>')
        for field in table.get("fields") or []:
            if field.get("numeric_changed"):
                out.append(f'<p>{_text(field.get("name"))} · column mean '
                           f'{_means(field)}'
                           f' · increased {_text(field.get("values_increased"))}, decreased {_text(field.get("values_decreased"))}</p>')
    statements = record.get("statements") or {}
    for change in statements.get("changes") or []:
        if change.get("status") == "not_compared":
            out.append(f'<p>Statements not compared · {_label(change.get("reason"))}</p>')
        else:
            out.append(f'<p>Statement · {_label(change.get("status"))} {_source(change)}<br>'
                       f'{_text(change.get("before"))} → {_text(change.get("after"))}</p>')
    repetition = record.get("repetition") or {}
    if repetition.get("candidate"):
        reasons = ", ".join(_label(x) for x in repetition.get("signals", []))
        out.append(f'<p>Repetition signal · {reasons}. The same files can contain new results.</p>')
    notes = (record.get("notes") or []) + (record.get("limitations") or [])
    if notes:
        out.append("<details><summary>Comparison notes</summary>" + "".join(f"<p>{_text(x)}</p>" for x in notes) + "</details>")
    return "".join(out)


_STYLE = """
*{box-sizing:border-box}body{margin:0;background:#fcfbf7;color:#1c3039;font:16px/1.55 system-ui,sans-serif}
main{max-width:1050px;margin:auto;padding:24px clamp(16px,4vw,54px);overflow-wrap:anywhere}
h1,h2{font:600 clamp(26px,4vw,42px)/1.2 Georgia,serif}h2{font-size:30px}h3{font:600 22px/1.35 Georgia,serif}
nav,article,section{border-top:1px solid #9aafac;padding:1em 0}a,b{color:#115e56}a{margin-right:1em;text-underline-offset:4px}
code,small{font:14px/1.5 monospace;color:#455b61}li{margin:.7em 0}ul{padding-left:1.2em}
.pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(280px,100%),1fr));gap:1em}
blockquote{margin:0;padding:1em;background:#f3efe6;white-space:pre-wrap}blockquote+blockquote{background:#e5f1ed}
.warning{color:#873709}summary{cursor:pointer;color:#115e56}details{padding:10px 0}article:target{border-top:4px solid #115e56}
"""


def render_english_report(observations, *, generated_at, round_history):
    """Render the English reading view from the same Basic run and history."""
    title = _text(observations["project"]["title"])
    if (observations.get("folder_history") or {}).get("version") == 1:
        from .folder_report import render_folder_report
        return render_folder_report(
            observations, generated_at, english=True, css=_STYLE,
            since_html=_changes(observations.get("since_last_run") or {}),
            working_html=_changes(observations.get("working_state") or {}),
        )
    rounds = observations.get("rounds") or []
    data = observations.get("summary") or {}
    numeric = data.get("numeric_change_totals") or {}
    history = {str(r["id"]): r for r in (round_history or {}).get("rounds", [])}
    lead = (f'{len(rounds)} rounds · {_text(numeric.get("rows", 0))} rows with numeric changes in matched tables. '
            'Missing values and changes in other formats are listed separately where detected.')
    baseline = observations.get("since_last_run") or {}
    if rounds and len(data.get("inventory_only_round_ids") or []) == len(rounds):
        lead = "A current file inventory cannot establish earlier changes."
        if baseline.get("status") == "baseline_established":
            lead = "First baseline saved. Run again after editing your files to see changes."
        elif baseline.get("status") == "changed":
            counts = baseline.get("summary") or {}
            total = counts.get("file_change_counts", {}).get("total")
            rows = counts.get("numeric_change_totals", {}).get("rows")
            lead = (f'Changes since the previous run · {_text(total)} files · {_text(rows)} rows with numeric changes in matched tables. '
                    '<a href="#baseline">See comparison</a>')
    out = ['<!doctype html><html lang="en"><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           f'<title>{title} · Roundweft</title><style>{_STYLE}</style><body><main id="top">',
           f'<strong>Roundweft</strong> · Basic {__version__} · Offline · No model calls',
           '<p><small>' + _text(generated_at) + '</small></p>',
           f'<h1>{title}</h1><p>{lead}</p>',
           '<nav><a href="#research-history">Research history</a><a href="#working">Working files</a>'
           '<a href="#baseline">Since last run</a><a href="#limits">Coverage</a></nav>',
           '<section id="research-history"><h2>Research history</h2>',
           '<p>∅ marks a missing value. Check the cited files before interpreting a candidate.</p>']
    if len(rounds) > 6:
        out.append(f"<details><summary>Browse all {len(rounds)} rounds</summary>")
    for r in rounds:
        rid = _text(r["id"])
        out.append(f'<p><a href="#round-{rid}">{rid} · {_round_title(r)}</a></p>')
    if len(rounds) > 6:
        out.append("</details>")
        last = rounds[-1]
        latest = history.get(str(last["id"])) or {}
        out.append(f'<h3>Latest · <a href="#round-{_text(last["id"])}">{_round_title(last)}</a></h3>')
        events = (latest.get("result_lifecycle") or {}).get("events") or []
        if events:
            out.append("<ul>" + "".join(map(_event, events[:3])) + "</ul>")
        if len(events) > 3:
            out.append(f'<p>Showing 3 of {len(events)} recorded events. Open the round for details.</p>')
    for r in rounds:
        rid = _text(r["id"])
        source = r.get("source") or {}
        out.append(f'<article id="round-{rid}"><small>{_text(r.get("date"))} · {_text(source.get("ref"))}</small>'
                   f'<h3>{rid} · {_round_title(r)}</h3>')
        out.append(_evidence(history.get(str(r["id"]))))
        out.append('<h4>Files and comparisons</h4>' + _changes(r) + '<a href="#top">Back to top</a></article>')
    out.append('</section><section id="working"><h2>Working files</h2>' + _changes(observations.get("working_state") or {}))
    out.append('</section><section id="baseline"><h2>Since last run</h2>' + _changes(observations.get("since_last_run") or {}))
    out.append('</section><section id="limits"><h2>Coverage</h2><p>Historical files available for '
               f'{sum(bool(r.get("view_available")) for r in history.values())} of {len(rounds)} rounds. '
               'Missing evidence can hide changes. Changes in wording and code do not establish validity or execution.</p>')
    out.extend(f'<p>{_text(x)}</p>' for x in observations.get("limitations", []))
    out.append('<a href="#top">Back to top</a></section></main></body></html>')
    return "\n".join(out)
