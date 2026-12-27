#!/usr/bin/env python3
"""DenNews: собирает статический сайт из еженедельных отчётов (markdown).

Вход:  src/<rubric>-YYYY-MM-DD.md   (rubric = nauka | prom)
Выход: docs/  (index.html, archive.html, about.html, issues/*.html, style.css)

Перед публикацией из текста удаляется всё личное: разделы с возможностями
для продаж, деньгами, библиотекой, ссылки на claude.ai, пути к локальным папкам,
обращения на «ты/вы».
"""
import datetime as dt
import html
import json
import pathlib
import re
import sys

import markdown

ROOT = pathlib.Path(__file__).resolve().parent
SRC = ROOT / "src"
OUT = ROOT / "docs"
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))

RUBRICS = {
    "nauka": {"name": "Наука за неделю", "short": "Наука", "color": "nauka"},
    "prom": {"name": "Промышленность за неделю", "short": "Промышленность", "color": "prom"},
}
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]

# ---------------------------------------------------------------- очистка

DROP_SECTIONS = re.compile(
    r"^(Возможност|Деньги|Книги и статьи|Индекс скачанных|Что почитать|"
    r"Библиотек|В библиотеку|Для Дениса|Личное)", re.I)
DROP_PARAGRAPH = re.compile(
    r"Копатыч|Пробел библиотеки|claude\.ai|D:\\\\|D:\\|darkstar|Из библиотеки|"
    r"Сплитекс|Глоботэк|Фобос|МС Сервис|Денис", re.I)
DROP_SENTENCE = re.compile(
    r"\b(тво[йеёия]\w*|ваш\w*|вам|вас|тебе|тебя)\b", re.I)
INLINE_CLEAN = [
    (re.compile(r"[;,]?\s*(обе |оба |тоже |)есть в библиотеке"), ""),
    (re.compile(r"[;,]?\s*обе в библиотеке"), ""),
    (re.compile(r"\s*\(\s*\)"), ""),
]
BYLINE = re.compile(r"^.*@\w+.*$")


def split_blocks(text):
    return re.split(r"\n\s*\n", text.strip())


def clean_sentences(block):
    """Убрать предложения с обращением на «ты/вы» (кроме таблиц и списков ссылок)."""
    if block.lstrip().startswith("|"):
        return block
    parts = re.split(r"(?<=[.!?])\s+", block)
    kept = []
    for p in parts:
        if DROP_SENTENCE.search(p):
            label = re.match(r"^(\s*(?:- )?\*\*[^*]+\*\*)", p)
            if label and not kept:
                kept.append(label.group(1))   # сохранить жирную подпись абзаца
            continue
        kept.append(p)
    return " ".join(kept).strip()


def sanitize(md):
    blocks = split_blocks(md)
    out = []
    skipping = False      # внутри удаляемого раздела ##
    skip_list = False     # список сразу после удалённого абзаца-заголовка
    for b in blocks:
        first = b.lstrip()
        if first.startswith("## "):
            skipping = bool(DROP_SECTIONS.match(first[3:].strip()))
            skip_list = False
            if skipping:
                continue
        elif first.startswith("# "):
            skipping = False
        if skipping:
            continue
        if skip_list and first.startswith(("- ", "* ", "1. ")):
            continue
        skip_list = False
        if BYLINE.match(first.splitlines()[0]) and len(first) < 80:
            continue
        if DROP_PARAGRAPH.search(b):
            # если это строка-подзаголовок списка — выкинуть и список после неё
            if not first.startswith(("- ", "* ", "|")) and len(first) < 120:
                skip_list = True
            if first.startswith(("- ", "* ")):
                lines = [l for l in b.splitlines() if not DROP_PARAGRAPH.search(l)]
                if lines:
                    out.append("\n".join(lines))
            continue
        for rx, rep in INLINE_CLEAN:
            b = rx.sub(rep, b)
        b = clean_sentences(b)
        if b:
            out.append(b)
    text = "\n\n".join(out) + "\n"
    # экранированные бэкслеши экспорта
    text = text.replace("\\\\", "\\")
    return text


LEAK = re.compile(r"Денис|@Denis|Сплитекс|Глоботэк|Фобос|МС Сервис|Полюс\b|Росатом|"
                  r"Копатыч|библиотек|claude\.ai|D:\\|твое|твоей|твоём|ваш", re.I)


def check_leaks(name, text):
    hits = [l for l in text.splitlines() if LEAK.search(l)]
    return [(name, h[:160]) for h in hits]


# ---------------------------------------------------------------- данные

