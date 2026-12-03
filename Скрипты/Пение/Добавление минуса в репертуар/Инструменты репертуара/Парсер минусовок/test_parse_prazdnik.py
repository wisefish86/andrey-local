import unittest
from unittest.mock import patch
from category_input import category_base, ask_category, page_url
from parse_prazdnik import parse_detail, parse_votes


class DetailTests(unittest.TestCase):
    def test_child(self):
        html = '<tr><th>Тематика песни, теги</th><td><a href="/audio/tags/13/">Дети</a><a href="/audio/tags/1/">Новогодние</a></td></tr><div id="votes">Голосов 7 (средний 4.86)</div>'
        self.assertEqual(parse_detail(html), (True, ['Дети', 'Новогодние'], 7, 4.86))

    def test_adult(self):
        html = '<tr><th>Тематика песни, теги</th><td><a href="/audio/tags/1/">Новогодние</a></td></tr>'
        self.assertEqual(parse_detail(html), (False, ['Новогодние'], None, None))

    def test_unknown(self):
        with self.assertRaises(ValueError):
            parse_detail('<html>Ошибка</html>')

    def test_votes(self):
        self.assertEqual(parse_votes('Голосов 0'), (0, None))
        self.assertEqual(parse_votes('Голосов 7 (средний 4,86)'), (7, 4.86))
        self.assertEqual(parse_votes('Загрузка'), (None, None))



class CategoryTests(unittest.TestCase):
    def test_pagination(self):
        for suffix in ('', '/', '/4', '/22/'):
            self.assertEqual(category_base('http://agentstvo-prazdnik.com/audio/tags/58/type/4'+suffix),
                             'http://agentstvo-prazdnik.com/audio/tags/58/type/4/')
    def test_performer(self):
        base = 'http://agentstvo-prazdnik.com/audio/performer/978-Michael_Buble/'
        for suffix in ('', '1', '2', '3/'):
            self.assertEqual(category_base(base + suffix), base)
        self.assertEqual(page_url(base, 1), base)
        self.assertEqual(page_url(base, 2), base + '2')
        self.assertEqual(page_url(base, 3), base + '3')
    def test_reject_song(self):
        with self.assertRaises(ValueError):
            category_base('https://agentstvo-prazdnik.com/audio/performer/978-Michael_Buble/123-song.html')
    def test_other_category(self):
        self.assertEqual(category_base('https://agentstvo-prazdnik.com/audio/tags/12/3'),
                         'https://agentstvo-prazdnik.com/audio/tags/12/')
    def test_reject_other_site(self):
        with self.assertRaises(ValueError):
            category_base('https://example.com/audio/tags/58/type/4/4')
    def test_prompt(self):
        with patch('builtins.input', side_effect=['bad', 'http://agentstvo-prazdnik.com/audio/tags/58/type/4/4']):
            self.assertEqual(ask_category(), 'http://agentstvo-prazdnik.com/audio/tags/58/type/4/4')
    def test_cancel(self):
        with patch('builtins.input', return_value=''):
            self.assertIsNone(ask_category())


if __name__ == '__main__':
    unittest.main()
