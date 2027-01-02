"""Bilingual, offline reading view for inventory-only Basic runs."""
from collections import defaultdict
from datetime import datetime
from html import escape

from . import __version__


_STYLE = """
body.folder{margin:0;background:#fcfcf9;color:#1b3239;font:16px/1.7 system-ui,sans-serif}
.folder main{max-width:1000px;margin:auto;padding:24px clamp(16px,4vw,54px) 64px;overflow-wrap:anywhere}
.folder .mast,.folder .day{display:flex;justify-content:space-between;gap:1em;flex-wrap:wrap}
.folder .mast{align-items:baseline;padding-bottom:16px;border-bottom:3px solid #1b3239}
.folder .mast b,.folder h1,.folder h2{font-family:Georgia,"Songti SC",serif}
.folder .mast b{font-size:21px}.folder h1{margin:.8em 0 .4em;font-size:clamp(28px,4vw,44px);line-height:1.22}
.folder h2{font-size:24px;margin:0 0 .4em}.folder p{margin:.5em 0 1em}
.folder .lead{max-width:74ch;font-size:18px}.folder nav{display:flex;gap:1.3em;flex-wrap:wrap;margin:1em 0}
.folder a,.folder summary{color:#115e56;cursor:pointer;text-underline-offset:4px}
.folder .part{border-top:1px solid #90a5a3;padding:22px 0;scroll-margin:12px}
.folder .day{border-top:1px solid #d9e0dc;padding:12px 0}
.folder .day time{font:15px/1.8 ui-monospace,monospace;min-width:116px}
.folder .items{flex:1;min-width:min(290px,100%)}.folder .sub{padding:6px 0}
.folder .meta,.folder small{font:14px/1.6 system-ui,sans-serif;color:#496266}
.folder ul{margin:6px 0;padding-left:24px}.folder li{margin:4px 0}
.folder code{font:14px/1.65 ui-monospace,monospace;white-space:normal;overflow-wrap:anywhere}
.folder .record{padding:14px 18px;background:#eaf1ed;margin:12px 0;border-left:3px solid #377365}
.folder .record p{margin:.25em 0}.folder .notice{color:#863e1e}
.folder details>summary{display:list-item;list-style:revert;padding:3px 0}
.folder details>summary::before,.folder details>summary::after{content:none}
@media(max-width:560px){.folder .day{display:block}.folder .mast{gap:4px}.folder nav{gap:12px}}
"""


def _e(value):
    return escape(str(value))


def _timestamp(raw):
    try:
        return datetime.fromisoformat(raw).isoformat(sep=" ", timespec="minutes").replace("+00:00", " UTC")
    except (ValueError, TypeError):
        return _e(raw)


def _paths(paths):
    return "<ul>" + "".join(f"<li><code>{_e(p)}</code></li>" for p in paths) + "</ul>"


def _timeline(info, tr):
    # Same-day activities stay separate. Standalone files share a day row.
    days = defaultdict(list)
    for group in info["groups"]:
        days[group["day"]].append(group)
    out = []
    for day, groups in days.items():
        label = _e(day) if day else tr("无明确日期", "Undated")
        out.append(f'<div class="day"><time>{label}</time><div class="items">')
        others = []
        for group in groups:
            if group["kind"] != "folder":
                others.extend(group["files"])
                continue
            source = group["source"]
            n = len(group["files"])
            out.append(f'<details><summary>{_e(source)}　<small>{tr(f"{n} 个文件", f"Files · {n}")}</small></summary>'
                       + _paths(p[len(source)+1:] for p in group["files"]) + '</details>')
        if others:
            if len(others) == 1:
                out.append(f'<code>{_e(others[0])}</code>')
            else:
                n = len(others)
                out.append('<details><summary>' + tr(f'文件列表 · {n}', f'Individual files · {n}')
                           + '</summary>' + _paths(others) + '</details>')
        out.append('</div></div>')
    return ''.join(out)