def parse_issue(path):
    m = re.match(r"(nauka|prom)-(\d{4}-\d{2}-\d{2})\.md$", path.name)
    if not m:
        return None
    rubric, d = m.group(1), dt.date.fromisoformat(m.group(2))
    raw = path.read_text(encoding="utf-8")
    text = sanitize(raw)
    title_m = re.search(r"^# (.+)$", text, re.M)
    title = title_m.group(1).strip() if title_m else RUBRICS[rubric]["name"]
    body = re.sub(r"^# .+\n", "", text, count=1, flags=re.M)
    lead = extract_lead(body)
    # неделя = ближайшее воскресенье не позже даты (+1 день допуска)
    week_end = d - dt.timedelta(days=(d.weekday() + 1) % 7)
    return {
        "rubric": rubric, "date": d, "week_end": week_end, "title": title,
        "body_md": body, "lead": lead, "slug": f"{d.isoformat()}-{rubric}",
        "src": path.name,
    }


def extract_lead(body):
    """Первый содержательный абзац после «Главный вывод»."""
    blocks = split_blocks(body)
    for i, b in enumerate(blocks):
        s = b.strip()
        if s.startswith("## ") and "главн" in s.lower():
            for nb in blocks[i + 1:]:
                t = nb.strip()
                if t and not t.startswith(("#", "|", "-")):
                    return plain(t)
        if s.startswith("**Главный вывод"):
            return plain(re.sub(r"^\*\*Главный вывод\.?\*\*\s*", "", s))
    for b in blocks:
        t = b.strip()
        if t and not t.startswith(("#", "|", "-")):
            return plain(t)
    return ""


def plain(t):
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = re.sub(r"[*_`]", "", t)
    return t.strip()


def ru_date(d):
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


# ---------------------------------------------------------------- HTML

HERO_SVG = """<svg class="hero-art" viewBox="0 0 720 220" role="img" aria-label="Наука и промышленность" xmlns="http://www.w3.org/2000/svg">
<defs>
 <radialGradient id="pl" cx="35%" cy="35%"><stop offset="0" stop-color="#8be6f2"/><stop offset="1" stop-color="#1f7a8c"/></radialGradient>
 <linearGradient id="fl" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#ff7a3d"/><stop offset="1" stop-color="#ffd84a"/></linearGradient>
</defs>
<g fill="#fff" opacity=".8"><circle cx="30" cy="30" r="1.5"/><circle cx="160" cy="22" r="1.2"/><circle cx="300" cy="35" r="1.6"/><circle cx="20" cy="150" r="1.2"/><circle cx="330" cy="100" r="1.1"/><circle cx="130" cy="185" r="1.3"/><circle cx="270" cy="120" r="1"/></g>
<g><circle cx="90" cy="88" r="32" fill="url(#pl)"/>
 <ellipse cx="90" cy="88" rx="58" ry="12" fill="none" stroke="#ff7b7b" stroke-width="3" transform="rotate(-18 90 88)"/></g>
<g fill="none" stroke="#9fe3f0" stroke-width="2.2">
 <ellipse cx="230" cy="70" rx="36" ry="12"/><ellipse cx="230" cy="70" rx="36" ry="12" transform="rotate(60 230 70)"/><ellipse cx="230" cy="70" rx="36" ry="12" transform="rotate(120 230 70)"/></g>
<circle cx="230" cy="70" r="5" fill="#ff7b7b"/>
<g fill="none" stroke-width="2.6" stroke-linecap="round">
 <path d="M150 155 C170 132 190 132 210 155 S250 178 270 155 S310 132 330 155" stroke="#5fd0e0"/>
 <path d="M150 155 C170 178 190 178 210 155 S250 132 270 155 S310 178 330 155" stroke="#ff7b7b"/></g>
<g stroke="#cfe8f3" stroke-width="1.6" opacity=".8">
 <line x1="180" y1="142" x2="180" y2="168"/><line x1="240" y1="142" x2="240" y2="168"/><line x1="300" y1="142" x2="300" y2="168"/>
 <line x1="165" y1="148" x2="165" y2="162"/><line x1="195" y1="148" x2="195" y2="162"/><line x1="225" y1="148" x2="225" y2="162"/>
 <line x1="255" y1="148" x2="255" y2="162"/><line x1="285" y1="148" x2="285" y2="162"/><line x1="315" y1="148" x2="315" y2="162"/></g>
<path d="M330 155 H372 V180 H420" fill="none" stroke="#ff7b7b" stroke-width="2" stroke-dasharray="5 5"/>
<circle cx="372" cy="155" r="3" fill="#ff7b7b"/>
<g fill="rgba(255,255,255,.12)" stroke="#cfe8f3" stroke-width="2">
 <rect x="420" y="72" width="28" height="128" rx="7"/><rect x="456" y="42" width="22" height="158" rx="6"/>
 <rect x="500" y="150" width="72" height="50"/><ellipse cx="536" cy="150" rx="36" ry="8"/>
 <rect x="640" y="92" width="18" height="108"/></g>
<g stroke="#cfe8f3" stroke-width="1.4" opacity=".7">
 <line x1="420" y1="100" x2="448" y2="100"/><line x1="420" y1="130" x2="448" y2="130"/><line x1="420" y1="160" x2="448" y2="160"/>
 <line x1="456" y1="80" x2="478" y2="80"/><line x1="456" y1="115" x2="478" y2="115"/><line x1="456" y1="150" x2="478" y2="150"/></g>
<path d="M448 185 H500 M478 120 H492 V150" fill="none" stroke="#cfe8f3" stroke-width="2.5"/>
<line x1="604" y1="200" x2="604" y2="70" stroke="#cfe8f3" stroke-width="3"/>
<path d="M604 68 C594 56 598 44 604 32 C606 42 614 46 612 56 C611 62 608 66 604 68 Z" fill="url(#fl)"/>
<g fill="rgba(255,255,255,.35)"><circle cx="652" cy="80" r="9"/><circle cx="664" cy="66" r="12"/><circle cx="684" cy="54" r="15"/></g>
<g><circle cx="690" cy="150" r="20" fill="none" stroke="#ff7b7b" stroke-width="8" stroke-dasharray="6 5"/>
 <circle cx="690" cy="150" r="13" fill="none" stroke="#ff7b7b" stroke-width="3"/><circle cx="690" cy="150" r="4" fill="#ff7b7b"/></g>
<line x1="0" y1="200" x2="720" y2="200" stroke="#cfe8f3" stroke-width="2" opacity=".6"/>
</svg>"""

