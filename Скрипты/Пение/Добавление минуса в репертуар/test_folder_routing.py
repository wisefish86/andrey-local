import unittest
from pathlib import Path
from src.folder_routing import route_parent

class RoutingTests(unittest.TestCase):
    def test_routes(self):
        r=Path("library")
        cfg={"enabled":True,"audience_folders":{"rock":"- Рок"},"thematic_audience":"theme","thematic_folder":"- Тематические","situation_folders":{"ny":"Новый год","may":"9 мая"}}
        self.assertEqual(route_parent(r,cfg,"rock",["ny"]),r/"- Рок")
        self.assertEqual(route_parent(r,cfg,"theme",["ny"]),r/"- Тематические"/"Новый год")
        self.assertEqual(route_parent(r,cfg,"other",["ny"]),r)
        for values in ([],["ny","may"]):
            with self.assertRaises(ValueError): route_parent(r,cfg,"theme",values)
