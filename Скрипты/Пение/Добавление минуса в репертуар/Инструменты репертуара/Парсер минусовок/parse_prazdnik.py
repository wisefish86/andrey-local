"""Collect track metadata from agentstvo-prazdnik.com category pages."""
import argparse
import csv
import json
import re
import time
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from bs4 import BeautifulSoup
from category_input import category_base, ask_category

HOST = 'agentstvo-prazdnik.com'
DEFAULT = 'http://agentstvo-prazdnik.com/audio/tags/58/type/4/'
HEADERS = ['Исполнитель', 'Название', 'Комментарии', 'Ссылка', 'Свойства', 'Примечание', 'Рейтинг', 'Голосов', 'Тематика и теги', 'Статус']


def parse(html, url):
    soup = BeautifulSoup(html, 'html.parser')
    tracks = []
    for table in soup.select('.gTable.gAudioNew'):
        cells = table.find_all('div', class_='gACell', recursive=False)
        for i, cell in enumerate(cells):
            if not re.fullmatch(r'ta\d+', cell.get('id', '')):
                continue
            if i < 1 or i + 4 >= len(cells):
                raise ValueError('Неполная строка каталога')
            link = cell.find('a', href=lambda h: h and re.search(r'/audio/performer/[^/]+/'+cell['id'][2:]+r'-[^/?#]+\.html(?:[?#].*)?
            if not link:
                raise ValueError(f'Нет канонической ссылки на трек {cell["id"]}')
            target = urljoin(url, link['href'])
            if urlsplit(target).hostname != HOST:
                raise ValueError('Неожиданный адрес трека')
            count = cells[i+4].get_text(strip=True)
            if count and not count.isdecimal():
                raise ValueError(f'Неизвестный формат комментариев: {count!r}')
            tracks.append((cells[i-1].get_text(' ', strip=True), link.get_text(' ', strip=True), int(count or 0), target, cells[i+1].get_text(' ', strip=True), cells[i+2].get_text(' ', strip=True)))
    if not tracks:
        raise ValueError('Треки не найдены: возможно, сайт изменился или требует входа')
    pages = [int(a.get_text(strip=True).lstrip('.')) for a in soup.select('.nav_menu a') if a.get_text(strip=True).lstrip('.').isdigit()]
    return tracks, max(pages, default=1)


def read_saved(path):
    data = path.read_bytes()
    if path.suffix.lower() in ('.mhtml', '.mht'):
        message = BytesParser(policy=policy.default).parsebytes(data)
        part = next(p for p in message.walk() if p.get_content_type() == 'text/html')
        return part.get_payload(decode=True), str(part['Content-Location'] or DEFAULT)
    return data, DEFAULT


def download(url):
    req = Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36', 'Accept': 'text/html,application/xhtml+xml', 'Accept-Language': 'ru-RU,ru;q=0.9', 'Referer': f'http://{HOST}/audio/'})
    with urlopen(req, timeout=30) as response:
        if urlsplit(response.geturl()).hostname != HOST:
            raise ValueError('Переадресация на другой сайт')
        data = response.read(8_000_001)
        if len(data) > 8_000_000:
            raise ValueError('Слишком большая страница')
        return data



def parse_detail(html):
    soup = BeautifulSoup(html, 'html.parser')
    heading = next((th for th in soup.select('th') if th.get_text(' ', strip=True).casefold() == 'тематика песни, теги'), None)
    if heading is None:
        raise ValueError('Блок тематики не найден')
    links = heading.parent.select('a[href]')
    tags = [a.get_text(' ', strip=True) for a in links if a.get_text(' ', strip=True)]
    children = any(a.get_text(' ', strip=True).casefold() == 'дети' or
                   re.fullmatch(r'/audio/tags/13/?', urlsplit(a['href']).path) for a in links)
    votes, rating = parse_votes(soup.select_one('#votes'))
    return children, tags, votes, rating


def parse_votes(element):
    value = element.get_text(' ', strip=True) if hasattr(element, 'get_text') else str(element or '')
    match = re.search(r'Голосов\s*[:：]?\s*(\d+)(?:\s*\(\s*средний\s*[:：]?\s*(\d+(?:[.,]\d+)?)\s*\))?', value, re.I)
    if not match:
        return None, None
    votes = int(match[1])
    rating = float(match[2].replace(',', '.')) if match[2] else None
    if rating is not None and not 0 <= rating <= 5:
        return votes, None
    return votes, rating


class RatingBrowser:
    """One reusable browser; never click stars, log in or bypass access restrictions."""
    def __init__(self):
        self.manager = self.browser = self.page = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        try:
            if self.browser:
                self.browser.close()
        finally:
            if self.manager:
                self.manager.stop()

    def open(self, url):
        if self.page is None:
            from playwright.sync_api import sync_playwright
            self.manager = sync_playwright().start()
            self.browser = self.manager.chromium.launch(headless=True)
            self.page = self.browser.new_page()
            self.page.route('**/*', lambda route: route.abort() if route.request.resource_type in ('image', 'media', 'font') else route.continue_())
        response = self.page.goto(url, wait_until='domcontentloaded', timeout=30000)
        if response is None or response.status >= 400 or urlsplit(self.page.url).hostname != HOST:
            if response is not None and response.status >= 400:
                raise HTTPError(url, response.status, 'Browser HTTP error', {}, None)
            raise ValueError('Страница песни недоступна')
        return self.page.content()

    def get(self, url, already_open=False):
        if not already_open:
            self.open(url)
        self.page.wait_for_function(
            r"""() => /Голосов\s*[:：]?\s*\d+/i.test(document.querySelector('#votes')?.textContent || '')""",
            timeout=10000)
        return parse_votes(self.page.locator('#votes').inner_text())


def export_rows(path, rows):
    temp = path.with_name(path.name + '.tmp')
    with temp.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f, delimiter=';')
        writer.writerow(HEADERS)
        writer.writerows(tuple(("'" + x if isinstance(x, str) and x.startswith(('=', '+', '-', '@', '\t', '\r')) else x) for x in row) for row in rows)
    temp.replace(path)


def enrich(rows, args):
    accepted, unchecked = [], []
    excluded = 0
    cache_path = args.output.with_name(args.output.stem + '_cache.json')
    cache = {}
    if cache_path.exists() and not args.refresh:
        try:
            cache = json.loads(cache_path.read_text(encoding='utf-8'))
            if not isinstance(cache, dict):
                cache = {}
        except (OSError, ValueError):
            cache = {}
    def persist():
        temp = cache_path.with_name(cache_path.name + '.tmp')
        temp.write_text(json.dumps(cache, ensure_ascii=False), encoding='utf-8')
        temp.replace(cache_path)
    with RatingBrowser() as browser:
        browser_failed = False
        consecutive_errors = 0
        browser_details = False
        for i, row in enumerate(rows, 1):
            url = row[3]
            try:
                if url in cache:
                    children, tags, votes, rating = cache[url]
                else:
                    time.sleep(args.delay)
                    opened = False
                    try:
                        if browser_details:
                            html = browser.open(url)
                            opened = True
                        else:
                            html = download(url)
                    except HTTPError as exc:
                        if exc.code != 404 or args.no_browser or browser_failed or browser_details:
                            raise
                        # A normal browser navigation is a diagnostic fallback for 404,
                        # never used for access-denied or rate-limit responses.
                        print(f'HTTP 404: {url}; проверяю обычную загрузку в Chromium', flush=True)
                        html = browser.open(url)
                        opened = True
                        browser_details = True
                    children, tags, votes, rating = parse_detail(html)
                    if not children and (votes is None or (votes > 0 and rating is None)) and not args.no_browser and not browser_failed:
                        try:
                            time.sleep(args.delay)
                            votes, rating = browser.get(url, already_open=opened)
                        except ImportError:
                            browser_failed = True
                            print('Playwright не установлен: рейтинг доступен только из HTML.', flush=True)
                        except HTTPError as exc:
                            if exc.code in (403, 429):
                                raise
                            print(f'Рейтинг не получен: {exc}', flush=True)
                        except Exception as exc:
                            print(f'Рейтинг не получен: {exc}', flush=True)
                            if browser.page is None:
                                browser_failed = True
                    if children or votes == 0 or (votes is not None and rating is not None):
                        cache[url] = [children, tags, votes, rating]
                        persist()
                consecutive_errors = 0
                if children:
                    excluded += 1
                    status = 'Дети — исключено'
                else:
                    status = 'Проверено' if votes == 0 or (votes is not None and rating is not None) else 'Рейтинг не получен'
                    accepted.append((*row, rating, votes, ', '.join(tags), status))
            except Exception as exc:
                status = 'Теги не проверены'
                unchecked.append((*row, None, None, '', status))
                consecutive_errors += 1
                print(f'Ошибка: {exc}; URL: {url}', flush=True)
                if consecutive_errors >= 3 or (isinstance(exc, HTTPError) and exc.code in (403, 429)):
                    # Stop rather than bypass a site's access or rate restrictions.
                    unchecked.extend((*r, None, None, '', 'Не проверено: обход остановлен') for r in rows[i:])
                    print('Серия ошибок или ограничение сайта. Обход остановлен; каталог сохранён.', flush=True)
                    break
            print(f'{i}/{len(rows)}: {row[0]} — {row[1]} | {status}', flush=True)
    return accepted, unchecked, excluded


def main():
    ap = argparse.ArgumentParser(description='Список минусовок по числу комментариев')
    ap.add_argument('url', nargs='?', help='Ссылка на категорию; если не указана, будет запрошена')
    ap.add_argument('--saved', type=Path, nargs='+', help='Локальные HTML/MHTML, без сетевых запросов')
    ap.add_argument('--output', type=Path, default=Path('songs.csv'))
    ap.add_argument('--list-only', action='store_true', help='Только каталог, без проверки тегов и рейтинга')
    ap.add_argument('--no-browser', action='store_true', help='Без браузерной загрузки рейтинга')
    ap.add_argument('--refresh', action='store_true', help='Не использовать ранее сохранённые результаты проверки')
    ap.add_argument('--delay', type=float, default=1.5, help='Пауза между запросами, минимум 1.5 сек.')
    args = ap.parse_args()
    if args.delay < 1.5:
        ap.error('Пауза должна быть не менее 1.5 секунды')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    records = {}
    def collect(data, url):
        rows, pages = parse(data, url)
        for row in rows:
            records[row[3]] = row
        return len(rows), pages
    if args.saved:
        for path in args.saved:
            data, url = read_saved(path)
            count, pages = collect(data, url)
            print(f'{path.name}: {count} треков; страниц в каталоге: {pages}')
    else:
        url = args.url or ask_category()
        if not url:
            print('Запуск отменён.')
            return
        try:
            base = category_base(url)
        except ValueError as exc:
            ap.error(str(exc))
        count, pages = collect(download(base+'1'), base+'1')
        print(f'1/{pages}: {count} треков', flush=True)
        for page in range(2, pages+1):
            time.sleep(args.delay)
            count, _ = collect(download(base+str(page)), base+str(page))
            print(f'{page}/{pages}: {count} треков', flush=True)
    rows = sorted(records.values(), key=lambda r: (-r[2], r[0].casefold(), r[1].casefold()))
    catalog = args.output.with_name(args.output.stem + '_catalog.csv')
    export_rows(catalog, [(*row, None, None, '', 'Теги не проверены') for row in rows])
    print(f'Полный каталог сохранён: {catalog.resolve()}', flush=True)
    if args.saved or args.list_only:
        accepted = [(*row, None, None, '', 'Теги не проверены') for row in rows]
        unchecked, excluded = [], 0
    else:
        accepted, unchecked, excluded = enrich(rows, args)
    export_rows(args.output, accepted)
    if not args.saved and not args.list_only:
        export_rows(args.output.with_name(args.output.stem + '_unchecked.csv'), unchecked)
    print(f'Сохранено {len(accepted)} треков: {args.output.resolve()}')
    print(f'Исключено по тегу «Дети»: {excluded}. Не проверено: {len(unchecked)}.')
    if unchecked and not accepted and not excluded:
        raise SystemExit('Не удалось проверить ни одной песни. См. каталог и журнал ошибок.')



if __name__ == '__main__':
    main()
, urlsplit(urljoin(url, h)).path))
            if not link:
                raise ValueError('Нет ссылки на трек')
            target = urljoin(url, link['href'])
            if urlsplit(target).hostname != HOST:
                raise ValueError('Неожиданный адрес трека')
            count = cells[i+4].get_text(strip=True)
            if count and not count.isdecimal():
                raise ValueError(f'Неизвестный формат комментариев: {count!r}')
            tracks.append((cells[i-1].get_text(' ', strip=True), link.get_text(' ', strip=True), int(count or 0), target, cells[i+1].get_text(' ', strip=True), cells[i+2].get_text(' ', strip=True)))
    if not tracks:
        raise ValueError('Треки не найдены: возможно, сайт изменился или требует входа')
    pages = [int(a.get_text(strip=True).lstrip('.')) for a in soup.select('.nav_menu a') if a.get_text(strip=True).lstrip('.').isdigit()]
    return tracks, max(pages, default=1)


