"""Suivre l'aspirateur d'une lecture à l'autre : nettoyage fini, ou arrêté en route ?

Son état seul ne le dit pas. Un robot coincé signale une panne (« Erreur »), puis renonce au bout de quelques minutes
et se met « En attente »… là où il est. Vu chez Tof (24/12/2026) : Éole prenait « En attente » pour un retour à la base et
annonçait « Nettoyage terminé, revenu sur sa base » (Xiaomi Home aussi dit que c'est fini). Ce qui le dit, c'est la
charge (propriété 3.2) : un robot qui attend sans charger n'est pas chez lui.

Rentré ne veut pas dire fini non plus (Tof, 29/12/2026) : il revient laver sa serpillière au milieu d'un nettoyage, ou se
recharger. Sa tâche (propriété 4.7) le dit : `pending`.

`journal` : chaque changement d'état, tel que le robot le donne. Pas d'aspirateur ici pour essayer : c'est ce fichier
(~/.local/share/eole/journal.txt) qu'on demande à qui a le robot quand Éole ne le raconte pas bien."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Optional

from . import store


FULL = 95                            # batterie : au-dessus, il ne charge peut-être plus tout en étant sur sa base


def on_base(spec: dict, values: dict) -> Optional[bool]:
    """Sur sa base ? None : on ne sait pas."""
    charging = values.get("charging")
    if values.get("status") in spec["docked"] or charging in spec["on_base"]:
        return True
    return False if charging in spec["off_base"] and (values.get("battery") or 0) < FULL else None


def pending(spec: dict, values: dict) -> Optional[bool]:
    """Un nettoyage reste-t-il à finir, en pause ou en cours, base comprise ? None : le robot ne le dit pas."""
    task = values.get("task")
    return task not in spec["task_over"] if isinstance(task, int) and "task_over" in spec else None


@dataclass(frozen=True)
class Trouble:
    fault: int                       # numéro de panne, 0 si le robot n'en a pas donné
    at: float                        # depuis quand ; 0 : on ne sait pas


class Follow:
    """`trouble` : il attend de l'aide, avec la raison et l'heure, gardées jusqu'à ce qu'il reparte ou rentre (il oublie
    sa panne en se mettant en attente) ; None si tout va bien. `away` : il a renoncé, arrêté hors de sa base."""

    AWAY_S = 60.0                    # quelques secondes en attente, entre la fin du nettoyage et le retour : normal
    WATCH_S = 120.0                  # plus longtemps sans nouvelles (Éole fermé, PC en veille) : depuis quand ? inconnu

    def __init__(self, spec: dict):
        self.spec = spec
        self.trouble: Optional[Trouble] = None
        self.away = False
        self.cut: Optional[Trouble] = None       # ce qui a interrompu le nettoyage en cours
        self._out = False                        # il a nettoyé depuis son départ
        self._idle: Optional[float] = None       # en attente hors de sa base, depuis
        self._last = 0.0                         # dernière lecture
        self._status = None                      # état lu avant celui-là
        self.returning = False                   # en pause sur le chemin de sa base
        self._ours = False                       # arrêté ou renvoyé à sa base d'ici : il n'a pas besoin d'aide
        self._ended = False                      # … avant la fin de son nettoyage

    def halt(self, values: dict):
        """« Arrêter » ou « Retour à la base » demandé d'ici."""
        left = pending(self.spec, values)
        self._ours = True
        self._ended |= self._out and (left if left is not None else values.get("status") != 5)

    def go(self):
        """Nettoyage lancé d'ici, ou arrêt refusé par le robot."""
        self._ours = self._ended = False

    def feed(self, values: dict, now: float) -> str:
        """Ce qui vient d'arriver : « help » (panne), « away » (il a renoncé), « done » (nettoyage fini, rentré), « back »
        (rentré seul, nettoyage interrompu), « carried » (interrompu, reposé à la main sur sa base), « » sinon."""
        spec, status, fault = self.spec, values.get("status"), values.get("fault") or 0
        since = now if now - self._last < self.WATCH_S else 0.0
        self._last = now
        before, self._status = self._status, status
        self.returning = status in spec["paused"] and (
            values.get("task") in spec.get("task_docking", ()) or before == 5 or self.returning)
        if status in spec["working"]:            # il bouge, ou la station s'occupe de lui
            self.trouble, self.away, self._idle = None, False, None
            if status in spec["cleaning"]:
                self._out, self.cut = True, None
                if before not in spec["cleaning"]:           # sinon : l'ordre d'arrêter vient de partir
                    self.go()
            return ""
        home, waiting = on_base(spec, values), status in spec["idle"]
        if not (waiting and home is False):
            if self.away and not self.trouble.fault:
                self.trouble = None              # arrêté sans raison connue, puis repris en main
            self.away, self._idle = False, None
        elif self._ours and not fault and self.trouble is None:
            self._idle = None
        elif self._idle is None:
            self._idle = since
        if self._idle is not None and not self.away and now - self._idle >= self.AWAY_S:
            self.away = True
            known = self._out or fault or self.trouble is not None    # sinon : posé là à la main, peut-être
            self._help(fault, self._idle)
            return "away" if known else ""
        stuck = fault and home is False and not self.away and (waiting or status in spec["paused"])
        if status in spec["error"] or stuck:
            return "help" if self._help(fault, since) else ""
        if status in spec["docked"] or waiting and home:         # en pause sur sa base : le nettoyage peut continuer
            if pending(spec, values) and self.trouble is None:
                return ""                        # il lave sa serpillière ou se recharge, puis repart
            event = ("" if not self._out else "carried" if self.cut and self.trouble
                     else "back" if self.cut or self._ended else "done")
            self.trouble, self.cut, self._out = None, None, False
            self.go()
            return event
        return ""

    def _help(self, fault: int, at: float) -> bool:
        """Vrai si c'est nouveau."""
        old = self.trouble
        if old is not None and fault in (0, old.fault):
            return False
        self.trouble = Trouble(fault, old.at if old else at)
        if self._out:
            self.cut = self.trouble
        return True


# ------------------------------------------------ journal
NOTED = ("status", "fault", "charging", "detail", "task", "faults")          # un changement = une ligne
ALSO = ("resume", "cancel", "battery")                                       # écrits en plus
JOURNAL_MAX = 200_000


def journal_path() -> str:
    return os.path.join(store.data_dir(), "journal.txt")


def journal(name: str, before, state):
    """Une ligne si l'état a changé. Sans secret : ni token, ni adresse."""
    if before.online == state.online and all(before.values.get(k) == state.values.get(k) for k in NOTED):
        return
    said = " ".join(f"{k}={state.values[k]}" for k in NOTED + ALSO if k in state.values)
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {name}: {said if state.online else 'injoignable ' + state.error}\n"
    path = journal_path()
    try:
        if os.path.exists(path) and os.path.getsize(path) > JOURNAL_MAX:
            with open(path, "rb") as fh:
                fh.seek(-JOURNAL_MAX // 2, os.SEEK_END)
                store.write_private(path, fh.read().partition(b"\n")[2])
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "ab") as fh:
            fh.write(line.encode("utf-8", "replace"))
    except OSError:
        pass                                     # disque plein… : le journal n'est qu'une aide
