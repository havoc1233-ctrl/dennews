#!/usr/bin/env python3
"""DenNews: собирает двуязычный статический сайт из выпусков (markdown).

Вход:  src/<rubric>-YYYY-MM-DD.md      русский выпуск (rubric = nauka | prom)
       src/en/<то же имя>.md           английский перевод
       _pages/ru|en/*.html             постоянные страницы (Лаборатория, Контакты, О проекте)
Выход: корень репозитория (русская версия) и en/ (английская).
       GitHub Pages раздаёт сайт из корня ветки main.

Перед публикацией из выпусков удаляется всё личное; если что-то осталось, сборка останавливается.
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
OUT = ROOT
PAGES = ROOT / "_pages"
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))

LANGS = ("ru", "en")
RUBRICS = {
    "nauka": {"color": "nauka",
              "ru": {"name": "Наука за неделю", "short": "Наука"},
              "en": {"name": "Science This Week", "short": "Science"}},
    "prom": {"color": "prom",
             "ru": {"name": "Промышленность за неделю", "short": "Промышленность"},
             "en": {"name": "Industry This Week", "short": "Industry"}},
}
MONTHS = {
    "ru": ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
           "августа", "сентября", "октября", "ноября", "декабря"],
    "en": ["January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"],
}
TXT = {
    "ru": {
        "tagline": "наука и промышленность за неделю",
        "nav": [("index.html", "Свежее"), ("archive.html", "Архив"), ("lab.html", "Лаборатория"),
                ("about.html", "О проекте"), ("contacts.html", "Контакты")],
        "switch": "EN", "switch_title": "English version", "back": "← Назад",
        "foot": "Новые выпуски два раза в неделю.",
        "legal": "Обзоры готовятся с помощью ИИ-ассистента Claude по открытым источникам; у каждой новости есть ссылка на первоисточник. Это не инвестиционная, медицинская или инженерная рекомендация.",
        "counter": "Яндекс.Метрика", "counter_t": "Просмотры за сегодня",
        "read": "Читать выпуск →", "kicker": "Новости два раза в неделю",
        "h1": "Наука и промышленность <span>за неделю</span>",
        "intro": "Что нового в науке и что реально внедряют на заводах мира — коротко, с цифрами и ссылками на первоисточники.",
        "art": "Наука и промышленность", "fresh": "Свежие выпуски", "past": "Прошлые выпуски",
        "all": "Весь архив →", "archive": "Архив", "archive_h1": "Архив по неделям",
        "lab": "Лаборатория", "lab_text": "Наши исследования ИИ: индикатор достоверности ответов нейросетей и непрерывная работа ИИ-агентов. Что проверяем, как и что получается.",
        "open": "Открыть →", "home_title": "наука и промышленность за неделю",
    },
    "en": {
        "tagline": "science and industry, week by week",
        "nav": [("index.html", "Latest"), ("archive.html", "Archive"), ("lab.html", "Lab"),
                ("about.html", "About"), ("contacts.html", "Contact")],
        "switch": "RU", "switch_title": "Русская версия", "back": "← Back",
        "foot": "New issues twice a week.",
        "legal": "The reviews are prepared from open sources with the help of the AI assistant Claude; every story links to its source. This is not investment, medical or engineering advice.",
        "counter": "Yandex Metrica", "counter_t": "Views today",
        "read": "Read the issue →", "kicker": "News twice a week",
        "h1": "Science and industry, <span>week by week</span>",
        "intro": "What is new in science and what plants around the world are actually deploying: short, with figures and links to the sources.",
        "art": "Science and industry", "fresh": "Latest issues", "past": "Earlier issues",
        "all": "Full archive →", "archive": "Archive", "archive_h1": "Archive by week",
        "lab": "Lab", "lab_text": "Our AI research: a reliability indicator for neural network answers and continuous work by AI agents. What we test, how, and what comes out of it.",
        "open": "Open →", "home_title": "science and industry, week by week",
    },
}
FRESH = 4   # сколько последних выпусков показывать карточками на главной

# ---------------------------------------------------------------- очистка

DROP_SECTIONS = re.compile(
    r"^(Возможност|Деньги|Книги и статьи|Индекс скачанных|Что почитать|"
    r"Библиотек|В библиотеку|Для Дениса|Личное|"
    r"Opportunit|Money|Library|Books and)", re.I)
DROP_PARAGRAPH = re.compile(
    r"Копатыч|Пробел библиотеки|claude\.ai|D:\\\\|D:\\|darkstar|Из библиотеки|"
    r"Сплитекс|Глоботэк|Фобос|МС Сервис|Денис|"
    r"Kopatych|Splitex|Globotek|Indasoft|Innostage|\\bDenis\\b", re.I)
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


def clean_line(line):
    if line.lstrip().startswith("|"):
        return line
    kept = []
    for p in re.split(r"(?<=[.!?])\s+", line):
        if DROP_SENTENCE.search(p):
            label = re.match(r"^(\s*(?:- )?\*\*[^*]+\*\*)", p)
            if label and not kept:
                kept.append(label.group(1))   # сохранить жирную подпись абзаца
            continue
        kept.append(p)
    return " ".join(kept).rstrip()


def clean_sentences(block):
    """Убрать предложения с обращением на «ты/вы». Построчно, чтобы не склеивать пункты списков."""
    lines = [clean_line(l) for l in block.splitlines()]
    return "\n".join(l for l in lines if l.strip() not in ("", "-")).strip()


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
    text = text.replace("\\\\", "\\").replace("\\~", "~")
    return text


LEAK = re.compile(r"Денис|@Denis|Сплитекс|Глоботэк|Фобос|МС Сервис|Полюс\b|Росатом|"
                  r"Копатыч|библиотек|claude\.ai|D:\\|твое|твоей|твоём|ваш|"
                  r"Kopatych|Splitex|Globotek|Indasoft|Innostage|\bDenis\b", re.I)


def check_leaks(name, text):
    hits = [l for l in text.splitlines() if LEAK.search(l)]
    return [(name, h[:160]) for h in hits]


# ---------------------------------------------------------------- данные

def parse_issue(path, lang):
    m = re.match(r"(nauka|prom)-(\d{4}-\d{2}-\d{2})\.md$", path.name)
    if not m:
        return None
    rubric, d = m.group(1), dt.date.fromisoformat(m.group(2))
    raw = path.read_text(encoding="utf-8")
    text = sanitize(raw)
    title_m = re.search(r"^# (.+)$", text, re.M)
    title = title_m.group(1).strip() if title_m else RUBRICS[rubric][lang]["name"]
    body = re.sub(r"^# .+\n", "", text, count=1, flags=re.M)
    lead = extract_lead(body)
    # неделя = пн–вс; выпуск понедельника относится к прошедшей неделе
    week_end = d - dt.timedelta(days=1) if d.weekday() == 0 else d + dt.timedelta(days=6 - d.weekday())
    return {
        "rubric": rubric, "date": d, "week_end": week_end, "title": title,
        "body_md": body, "lead": lead, "slug": f"{d.isoformat()}-{rubric}",
        "src": path.name, "lang": lang,
    }


def extract_lead(body):
    """Первый содержательный абзац после «Главный вывод»."""
    blocks = split_blocks(body)
    for i, b in enumerate(blocks):
        s = b.strip()
        if s.startswith("## ") and re.search("главн|takeaway", s, re.I):
            for nb in blocks[i + 1:]:
                t = nb.strip()
                if t and not t.startswith(("#", "|", "-")):
                    return plain(t)
        if re.match(r"\*\*(Главный вывод|The main takeaway)", s):
            return plain(re.sub(r"^\*\*[^*]+\*\*\s*", "", s))
    for b in blocks:
        t = b.strip()
        if t and not t.startswith(("#", "|", "-")):
            return plain(t)
    return ""


def plain(t):
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = re.sub(r"[*_`]", "", t)
    return t.strip()


def fmt_date(d, lang):
    m = MONTHS[lang][d.month - 1]
    return f"{d.day} {m} {d.year}" if lang == "ru" else f"{m} {d.day}, {d.year}"


# ---------------------------------------------------------------- HTML

HERO_SVG = """<svg class="hero-art" viewBox="0 0 720 220" role="img" aria-label="{art}" xmlns="http://www.w3.org/2000/svg">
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
 "lab": '<svg viewBox="0 0 32 32" class="ico" aria-hidden="true"><path d="M12 4 H20 M13 4 V13 L6 26 C5 28 6 29 8 29 H24 C26 29 27 28 26 26 L19 13 V4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M9 21 H23" stroke="currentColor" stroke-width="1.8"/><circle cx="14" cy="24.5" r="1.4" fill="currentColor"/><circle cx="18.5" cy="23" r="1" fill="currentColor"/></svg>',
}