def read_saved(path):
    data = path.read_bytes()
    if path.suffix.lower() in ('.mhtml', '.mht'):
        message = BytesParser(policy=policy.default).parsebytes(data)
        part = next(p for p in message.walk() if p.get_content_type() == 'text/html')
        return part.get_payload(decode=True), str(part['Content-Location'] or DEFAULT)
    return data, DEFAULT


def download(url):
    req = Request(url, headers={'User-Agent': 'RepertoireResearch/1.0'})
    with urlopen(req, timeout=30) as response:
        if urlsplit(response.geturl()).hostname != HOST:
            raise ValueError('Переадресация на другой сайт')
        data = response.read(8_000_001)
        if len(data) > 8_000_000:
            raise ValueError('Слишком большая страница')
        return data



def parse_detail(html):
    soup = BeautifulSoup(html, 'html.parser')
    heading = next((th for th in soup.select('th') if th.get_text(' ', strip=True).casefold() == 'тематика песни, теги'), None)
    if heading is None:
        raise ValueError('Блок тематики не найден')
    links = heading.parent.select('a[href]')
    tags = [a.get_text(' ', strip=True) for a in links if a.get_text(' ', strip=True)]
    children = any(a.get_text(' ', strip=True).casefold() == 'дети' or
                   re.fullmatch(r'/audio/tags/13/?', urlsplit(a['href']).path) for a in links)
    votes, rating = parse_votes(soup.select_one('#votes'))
    return children, tags, votes, rating


