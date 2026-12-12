"""Ограниченный импорт публичных витрин и MCP в локальный каталог."""

import gzip
import io
import json
import re
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime
from http.client import HTTPException
from importlib import import_module
from queue import Empty, SimpleQueue
from threading import Thread
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import catalog, vkusvill
from .model import context, fields, key, label, timestamp


USER_AGENT = "EdaProCatalog/1.0"
REQUEST_TIMEOUT = 10
HOST_INTERVAL = 0.75
MAX_RULES = 512 * 1024
MAX_HTML = 4 * 1024 * 1024
MAX_MANIFEST_SOURCES = 12
MAX_CATEGORY_LIMIT = 5
REDIRECTS = {301, 302, 303, 307, 308}


@dataclass(frozen=True)
class Source:
    provider: str
    retailer: str
    hosts: tuple[str, ...]
    adapter: str
    card: re.Pattern
    category: re.Pattern


X5_CARD = re.compile(r"/product/[a-z0-9-]+--(?P<sku>[0-9]+)/?")
SOURCES = (
    Source("shopoclick", "Шопоклик", ("shopoclick.ru",), "market_feeds", re.compile(r"(?!)"),
           re.compile(r"/sravnenie/(?:pyaterochka-ashan|perekrestok-lenta|lenta-metro|ashan-globus|pyaterochka-chizhik)")),
    Source("svetofor", "Светофор", ("msk-dom.svetoforonline.ru",), "market_feeds", re.compile(r"(?!)"),
           re.compile(r"/(?:bakaleya-i-drugie-produkti|molochnaya-produktsiya)/")),
    Source("proshoper", "ПроШопер", ("mos.proshoper.ru",), "market_feeds", re.compile(r"(?!)"),
           re.compile(r"/actions/okej/(?:moskva/\d+/)?")),
    Source("pyaterochka", "Пятёрочка", ("5ka.ru", "www.5ka.ru"), "x5_catalog", X5_CARD,
           re.compile(r"/catalog(?:/[A-Za-z0-9_-]+)*/?")),
    Source("perekrestok", "Перекрёсток", ("www.perekrestok.ru", "perekrestok.ru"), "x5_catalog", X5_CARD,
           re.compile(r"/(?:catalog|tags|brands)(?:/[A-Za-z0-9_-]+)*/?")),
    Source("magnit", "Магнит", ("magnit.ru", "www.magnit.ru"), "magnit_catalog",
           re.compile(r"/product/(?P<sku>[0-9]+)-[a-z0-9_-]+/?"),
           re.compile(r"/catalog(?:/[0-9]+-[A-Za-z0-9_-]+)?/?")),
)
HOSTS = {host: source for source in SOURCES for host in source.hosts}


class FetchError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Route:
    url: str
    host: str
    source: Source
    kind: str
    sku: str | None = None


def route(url, *, robots=False):
    if (not isinstance(url, str) or len(url) > 500
            or re.search(r"[\x00-\x20\x7f?#\\]", url)):
        raise FetchError("invalid_url", "ожидается адрес публичной витрины HTTPS без параметров")
    parts = urlsplit(url)
    host = parts.netloc.lower()
    source = HOSTS.get(host)
    if parts.scheme != "https" or source is None:
        raise FetchError("invalid_url", "домен HTTPS не поддерживается")
    url = f"https://{host}{parts.path}"
    if robots and parts.path == "/robots.txt":
        return Route(url, host, source, "robots")
    if not robots and (card := source.card.fullmatch(parts.path)):
        return Route(url, host, source, "card", card["sku"])
    if not robots and source.category.fullmatch(parts.path):
        return Route(url, host, source, "category")
    raise FetchError("invalid_url", "путь публичной витрины не поддерживается")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request_once(url, limit):
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip",
                                    "Accept": "text/html, application/xhtml+xml, text/plain"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=REQUEST_TIMEOUT) as response:
            status = response.status
            headers = response.headers
            if status != 200:
                return status, headers, b""
            data = response.read(limit + 1)
    except HTTPError as error:
        with error:
            return error.code, error.headers, b""
    except (URLError, OSError, HTTPException) as error:
        raise FetchError("unavailable", f"сбой HTTPS: {error}") from error
    if len(data) > limit:
        raise FetchError("invalid_response", "ответ превышает допустимый размер")
    encoding = headers.get("Content-Encoding", "identity").strip().lower()
    if encoding == "gzip":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                data = stream.read(limit + 1)
        except (OSError, EOFError, zlib.error) as error:
            raise FetchError("invalid_response", "повреждённый ответ gzip") from error
    elif encoding != "identity":
        raise FetchError("invalid_response", "неизвестное сжатие ответа")
    if len(data) > limit:
        raise FetchError("invalid_response", "распакованный ответ превышает допустимый размер")
    return 200, headers, data


