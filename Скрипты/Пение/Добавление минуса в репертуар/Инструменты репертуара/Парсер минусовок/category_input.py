import re
from urllib.parse import urlsplit

HOST = 'agentstvo-prazdnik.com'


def category_base(url):
    u = urlsplit(url.strip())
    match = re.fullmatch(r'(/audio/tags/\d+(?:/type/\d+)?)(?:/\d+)?/?', u.path)
    if u.scheme not in ('http', 'https') or u.netloc.lower() != HOST or not match or u.query or u.fragment:
        raise ValueError('Нужна ссылка на категорию agentstvo-prazdnik.com/audio/tags/...')
    return f'{u.scheme}://{HOST}{match[1]}/'


def ask_category():
    print('\nПарсер минусовок — Агентство Праздник', flush=True)
    while True:
        try:
            url = input('Введите ссылку на категорию или страницу каталога (Enter без ссылки — выход):\n> ').strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if not url:
            return None
        try:
            category_base(url)
            return url
        except ValueError as exc:
            print(exc, flush=True)


