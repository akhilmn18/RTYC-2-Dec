"""The final research document. Built by code from approved parts and the user's
decisions. One Markdown source; .docx and the print-to-PDF page are rendered from it."""
import datetime as dt
import html
import io
import re
from typing import List

from docx import Document
from docx.shared import Pt, RGBColor

from . import rules
from .pipeline import final_status, part_by_id

LABEL = {"STRONG": "Validated", "THIN": "Partly backed", "CONFLICTED": "Disputed", "YOUR_CALL": "Your call",
         "MISSING": "No data", "NOT_COVERING": "Not covering"}


def _cell(s) -> str:
    return str(s or "").replace("|", "/").replace("\n", " ")


def _all_parts(run):
    return run["parts"] + run["removed"]


def to_markdown(run: dict) -> str:
    L: List[str] = []
    date = dt.datetime.fromisoformat(run["created"]).strftime("%d %b %Y")
    L.append("# %s" % run["topic"])
    L.append("Prepared with Factored! · %s%s" % (date, (" · " + run["purpose"]) if run["purpose"] else ""))
    if run.get("mock"):
        L.append("")
        L.append("> SAMPLE DATA. This document was produced in demo mode. Its sources are placeholders, not real research.")
    L.append("")
    ctx = run.get("context")
    if ctx:
        L.append("## Research brief")
        L.append("Confirmed by you before research started%s." % ((" on " + dt.datetime.fromisoformat(ctx["confirmed_at"]).strftime("%d %b %Y, %H:%M IST")) if ctx.get("confirmed_at") else ""))
        if ctx.get("summary"):
            L.append("")
            L.append(ctx["summary"])
        L.append("")
        L.append("- Purpose: %s" % (ctx.get("purpose") or "Not given"))
        L.append("- Audience: %s" % (ctx.get("audience") or "Not given"))
        L.append("- In scope: %s" % ("; ".join(ctx.get("in_scope") or []) or "The whole topic"))
        L.append("- Out of scope: %s" % ("; ".join(ctx.get("out_of_scope") or []) or "Nothing listed"))
        L.append("- Geography: %s · Period: %s" % (ctx.get("geography") or "Not specified", ctx.get("period") or "Not specified"))
        if ctx.get("notes"):
            L.append("- Your rules: %s" % ctx["notes"])
        L.append("")
    approved = {pid for pid, v in run["approvals"].items() if v == "approve"}
    excluded = {pid for pid, v in run["approvals"].items() if v == "exclude"}
    res = run["results"]

    L.append("## Coverage at a glance")
    L.append("| Part | Status | Evidence |")
    L.append("|---|---|---|")
    for p in _all_parts(run):
        st = final_status(run, p["id"])
        r = res.get(p["id"], {})
        if p["id"] in excluded:
            status, ev = "Excluded", "Excluded by you"
        elif st == "NOT_COVERING":
            status, ev = "Not covering", p.get("nc_reason") or "Marked not covering at a decision"
        elif st == "CONFLICTED":
            d = run["decisions"].get(p["id"], {})
            status = "Disputed → your call: Position %s" % d["position"] if d.get("choice") == "pick" else "Disputed → kept all positions"
            ev = r.get("evidence", "")
        else:
            status, ev = LABEL.get(st, st), r.get("evidence", "")
        L.append("| %s | %s | %s |" % (_cell(p["name"]), _cell(status), _cell(ev)))
    L.append("")

    L.append("## Summary")
    L.append("Each sentence carries its status in brackets.")
    for s in (run.get("brief") or {}).get("summary", []):
        if s["part"] in excluded:
            continue
        L.append("- [%s] %s" % (LABEL.get(s["status"], s["status"]), s["text"]))
    L.append("")

    L.append("## Findings by part")
    for p in run["parts"]:
        if p["id"] not in approved:
            continue
        st = final_status(run, p["id"])
        r = res.get(p["id"], {})
        L.append("### %s — %s" % (p["name"], LABEL.get(st, st)))
        L.append(r.get("answer") or "")
        if r.get("rerun_note"):
            L.append("")
            L.append("After your choice: %s" % r["rerun_note"])
        L.append("")
        L.append("Evidence:")
        for i, c in enumerate(rules.usable(run["claims"].get(p["id"], [])), 1):
            src = c["sources"][0]
            more = " (+%d more pages)" % (len(c["sources"]) - 1) if len(c["sources"]) > 1 else ""
            bits = ", ".join(x for x in [c["value"], c["year"], c["scope"]] if x)
            L.append("%d. %s — %s. Origin: %s. Source: [%s](%s) (%s)%s" % (
                i, c["text"], bits or "no figure", c["origin"] or "unknown", src["domain"], src["url"], c["type"], more))
        L.append("")

    disputed = [p for p in run["parts"] if p["id"] in run["decisions"]]
    if disputed:
        L.append("## Points of contention and your decisions")
        for p in disputed:
            d = run["decisions"][p["id"]]
            r = res[p["id"]]
            L.append("### %s" % p["name"])
            L.append("| Position | Value | Measure | Who says it | Why it differs |")
            L.append("|---|---|---|---|---|")
            for pos in r["positions"]:
                tag = " (chosen)" if d.get("position") == pos["id"] else ""
                why = pos.get("why") or ("Real disagreement" if pos["tag"] == "REAL" else "Different measure")
                L.append("| %s%s | %s | %s | %s | %s |" % (pos["id"], tag, _cell(pos["value"]), _cell(pos["measure"]), _cell(pos["who"]), _cell(why)))
            at = dt.datetime.fromisoformat(d["at"]).strftime("%d %b %Y, %H:%M IST")
            if d["choice"] == "pick":
                L.append("Decision: Position %s, chosen by you on %s. Alternatives kept above." % (d["position"], at))
            elif d["choice"] == "keep_all":
                L.append("Decision: keep all positions and compare, chosen by you on %s." % at)
            else:
                L.append("Decision: marked not covering by you on %s." % at)
            L.append("")

    L.append("## Not in this report")
    L.append("| Part | Why | What we searched | How you could get it |")
    L.append("|---|---|---|---|")
    for p in _all_parts(run):
        st = final_status(run, p["id"])
        r = res.get(p["id"], {})
        q = "; ".join(run["queries"].get(p["id"], [])[:4]) or "Not searched"
        if p["id"] in excluded:
            L.append("| %s | Excluded by you | %s | — |" % (_cell(p["name"]), _cell(q)))
        elif st == "NOT_COVERING":
            L.append("| %s | %s | %s | — |" % (_cell(p["name"]), _cell(p.get("nc_reason") or "Marked not covering at a decision"), _cell(q)))
        elif st == "MISSING":
            L.append("| %s | No data after %d searches | %s | %s |" % (_cell(p["name"]), 2 + r.get("rounds", 0), _cell(q), _cell(r.get("how_to_get"))))
        elif st == "THIN" and p["id"] in approved:
            L.append("| %s | Partly backed: %s | %s | %s |" % (_cell(p["name"]), _cell(r.get("evidence")), _cell(q), _cell(r.get("how_to_get"))))
    L.append("")

    L.append("## Sources")
    seen, n = set(), 0
    for p in run["parts"]:
        if p["id"] not in approved:
            continue
        for c in rules.usable(run["claims"].get(p["id"], [])):
            for s in c["sources"]:
                if s["url"] in seen:
                    continue
                seen.add(s["url"])
                n += 1
                L.append("%d. %s — %s — %s — %s — origin: %s" % (n, s["domain"], s["title"], s["url"], c["type"], c["origin"] or "unknown"))
    if not n:
        L.append("No sources: no part was approved.")
    L.append("")

    L.append("## Method")
    L.append("Planned the research before searching. Searched each part from two angles (main and counter), "
             "and searched again with other source types where evidence was missing or thin.")
    L.append("Status set by fixed rules in code: Validated = 2+ independent origins; Partly backed = 1 origin or data older than 3 years; "
             "Disputed = same measure more than 25% apart, or opposite conclusions; No data = nothing sourced. "
             "Pages quoting the same report count as one origin. Claims without a source page were not used.")
    L.append("Disagreements were shown, not resolved. Directions were chosen by the user. Model: %s." % run.get("model", ""))
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- docx