def bounded_call(function, timeout, *args, **kwargs):
    # Таймаут сокета ограничивает паузы, очередь также ограничивает общее ожидание.
    result = SimpleQueue()

    def receive():
        try:
            result.put(function(*args, **kwargs))
        except Exception as error:
            result.put(error)

    Thread(target=receive, daemon=True).start()
    try:
        response = result.get(timeout=timeout)
    except Empty as error:
        raise FetchError("timeout", "истекло время ожидания HTTPS") from error
    if isinstance(response, Exception):
        raise response
    return response


def bounded_request(url, limit):
    return bounded_call(request_once, REQUEST_TIMEOUT, url, limit)


def decode_document(data, headers, kind):
    content_type = headers.get_content_type()
    allowed = ("text/plain",) if kind == "robots" else ("text/html", "application/xhtml+xml")
    if content_type not in allowed:
        raise FetchError("invalid_response", f"неподходящий тип ответа {content_type}")
    charset = headers.get_content_charset("utf-8").lower()
    if charset not in ("utf-8", "utf-8-sig", "us-ascii", "windows-1251", "cp1251"):
        raise FetchError("invalid_response", "неподдерживаемая кодировка ответа")
    try:
        return data.decode("utf-8-sig" if charset == "utf-8" else charset)
    except UnicodeError as error:
        raise FetchError("invalid_response", "ответ не соответствует объявленной кодировке") from error


def unreserved_escape(match):
    char = chr(int(match[0][1:], 16))
    return char if re.fullmatch(r"[A-Za-z0-9_~.-]", char) else match[0].upper()


def robot_policy(document):
    # Сопоставление наиболее точного правила, * и $ одинаково на Python 3.11+.
    groups = []
    for raw in document.splitlines():
        name, _, value = raw.split("#", 1)[0].partition(":")
        name, value = name.strip().lower(), value.strip()
        if name == "user-agent" and value:
            if not groups or groups[-1][1]:
                groups.append(([], []))
            groups[-1][0].append(value.lower())
        elif groups and name in {"allow", "disallow", "crawl-delay", "request-rate"}:
            groups[-1][1].append((name, value))
    agent = USER_AGENT.split("/", 1)[0].lower()
    selected = [rules for agents, rules in groups if agent in agents]
    if not selected:
        selected = [rules for agents, rules in groups if "*" in agents]
    patterns = []
    delay = HOST_INTERVAL
    for rules in selected:
        for name, value in rules:
            if name in {"allow", "disallow"} and value.startswith(("/", "*")):
                path = re.sub(r"%[0-9a-fA-F]{2}", unreserved_escape, value.removesuffix("$"))
                regex = re.escape(path).replace(r"\*", ".*") + (r"\Z" if value.endswith("$") else "")
                patterns.append((len(path.replace("*", "")), name == "allow", re.compile(regex)))
            elif name == "crawl-delay" and re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,8})?", value):
                delay = max(delay, float(value))
            elif name == "request-rate" and re.fullmatch(r"[1-9][0-9]{0,7}/[0-9]{1,8}", value):
                times, seconds = map(int, value.split("/"))
                delay = max(delay, seconds / times)
    return patterns, delay


