import unittest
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


if __name__ == '__main__':
    unittest.main()