_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def _plain(s: str) -> str:
    return _LINK.sub(lambda m: "%s (%s)" % (m.group(1), m.group(2)), s)


def to_docx(run: dict) -> bytes:
    md = to_markdown(run)
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Arial"
    st.font.size = Pt(10.5)
    table_rows: List[List[str]] = []

    def flush():
        nonlocal table_rows
        rows = [r for r in table_rows if not all(re.fullmatch(r"-+", c.strip()) for c in r)]
        if rows:
            t = doc.add_table(rows=len(rows), cols=len(rows[0]))
            t.style = "Table Grid"
            for i, r in enumerate(rows):
                for j, c in enumerate(r[: len(rows[0])]):
                    cell = t.cell(i, j)
                    cell.text = _plain(c.strip())
                    if i == 0:
                        for run_ in cell.paragraphs[0].runs:
                            run_.bold = True
        table_rows = []

    for line in md.splitlines():
        if line.startswith("|"):
            table_rows.append(line.strip("|").split("|"))
            continue
        flush()
        if line.startswith("# "):
            doc.add_heading(line[2:], 0)
        elif line.startswith("## "):
            doc.add_heading(line[3:], 1)
        elif line.startswith("### "):
            doc.add_heading(line[4:], 2)
        elif line.startswith("- "):
            doc.add_paragraph(_plain(line[2:]), style="List Bullet")
        elif re.match(r"^\d+\. ", line):
            doc.add_paragraph(_plain(re.sub(r"^\d+\. ", "", line)), style="List Number")
        elif line.startswith("> "):
            p = doc.add_paragraph()
            r = p.add_run(line[2:])
            r.bold = True
            r.font.color.rgb = RGBColor(0x96, 0x24, 0x1B)
        elif line.strip():
            doc.add_paragraph(_plain(line))
    flush()
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- html (preview and print-to-PDF)

