"""An offline worksheet for a person's review of synthetic order descriptions."""

from html import escape
from pathlib import Path


def worksheet(path: Path, rows) -> None:
    """Write only the supplied synthetic review items. A saved copy retains each choice without browser storage."""
    entries = []
    for index, row in enumerate(rows, 1):
        source, page, paragraph, words, description, party, day = map(lambda value: escape(str(value)), row)
        where = f"Page {page}" + (f" · Paragraph {paragraph}" if paragraph != "-" else "")
        who = "Unassigned" if party == "-" else party
        due = {"?": "Check date", "-": "No fixed date"}.get(day, day)
        entries.append(f"""
<tr>
  <td><div class="meta"><b>{index:03d}</b> {source} · {where}</div>
    <p>{words}</p></td>
  <td><div class="meta">{who} · {due}</div><p>{description}</p></td>
  <td><label for="choice-{index}">Decision for item {index}</label>
    <select id="choice-{index}">
      <option value="pending">Unreviewed</option>
      <option value="same">Same meaning</option>
      <option value="changed">Meaning changed</option>
      <option value="unsure">Unsure</option>
    </select>
  </td>
</tr>""")
    path.write_text(_PAGE.replace("<!-- entries -->", "".join(entries)), encoding="utf-8")


_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Review order descriptions</title>
<style>
*{box-sizing:border-box}
:root{font:16px/1.5 system-ui,sans-serif;color:#192e37;background:white}
body{max-width:100rem;margin:0 auto;padding:2.25rem 4vw 4rem}
.kicker,th{font-size:.8rem;font-weight:700;color:#315864;letter-spacing:.06em;text-transform:uppercase}
h1{font-size:clamp(1.65rem,4vw,2.2rem);line-height:1.2;letter-spacing:-.03em;margin:.4rem 0 .8rem}
p{margin:.4rem 0 0}
header p{max-width:78ch;color:#39515a}
.bar,.actions{display:flex;align-items:center;gap:.75rem;flex-wrap:wrap}
.actions{margin:1.35rem 0 1rem}
#progress{font-weight:600}
button,select{font:inherit;cursor:pointer;border:1px solid #9aadb4;background:white;color:inherit;padding:.55rem .7rem;border-radius:4px}
button:focus-visible,select:focus-visible{outline:3px solid #1b68c0;outline-offset:2px}
#save{background:#105960;color:white;border:1px solid #105960;font-weight:600}
small{display:block;color:#415962;font-size:.88rem}
.bar{gap:.18rem;border-block:1px solid #b9c9cf;background:white;padding:.55rem 0;margin-top:1.4rem}
.bar button{border-color:transparent;padding:.35rem .65rem;font-size:.91rem}
.bar button[aria-pressed=true]{font-weight:650;color:#064c51;background:#e0f2ef;border-color:#9acac3}
.bar button:hover{border-color:#47757d}
table{border-collapse:collapse;width:100%;table-layout:fixed}
th,td{padding:1.1rem .9rem;text-align:left;vertical-align:top;border-bottom:1px solid #d6e0e2;overflow-wrap:anywhere}
th{background:#f5f8f9;padding-block:.85rem}
th:first-child{width:45%}
th:last-child{width:13rem}
td:first-child p{font:1.06rem/1.55 Georgia,serif;color:#162f39}
.meta{font-size:.85rem;color:#47616b}
.meta b{margin-right:.5rem;font-variant-numeric:tabular-nums}
select{width:100%;font-size:.95rem}
label{position:absolute;clip-path:inset(50%);overflow:hidden;width:1px;height:1px}
#empty{padding:1rem;color:#45616b}
[hidden]{display:none!important}
@media(min-width:58rem){.bar{position:sticky;top:0;z-index:1}select{scroll-margin:6rem}}
@media(max-width:48rem){
 body{padding:1.2rem 1rem}
 .bar{gap:.1rem}
 .bar button{font-size:.85rem;padding:.4rem}
 table,tbody,tr,td{display:block;width:100%}
 thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
 tr{padding:1rem 0;border-bottom:1px solid #acbfc4}
 td{padding:.4rem 0;border:0}
 td:nth-child(2)::before{content:"Suggested description";font-size:.8rem;color:#315864;font-weight:700}
}
@media print{button,.bar,small{display:none}tr{break-inside:avoid}}
</style>
</head>
<body>
<header>
<div class="kicker">Synthetic orders · Human review</div>
<h1>Review order descriptions</h1>
<p>Compare each suggestion with the original words. Check who must act, what they must do, and any amount, condition
or prohibition. The date appears separately. Choose “Unsure” if you need more context.</p>
<div class="actions"><button id="save" type="button">Save a copy</button><span id="progress" role="status"></span></div>
<small>Save a copy before closing. Open the downloaded file to resume. Your decisions stay on this device.</small>
</header>
<noscript>Turn on JavaScript to filter and save decisions.</noscript>
<nav class="bar" aria-label="Filter review items">
<button data-view="all">All</button><button data-view="pending">Unreviewed</button>
<button data-view="same">Same meaning</button><button data-view="changed">Meaning changed</button>
<button data-view="unsure">Unsure</button>
</nav>
<table aria-label="Order descriptions for review">
<thead><tr><th scope="col">Original words</th><th scope="col">Suggested description</th><th scope="col">Your decision</th></tr></thead>
<tbody><!-- entries --></tbody>
</table>
<p id="empty" hidden>No items in this view.</p>
<script>
const buttons = Array.from(document.querySelectorAll("[data-view]"))
const rows = Array.from(document.querySelectorAll("tbody tr"))
const title = {all: "All", pending: "Unreviewed", same: "Same meaning", changed: "Meaning changed", unsure: "Unsure"}
let view = "all"
const progress = document.querySelector("#progress")
function render() {
  const count = {all: rows.length, pending: 0, same: 0, changed: 0, unsure: 0}
  for (const row of rows) {
    const value = row.querySelector("select").value
    count[value]++
    row.hidden = view !== "all" && view !== value
  }
  for (const b of buttons) {
    const key = b.dataset.view
    b.textContent = title[key] + " (" + count[key] + ")"
    b.setAttribute("aria-pressed", String(key === view))
  }
  document.querySelector("#empty").hidden = count[view] !== 0
  const decided = count.same + count.changed
  let text = decided + " of " + count.all + " decided"
  if (count.unsure) text += " · " + count.unsure + " unsure"
  if (count.all && decided === count.all) {
    text += " · " + count.changed + " changed meaning"
    text += count.changed * 20 <= count.all ? " · Within the 5% limit" : " · Above the 5% limit"
  }
  progress.textContent = text
}
for (const button of buttons) button.addEventListener("click", () => { view = button.dataset.view; render() })
rows.forEach((row, i) => row.querySelector("select").addEventListener("change", () => {
  render()
  if (row.hidden) {
    const next = [...rows.slice(i + 1), ...rows.slice(0, i)].find(r => !r.hidden)
    const target = next ? next.querySelector("select") : buttons.find(b => b.dataset.view === view)
    target.focus()
  }
}))
document.querySelector("#save").addEventListener("click", () => {
  const copy = document.documentElement.cloneNode(true)
  copy.querySelectorAll("select").forEach((s,i) => {
    const pos = rows[i].querySelector("select").selectedIndex
    Array.from(s.options).forEach((o,j) => o.toggleAttribute("selected", j === pos))
  })
  const blob = new Blob(["<!doctype html>", copy.outerHTML], {type: "text/html;charset=utf-8"})
  const a = document.createElement("a")
  a.href = URL.createObjectURL(blob)
  a.download = "order-descriptions-review.html"
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
})
render()
</script>
</body></html>
"""