def _records(info, tr):
    out = []
    for manifest in info["manifests"]:
        n, states = manifest["records"], manifest["states"]
        versions = manifest["versions"]
        changed = sum(v > 1 for v in versions.values())
        first, last = _e(manifest["first"][:10]), _e(manifest["last"][:10])
        out.append('<div class="record"><small>' + _e(manifest["source"]) + '</small><p>'
                   + tr(f'{first} 至 {last}（UTC）有 {n} 条清单记录，{changed} 个文件出现过不同的校验值。',
                        f'{first} to {last} (UTC) · {n} manifest entries. Files with multiple recorded hashes: {changed}.')
                   + '</p>')
        latest = manifest["latest"]
        if latest is None:
            note = tr('末次时间对应多份不同的清单，无法确定以哪份为准。',
                      'Conflicting entries share the latest timestamp. No current match was selected.')
        else:
            ok, diff, unknown = (latest.get(k, 0) for k in ("match", "different", "unknown"))
            note = tr(f'最新清单与当前文件比对，{ok} 个一致，{diff} 个不同，{unknown} 个无法核对。',
                      f'Latest entry vs. current files · {ok} matching, {diff} different, {unknown} unavailable.')
        out.append('<p>' + note + '</p><details><summary>'
                   + tr('查看各文件记录的版本数', 'Distinct hashes by file') + '</summary><p>'
                   + tr(f'按可识别的路径和校验值，共有 {states} 种清单组合。文件增减也会改变组合。',
                        f'{states} distinct lists of recognized paths and hashes. Changing the file set also changes the list.')
                   + '</p>' + _paths(f'{path}  × {count}' for path, count in versions.items()) + '</details>')
        if manifest["transitions"]:
            out.append('<details><summary>' + tr('逐次查看清单差异（UTC）', 'Compare consecutive entries (UTC)')
                       + '</summary>')
            for delta in manifest["transitions"]:
                shared, names = delta["shared"], delta["different"]
                stamp = _e(delta["from"][:-6].replace("T", " ")) + ' ↔ ' + _e(delta["to"][:-6].replace("T", " "))
                counts = tr(f'共同列出 {shared} 个文件，{len(names)} 个校验值不同',
                            f'{shared} shared paths, {len(names)} changed hashes')
                line = f'<code>{stamp}</code> · {counts}'
                out.append('<details><summary>' + line + '</summary>' + _paths(names)
                           + '</details>' if names else '<p>' + line + '</p>')
            out.append('</details>')
        out.append('<small>' + tr('仅核对清单中能对应到当前文件的条目。校验值不能还原旧正文，也不能证明记录时间。',
                                  'Only recognized current paths are checked. Hashes do not recover earlier text or verify dates.')
                   + '</small>')
        if manifest["skipped"]:
            out.append('<p class="notice">' + tr('跳过的记录或条目', 'Skipped records or entries')
                       + ' · ' + str(manifest["skipped"]) + '</p>')
        out.append('</div>')
    for log in info["ledgers"]:
        n = sum(log["days"].values())
        out.append('<div class="record"><small>' + _e(log["source"]) + '</small><details><summary>'
                   + tr(f'{n} 行带日期的记录，分布在 {len(log["days"])} 天', f'{n} dated rows across {len(log["days"])} days')
                   + '</summary>' + _paths(f'{d}  × {count}' for d, count in log["days"].items())
                   + '</details><small>' + tr('仅统计表内日期，未核验记录内容。', 'Dates are taken from the log. Row contents were not verified.')
                   + '</small>')
        if log["skipped"]:
            out.append('<p class="notice">' + tr('未计入的行数', 'Rows omitted') + ' · ' + str(log["skipped"]) + '</p>')
        out.append('</div>')
    return ''.join(out)


