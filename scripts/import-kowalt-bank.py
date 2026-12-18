#!/usr/bin/env python3
"""Import task statements, source figures, answers and KOWALT worked solutions.

Worked solutions and their embedded SVG diagrams are retained with source attribution;
they are not represented as official FIPI explanations.
"""
from __future__ import annotations

import json
import re
import time
import mimetypes
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup, NavigableString

BASE = "https://ege.kowalt.ru/matematika-profil"
BANK = BASE + "/bank/"
OUT = Path("data/kowalt-bank.json")
ASSETS = Path("assets/kowalt")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; FIPI-Trainer educational importer/1.0; +https://vladeeka.github.io/fipi-trainer/)"}
TIMEOUT = 35
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

def get(url: str) -> str:
    last = None
    for attempt in range(4):
        try:
            r = SESSION.get(url, timeout=TIMEOUT)
            r.raise_for_status()
            r.encoding = r.apparent_encoding or "utf-8"
            return r.text
        except requests.RequestException as exc:
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"GET failed: {url}: {last}")

def collect_problem_urls():
    found = {}
    for page in range(1, 13):
        url = BANK if page == 1 else f"{BANK}page-{page}/"
        html = get(url)
        soup = BeautifulSoup(html, "html.parser")
        links = soup.select('a[href*="/matematika-profil/problem/"]')
        page_found = 0
        for a in links:
            href = urljoin(url, a.get("href", ""))
            m = re.search(r"/problem/([a-fA-F0-9]+)/?", href)
            if m:
                found[m.group(1).lower()] = href.split("?")[0]
                page_found += 1
        print(f"Catalogue page {page}: {page_found} task links; unique {len(found)}", flush=True)
        if page_found == 0:
            break
    return found

def get_task_number(soup):
    text = soup.get_text(" ", strip=True)
    m = re.search(r"Задание\s*(\d{1,2})\s*[·—-]", text)
    if not m:
        m = re.search(r"Задание\s*(\d{1,2})", text)
    n = int(m.group(1)) if m else None
    return n if n and 1 <= n <= 19 else None

def save_image(src, slug, index):
    url = urljoin(BASE + "/", src)
    try:
        r = SESSION.get(url, timeout=TIMEOUT)
        r.raise_for_status()
        ctype = r.headers.get("content-type", "").split(";")[0]
        ext = mimetypes.guess_extension(ctype) or Path(urlparse(url).path).suffix or ".png"
        if ext == ".jpe":
            ext = ".jpg"
        ASSETS.mkdir(parents=True, exist_ok=True)
        name = f"{slug}-{index}{ext}"
        (ASSETS / name).write_bytes(r.content)
        return "./assets/kowalt/" + name
    except Exception as exc:
        print(f"Image skipped {url}: {exc}", flush=True)
        return url