ICONS = {
 "nauka": '<svg viewBox="0 0 32 32" class="ico" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="1.8"><ellipse cx="16" cy="16" rx="13" ry="5"/><ellipse cx="16" cy="16" rx="13" ry="5" transform="rotate(60 16 16)"/><ellipse cx="16" cy="16" rx="13" ry="5" transform="rotate(120 16 16)"/></g><circle cx="16" cy="16" r="2.6" fill="currentColor"/></svg>',
 "prom": '<svg viewBox="0 0 32 32" class="ico" aria-hidden="true"><path d="M3 28 V15 L10 19 V15 L17 19 V15 L24 19 V6 H28 V28 Z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><rect x="8" y="22" width="3" height="3" fill="currentColor"/><rect x="15" y="22" width="3" height="3" fill="currentColor"/><rect x="22" y="22" width="3" height="3" fill="currentColor"/></svg>',
}


def counter_snippet():
    mid = str(CONFIG.get("yandex_metrika_id") or "").strip()
    if not mid.isdigit():
        return "", ""
    head = f"""<script type="text/javascript">
(function(m,e,t,r,i,k,a){{m[i]=m[i]||function(){{(m[i].a=m[i].a||[]).push(arguments)}};
m[i].l=1*new Date();for(var j=0;j<document.scripts.length;j++){{if(document.scripts[j].src===r)return;}}
k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,a.parentNode.insertBefore(k,a)}})
(window,document,"script","https://mc.yandex.ru/metrika/tag.js","ym");
ym({mid},"init",{{clickmap:true,trackLinks:true,accurateTrackBounce:true}});
</script><noscript><div><img src="https://mc.yandex.ru/watch/{mid}" style="position:absolute;left:-9999px;" alt=""></div></noscript>"""
    badge = (f'<a class="counter" href="https://metrika.yandex.ru/stat/?id={mid}&amp;from=informer" '
             f'target="_blank" rel="nofollow"><img src="https://informer.yandex.ru/informer/{mid}/3_1_FFFFFFFF_EFEFEFFF_0_pageviews" '
             f'style="width:88px;height:31px;border:0" alt="Яндекс.Метрика" title="Просмотры за сегодня"></a>')
    return head, badge