def counter_snippet(lang):
    mid = str(CONFIG.get("yandex_metrika_id") or "").strip()
    if not mid.isdigit():
        return "", ""
    head = """<!-- Yandex.Metrika counter -->
<script type="text/javascript">
    (function(m,e,t,r,i,k,a){
        m[i]=m[i]||function(){(m[i].a=m[i].a||[]).push(arguments)};
        m[i].l=1*new Date();
        for (var j = 0; j < document.scripts.length; j++) {if (document.scripts[j].src === r) { return; }}
        k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,a.parentNode.insertBefore(k,a)
    })(window, document,'script','https://mc.yandex.ru/metrika/tag.js?id=MID', 'ym');

    ym(MID, 'init', {ssr:true, webvisor:true, clickmap:true, ecommerce:"dataLayer", referrer: document.referrer, url: location.href, accurateTrackBounce:true, trackLinks:true});
</script>
<noscript><div><img src="https://mc.yandex.ru/watch/MID" style="position:absolute; left:-9999px;" alt="" /></div></noscript>
<!-- /Yandex.Metrika counter -->""".replace("MID", mid)
    badge = (f'<a class="counter" href="https://metrika.yandex.ru/stat/?id={mid}&amp;from=informer" target="_blank" rel="nofollow">'
             f'<img src="https://informer.yandex.ru/informer/{mid}/3_1_FFFFFFFF_EFEFEFFF_0_pageviews" style="width:88px;height:31px;border:0" '
             f'alt="{TXT[lang]["counter"]}" title="{TXT[lang]["counter_t"]}" onerror="this.parentNode.style.display=\'none\'"></a>')
    return head, badge


