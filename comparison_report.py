"""Self-contained, printable comparisons. Never include full source passages."""

import unicodedata
from html import escape

from deadlines import anchor_key

HEADINGS = {
    "consistent": "Найденные условия совпадают",
    "conflict": "Условия поставки различаются",
    "ambiguous": "Нужно уточнить условия",
    "insufficient_evidence": "Недостаточно данных",
}


def clean_field(value: str) -> str:
    """Keep control and direction overrides out of displayed document labels."""
    return "".join(
        "�" if unicodedata.category(char) in {"Cc", "Cf"} else char
        for char in " ".join(value.split())
    )


def missing_reason(result: dict) -> str:
    # A partial result can include unrelated or untrusted source passages.
    if result.get("reason") == "untrusted_text":
        return "Сравнение остановлено из-за недоверенного текста."
    if result.get("reason") == "incomplete_selection":
        return (
            f"Срок найден в {result['matched_documents']} из {result['requested_documents']} "
            "выбранных документов. Проверьте идентификаторы и текст каждого документа."
        )
    return "Для сравнения нужны сроки хотя бы из двух документов."


def review_fields(items: list[dict]) -> dict[str, str]:
    """Explain which fields to inspect, leaving the decision to compare_terms."""
    labels = {}
    if len({item["days"] for item in items}) > 1:
        labels["days"] = "Число дней"
    if len({item["basis"] for item in items}) > 1:
        labels["basis"] = "Вид дней"
    anchors = {anchor_key(item["anchor"]) for item in items}
    if len(anchors) > 1 or None in anchors:
        labels["anchor"] = "Начало отсчёта"
    return labels


def source_card(number: int, item: dict, fields: dict[str, str]) -> str:
    def field(name: str) -> str:
        value = item[name]
        return escape(clean_field(value)) if value else "Не указано"

    duration = "review" if "days" in fields or "basis" in fields else ""
    anchor = "review" if "anchor" in fields else ""
    return f"""<article id="term-{number}" aria-labelledby="name-{number}">
<h3 id="name-{number}"><bdi>{field("file")}</bdi></h3>
<a href="#term-{number}"><span class="index">№ {number:02}</span> <bdi>{field("locator")}</bdi></a>
<dl>
<div class="{duration}"><dt>Срок поставки</dt><dd>{field("duration")}</dd></div>
<div class="{anchor}"><dt>Начало отсчёта</dt><dd>{field("anchor")}</dd></div>
</dl>
</article>"""


def html_report(result: dict) -> str:
    status = result["status"]
    heading = HEADINGS[status]
    content = ""
    if status == "insufficient_evidence":
        summary = f"<p>{escape(missing_reason(result))}</p>"
    else:
        items = result["evidence"]
        fields = review_fields(items)
        count = len({item["file"] for item in items})
        summary = f"<p>Документов —&nbsp;{count} <span>·</span> Сроков —&nbsp;{len(items)}</p>"
        if fields:
            chips = "".join(f"<li>{label}</li>" for label in fields.values())
            summary += f'<div class="checks"><h2>Проверить</h2><ul>{chips}</ul></div>'
        cards = "\n".join(source_card(i, item, fields) for i, item in enumerate(items, start=1))
        content = f"""<section aria-labelledby="source-title">
<h2 id="source-title">Позиции в документах</h2>
<div class="cards">{cards}</div>
</section>
<footer>Сверьте указанные позиции с оригиналами. В отчёт вошли только распознанные сроки поставки.</footer>"""

    # All fragments are fixed templates. User-controlled values only enter escaped text nodes.
    return f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer">