def _inline(s: str) -> str:
    s = html.escape(s)
    return _LINK.sub(lambda m: '<a href="%s">%s</a>' % (m.group(2), m.group(1)), s)


def md_to_html(md: str) -> str:
    out, rows = [], []
    in_ol = in_ul = False

    def close_lists():
        nonlocal in_ol, in_ul
        if in_ol:
            out.append("</ol>")
        if in_ul:
            out.append("</ul>")
        in_ol = in_ul = False

    def flush():
        nonlocal rows
        rows_ = [r for r in rows if not all(re.fullmatch(r"-+", c.strip()) for c in r)]
        if rows_:
            out.append('<div class="tw"><table>')
            for i, r in enumerate(rows_):
                tag = "th" if i == 0 else "td"
                out.append("<tr>" + "".join("<%s>%s</%s>" % (tag, _inline(c.strip()), tag) for c in r) + "</tr>")
            out.append("</table></div>")
        rows = []

    for line in md.splitlines():
        if line.startswith("|"):
            close_lists()
            rows.append(line.strip("|").split("|"))
            continue
        flush()
        m = re.match(r"^(#{1,3}) (.*)", line)
        if m:
            close_lists()
            n = len(m.group(1))
            out.append("<h%d>%s</h%d>" % (n, _inline(m.group(2)), n))
        elif line.startswith("- "):
            if not in_ul:
                close_lists()
                out.append("<ul>")
                in_ul = True
            item = _inline(line[2:])
            item = re.sub(r"^\[([^\]]+)\]", r'<span class="tag">\1</span>', item)
            out.append("<li>%s</li>" % item)
        elif re.match(r"^\d+\. ", line):
            if not in_ol:
                close_lists()
                out.append("<ol>")
                in_ol = True
            out.append("<li>%s</li>" % _inline(re.sub(r"^\d+\. ", "", line)))
        elif line.startswith("> "):
            close_lists()
            out.append('<p class="warn">%s</p>' % _inline(line[2:]))
        elif line.strip():
            close_lists()
            out.append("<p>%s</p>" % _inline(line))
        else:
            close_lists()
    flush()
    close_lists()
    return "\n".join(out)


PRINT_CSS = """
body{font-family:Archivo,Arial,sans-serif;color:#000;max-width:820px;margin:32px auto;padding:0 20px;line-height:1.55;font-size:14px}
h1{font-weight:800;letter-spacing:-.035em;font-size:30px;line-height:1.1;margin:0 0 6px}
h2{font-weight:800;letter-spacing:-.02em;font-size:19px;margin:28px 0 8px;border-top:3px solid #FFC20E;padding-top:10px}
h3{font-size:15px;margin:18px 0 6px}
table{border-collapse:collapse;width:100%;font-size:12.5px}th,td{border:1px solid #E0E0E0;padding:6px 8px;text-align:left;vertical-align:top}
th{background:#000;color:#fff;font-weight:700}.tw{overflow-x:auto}
a{color:#2F2A8F;word-break:break-all}.tag{display:inline-block;font-size:10.5px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;border:1px solid #000;border-radius:2px;padding:0 5px;margin-right:6px}
.warn{background:#FBE3E1;color:#96241B;padding:8px 12px;font-weight:700;border-radius:4px}
@media print{a{color:#000}body{margin:0}}
"""


def to_print_html(run: dict) -> str:
    body = md_to_html(to_markdown(run))
    return ("<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>%s · Factored!</title><link href='https://fonts.googleapis.com/css2?family=Archivo:wght@400;700;800&display=swap' rel='stylesheet'>"
            "<style>%s</style></head><body>%s<script>window.onload=function(){setTimeout(function(){window.print()},400)}</script></body></html>"
            % (html.escape(run["topic"]), PRINT_CSS, body))