def parse_votes(element):
    value = element.get_text(' ', strip=True) if hasattr(element, 'get_text') else str(element or '')
    match = re.search(r'Голосов\s*[:：]?\s*(\d+)(?:\s*\(\s*средний\s*[:：]?\s*(\d+(?:[.,]\d+)?)\s*\))?', value, re.I)
    if not match:
        return None, None
    votes = int(match[1])
    rating = float(match[2].replace(',', '.')) if match[2] else None
    if rating is not None and not 0 <= rating <= 5:
        return votes, None
    return votes, rating


class RatingBrowser:
    """One reusable browser; never click stars, log in or bypass access restrictions."""
    def __init__(self):
        self.manager = self.browser = self.page = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        try:
            if self.browser:
                self.browser.close()
        finally:
            if self.manager:
                self.manager.stop()

    def get(self, url):
        if self.page is None:
            from playwright.sync_api import sync_playwright
            self.manager = sync_playwright().start()
            self.browser = self.manager.chromium.launch(headless=True)
            self.page = self.browser.new_page()
            self.page.route('**/*', lambda route: route.abort() if route.request.resource_type in ('image', 'media', 'font') else route.continue_())
        response = self.page.goto(url, wait_until='domcontentloaded', timeout=30000)
        if response is None or response.status >= 400 or urlsplit(self.page.url).hostname != HOST:
            raise ValueError('Страница рейтинга недоступна')
        self.page.wait_for_function(
            r"""() => /Голосов\s*[:：]?\s*\d+/i.test(document.querySelector('#votes')?.textContent || '')""",
            timeout=10000)
        return parse_votes(self.page.locator('#votes').inner_text())


