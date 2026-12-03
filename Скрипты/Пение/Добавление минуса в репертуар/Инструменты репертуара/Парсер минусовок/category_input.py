import re
from urllib.parse import urlsplit

HOST = 'agentstvo-prazdnik.com'


def category_base(url):
    u = urlsplit(url.strip())
    match = re.fullmatch(r'(/audio/(?:tags/\d+(?:/type/\d+)?|performer/\d+-[^/]+))(?:/\d+)?/?', u.path)
    if u.scheme not in ('http', 'https') or u.netloc.lower() != HOST or not match or (match and match[1].lower().endswith('.html')) or u.query or u.fragment:
        raise ValueError('Нужна ссылка на категорию или исполнителя сайта agentstvo-prazdnik.com')
    return f'{u.scheme}://{HOST}{match[1]}/'


def page_url(base, page):
    if page < 1:
        raise ValueError('Номер страницы должен быть положительным')
    return base if page == 1 else base + str(page)


def ask_category():
    print('\nПарсер минусовок — Агентство Праздник', flush=True)
    while True:
        try:
            url = input('Введите ссылку на категорию или исполнителя (Enter без ссылки — выход):\n> ').strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if not url:
            return None
        try:
            category_base(url)
            return url
        except ValueError as exc:
            print(exc, flush=True)