<meta name="robots" content="noindex">
<link rel="icon" href="data:,">
<title>{heading} · Document Intelligence</title>
<style>{STYLE}</style>
</head>
<body class="{status}">
<main>
<header><span>Document Intelligence</span><code>{status}</code></header>
<div class="summary">
<div class="eyebrow">Сверка срока поставки</div>
<h1>{heading}</h1>
{summary}
</div>
{content}
</main>
</body>
</html>"""


STYLE = """
*{box-sizing:border-box}
body{--ink:#1d2b37;--muted:#526171;--line:#d4dde2;--tone:#405466;--wash:#e7edf1;
 margin:0;color:var(--ink);background:#f4f6f7;font:1rem/1.5 system-ui,sans-serif;overflow-wrap:anywhere}
.conflict{--tone:#943418;--wash:#ffede3}
.consistent{--tone:#116551;--wash:#dbf4ea}
.ambiguous{--tone:#765006;--wash:#fff2ca}
main{width:min(94%,62rem);margin:2rem auto;padding:clamp(1rem,4vw,3rem)}
header,.checks,ul{display:flex;flex-wrap:wrap;align-items:center;gap:.55rem}
header{padding-bottom:1.15rem;border-bottom:1px solid var(--line);justify-content:space-between}
header span{display:flex;align-items:center;gap:.6rem;font-weight:700;letter-spacing:-.02em}
header span:before{content:"";width:.9rem;height:1.1rem;border:2px solid currentColor;
 border-radius:.18rem;background:linear-gradient(currentColor,currentColor) center 36%/.55rem 2px no-repeat,
 linear-gradient(currentColor,currentColor) center 68%/.55rem 2px no-repeat}
code,li{border-radius:.35rem;color:var(--tone);background:var(--wash);padding:.3rem .6rem;font-size:.875rem;font-weight:650}
.summary{margin:clamp(1.7rem,4vw,2.7rem) 0}
.eyebrow,dt,.checks h2{color:var(--muted);font-size:.875rem;font-weight:600}
h1,h2,h3,p,ul,dl,dd{margin:0}
h1{font-size:clamp(1.85rem,4vw,2.85rem);line-height:1.12;letter-spacing:-.04em;margin:.4rem 0 1rem}
h2{font-size:1.125rem;line-height:1.3}
p,footer{color:var(--muted);max-width:65ch}
p span{padding:0 .25em}
.checks{margin-top:1.3rem}
ul{list-style:none;padding:0}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,21rem),1fr));gap:1rem;margin:1.1rem 0}
article{min-width:0;background:#fff;border:1px solid var(--line);border-radius:1rem;
 padding:clamp(1rem,3vw,1.65rem);break-inside:avoid;scroll-margin:1rem}
article:target,a:focus-visible{outline:3px solid #185398;outline-offset:3px}
h3{font-size:1.2rem}
a{display:inline-block;max-width:100%;margin:.25rem 0 .4rem;color:#24578b;
 font: .9rem/1.62 ui-monospace,monospace;text-underline-offset:.2em}
.index{margin-right:.45rem}
dl>div{border-top:1px solid var(--line);margin-top:1rem;padding-top:1rem}
dd{font-weight:550;margin-top:.25rem}
dl>div:first-child dd{font-size:clamp(1.3rem,3vw,1.7rem);line-height:1.25;font-weight:700;letter-spacing:-.025em}
.review dd{color:var(--tone)}
.review dt:before{content:"◆";color:var(--tone);font-size:.8rem;margin-right:.5rem}
footer{padding-top:.5rem;font-size:.9rem}
@page{margin:15mm}
@media print{
 body{font-size:10pt;background:white}
 main{width:100%;padding:0;margin:0}
 header,.summary,section>h2{break-after:avoid}
 .summary{margin:1rem 0}
 h1{font-size:19pt}
 .cards{display:block}
 article{border-radius:0;margin:.65rem 0;padding:.8rem}
 h3{display:inline;font-size:12pt;margin-right:1rem}
 dl{display:grid;grid-template-columns:1fr 1fr;gap:1rem}
 dl>div{margin-top:.25rem;padding-top:.45rem}
 dl>div:first-child dd{font-size:12pt}
 a{text-decoration:none}
 article:target{outline:none}
}
"""