def render_folder_report(obs, timestamp, *, english, css, since_html, working_html, statements_html=""):
    def tr(zh, en):
        return en if english else zh

    info = obs["folder_history"]
    total, dated, hashed = info["files"], info["dated_files"], info["hashed"]
    title = _e(obs["project"]["title"])
    since = obs.get("since_last_run") or {}
    status = since.get("status")
    comparison = status == "changed"
    if status == "baseline_established":
        lead = tr('首次记录已保存。还没有上一次记录可供比较。下次运行时，这份记录将用作对照。',
                  'First baseline saved. There is no earlier run to compare. Run again after editing your files.')
    elif comparison:
        n = since["summary"]["file_change_counts"]["total"]
        lead = tr(f'与上次记录相比，{n} 个文件有变化。', f'Files changed since the previous run: {n}.')
    elif status == "clean":
        lead = tr('与上次记录相比，可比文件未发现变化。', 'No changes detected among comparable files since the previous run.')
    else:
        lead = tr('上次记录不可用，未能比较文件变化。', 'Previous baseline unavailable. File changes could not be compared.')
    records = _records(info, tr)
    activity = tr("项目时间线", "Project timeline")
    evidence = tr("清单与日志", "Manifests and logs")
    compare = tr("查看本次对比", "See comparison") if comparison else tr("监测记录", "Monitoring record")
    scope = tr("覆盖范围", "Coverage")
    nav = [('since-last-run', compare)] if comparison else []
    nav.append(('timeline', activity))
    if records:
        nav.append(('evidence', evidence))
    if not comparison:
        nav.append(('since-last-run', compare))
    nav.append(('method', scope))
    links = ''.join(f'<a href="#{key}">{name}</a>' for key, name in nav)
    out = [f'<!doctype html><html lang="{tr("zh-CN","en")}" data-mode="basic"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           f'<title>{title} · Roundweft</title><style>{css}{_STYLE}</style></head><body class="folder"><main id="overview">',
           f'<div class="mast"><b>Roundweft　<small>Basic {__version__}</small></b><small>{_timestamp(timestamp)} · '
           + tr('本地报告 · 未调用模型', 'Local report · No model calls') + '</small></div>',
           f'<h1>{title}</h1><p class="lead">{lead}</p><p>'
           + tr(f'共记录 {total} 个文件，其中 {dated} 个可按目录或文件名中的日期归组，{total-dated} 个没有明确日期。',
                f'{total} files recorded. {dated} have dates in their paths, {total-dated} are undated.')
           + '</p>']
    if total != hashed or info["outside_cap"]:
        out.append('<p class="notice">' + tr(f'其中 {total-hashed} 个文件没有校验值，另有 {info["outside_cap"]} 个文件超出清单数量上限。',
                                            f'{total-hashed} files lack a hash. Files beyond the inventory cap: {info["outside_cap"]}.') + '</p>')
    out.append(f'<nav>{links}</nav>')
    since_block = f'<section class="part" id="since-last-run"><h2>{compare}</h2>'
    if comparison:
        out.append(since_block + since_html + '</section>')
    out.append(f'<section class="part" id="timeline"><h2>{activity}</h2><p>'
               + tr('日期取自目录或文件名，不能确定实际工作时间或迭代次数。展开可查看文件。' if dated else
                    '未从路径识别出明确日期。下方保留当前文件，修改时间可在覆盖范围中查看。',
                    'Dates come from folder or file names. They do not establish work dates or revision counts. Expand to inspect files.' if dated else
                    'No clear dates in paths. See Coverage for filesystem timestamps.')
               + '</p>' + _timeline(info, tr) + '</section>')
    if records:
        out.append(f'<section class="part" id="evidence"><h2>{evidence}</h2>{records}</section>')
    if not comparison:
        out.append(since_block + '<details><summary>' + tr('查看基线详情', 'Baseline details')
                   + '</summary>' + since_html + '</details></section>')
    working = (obs.get("working_state") or {}).get("available")
    out.append('<section class="part" id="working-state">' + ('<h2>' + tr('当前工作区', 'Working files') + '</h2>' + working_html if working else
               tr('没有可用的 Git 工作区对比。', 'No Git working tree comparison available.')) + '</section>')
    if statements_html:
        out.append('<details id="explicit-statements"><summary>显式陈述变化</summary>' + statements_html + '</details>')
    out.append(f'<section class="part" id="method"><h2>{scope}</h2><p>'
               + tr(f'已为 {hashed} 个文件记录校验值。仅部分文件保存了内容副本。目录日期按路径中最先出现的明确日期归组，同一文件只计一次。',
                    f'{hashed} files have hashes. Only selected files have content copies. Each file is counted once under the first unambiguous dated path component.')
               + '</p>')
    for limitation in obs.get("limitations") or []:
        out.append("<p>" + _e(limitation) + "</p>")
    if info["unread_sources"]:
        n = info["unread_sources"]
        out.append('<p>' + tr(f'有 {n} 个疑似清单或日志未解析，可能缺少副本、超出大小限制或格式不支持。',
                              f'{n} possible logs or manifests were unavailable, over budget or unsupported.') + '</p>')
    if info["modified_utc"]:
        out.append('<details><summary>' + tr('文件修改时间（UTC，仅供参考）', 'Modification dates (UTC, approximate)')
                   + '</summary><p>' + tr('复制和解压也可能改变时间。这里仅统计文件数。', 'Copying and extraction can change timestamps. Counts are files only.')
                   + '</p>')
        for day, files in reversed(info["modified_utc"].items()):
            out.append(f'<details><summary>{_e(day)} · {len(files)}</summary>' + _paths(files) + '</details>')
        out.append('</details>')
    out.append('<details><summary>' + tr('原始文件分组（仅作索引）', 'Original inventory groups') + ' · ' + _e(obs["method"]) + '</summary>')
    for r in obs['rounds']:
        out.append(f'<details id="round-{_e(r["id"])}"><summary>{_e(r["id"])} · {_e(r.get("title") or "")}</summary>'
                   + _paths(f['path'] for f in r.get('inventory', [])) + '</details>')
    out.append('</details><p class="meta">' + tr('Basic 不调用模型，不推断研究含义。语义层：未包含。', 'Basic makes no model calls. No semantic interpretation.')
               + '</p><a href="#overview">' + tr('回到顶部', 'Back to top') + '</a></section></main></body></html>')
    return '\n'.join(out)