def parse_one(item):
    slug, url = item
    html = get(url)
    soup = BeautifulSoup(html, "html.parser")
    title = soup.find("h1")
    title_text = title.get_text(" ", strip=True) if title else f"Задание {slug}"
    number = get_task_number(soup)

    # Locate the condition block by its heading and keep its mathematical markup.
    heading = next((h for h in soup.find_all(["h2", "h3", "h4"])
                    if "условие" in h.get_text(" ", strip=True).lower()), None)
    block = None
    if heading:
        block = heading.find_parent("section") or heading.find_parent("article")
        if block is None:
            block = heading.parent
    if block is None:
        block = soup.find("main") or soup.body or soup
    content = BeautifulSoup(str(block), "html.parser")
    for node in content.select("script,style,nav,footer,form,button,input,select,textarea"):
        node.decompose()
    # If a section wrapper was not available, remove headings and unrelated blocks.
    for node in content.select(".cookie,.cookie-banner,.menu,.breadcrumbs"):
        node.decompose()

    images = []
    for i, img in enumerate(content.find_all("img"), 1):
        src = img.get("src") or img.get("data-src") or img.get("data-lazy-src")
        if not src:
            img.decompose()
            continue
        local = save_image(src, slug, i)
        images.append({"src": local, "alt": img.get("alt", "")})
        img["src"] = local
        for attr in ("srcset", "data-src", "data-lazy-src", "loading"):
            img.attrs.pop(attr, None)

    # Images are stored separately and rendered once by the local trainer.
    for node in content.find_all("img"):
        node.decompose()
    condition_html = str(content)
    # Convert legacy KOWALT rasterized inline formula fragments to real text.
    # These are mathematical tokens, not task illustrations.
    inline_text = {
        "1dd37a": ["ABC", "AB", "3√2", "C", "135°"],
        "5b3f1a": ["ABC", "DE", "AB", "DEBA"],
        "b54d55": ["B", "ABC", "21°", "CD", "CM", "C"],
        "a3fd10": ["tg α", "sin α = √26/26", "α ∈ (0; π/2)"],
        "beb5e7": ["y = x√x − 6x + 3", "[0; 40]"],
        "f82962": ["y = (x + 5) · e^(x − 5)"],
    }
    if slug.lower() in inline_text:
        parsed_condition = BeautifulSoup(condition_html, "html.parser")
        pictures = parsed_condition.find_all("picture")
        for picture, value in zip(pictures, inline_text[slug.lower()]):
            picture.replace_with(NavigableString(value))
        condition_html = str(parsed_condition)
        # Drop rasterized formula fragments from the image list. Remaining
        # images are genuine diagrams and are displayed below the statement.
        images = images[len(inline_text[slug.lower()]):]
    # Drop a wrapper heading if it is only the label "Условие".
    parsed_condition = BeautifulSoup(condition_html, "html.parser")
    for h in parsed_condition.find_all(["h2", "h3", "h4"]):
        if h.get_text(" ", strip=True).lower() == "условие":
            h.decompose()
    # Keep prior inline-math replacements; do not overwrite them with the
    # original parsed block (which would reintroduce raster formula fragments).
    condition_html = str(parsed_condition)

    # Import the task-specific worked solution and final answer from KOWALT.
    # It is attributed to the source, not presented as an official FIPI explanation.
    solution_link = next((a.get("href") for a in soup.find_all("a", href=True)
                          if "reshenie" in a.get("href", "").lower()), None)
    answer = None
    solution_html = ""
    solution_url = urljoin(url, solution_link) if solution_link else None
    if solution_url:
        try:
            sol = BeautifulSoup(get(solution_url), "html.parser")
            text = sol.get_text(" ", strip=True)
            m = re.search(r"Ответ\s*:\s*(.{1,160}?)(?:\s+(?:Ещё задания|Источник|Проект|Задание)\b|$)", text, re.I)
            if m:
                answer = m.group(1).strip(" .")
            heading = next((h for h in sol.find_all(["h2", "h3", "h4"])
                            if h.get_text(" ", strip=True).lower() == "решение"), None)
            if heading:
                section = BeautifulSoup("<div class='source-solution'></div>", "html.parser").div
                for sibling in heading.next_siblings:
                    if getattr(sibling, "name", None) in ("h2", "h3", "h4") and "ещё задания" in sibling.get_text(" ", strip=True).lower():
                        break
                    if getattr(sibling, "name", None) in ("nav", "footer", "script", "style", "form"):
                        continue
                    section.append(BeautifulSoup(str(sibling), "html.parser") if getattr(sibling, "name", None) else str(sibling))
                for node in section.select("script,style,nav,footer,form,button,input,select,textarea"):
                    node.decompose()
                # Preserve source illustrations from the worked solution.
                # KOWALT uses lazy images, picture/source, external SVG files,
                # and inline SVG graphs. Search all solution/answer/graph areas.
                figure_index = 100
                containers = sol.select(
                    ".solution, .solution__body, .solution__content, "
                    ".task__solution, .solution-graph, .graph, .plot, "
                    ".answer, .answer__body, figure, [class*='solution'], "
                    "[class*='graph'], [class*='plot']"
                )
                candidates = []
                for container in containers:
                    candidates.extend(container.select("img, picture, source"))
                    candidates.extend(container.select("svg"))
                seen_nodes = set()
                for visual in candidates:
                    if id(visual) in seen_nodes:
                        continue
                    seen_nodes.add(id(visual))
                    if visual.name == "svg":
                        # SVG inside the extracted fragment is already retained.
                        if visual not in section.descendants:
                            section.append(BeautifulSoup(str(visual), "html.parser"))
                        continue
                    src = (visual.get("src") or visual.get("data-src")
                           or visual.get("data-lazy-src") or visual.get("data-original")
                           or visual.get("data-url") or visual.get("srcset"))
                    if visual.name == "picture":
                        img = visual.find("img")
                        if img:
                            src = (img.get("src") or img.get("data-src")
                                   or img.get("data-lazy-src") or img.get("data-original"))
                    if not src:
                        continue
                    src = src.split(",")[0].strip().split(" ")[0]
                    absolute = urljoin(solution_url, src)
                    alt = (visual.get("alt") or "").lower()
                    classes = " ".join(visual.get("class", [])).lower()
                    try:
                        width = int(visual.get("width", 0))
                    except (TypeError, ValueError):
                        width = 0
                    if width and width < 90 and not any(
                        token in classes + " " + alt
                        for token in ("graph", "plot", "scheme", "figure", "diagram")
                    ):
                        continue
                    local = save_image(absolute, slug + "-solution", figure_index)
                    figure_index += 1
                    figure = BeautifulSoup(
                        f'<figure class="solution-figure"><img src="{local}" alt="{visual.get("alt", "Иллюстрация к решению")}"></figure>',
                        "html.parser"
                    )
                    section.append(figure)
                for node in section.select("script,style,nav,footer,form,button,input,select,textarea"):
                    node.decompose()
                solution_html = str(section).strip()
                if len(BeautifulSoup(solution_html, "html.parser").get_text(" ", strip=True)) < 30:
                    solution_html = ""
        except Exception as exc:
            print(f"Solution unavailable for {slug}: {exc}", flush=True)

    source_number = re.search(r"№\s*банка\s*ФИПИ\s*([A-Fa-f0-9]+)", soup.get_text(" ", strip=True))
    fipi_id = source_number.group(1) if source_number else slug.upper()

    # A few KOWALT cards encode inline mathematical notation as tiny picture
    # files. Keep those expressions as ordinary readable text, not images.
    if slug.lower() == "1dd37a":
        inline_values = ["ABC", "AB", "3√2", "C", "135°"]
        for value in inline_values:
            condition_html, count = re.subn(
                r"<sub>\s*<picture\b[\s\S]*?</picture>\s*</sub>",
                f'<span class="math-text">{value}</span>',
                condition_html, count=1, flags=re.I
            )
            if count != 1:
                raise RuntimeError("Could not replace an inline formula in task 1DD37A")
        images = images[5:]
    elif slug.lower() == "f82962":
        condition_html, count = re.subn(
            r"<sub>\s*<picture\b[\s\S]*?</picture>\s*</sub>",
            '<span class="math-text">y = (x + 5) · e^(x − 5)</span>',
            condition_html, count=1, flags=re.I
        )
        if count != 1:
            raise RuntimeError("Could not replace the inline formula in task F82962")
        images = []

    return {
        "qid": slug.upper(),
        "fipi_id": fipi_id,
        "title": title_text,
        "task_numbers": [number] if number else [],
        "condition_html": condition_html,
        "images": images,
        "answer": answer,
        "solution_html": solution_html,
        "source_url": url,
        "source_name": "KOWALT (условие из открытого банка ФИПИ)",
        "solution_source_url": solution_url,
        "solution_status": "нужно независимое подробное решение",
    }

def main():
    urls = collect_problem_urls()
    if not urls:
        raise SystemExit("No KOWALT task pages found; refusing to publish an empty bank.")
    tasks = []
    errors = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(parse_one, item): item for item in urls.items()}
        for future in as_completed(futures):
            slug, url = futures[future]
            try:
                tasks.append(future.result())
            except Exception as exc:
                errors.append({"id": slug, "url": url, "error": str(exc)})
                print(f"Task failed {slug}: {exc}", flush=True)
    tasks.sort(key=lambda t: (t["task_numbers"][0] if t["task_numbers"] else 99, t["qid"]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source": "KOWALT / открытый банк заданий ФИПИ",
        "source_url": BANK,
        "imported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "count": len(tasks),
        "errors": errors,
        "tasks": tasks,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(f"Imported {len(tasks)} tasks; errors: {len(errors)}", flush=True)
    if len(tasks) < 1000:
        raise SystemExit(f"Refusing to publish incomplete import: only {len(tasks)} of expected ~1148")
    if len(errors) > max(10, len(urls) // 20):
        raise SystemExit(f"Too many failed tasks: {len(errors)}")
if __name__ == "__main__":
    main()
