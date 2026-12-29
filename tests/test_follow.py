"""Nettoyage fini, ou arrêté en route ? (backend/follow.py) — sans interface ni robot."""

import os
import re
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from eole.backend import follow, vacuum  # noqa: E402
from eole.backend.models import X20  # noqa: E402

BASE, OUT, GOING = 1, 2, 5                    # charge (3.2)
T0, GAP = 1_700_000_000, None


class FollowTest(unittest.TestCase):
    def tell(self, *story, **more) -> list:
        """[(minutes, état, charge, panne)] lus toutes les 20 s, comme en vrai (`GAP` : PC en veille ou Éole fermé jusqu'à
        l'étape suivante) → ce qu'Éole en dit, dans l'ordre."""
        self.f, said, now, values = follow.Follow(X20), [], 0, None
        for step in story:
            if step is GAP:
                values = None
                continue
            minutes, status, charging, *fault = step
            while values and now + 20 < minutes * 60:
                now += 20
                said.append(self.f.feed(values, T0 + now))
            now, values = minutes * 60, {"status": status, "charging": charging, "fault": (fault or [0])[0],
                                         "battery": 54, **more}
            said.append(self.f.feed(values, T0 + now))
        return [s for s in said if s]

    def test_stuck_then_waiting(self):
        """Vu chez Tof : coincé, puis « En attente » là où il est. Éole annonçait « Nettoyage terminé »."""
        story = [(0, 6, BASE), (1, 12, OUT), (30, 4, OUT, 18), (40, 2, OUT), (40.9, 2, OUT)]
        self.assertEqual(self.tell(*story), ["help"])
        self.assertEqual((self.f.trouble, self.f.away), (follow.Trouble(18, T0 + 1800), False))
        self.assertEqual(self.tell(*story, (90, 2, OUT)), ["help", "away"])
        self.assertEqual((self.f.trouble, self.f.away), (follow.Trouble(18, T0 + 1800), True))     # raison, heure gardées
        self.assertEqual(self.tell(*story, (95, 6, BASE)), ["help", "away", "carried"])
        self.assertEqual((self.f.trouble, self.f.away), (None, False))

    def test_ordinary_cleaning(self):
        """Il va laver sa serpillière en route, et attend quelques secondes avant de rentrer : rien à signaler."""
        self.assertEqual(self.tell((0, 6, BASE), (1, 12, OUT), (9, 10, OUT), (10, 9, BASE), (12, 22, BASE), (13, 12, OUT),
                                   (40, 2, OUT), (40.9, 5, GOING), (41, 9, BASE), (43, 8, BASE), (200, 6, BASE), (300, 13, BASE)),
                         ["done"])
        self.assertEqual(self.tell((1, 1, OUT), (40, 2, BASE), (50, 2, BASE)), ["done"])      # en attente, mais sur sa base
        self.assertEqual(self.tell((0, 6, BASE), (1, 2, BASE), (2, 6, BASE)), [])                       # pas sorti
        self.assertEqual(self.tell((1, 12, OUT), (5, 3, BASE), (6, 12, OUT), (9, 6, BASE)), ["done"])   # pause au lavage

    def test_freed(self):
        self.assertEqual(self.tell((1, 12, OUT), (5, 4, OUT, 47), (6, 12, OUT), (30, 5, GOING), (31, 6, BASE)),
                         ["help", "done"])                                     # relancé : il a fini
        self.assertEqual(self.tell((1, 12, OUT), (5, 4, OUT, 47), (6, 5, GOING), (7, 6, BASE)), ["help", "back"])
        self.assertEqual(self.tell((1, 12, OUT), (5, 4, OUT, 47), (6, 12, OUT), (8, 4, OUT, 47)), ["help", "help"])

    def test_stopped_without_a_word(self):
        self.assertEqual(self.tell((1, 12, OUT), (5, 3, OUT), (15, 2, OUT), (17, 2, OUT)), ["away"])    # pause oubliée
        self.assertEqual(self.f.trouble, follow.Trouble(0, T0 + 900))
        self.assertEqual(self.tell((1, 12, OUT), (15, 2, OUT), (17, 2, OUT), (18, 3, OUT)), ["away"])
        self.assertEqual((self.f.trouble, self.f.away), (None, False))         # repris en main : plus rien à dire

    def test_since_when(self):
        """Éole fermé, PC en veille : dit tout de suite, sans inventer l'heure ; annoncé seulement si c'est sûr."""
        self.assertEqual(self.tell((1, 12, OUT), GAP, (300, 2, OUT), (310, 2, OUT)), ["away"])
        self.assertEqual((self.f.trouble, self.f.away), (follow.Trouble(0, 0.0), True))
        self.assertEqual(self.tell((1, 12, OUT), (9, 4, OUT, 18), GAP, (300, 2, OUT)), ["help", "away"])
        self.assertEqual(self.f.trouble, follow.Trouble(18, T0 + 540))
        self.assertEqual(self.tell((300, 2, OUT)), [])                         # Éole s'ouvre : posé là à la main, peut-être
        self.assertTrue(self.f.away)
        self.assertEqual(self.tell((300, 2, OUT, 18), (310, 2, OUT, 18)), ["away"])
        self.assertEqual(self.tell((300, 4, OUT, 18), (310, 4, OUT, 18)), ["help"])
        self.assertEqual(self.f.trouble, follow.Trouble(18, 0.0))

    def test_not_sure(self):
        """Pas de fausse alerte quand on ne sait pas où il est : chargé, au repos sur sa base, ou charge inconnue."""
        for more in {"battery": 100}, {"battery": 97}, {"charging": None}:
            for story in ((0, 13, BASE), (40, 2, OUT), (90, 2, OUT)), ((1, 12, OUT), (40, 2, OUT), (90, 2, OUT)):
                self.assertEqual(self.tell(*story, **more), [], more)
                self.assertFalse(self.f.away or self.f.trouble, more)

    def test_trouble_at_the_station(self):
        self.assertEqual(self.tell((0, 6, BASE), (1, 4, BASE, 105), (9, 4, BASE, 105)), ["help"])
        self.assertFalse(self.f.away)
        self.assertEqual(self.tell((0, 6, BASE), (1, 4, BASE, 105), (9, 6, BASE)), ["help"])
        self.assertIsNone(self.f.trouble)
        self.assertEqual(self.tell((1, 12, OUT), (5, 4, OUT), (6, 4, OUT, 18), (7, 4, OUT)), ["help", "help"])
        self.assertEqual(self.f.trouble, follow.Trouble(18, T0 + 300))         # le numéro arrive après

    def feed(self, *steps) -> list:
        """[(état, charge, tâche)] lus toutes les 20 s, ou « halt » / « go » : demandé d'ici."""
        self.f, said, now, values = follow.Follow(X20), [], T0, {}
        for step in steps:
            if step == "halt":
                self.f.halt(values)
            elif step == "go":
                self.f.go()
            else:
                now += 20
                values = dict(zip(("status", "charging", "task"), step), battery=54)
                said.append(self.f.feed(values, now))
        return [s for s in said if s]

    def test_back_for_a_wash_is_not_the_end(self):
        """Tof, 29/12/2026 : rentré laver sa serpillière au milieu du nettoyage, Éole annonçait « Nettoyage terminé »."""
        wash = [(12, OUT, 3), (10, OUT, 3), (6, BASE, 3), (9, BASE, 3), (6, BASE, 3)]
        end = [(5, GOING, 0), (6, BASE, 0), (9, BASE, 0), (8, BASE, 0), (6, BASE, 0)]
        self.assertEqual(self.feed(*wash), [])
        self.assertEqual(self.feed(*wash, (12, OUT, 3), *wash, (12, OUT, 3), *end), ["done"])
        self.assertEqual(self.feed(*wash, *end), ["done"])                       # le lavage était le dernier
        self.assertEqual(self.feed((1, OUT, 1), (5, GOING, 6), (6, BASE, 6), (6, BASE, 6), (1, OUT, 1), *end), ["done"])  # recharge
        self.assertEqual(self.feed((1, OUT, 1), (3, OUT, 6), (3, BASE, 6), (2, BASE, 6)), [])

    def test_stopped_from_here(self):
        """« Arrêter » ou « Retour à la base » : ni « terminé », ni « a besoin d'aide »."""
        rest = [(2, OUT, 0)] * 9
        self.assertEqual(self.feed((1, OUT, 1), "halt", (1, OUT, 1), *rest), [])
        self.assertFalse(self.f.away or self.f.trouble)
        self.assertEqual(self.feed((1, OUT, 1), "halt", *rest, (5, GOING, 0), (6, BASE, 0)), ["back"])
        self.assertEqual(self.feed((1, OUT, 1), "halt", (5, GOING, 0), (6, BASE, 0)), ["back"])
        self.assertEqual(self.feed((1, OUT, 1), (5, GOING, 0), "halt", *rest, (5, GOING, 0), (6, BASE, 0)), ["done"])  # avait fini
        self.assertEqual(self.feed((1, OUT, 1), "halt", "go", (1, OUT, 3), (6, BASE, 0)), ["done"])      # relancé aussitôt
        self.assertEqual(self.feed((1, OUT, 1), "halt", (2, OUT, 0), (1, OUT, 1), (6, BASE, 0)), ["done"])   # relancé du robot
        self.assertEqual(self.feed((1, OUT, 1), *rest), ["away"])                # arrêté tout seul : à dire

    def test_pause_or_stop(self):
        def says(status, task=0, returning=False):
            values = {"status": status, "task": task}
            stop = vacuum.stop_action(X20, values, returning)
            return (*vacuum.main_action(X20, values, returning), *(stop or ("", "")), vacuum.busy(X20, values))
        for state, expected in {
                (1, 1): ("pause", "stop", "clean", "end", True), (12, 3): ("pause", "stop", "clean", "end", True),
                (9, 3): ("pause", "stop", "clean", "end", True), (22, 3): ("pause", "stop", "clean", "end", True),
                (3, 8): ("resume", "start", "clean", "end", False), (6, 8): ("resume", "start", "clean", "end", False),
                (21, 13): ("resume", "wash_mop", "clean", "end", False), (2, 6): ("resume", "start", "clean", "end", False),
                (4, 6): ("resume", "start", "clean", "end", False),
                (5, 0): ("pause", "stop", "return", "end", False), (3, 11): ("resume", "dock", "return", "end", False),
                (3, 0, True): ("resume", "dock", "return", "end", False),
                (9, 0): ("pause", "stop", "wash", "end", False), (21, 0): ("resume", "wash_mop", "wash", "end", False),
                (8, 0): ("start", "start", "dry", "stop_dry", False), (22, 0): ("start", "start", "empty", "stop", False),
                (6, 0): ("start", "start", "", "", False), (2, 0): ("start", "start", "", "", False),
                (1, None): ("pause", "stop", "clean", "end", True), (3, None): ("resume", "start", "clean", "end", False),
                (9, None): ("pause", "stop", "wash", "end", False)}.items():
            self.assertEqual(says(*state), expected, state)
        self.feed((1, OUT, 1), (5, GOING, 0), (3, OUT, 0), (3, OUT, 0))
        self.assertTrue(self.f.returning)
        self.feed((1, OUT, 1), (3, OUT, 6))
        self.assertFalse(self.f.returning)

    def test_journal(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, XDG_DATA_HOME=d):
            before, state = vacuum.VacuumState(), vacuum.VacuumState({"status": 4, "fault": 18, "battery": 54}, True)
            follow.journal("X20+", before, state)
            follow.journal("X20+", state, vacuum.VacuumState({**state.values, "battery": 53}, True))    # rien de neuf
            follow.journal("X20+", state, vacuum.VacuumState(state.values, False, "timeout"))
            path = follow.journal_path()
            text = open(path).read()
            self.assertEqual([re.sub(r"^\S+ \S+ ", "", line) for line in text.splitlines()],
                             ["X20+: status=4 fault=18 battery=54", "X20+: injoignable timeout"])
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            with open(path, "a") as f:
                f.write("vieille ligne\n" * 20_000)
            follow.journal("X20+", before, state)
            self.assertLess(os.path.getsize(path), follow.JOURNAL_MAX)
            self.assertTrue(open(path).read().endswith("status=4 fault=18 battery=54\n"))
            self.assertTrue(open(path).read().startswith("vieille ligne\n"))


if __name__ == "__main__":
    unittest.main()
