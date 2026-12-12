"""Импорт публичных карточек Рамблер/Еды в локальный каталог."""

import argparse
import json
import re
import time
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser


BASE = "https://eda.rambler.ru"
AGENT = "EdaProRecipeReader"
DEST = Path(__file__).resolve().parents[1] / "data" / "eda-recipes.json"
PATH = re.compile(r"/recepty/[a-z0-9-]+/[a-z0-9-]+-(\d+)")


def fetch(path):
    url = BASE + path
    with urlopen(Request(url, headers={"User-Agent": AGENT + "/1.0"}), timeout=20) as response:
        if response.url.rstrip("/") != url:
            raise ValueError("изменился адрес страницы")
        raw = response.read(8_000_001)
    if len(raw) > 8_000_000:
        raise ValueError("слишком большая страница")
    return raw.decode("utf-8")


def links(html):
    return list(dict.fromkeys(p for p in re.findall(r'href="([^"]+)"', html) if PATH.fullmatch(p)))


def clean(value):
    if not isinstance(value, str):
        raise ValueError("нет текста")
    text = " ".join(unescape(re.sub(r"<[^>]*>", " ", value)).split())
    if not text:
        raise ValueError("пустое поле")
    return text


def photos(html):
    for tag in re.findall(r"<img [^>]+>", html):
        if "Фотография рецепта" not in tag:
            continue
        urls = re.findall(r'https://img\d+\.rl0\.ru/[\w-]+/[\w-]+/s1\.eda\.ru/StaticContent/Photos/[\w./-]+', tag)
        if urls:
            return {"image": "https://" + urls[0].split("/", 5)[5],
                    "thumbnail": urls[1] if len(urls) > 1 else urls[0]}
    return {}


def parse(html, path):
    match = PATH.fullmatch(path)
    if not match:
        raise ValueError("неверный адрес рецепта")
    for script in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            doc = json.loads(script)
        except ValueError:
            continue
        nodes = doc if isinstance(doc, list) else doc.get("@graph", [doc]) if isinstance(doc, dict) else []
        for item in nodes:
            if not isinstance(item, dict) or item.get("@type") != "Recipe":
                continue
            if item.get("url") and item["url"].rstrip("/") != BASE + path:
                continue
            duration = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?", item.get("totalTime", ""))
            minutes = sum(int(n or 0) * k for n, k in zip(duration.groups(), (60, 1))) if duration else 0
            portions = int(item["recipeYield"])
            ingredients, steps = item["recipeIngredient"], item["recipeInstructions"]
            if not all(isinstance(seq, list) and seq for seq in (ingredients, steps)) or min(minutes, portions) < 1:
                raise ValueError("неполная карточка")
            author = item.get("author", {})
            if isinstance(author, list):
                author = author[0] if author else {}
            rating = item.get("aggregateRating") or {}
            return {**photos(html), "id": "eda-" + match[1], "name": clean(item["name"]), "url": BASE + path,
                    "author": author.get("name", "") if isinstance(author, dict) else str(author),
                    "category": item.get("recipeCategory", ""), "portions": portions, "minutes": minutes,
                    "ingredients": [clean(x) for x in ingredients],
                    "steps": [clean(x["text"] if isinstance(x, dict) else x) for x in steps],
                    "rating": rating.get("ratingValue"), "votes": rating.get("ratingCount", 0),
                    "imported": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    raise ValueError("нет Recipe JSON-LD")


def load(dest=DEST):
    if not dest.exists():
        return {}
    rows = json.loads(dest.read_text(encoding="utf-8"))
    return {r["id"]: r for r in rows if r["url"].startswith(BASE) and
            (m := PATH.fullmatch(r["url"][len(BASE):])) and r["id"] == "eda-" + m[1]}


def save(rows, dest):
    with NamedTemporaryFile("w", dir=dest.parent, delete=False, encoding="utf-8") as f:
        json.dump(list(rows.values()), f, ensure_ascii=False, indent=2)
    Path(f.name).replace(dest)


def sync(category="", limit=12, refresh=False, dest=DEST, page=1, pages=1):
    if not re.fullmatch(r"[a-z0-9-]*", category) or not 1 <= limit <= 50 or page < 1 or not 1 <= pages <= 10:
        raise ValueError("проверьте категорию, лимит (1–50) и число страниц (1–10)")
    rows = load(dest)
    robots = RobotFileParser()
    robots.parse(fetch("/robots.txt").splitlines())
    def read(path):
        if not robots.can_fetch(AGENT, BASE + path):
            raise ValueError("страница закрыта для роботов")
        time.sleep(max(1, robots.crawl_delay(AGENT) or 0))
        return fetch(path)
    listing = "/recepty" + ("/" + category if category else "")
    pending = {}
    for n in range(page, page + pages):
        html = read(listing + (f"?page={n}" if n > 1 else ""))
        candidates = links(html)
        if not candidates:
            raise ValueError("нет ссылок на рецепты")
        for path in candidates:
            key = "eda-" + PATH.fullmatch(path)[1]
            if refresh or key not in rows:
                pending.setdefault(key, path)
            if len(pending) == limit:
                break
        if len(pending) == limit or f'href="{listing}?page={n + 1}"' not in html:
            break
    count = 0
    for path in pending.values():
        try:
            row = parse(read(path), path)
        except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
            print(path, exc, flush=True)
            if getattr(exc, "code", None) in (403, 429):
                break
            continue
        rows[row["id"]] = row
        save(rows, dest)
        count += 1
        print(row["id"], row["name"], flush=True)
    print(f"Обновлено {count} из {len(pending)}, всего {len(rows)}")
    return count == len(pending)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--category", default="")
    cli.add_argument("--page", type=int, default=1)
    cli.add_argument("--pages", type=int, default=1)
    cli.add_argument("--limit", type=int, default=12)
    cli.add_argument("--refresh", action="store_true")
    raise SystemExit(0 if sync(**vars(cli.parse_args())) else 1)
