"""Chasse de décembre 2026 : chaque test échoue sur la 1.1.1."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from eole.backend import dreame_map as dm  # noqa: E402
from eole.backend import vacuum, vacuum_maps, xiaomi_cloud  # noqa: E402
from fake_miio import TOKEN, FakeVacuum  # noqa: E402
from test_dreame_map import make_map  # noqa: E402

MODEL = "xiaomi.vacuum.c102gl"


class HuntTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="eole-hunt-")
        p = mock.patch.dict(os.environ, XDG_CONFIG_HOME=self.d, XDG_DATA_HOME=self.d)
        p.start()
        self.addCleanup(p.stop)

    def backup(self, name, **extra):
        text, key = dm.split_key(make_map(rism=True))
        os.makedirs(vacuum_maps.maps_dir(), exist_ok=True)
        path = os.path.join(vacuum_maps.maps_dir(), f"carte-{name}.json")
        with open(path, "w") as fh:
            json.dump({"model": MODEL, "key": key, "data": text, **extra}, fh)
        return path

    def test_commands_sent_before_stop_are_not_lost(self):
        fake = FakeVacuum()
        self.addCleanup(fake.close)
        first = threading.Event()
        link = vacuum.VacuumLink(vacuum.VacuumConfig("X", "127.0.0.1", TOKEN, MODEL),
                                 lambda *_: first.set(), port=fake.port)
        link.start()
        self.assertTrue(first.wait(5))
        link.set("suction", 3)
        link.set("volume", 25)
        link.save_cleanset({1: [2, 4, 2, 1, 2, 0]})
        link.stop()                                  # « Quitter » juste après
        link.join(6)
        self.assertEqual((fake.props[(2, 3)], fake.props[(7, 1)], len(fake.map_updates)), (3, 25, 1))

    def test_map_of_the_right_vacuum(self):
        up = self.backup("20261201-100000", ip="192.168.0.41")
        self.backup("20261202-100000", ip="192.168.0.42")
        self.assertEqual(vacuum_maps.latest("192.168.0.41", alone=False)[1], up)
        self.assertIsNone(vacuum_maps.latest("192.168.0.43", alone=False))
        self.assertIsNotNone(vacuum_maps.latest("192.168.0.43"))     # un seul aspirateur, adresse changée

    def test_damaged_backup_does_not_stop_eole(self):
        good = self.backup("20261201-100000")
        bad = self.backup("20261202-100000")
        with open(bad, "w") as fh:
            json.dump({"model": MODEL, "key": 12, "data": "AAAA"}, fh)
        self.assertEqual(vacuum_maps.latest()[1], good)

    def test_device_found_by_token(self):
        c = xiaomi_cloud.XiaomiCloud()
        c.devices = lambda: [{"did": "1", "model": MODEL, "localip": "192.168.0.9", "token": "a" * 32},
                             {"did": "2", "model": MODEL, "localip": "192.168.0.8", "token": TOKEN}]
        self.assertEqual(c.find_device("192.168.0.50", MODEL, TOKEN)["did"], "2")
        self.assertIsNone(c.find_device("192.168.0.50", MODEL, "b" * 32))      # deux du même modèle : lequel ?

    def test_bad_token_in_file_is_skipped(self):
        vacuum.save_configs([vacuum.VacuumConfig("X", "192.168.0.4", "abîmé", MODEL),
                             vacuum.VacuumConfig("Y", "192.168.0.5", TOKEN, MODEL)])
        self.assertEqual([c.name for c in vacuum.load_configs()], ["Y"])

    def test_autostart_switched_off_elsewhere(self):
        from eole import autostart
        with mock.patch.object(autostart, "path", lambda: os.path.join(self.d, "eole.desktop")):
            autostart.set_enabled(True)
            self.assertTrue(autostart.enabled())
            with open(autostart.path(), "a") as fh:
                fh.write("Hidden=true\n")
            self.assertFalse(autostart.enabled())

    def test_settings_of_the_wrong_kind(self):
        from eole.settings import Settings
        p = os.path.join(self.d, "s.json")
        with open(p, "w") as fh:
            json.dump({"window_width": 640.5, "window_height": -3, "theme": "dark"}, fh)
        s = Settings(p)
        self.assertEqual((s["window_width"], s["window_height"], s["theme"]), (640, 860, "dark"))


class RestrictedMergeTest(unittest.TestCase):
    def test_changes_made_elsewhere_are_kept(self):
        base = [[0, 0, 1000, 0], [0, 500, 1000, 500]]
        mine = [[0, 500, 1000, 500], [0, 900, 700, 900]]                 # 1er retiré, un ajouté
        theirs = [[0, 0, 1000, 0], [0, 500, 1010, 500, 9], [5000, 0, 5000, 900]]    # ajouté depuis Xiaomi Home
        self.assertEqual(dm.merge_shapes(base, mine, theirs),
                         [[0, 500, 1010, 500, 9], [5000, 0, 5000, 900], [0, 900, 700, 900]])

    def test_map_without_walls_field(self):
        m = dm.decode(make_map(rism=True))
        self.assertTrue(m.has_vw)


if __name__ == "__main__":
    unittest.main()