def export_rows(path, rows):
    temp = path.with_name(path.name + '.tmp')
    with temp.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f, delimiter=';')
        writer.writerow(HEADERS)
        writer.writerows(tuple(("'" + x if isinstance(x, str) and x.startswith(('=', '+', '-', '@', '\t', '\r')) else x) for x in row) for row in rows)
    temp.replace(path)


def enrich(rows, args):
    accepted, unchecked = [], []
    excluded = 0
    cache_path = args.output.with_name(args.output.stem + '_cache.json')
    cache = {}
    if cache_path.exists() and not args.refresh:
        try:
            cache = json.loads(cache_path.read_text(encoding='utf-8'))
            if not isinstance(cache, dict):
                cache = {}
        except (OSError, ValueError):
            cache = {}
    def persist():
        temp = cache_path.with_name(cache_path.name + '.tmp')
        temp.write_text(json.dumps(cache, ensure_ascii=False), encoding='utf-8')
        temp.replace(cache_path)
    with RatingBrowser() as browser:
        browser_failed = False
        for i, row in enumerate(rows, 1):
            url = row[3]
            try:
                if url in cache:
                    children, tags, votes, rating = cache[url]
                else:
                    time.sleep(args.delay)
                    children, tags, votes, rating = parse_detail(download(url))
                    if not children and (votes is None or (votes > 0 and rating is None)) and not args.no_browser and not browser_failed:
                        try:
                            time.sleep(args.delay)
                            votes, rating = browser.get(url)
                        except ImportError:
                            browser_failed = True
                            print('Playwright не установлен: рейтинг доступен только из HTML.', flush=True)
                        except Exception as exc:
                            print(f'Рейтинг не получен: {exc}', flush=True)
                            if browser.page is None:
                                browser_failed = True
                    if children or votes == 0 or (votes is not None and rating is not None):
                        cache[url] = [children, tags, votes, rating]
                        persist()
                if children:
                    excluded += 1
                    status = 'Дети — исключено'
                else:
                    status = 'Проверено' if votes == 0 or (votes is not None and rating is not None) else 'Рейтинг не получен'
                    accepted.append((*row, rating, votes, ', '.join(tags), status))
            except Exception as exc:
                status = 'Теги не проверены'
                unchecked.append((*row, None, None, '', status))
                print(f'Ошибка: {exc}', flush=True)
                if isinstance(exc, HTTPError) and exc.code in (403, 429):
                    # Stop rather than bypass a site's access or rate restrictions.
                    unchecked.extend((*r, None, None, '', 'Не проверено: обход остановлен') for r in rows[i:])
                    print('Сайт ограничил запросы. Обход остановлен.', flush=True)
                    break
            print(f'{i}/{len(rows)}: {row[0]} — {row[1]} | {status}', flush=True)
    return accepted, unchecked, excluded