class Fetcher:
    def __init__(self):
        self.policies = {}
        self.delay = {}
        self.last_request = {}
        self.blocked = {}

    def request(self, address, limit):
        provider = address.source.provider
        if provider in self.blocked:
            raise self.blocked[provider]
        if (last := self.last_request.get(address.host)) is not None:
            wait = last + self.delay.get(address.host, HOST_INTERVAL) - monotonic()
            if wait > REQUEST_TIMEOUT:
                raise FetchError("rate_limited", "пауза из robots.txt длиннее одного запроса")
            if wait > 0:
                sleep(wait)
        self.last_request[address.host] = monotonic()
        try:
            code, headers, data = bounded_request(address.url, limit)
        except FetchError as error:
            if error.status in {"timeout", "unavailable"}:
                self.blocked[provider] = error
            raise
        if code in (401, 403, 429, 503):
            status = {401: "blocked", 403: "blocked", 429: "rate_limited", 503: "unavailable"}[code]
            error = FetchError(status, f"HTTP {code} от {address.host}")
            self.blocked[provider] = error
            raise error
        return code, headers, data

    def document(self, address):
        visited = set()
        for _ in range(4):
            if address.url in visited:
                break
            visited.add(address.url)
            is_robots = address.kind == "robots"
            if not is_robots:
                self.check_robots(address)
            limit = 12 * 1024 * 1024 if address.source.provider == "proshoper" else MAX_HTML
            code, headers, data = self.request(address, MAX_RULES if is_robots else limit)
            if code in REDIRECTS:
                location = headers.get("Location")
                if not location:
                    raise FetchError("redirect_denied", "редирект без Location")
                try:
                    target = route(urljoin(address.url, location), robots=is_robots)
                except ValueError as error:
                    raise FetchError("redirect_denied", "редирект за пределы публичной витрины") from error
                if (target.source != address.source or target.kind != address.kind
                        or target.sku != address.sku):
                    raise FetchError("redirect_denied", "редирект за пределы исходного ресурса")
                address = target
            elif is_robots and code in (404, 410):
                return address, ""
            elif code != 200:
                status = "not_found" if code in (404, 410) else "http_error"
                raise FetchError(status, f"HTTP {code} от {address.host}")
            else:
                return address, decode_document(data, headers, address.kind)
        raise FetchError("redirect_denied", "слишком много редиректов")

    def check_robots(self, address):
        if address.host not in self.policies:
            try:
                robots = route(f"https://{address.host}/robots.txt", robots=True)
                _, document = self.document(robots)
                patterns, self.delay[address.host] = robot_policy(document)
                self.policies[address.host] = patterns
            except FetchError as error:
                status = error.status if error.status in {"blocked", "rate_limited"} else "robots_unavailable"
                self.policies[address.host] = FetchError(status, f"robots.txt: {error}")
        patterns = self.policies[address.host]
        if isinstance(patterns, FetchError):
            raise patterns
        path = urlsplit(address.url).path
        matches = ((length, allowed) for length, allowed, regex in patterns if regex.match(path))
        if not max(matches, default=(0, True))[1]:
            raise FetchError("robots_denied", "robots.txt запрещает этот путь")


def manifest(path):
    with path.open("rb") as stream:
        body = stream.read(16_385)
    if len(body) > 16_384:
        raise ValueError("манифест превышает 16 КБ")
    value = json.loads(body.decode("utf-8-sig"))
    fields(value, ("version", "sources"), "манифест")
    sources = value["sources"]
    if type(value["version"]) is not int or value["version"] != 1:
        raise ValueError("поддерживается только версия манифеста 1")
    if not isinstance(sources, list) or not 1 <= len(sources) <= MAX_MANIFEST_SOURCES:
        raise ValueError(f"укажите от 1 до {MAX_MANIFEST_SOURCES} источников в манифесте")
    return sources


def load_adapter(source):
    module = f"{__package__}.{source.adapter}"
    try:
        return import_module(module)
    except ModuleNotFoundError as error:
        if error.name != module:
            raise
        raise FetchError("adapter_unavailable", f"адаптер витрины {source.retailer} недоступен") from error


def public_item(address, html):
    source = address.source
    parser = load_adapter(source)
    item = parser.parse_card(html, address.url)
    canonical = route(item["url"])
    sku = label(item["sku"], "артикул")
    name = label(item["name"], "название")
    price = item["catalog_price_kopecks"]
    old_price = item.get("old_price_kopecks")
    if (canonical.source != source or canonical.kind != "card" or canonical.sku != sku
            or item["retailer"] != source.retailer or address.sku != sku):
        raise ValueError("карточка не соответствует запрошенному артикулу")
    if any(value is not None and (type(value) is not int or value < 0) for value in (price, old_price)):
        raise ValueError("неверный формат цены каталога")
    return {
        **item,
        "sku": sku,
        "name": name,
        "url": canonical.url,
        "price_status": "unknown" if price is None else "catalog",
        "availability": "unknown",
        "context": context(None, None, None, None),
        "source": address.url,
        "source_kind": "public_catalog",
        "observed_at": timestamp(datetime.now(UTC).isoformat()),
    }


