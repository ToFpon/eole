"""Reprise d'Euryclée (l'aspirateur y vivait jusqu'à la 0.10) : aspirateurs, session Xiaomi et cartes COPIÉS dans
Éole au premier lancement, fichiers privés ; jamais par-dessus ce qu'Éole a déjà."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="eole-store-")
        self.old = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME")}
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.base, "config")
        os.environ["XDG_DATA_HOME"] = os.path.join(self.base, "data")
        eury = os.path.join(self.base, "config", "euryclee")
        os.makedirs(eury)
        with open(os.path.join(eury, "xiaomi.json"), "w") as fh:
            json.dump([{"name": "X20+", "ip": "192.168.0.40", "token": "0" * 32,
                        "model": "xiaomi.vacuum.c102gl"}], fh)
        with open(os.path.join(eury, "xiaomi-cloud.json"), "w") as fh:
            json.dump({"user_id": "1"}, fh)
        maps = os.path.join(self.base, "data", "euryclee", "maps")
        os.makedirs(maps)
        with open(os.path.join(maps, "carte-20261208-075542.json"), "w") as fh:
            fh.write("{}")

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_copied_once_private(self):
        from eole.backend import store, vacuum
        self.assertTrue(store.import_from_euryclee())
        cfg = vacuum.load_configs()
        self.assertEqual([(c.name, c.ip) for c in cfg], [("X20+", "192.168.0.40")])
        for name in ("xiaomi.json", "xiaomi-cloud.json"):
            self.assertEqual(os.stat(os.path.join(store.config_dir(), name)).st_mode & 0o777, 0o600)
        m = os.path.join(store.data_dir(), "maps", "carte-20261208-075542.json")
        self.assertTrue(os.path.exists(m))
        self.assertEqual(os.stat(m).st_mode & 0o777, 0o600)
        self.assertTrue(os.path.exists(os.path.join(self.base, "config", "euryclee", "xiaomi.json")),
                        "copiés, pas déplacés")
        vacuum.save_configs([])
        os.remove(vacuum.xiaomi_path())
        vacuum.save_configs([vacuum.VacuumConfig("Mien", "10.0.0.2", "1" * 32, "xiaomi.vacuum.c102gl")])
        self.assertFalse(store.import_from_euryclee(), "Éole a déjà un aspirateur : rien d'écrasé")
        self.assertEqual([c.name for c in vacuum.load_configs()], ["Mien"])

    def test_nothing_to_import(self):
        from eole.backend import store
        os.remove(os.path.join(self.base, "config", "euryclee", "xiaomi.json"))
        self.assertFalse(store.import_from_euryclee())
        self.assertFalse(os.path.exists(os.path.join(store.config_dir(), "xiaomi.json")))


if __name__ == "__main__":
    unittest.main()