def main():
    ap = argparse.ArgumentParser(description='Список минусовок по числу комментариев')
    ap.add_argument('url', nargs='?', help='Ссылка на категорию; если не указана, будет запрошена')
    ap.add_argument('--saved', type=Path, nargs='+', help='Локальные HTML/MHTML, без сетевых запросов')
    ap.add_argument('--output', type=Path, default=Path('songs.csv'))
    ap.add_argument('--list-only', action='store_true', help='Только каталог, без проверки тегов и рейтинга')
    ap.add_argument('--no-browser', action='store_true', help='Без браузерной загрузки рейтинга')
    ap.add_argument('--refresh', action='store_true', help='Не использовать ранее сохранённые результаты проверки')
    ap.add_argument('--delay', type=float, default=1.5, help='Пауза между запросами, минимум 1.5 сек.')
    args = ap.parse_args()
    if args.delay < 1.5:
        ap.error('Пауза должна быть не менее 1.5 секунды')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    records = {}
    def collect(data, url):
        rows, pages = parse(data, url)
        for row in rows:
            records[row[3]] = row
        return len(rows), pages
    if args.saved:
        for path in args.saved:
            data, url = read_saved(path)
            count, pages = collect(data, url)
            print(f'{path.name}: {count} треков; страниц в каталоге: {pages}')
    else:
        url = args.url or ask_category()
        if not url:
            print('Запуск отменён.')
            return
        try:
            base = category_base(url)
        except ValueError as exc:
            ap.error(str(exc))
        count, pages = collect(download(base+'1'), base+'1')
        print(f'1/{pages}: {count} треков', flush=True)
        for page in range(2, pages+1):
            time.sleep(args.delay)
            count, _ = collect(download(base+str(page)), base+str(page))
            print(f'{page}/{pages}: {count} треков', flush=True)
    rows = sorted(records.values(), key=lambda r: (-r[2], r[0].casefold(), r[1].casefold()))
    if args.saved or args.list_only:
        accepted = [(*row, None, None, '', 'Теги не проверены') for row in rows]
        unchecked, excluded = [], 0
    else:
        accepted, unchecked, excluded = enrich(rows, args)
    export_rows(args.output, accepted)
    if not args.saved and not args.list_only:
        export_rows(args.output.with_name(args.output.stem + '_unchecked.csv'), unchecked)
    print(f'Сохранено {len(accepted)} треков: {args.output.resolve()}')
    print(f'Исключено по тегу «Дети»: {excluded}. Не проверено: {len(unchecked)}.')



if __name__ == '__main__':
    main()