def page(title, content, rel="", description=""):
    head_counter, badge = counter_snippet()
    site = html.escape(CONFIG["site_name"])
    desc = html.escape(description or CONFIG["tagline"])
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="claude:search" content="DenNews — сайт с еженедельными обзорами науки и промышленности: свежая неделя на главной и архив по неделям. Карточки рубрик, тематическая иллюстрация с атомом, ДНК и заводскими колоннами, страницы выпусков с источниками.">
<meta name="description" content="{desc}">
<meta property="og:title" content="{html.escape(title)}">
<meta property="og:description" content="{desc}">
<meta property="og:site_name" content="{site}">
<link rel="stylesheet" href="{rel}style.css">
<link rel="icon" href="{rel}favicon.svg" type="image/svg+xml">
{head_counter}
</head>
<body>
<header class="top">
  <div class="wrap top-in">
    <a class="logo" href="{rel}index.html"><span class="logo-d">Den</span>News</a>
    <nav>
      <a href="{rel}index.html">Свежее</a>
      <a href="{rel}archive.html">Архив</a>
      <a href="{rel}about.html">О проекте</a>
    </nav>
  </div>
</header>
<main class="wrap">
{content}
</main>
<footer class="foot">
  <div class="wrap foot-in">
    <p>{site} — {html.escape(CONFIG["tagline"])}. Выпуски выходят по выходным.</p>
    <p class="muted">Обзоры готовятся с помощью ИИ-ассистента Claude по открытым источникам; у каждой новости есть ссылка на первоисточник. Это не инвестиционная, медицинская или инженерная рекомендация.</p>
    {badge}
  </div>
</footer>
</body>
</html>
"""


def render_issue(it, prev_it, next_it):
    md = markdown.Markdown(extensions=["tables", "sane_lists", "smarty"],
                           extension_configs={"smarty": {"substitutions": {
                               "left-double-quote": "«", "right-double-quote": "»"}}})
    body = md.convert(it["body_md"])
    body = re.sub(r'<a href="(https?://[^"]+)"', r'<a href="\1" target="_blank" rel="noopener"', body)
    r = RUBRICS[it["rubric"]]
    nav = []
    if prev_it:
        nav.append(f'<a href="{prev_it["slug"]}.html">← {html.escape(prev_it["title"])}</a>')
    if next_it:
        nav.append(f'<a class="next" href="{next_it["slug"]}.html">{html.escape(next_it["title"])} →</a>')
    content = f"""
<article class="issue {r['color']}">
  <header class="issue-head {r['color']}">
    <span class="head-ico">{ICONS[it['rubric']]}</span>
    <p class="kicker light">{r['short']} · {ru_date(it['date'])}</p>
    <h1>{html.escape(it['title'])}</h1>
  </header>
  <div class="prose">{body}</div>
  <nav class="pager">{''.join(nav)}</nav>
</article>"""
    return page(f"{it['title']} — {CONFIG['site_name']}", content, rel="../",
                description=it["lead"][:200])


def short_lead(t, n=300):
    if len(t) <= n:
        return t
    cut = t[:n]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return (cut[:end + 1] if end > 120 else cut.rsplit(" ", 1)[0] + "…")


def card(it, rel=""):
    r = RUBRICS[it["rubric"]]
    lead = html.escape(short_lead(it["lead"]))
    return f"""<a class="card {r['color']}" href="{rel}issues/{it['slug']}.html">
  <span class="card-ico {r['color']}">{ICONS[it['rubric']]}</span>
  <span class="kicker {r['color']}">{r['short']}</span>
  <h3>{html.escape(it['title'])}</h3>
  <p>{lead}</p>
  <span class="more">Читать выпуск →</span>
</a>"""


def weeks(issues):
    by = {}
    for it in issues:
        by.setdefault(it["week_end"], []).append(it)
    for k in by:
        by[k].sort(key=lambda x: list(RUBRICS).index(x["rubric"]))
    return sorted(by.items(), key=lambda kv: kv[0], reverse=True)


def week_label(end):
    start = end - dt.timedelta(days=6)
    if start.month == end.month:
        return f"{start.day}–{end.day} {MONTHS[end.month - 1]} {end.year}"
    return f"{start.day} {MONTHS[start.month - 1]} – {end.day} {MONTHS[end.month - 1]} {end.year}"


def render_index(issues):
    ws = weeks(issues)
    latest_end, latest = ws[0]
    cards = "\n".join(card(it) for it in latest)
    recent = ""
    for end, its in ws[1:5]:
        links = " · ".join(f'<a href="issues/{it["slug"]}.html">{RUBRICS[it["rubric"]]["short"]}</a>' for it in its)
        recent += f'<li><span>{week_label(end)}</span> {links}</li>\n'
    content = f"""