def page(lang, path, title, content, description="", twin=True):
    """path — путь страницы внутри языковой версии, например issues/x.html.
    twin=False: перевода этой страницы нет, переключатель ведёт на главную другого языка."""
    t = TXT[lang]
    other = "en" if lang == "ru" else "ru"
    rel = "../" * path.count("/")                      # до корня языковой версии
    base = rel + ("../" if lang == "en" else "")       # до корня сайта (стили, картинки)
    target = path if twin else "index.html"
    switch = f"{base}{'en/' if other == 'en' else ''}{target}"
    site = html.escape(CONFIG["site_name"])
    root = f"https://{CONFIG['domain']}/"
    desc = html.escape(html.unescape(description or t["tagline"]), quote=True)
    head_counter, badge = counter_snippet(lang)
    alt = ""
    if twin:
        alt = "".join(f'<link rel="alternate" hreflang="{l}" href="{root}{"en/" if l == "en" else ""}{path}">\n' for l in LANGS)
    nav = "\n".join(f'      <a href="{rel}{h}">{n}</a>' for h, n in t["nav"])
    ttl = html.escape(title)
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{ttl}</title>
<meta name="description" content="{desc}">
<meta property="og:title" content="{ttl}">
<meta property="og:description" content="{desc}">
<meta property="og:site_name" content="{site}">
{alt}<link rel="stylesheet" href="{base}style.css">
<link rel="icon" href="{base}favicon.svg" type="image/svg+xml">
{head_counter}
</head>
<body>
<header class="top">
  <div class="wrap top-in">
    <a class="logo" href="{rel}index.html"><span class="logo-d">Den</span>News</a>
    <nav>
{nav}
    </nav>
    <a class="lang" href="{switch}" hreflang="{other}" lang="{other}" title="{t['switch_title']}">{t['switch']}</a>
  </div>
</header>
<main class="wrap">
{content}
</main>
<footer class="foot">
  <div class="wrap foot-in">
    <p>{site} — {html.escape(t["tagline"])}. {t["foot"]}</p>
    <p class="muted">{t["legal"]}</p>
    {badge}
  </div>
