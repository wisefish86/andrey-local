"""Collect track metadata from agentstvo-prazdnik.com category pages."""
import argparse
import csv
import re
import time
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen
from bs4 import BeautifulSoup

HOST = 'agentstvo-prazdnik.com'
DEFAULT = 'http://agentstvo-prazdnik.com/audio/tags/58/type/4/'
HEADERS = ['Исполнитель', 'Название', 'Комментарии', 'Ссылка', 'Свойства', 'Примечание']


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
            link = cell.find('a', href=True)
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


def main():
    ap = argparse.ArgumentParser(description='Список минусовок по числу комментариев')
    ap.add_argument('url', nargs='?', default=DEFAULT)
    ap.add_argument('--saved', type=Path, nargs='+', help='Локальные HTML/MHTML, без сетевых запросов')
    ap.add_argument('--output', type=Path, default=Path('songs.csv'))
    args = ap.parse_args()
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
        u = urlsplit(args.url)
        match = re.fullmatch(r'(/audio/tags/\d+(?:/type/\d+)?)(?:/\d+)?/?', u.path)
        if u.scheme not in ('http', 'https') or u.netloc != HOST or not match or u.query or u.fragment:
            ap.error('Нужна ссылка на категорию agentstvo-prazdnik.com/audio/tags/...')
        base = f'{u.scheme}://{HOST}{match[1]}/'
        count, pages = collect(download(base+'1'), base+'1')
        print(f'1/{pages}: {count} треков', flush=True)
        for page in range(2, pages+1):
            time.sleep(1.5)
            count, _ = collect(download(base+str(page)), base+str(page))
            print(f'{page}/{pages}: {count} треков', flush=True)
    rows = sorted(records.values(), key=lambda r: (-r[2], r[0].casefold(), r[1].casefold()))
    with args.output.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f, delimiter=';')
        writer.writerow(HEADERS)
        writer.writerows(tuple(('\''+x if isinstance(x,str) and x.startswith(('=','+','-','@','\t','\r')) else x) for x in r) for r in rows)
    print(f'Сохранено {len(rows)} треков: {args.output.resolve()}')


if __name__ == '__main__':
    main()