class Importer:
    def __init__(self, database, limit):
        self.database = database
        self.limit = limit
        self.fetcher = Fetcher()
        self.observed = set()
        self.requests = {}
        self.queries = {}
        self.counts = {"products_added": 0, "offers_added": 0}

    def save(self, provider, items):
        pending = {}
        for item in items:
            code = key(f"{provider}:{item['sku']}", "код товара")
            if code not in self.observed:
                pending.setdefault(code, item)
        if pending:
            saved = catalog.save_public(self.database, pending.values(), provider)
            self.observed.update(pending)
            for field, count in saved.items():
                self.counts[field] += count
        return list(pending)

    def webpage(self, address):
        if address.url in self.requests:
            return dict(self.requests[address.url], duplicate_request=True)
        output = {"provider": address.source.provider, "url": address.url}
        try:
            final, html = self.fetcher.document(address)
            if final.kind == "card":
                ids = self.save(final.source.provider, [public_item(final, html)])
                outcome = {"status": "ok", "product_ids": ids}
            else:
                outcome = self.category(final, html)
        except FetchError as error:
            outcome = {"status": error.status, "error": str(error)}
        except (KeyError, ValueError) as error:
            outcome = {"status": "invalid_response", "error": str(error)}
        output.update(outcome)
        self.requests[address.url] = output
        return output

    def category(self, address, html):
        module = load_adapter(address.source)
        if address.source.adapter == "market_feeds":
            groups = module.parse(address, html)
            counts = {store: len(self.save(store, items)) for store, items in groups.items()}
            return {"status": "ok" if groups else "no_cards", "saved_by_store": counts}
        urls = module.discover_cards(html, address.url)
        cards = []
        seen = set()
        for url in urls:
            try:
                candidate = route(url)
            except FetchError:
                continue
            if candidate.source != address.source or candidate.kind != "card" or candidate.sku in seen:
                continue
            seen.add(candidate.sku)
            cards.append(self.webpage(candidate))
            if len(cards) >= self.limit:
                break
        if not cards:
            return {"status": "no_cards", "error": "в публичной странице нет поддерживаемых ссылок на карточки"}
        successes = sum(card["status"] == "ok" for card in cards)
        status = "ok" if successes == len(cards) else "partial" if successes else "no_cards_saved"
        return {"status": status, "cards": cards}

    def run_source(self, entry):
        try:
            if isinstance(entry, dict) and set(entry) == {"url"}:
                return self.webpage(route(entry["url"]))
            fields(entry, ("provider", "query"), "источник")
            if entry["provider"] != "vkusvill":
                raise ValueError("поиск по запросу доступен для провайдера vkusvill")
            query = label(entry["query"], "запрос")
            if query in self.queries:
                return dict(self.queries[query], duplicate_request=True)
            outcome = {"provider": "vkusvill", "query": query}
            try:
                items = bounded_call(vkusvill.public_search, 3 * REQUEST_TIMEOUT, query, limit=self.limit)
                items = items[:self.limit]
            except (ValueError, OSError, HTTPException) as error:
                if isinstance(error, HTTPError):
                    error.close()
                outcome.update(status="unavailable", error=str(error))
            else:
                ids = self.save("vkusvill", items)
                outcome.update(status="ok" if items else "no_cards", product_ids=ids)
            self.queries[query] = outcome
            return outcome
        except (ValueError, KeyError) as error:
            return {"input": entry, "status": getattr(error, "status", "invalid_source"), "error": str(error)}


def fetch(database, entries, limit):
    if not 1 <= limit <= MAX_CATEGORY_LIMIT:
        raise ValueError(f"лимит должен быть от 1 до {MAX_CATEGORY_LIMIT}")
    importer = Importer(database, limit)
    sources = [importer.run_source(entry) for entry in entries]
    return {"kind": "public_catalog", "sources": sources, **importer.counts}
