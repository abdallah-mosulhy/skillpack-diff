"""A self-contained, script-free HTML view of a package comparison."""

from html import escape

CSS = """
*{box-sizing:border-box}
:root{--ink:#182d32;--weak:#50646a;--line:#d8e1dd;--accent:#006451}
body{margin:0;background:#f4f7f4;color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:1000px;margin:auto;padding:30px 5% 60px}
header,.row,.stats,.flag{display:flex;align-items:center}
header{justify-content:space-between;padding-bottom:18px;border-bottom:1px solid var(--line)}
.brand{font-weight:750;font-size:17px;letter-spacing:-.4px}
.brand b{display:inline-block;background:var(--ink);color:#c8ffc0;border-radius:7px;padding:3px 7px;margin-right:8px}
.tag{font-size:11px;font-weight:700;letter-spacing:.13em;color:var(--weak)}
h1{font-size:clamp(32px,5vw,52px);margin:26px 0 6px;line-height:1.1;letter-spacing:-.048em}
p{color:var(--weak);margin:8px 0 0}
.stats{display:grid;grid-template-columns:repeat(6,1fr);margin:25px 0;gap:8px}
.stats a{background:white;padding:14px;border:1px solid var(--line);border-top:4px solid var(--c);border-radius:8px;text-decoration:none;color:var(--ink)}
.stats a:hover,.stats a:focus{outline:2px solid var(--c);outline-offset:1px}
.stats strong{display:block;font-size:28px;font-variant-numeric:tabular-nums;line-height:1.25}
.stats span{font-size:13px;font-weight:600}
.off{opacity:.7;pointer-events:none}
.same{--c:#007058}.missing,.broken{--c:#a02d20}.case{--c:#905100}.unlinked{--c:#6646ae}.changed{--c:#1d50a1}.source{--c:#50646a}
section,details{margin-top:14px;background:white;border:1px solid var(--line);border-radius:10px;padding:18px 22px;scroll-margin-top:12px}
section:target,details:target{outline:2px solid var(--c)}
h2,summary{font-size:18px;font-weight:700;color:var(--c);margin:0}
summary{cursor:pointer}
h2 span{font-size:14px;margin-left:5px}
section p,details p{font-size:14px;margin:3px 0 12px}
.row{display:block;border-top:1px solid var(--line);padding:12px 0 3px;overflow-wrap:anywhere}
code{font:14px/1.6 ui-monospace,Consolas,monospace}
.path{display:block;font-weight:700}
.route{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-top:6px}
.route code{font-size:12px;background:#eef2ef;border-radius:4px;padding:2px 6px;max-width:100%}
.route code:last-child{color:var(--c);font-weight:bold}
.route span{color:#70817c}
.hint{display:block;color:var(--weak);font-size:13px;margin-top:6px}
footer{padding:22px 0 0;font-size:13px;color:var(--weak)}
@media(max-width:740px){.stats{grid-template-columns:repeat(3,1fr)}.stats a{padding:10px}section,details{padding:14px}.tag{font-size:10px}}
@media(max-width:380px){.stats{grid-template-columns:repeat(2,1fr)}.tag{display:none}}
@media print{body{background:white}main{padding:0}.row{break-inside:avoid}}
"""

TITLES = {
    "missing": (
        "Missing",
        "Include these files at their original paths in the package.",
    ),
    "case": (
        "Case mismatch",
        "Match the spelling exactly for case-sensitive installations.",
    ),
    "unlinked": (
        "Unlinked",
        "The file exists, but the package no longer has a route to it. Check the links earlier in each chain.",
    ),
    "changed": (
        "Changed",
        "The bytes differ. Check for intentional edits or line ending conversions.",
    ),
    "broken": (
        "New dead link",
        "The package points to a new unresolved destination. Review the link in its referring document.",
    ),
    "same": ("Unchanged", "The file is still reachable and its bytes match."),
    "source": (
        "Source warnings",
        "These destinations were unresolved before packaging. They do not affect the comparison exit code.",
    ),
}


def row(item):
    path = escape(item["path"])
    chain = '<span aria-hidden="true">→</span>'.join(
        f"<code><bdi>{escape(p)}</bdi></code>" for p in item["chain"]
    )
    note = ""
    if item.get("candidates"):
        names = ", ".join(escape(s) for s in item["candidates"])
        note = f'<span class="hint">Found <code><bdi>{names}</bdi></code></span>'
    elif item.get("changed"):
        note = '<span class="hint">File contents also differ.</span>'
    return f'<div class="row"><code class="path"><bdi>{path}</bdi></code><div class="route">{chain}</div>{note}</div>'


def render(report):
    stats = []
    blocks = []
    for status, (title, detail) in TITLES.items():
        items = (
            report["source_warnings"]
            if status == "source"
            else [r for r in report["files"] if r["status"] == status]
        )
        n = len(items)
        if status != "source":
            href = f'href="#{status}"' if n else ""
            mod = "" if n else " off"
            stats.append(
                f'<a class="{status}{mod}" {href}><strong>{n:,}</strong><span>{title}</span></a>'
            )
        if not n:
            continue
        group = "details" if status == "same" else "section"
        heading = "summary" if status == "same" else "h2"
        blocks.append(
            f'<{group} class="{status}" id="{status}"><{heading}>{title} ({n:,})</{heading}><p>{detail}</p>'
        )
        blocks.extend(row(item) for item in items)
        blocks.append(f"</{group}>")
    n = report["differences"]
    headline = (
        "No packaging differences"
        if not n
        else f"{n:,} packaging difference" + ("s" if n != 1 else "")
    )
    count = report["source_files"]
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>{headline} · Skillpack Diff</title><style>{CSS}</style></head>
<body><main><header><div class="brand"><b aria-hidden="true">↳</b>Skillpack Diff</div><span class="tag">PACKAGE REPORT</span></header>
<h1>{headline}</h1><p>Checked {count:,} source {"files" if count != 1 else "file"} reachable from <code>SKILL.md</code>. Each route shows a shortest path.</p>
<nav aria-label="Jump to results" class="stats">{"".join(stats)}</nav>
{"".join(blocks)}
<footer>Paths only · No file contents embedded. Review names before sharing this report.</footer></main></body></html>"""