</footer>
</body>
</html>
"""


def write(lang, path, text):
    f = OUT / ("en" if lang == "en" else "") / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")


BACK = ('<a class="back" href="../index.html" onclick="if(document.referrer&&document.referrer.indexOf(location.host)!==-1)'
        '{{history.back();return false}}">{}</a>')


def render_issue(it, prev_it, next_it, twin):
    lang = it["lang"]
    quotes = {"left-double-quote": "«", "right-double-quote": "»"} if lang == "ru" else {}
    md = markdown.Markdown(extensions=["tables", "sane_lists", "smarty"],
                           extension_configs={"smarty": {"substitutions": quotes}})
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
  {BACK.format(TXT[lang]["back"])}
  <header class="issue-head {r['color']}">
    <span class="head-ico">{ICONS[it['rubric']]}</span>
    <p class="kicker light">{r[lang]['short']} · {fmt_date(it['date'], lang)}</p>
    <h1>{html.escape(it['title'])}</h1>
  </header>
  <div class="prose">{body}</div>
  <nav class="pager">{''.join(nav)}</nav>
</article>"""
    return page(lang, f"issues/{it['slug']}.html", f"{it['title']} — {CONFIG['site_name']}", content,
                description=it["lead"][:200], twin=twin)


def short_lead(t, n=300):
    if len(t) <= n:
        return t
    cut = t[:n]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return (cut[:end + 1] if end > 120 else cut.rsplit(" ", 1)[0] + "…")


def card(it):
    lang, r = it["lang"], RUBRICS[it["rubric"]]
    return f"""<a class="card {r['color']}" href="issues/{it['slug']}.html">
  <span class="card-ico {r['color']}">{ICONS[it['rubric']]}</span>
  <span class="kicker {r['color']}">{r[lang]['short']}</span>
  <h3>{html.escape(it['title'])}</h3>
  <p>{html.escape(short_lead(it["lead"]))}</p>
  <span class="more">{TXT[lang]["read"]}</span>
</a>"""


def weeks(issues):
    by = {}
    for it in issues:
        by.setdefault(it["week_end"], []).append(it)
    for k in by:
        by[k].sort(key=lambda x: (x["date"], x["rubric"]), reverse=True)
    return sorted(by.items(), key=lambda kv: kv[0], reverse=True)


def week_label(end, lang):
    start = end - dt.timedelta(days=6)
    a, b = MONTHS[lang][start.month - 1], MONTHS[lang][end.month - 1]
    y = f" {start.year}" if start.year != end.year else ""
    if lang == "ru":
        return f"{start.day}–{end.day} {b} {end.year}" if a == b else f"{start.day} {a}{y} – {end.day} {b} {end.year}"
    y = f", {start.year}" if y else ""
    return f"{b} {start.day}–{end.day}, {end.year}" if a == b else f"{a} {start.day}{y} – {b} {end.day}, {end.year}"


def render_index(issues, lang):
    t = TXT[lang]
    last = sorted(issues, key=lambda x: (x["date"], x["rubric"] == "nauka"), reverse=True)
    cards = "\n".join(card(it) for it in last[:FRESH])
    recent = "".join(
        f'<li><span>{fmt_date(it["date"], lang)}</span> <a href="issues/{it["slug"]}.html">{RUBRICS[it["rubric"]][lang]["short"]}</a></li>\n'
        for it in last[FRESH:FRESH + 8])
    past = f'<h2>{t["past"]}</h2>\n  <ul class="weeks">{recent}</ul>\n  ' if recent else ""
    content = f"""
<section class="hero">
  <div class="hero-text">
    <p class="hero-kicker">{t["kicker"]}</p>
    <h1>{t["h1"]}</h1>
    <p>{t["intro"]}</p>
  </div>
  {HERO_SVG.replace("{art}", t["art"])}
</section>
<section>
  <h2 class="week">{t["fresh"]}</h2>
  <div class="cards">{cards}</div>
</section>
<a class="lab-teaser" href="lab.html">
  <span class="card-ico lab">{ICONS["lab"]}</span>
  <span class="lt-text"><b>{t["lab"]}</b><span>{t["lab_text"]}</span></span>
  <span class="more">{t["open"]}</span>
</a>
<section class="recent">
  {past}<p><a href="archive.html">{t["all"]}</a></p>
</section>"""
    return page(lang, "index.html", f"{CONFIG['site_name']} — {t['home_title']}", content)