<section class="hero">
  <div class="hero-text">
    <p class="hero-kicker">Еженедельный обзор</p>
    <h1>Наука и промышленность <span>за неделю</span></h1>
    <p>Что нового в науке и что реально внедряют на заводах мира — коротко, с цифрами и ссылками на первоисточники.</p>
  </div>
  {HERO_SVG}
</section>
<section>
  <h2 class="week">Неделя {week_label(latest_end)}</h2>
  <div class="cards">{cards}</div>
</section>
<section class="recent">
  <h2>Прошлые недели</h2>
  <ul class="weeks">{recent}</ul>
  <p><a href="archive.html">Весь архив →</a></p>
</section>"""
    return page(f"{CONFIG['site_name']} — наука и промышленность за неделю", content)


def render_archive(issues):
    rows = ""
    for end, its in weeks(issues):
        items = "".join(
            f'<li><span class="kicker {RUBRICS[it["rubric"]]["color"]}">{ICONS[it["rubric"]]} {RUBRICS[it["rubric"]]["short"]}</span> '
            f'<a href="issues/{it["slug"]}.html">{html.escape(it["title"])}</a></li>' for it in its)
        rows += f'<section class="arch-week"><h2>{week_label(end)}</h2><ul>{items}</ul></section>\n'
    return page(f"Архив — {CONFIG['site_name']}", f"<h1>Архив по неделям</h1>\n{rows}")


def render_about():
    content = f"""<article class="prose about">
<h1>О проекте</h1>
<p><b>{html.escape(CONFIG['site_name'])}</b> — два еженедельных обзора.</p>
<ul>
<li><b>Наука за неделю</b> — главные научные результаты: космология, физика, биология, медицина, ИИ. Простыми словами и с оценкой надёжности: рецензировано, препринт или пересказ.</li>
<li><b>Промышленность за неделю</b> — новые технологии на заводах мира: нефтепереработка и нефтехимия, химия, энергетика, АСУ ТП, промышленный ИИ, роботы, кибербезопасность. У каждой новости — кто и где внедрил, эффект в цифрах и кто его заявил.</li>
</ul>
<p>Правило проекта: цифры приводятся только так, как они указаны в источнике, и с пометкой, кто их заявил. Догадки отделены от фактов.</p>
<p>Обзоры готовятся с помощью ИИ-ассистента Claude (Anthropic) по открытым источникам и проверяются по ссылкам на первоисточники. Ошибки возможны — проверяйте важное по ссылкам.</p>
</article>"""
    return page(f"О проекте — {CONFIG['site_name']}", content)


FAVICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="#0b4f8a"/><text x="32" y="44" font-family="Georgia,serif" font-size="34" font-weight="700" text-anchor="middle" fill="#ffffff">D</text></svg>"""


def main():
    issues = [p for p in (parse_issue(f) for f in sorted(SRC.glob("*.md"))) if p]
    skip = set(CONFIG.get("skip_sources", []))
    issues = [it for it in issues if it["src"] not in skip]
    issues.sort(key=lambda x: (x["date"], x["rubric"]))
    leaks = []
    for it in issues:
        leaks += check_leaks(it["src"], it["body_md"])
    if leaks:
        print("ВНИМАНИЕ: возможные личные данные:", file=sys.stderr)
        for n, h in leaks:
            print(f"  {n}: {h}", file=sys.stderr)
        if "--force" not in sys.argv:
            sys.exit(2)
    (OUT / "issues").mkdir(parents=True, exist_ok=True)
    for f in (OUT / "issues").glob("*.html"):
        f.unlink()
    by_rubric = {}
    for it in issues:
        by_rubric.setdefault(it["rubric"], []).append(it)
    for lst in by_rubric.values():
        for i, it in enumerate(lst):
            prev_it = lst[i - 1] if i > 0 else None
            next_it = lst[i + 1] if i + 1 < len(lst) else None
            (OUT / "issues" / f"{it['slug']}.html").write_text(
                render_issue(it, prev_it, next_it), encoding="utf-8")
    (OUT / "index.html").write_text(render_index(issues), encoding="utf-8")
    (OUT / "archive.html").write_text(render_archive(issues), encoding="utf-8")
    (OUT / "about.html").write_text(render_about(), encoding="utf-8")
    (OUT / "style.css").write_text((ROOT / "style.css").read_text(encoding="utf-8"), encoding="utf-8")
    (OUT / "favicon.svg").write_text(FAVICON, encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    if CONFIG.get("domain"):
        (OUT / "CNAME").write_text(CONFIG["domain"].strip() + "\n", encoding="utf-8")
    print(f"Собрано выпусков: {len(issues)}; недель: {len(weeks(issues))}")


if __name__ == "__main__":
    main()