def render_archive(issues, lang):
    rows = ""
    for end, its in weeks(issues):
        items = "".join(
            f'<li><span class="kicker {RUBRICS[it["rubric"]]["color"]}">{ICONS[it["rubric"]]} {RUBRICS[it["rubric"]][lang]["short"]}</span> '
            f'<a href="issues/{it["slug"]}.html">{html.escape(it["title"])}</a></li>' for it in its)
        rows += f'<section class="arch-week"><h2>{week_label(end, lang)}</h2><ul>{items}</ul></section>\n'
    t = TXT[lang]
    return page(lang, "archive.html", f"{t['archive']} — {CONFIG['site_name']}", f"<h1>{t['archive_h1']}</h1>\n{rows}")


def render_static(f, lang):
    """Постоянная страница из _pages/<lang>/: первые строки — title и description."""
    raw = f.read_text(encoding="utf-8")
    meta = dict(re.findall(r"<!-- (title|description): (.*?) -->", raw))
    body = re.sub(r"<!-- (title|description): .*? -->\n", "", raw)
    path = f.relative_to(PAGES / lang).as_posix()
    if lang == "en":                                   # картинки лежат в корне сайта
        body = body.replace('src="../img/', 'src="../../img/').replace('src="img/', 'src="../img/')
    twin = (PAGES / ("en" if lang == "ru" else "ru") / path).exists()
    return path, page(lang, path, f"{meta['title']} — {CONFIG['site_name']}", body, meta.get("description", ""), twin)


FAVICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="#0b4f8a"/><text x="32" y="44" font-family="Georgia,serif" font-size="34" font-weight="700" text-anchor="middle" fill="#ffffff">D</text></svg>"""


def load(lang):
    folder = SRC / "en" if lang == "en" else SRC
    skip = set(CONFIG.get("skip_sources", []))
    issues = [p for p in (parse_issue(f, lang) for f in sorted(folder.glob("*.md"))) if p and p["src"] not in skip]
    issues.sort(key=lambda x: (x["date"], x["rubric"]))
    return issues


def main():
    all_issues = {lang: load(lang) for lang in LANGS}
    leaks = []
    for lang in LANGS:
        for it in all_issues[lang]:
            leaks += check_leaks(f"{lang}/{it['src']}", it["body_md"])
    if leaks:
        print("ВНИМАНИЕ: возможные личные данные:", file=sys.stderr)
        for n, h in leaks:
            print(f"  {n}: {h}", file=sys.stderr)
        if "--force" not in sys.argv:
            sys.exit(2)
    ru, en = ({it["src"] for it in all_issues[l]} for l in LANGS)
    if ru ^ en:
        print("ВНИМАНИЕ: нет пары на другом языке:", ", ".join(sorted(ru ^ en)), file=sys.stderr)
    for lang in LANGS:
        issues = all_issues[lang]
        old = OUT / ("en" if lang == "en" else "") / "issues"
        for f in old.glob("*.html"):
            f.unlink()
        for rubric in RUBRICS:
            lst = [it for it in issues if it["rubric"] == rubric]
            for i, it in enumerate(lst):
                write(lang, f"issues/{it['slug']}.html", render_issue(
                    it, lst[i - 1] if i else None, lst[i + 1] if i + 1 < len(lst) else None,
                    twin=it["src"] in ru & en))
        write(lang, "index.html", render_index(issues, lang))
        write(lang, "archive.html", render_archive(issues, lang))
        for f in sorted((PAGES / lang).rglob("*.html")):
            path, text = render_static(f, lang)
            write(lang, path, text)
    (OUT / "favicon.svg").write_text(FAVICON, encoding="utf-8")
    (OUT / "CNAME").write_text(CONFIG["domain"].strip() + "\n", encoding="utf-8")
    print(f"Собрано выпусков: русских {len(ru)}, английских {len(en)}")


if __name__ == "__main__":
    main()
