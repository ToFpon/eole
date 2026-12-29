"""Aspirateurs robots Xiaomi en LOCAL (miIO, backend/miio.py) — demande de Tof pour son X20+.

Modèles connus : leur spécification MIoT (miot-spec.org, numéros de service / propriété / action). Un fil par
aspirateur relit l'état (toutes les 5 s pendant un nettoyage, 20 s sinon) et passe les commandes une à une ;
les résultats repartent par `post` (la boucle GLib dans l'application, directs dans les tests).

Fichier `xiaomi.json` (~/.config/eole, 0600) : [{"name", "ip", "token", "model"}] — le token est un SECRET.
"""

from __future__ import annotations

import json
import queue
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import follow, miio, store
from .models import MODELS, supported  # descriptions des modèles : models.py


def station_button(spec: dict, name: str, status) -> str:
    """Ce que fait le bouton d'une action de la station selon l'état : « start », « stop » ou « resume »."""
    running, _stop, paused, _resume = spec["station"][name]
    if status in running:
        return "stop"
    if status in paused:
        return "resume"
    return "start"


def _paused_return(spec: dict, values: dict, returning: bool) -> bool:
    return values.get("status") in spec["paused"] and (returning or values.get("task") in spec.get("task_docking", ()))


def main_action(spec: dict, values: dict, returning: bool = False) -> tuple[str, str]:
    """Bouton principal : (« start », « pause » ou « resume », action à envoyer). `returning` : en pause sur le chemin de
    sa base (`Follow.returning`) — « Reprendre » le fait rentrer, pas nettoyer."""
    status, left = values.get("status"), follow.pending(spec, values)
    if status in spec["station"]["wash_mop"][2]:
        return "resume", "wash_mop"
    if status in spec["working"] and (left or status not in spec["station"]["empty_dust"][0]):
        return "pause", "stop"
    if _paused_return(spec, values, returning):
        return "resume", "dock"
    return ("resume" if left or status in spec["paused"] else "start"), "start"


def stop_action(spec: dict, values: dict, returning: bool = False) -> Optional[tuple[str, str]]:
    """Ce qu'« Arrêter » abandonne : (« clean », « return », « wash », « dry » ou « empty », action) ; None : rien."""
    status, station, end = values.get("status"), spec["station"], "end" if "end" in spec["actions"] else "stop"
    if status in station["dry"][0]:
        return "dry", station["dry"][1]
    if follow.pending(spec, values):
        return "clean", end                      # même pendant qu'il lave sa serpillière : tout le nettoyage
    if status in station["empty_dust"][0]:
        return "empty", station["empty_dust"][1]
    if status in station["wash_mop"][0] | station["wash_mop"][2]:
        return "wash", end
    if status == 5 or _paused_return(spec, values, returning):
        return "return", end
    return ("clean", end) if status in spec["working"] | spec["paused"] else None


def busy(spec: dict, values: dict) -> bool:
    """Nettoyage en cours, ni en pause ni arrêté : on ne choisit pas d'autres pièces."""
    status = values.get("status")
    if status in spec["station"]["wash_mop"][2]:
        return False
    return status in spec["cleaning"] | {11, 23} or status in spec["working"] and bool(follow.pending(spec, values))


def station_action(spec: dict, name: str, mode: str) -> str:
    running, stop, paused, resume = spec["station"][name]
    return {"stop": stop, "resume": resume or name}.get(mode, name)


# ------------------------------------------------ fichier des aspirateurs
@dataclass
class VacuumConfig:
    name: str
    ip: str
    token: str
    model: str

    @property
    def id(self) -> str:
        return "xiaomi:" + self.ip


IP_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
TOKEN_RE = re.compile(r"^[0-9a-fA-F]{32}$")


def xiaomi_path() -> str:
    import os
    return os.path.join(store.config_dir(), "xiaomi.json")


def load_configs() -> list[VacuumConfig]:
    data = store.read_json(xiaomi_path())
    out = []
    for e in data if isinstance(data, list) else []:
        if not isinstance(e, dict):
            continue
        vals = [e.get(k) for k in ("name", "ip", "token", "model")]
        if all(isinstance(v, str) and v.strip() for v in vals) and TOKEN_RE.match(vals[2].strip()):
            out.append(VacuumConfig(*(v.strip() for v in vals)))
    return out


def save_configs(configs: list[VacuumConfig]):
    data = [{"name": c.name, "ip": c.ip, "token": c.token, "model": c.model} for c in configs]
    store.write_private(xiaomi_path(), json.dumps(data, indent=1, ensure_ascii=True).encode())


def check_config(c: VacuumConfig) -> Optional[str]:
    """None si bon, sinon « name », « ip », « token » ou « model »."""
    if not c.name.strip():
        return "name"
    if not IP_RE.match(c.ip) or any(int(x) > 255 for x in c.ip.split(".")):
        return "ip"
    if not TOKEN_RE.match(c.token):
        return "token"
    if not supported(c.model):
        return "model"
    return None


def parse_extractor(text: str) -> dict:
    """Sortie de « Xiaomi Cloud Tokens Extractor » (NAME: / IP: / TOKEN: / MODEL:) → champs trouvés ; le premier
    appareil seulement."""
    out = {}
    for key, field_ in (("NAME", "name"), ("IP", "ip"), ("TOKEN", "token"), ("MODEL", "model")):
        m = re.search(rf"^\s*{key}\s*:\s*(\S.*?)\s*$", text or "", re.M)
        if m:
            out[field_] = m.group(1)
    return out


# ------------------------------------------------ état et fil de travail
@dataclass
class VacuumState:
    values: dict = field(default_factory=dict)        # nom → valeur (props du modèle)
    online: Optional[bool] = None                     # None = pas encore de nouvelles
    error: str = ""                                   # code de MiioError de la dernière lecture ratée
    seen: float = 0.0


class VacuumLink(threading.Thread):
    """Relit l'état et passe les commandes, une à la fois (l'appareil n'en traite qu'une)."""

    FAST, SLOW = 5.0, 20.0

    def __init__(self, config: VacuumConfig, post: Callable[[str, VacuumState], None],
                 done: Optional[Callable[[str, str, bool, str], None]] = None, port: int = miio.PORT):
        super().__init__(daemon=True)
        self.config = config
        self.spec = MODELS[config.model]
        self.dev = miio.Device(config.ip, config.token, port=port)
        self.post = post                    # (id, état)
        self.done = done                    # (id, commande, réussi, erreur)
        self.state = VacuumState()
        self.commands: queue.Queue = queue.Queue()
        self._stopping = threading.Event()   # pas « _stop » : c'est une méthode de threading.Thread
        self._lock = threading.Lock()
        self._todo = 0                       # commandes demandées, pas encore envoyées

    def stop(self):
        """Arrêt ; les commandes déjà demandées partent quand même (voir `finish_links`)."""
        self._stopping.set()
        self.commands.put(None)

    def pending(self) -> bool:
        return self._todo > 0

    def _put(self, kind: str, arg):
        with self._lock:
            self._todo += 1
        self.commands.put((kind, arg))

    def refresh(self):
        self.commands.put(("refresh", None))

    def action(self, name: str):
        self._put("action", name)

    def set(self, name: str, value):
        self._put("set", (name, value))

    def save_cleanset(self, cleanset: dict):
        """Réglages par pièce enregistrés DANS l'aspirateur (action 6.2, local) : Xiaomi Home les voit aussi."""
        self._put("cleanset", dict(cleanset))

    def edit_map(self, what: str, params: list):
        """Modification de la carte enregistrée (action 6.2, local) : `what` = rename / merge / split / restricted
        (rendu tel quel à `done`), `params` = ceux de dreame_map.*_params."""
        self._put("mapedit", (what, list(params)))

    def clean_zones(self, zones: list):
        """[(x1, y1, x2, y2 mm, passages, aspiration, eau)] → nettoyage de ces zones (action 4.1, local)."""
        self._put("zones", list(zones))

    def clean_rooms(self, selects: list):
        """[(pièce, passages, aspiration, eau)] → nettoyage de ces pièces (action 4.1, local)."""
        self._put("rooms", list(selects))

    def _read(self):
        props, before = self.spec["props"], VacuumState(dict(self.state.values), self.state.online)
        try:
            got = self.dev.get_properties(list(props.values()))
        except miio.MiioError as e:
            self.state.online = False
            self.state.error = e.code
        else:
            by_key = {v: k for k, v in props.items()}
            self.state.values.update({by_key[k]: v for k, v in got.items() if k in by_key})
            self.state.online, self.state.error, self.state.seen = True, "", time.time()
        follow.journal(self.config.name, before, self.state)
        self.post(self.config.id, VacuumState(dict(self.state.values), self.state.online, self.state.error,
                                              self.state.seen))

    def _run_command(self, kind: str, arg):
        ok, err = False, ""
        try:
            if kind == "action":
                ok = self.dev.action(*self.spec["actions"][arg])
            elif kind == "cleanset":
                from .dreame_map import cleanset_params
                result = self.dev.send("action", {"did": "call-6-2", "siid": 6, "aiid": 2,
                                                  "in": cleanset_params(arg)})
                ok = isinstance(result, dict) and result.get("code", 0) == 0
            elif kind == "mapedit":
                result = self.dev.send("action", {"did": "call-6-2", "siid": 6, "aiid": 2, "in": arg[1]})
                ok = isinstance(result, dict) and result.get("code", 0) == 0
            elif kind in ("rooms", "zones"):
                from .dreame_map import room_clean_params, zone_clean_params
                params = room_clean_params(arg) if kind == "rooms" else zone_clean_params(arg)
                result = self.dev.send("action", {"did": "call-4-1", "siid": 4, "aiid": 1, "in": params})
                ok = isinstance(result, dict) and result.get("code", 0) == 0
            else:
                name, value = arg
                ok = self.dev.set_property(*self.spec["props"][name], value)
                if ok:
                    self.state.values[name] = value
        except miio.MiioError as e:
            err = e.code
        finally:
            with self._lock:
                self._todo -= 1
        if self.done is not None:
            self.done(self.config.id, arg if kind == "action" else kind if kind in ("rooms", "zones", "cleanset")
                      else arg[0], ok, err)

    def run(self):
        self._loop()
        while True:                          # arrêté : ce qui était demandé part encore
            try:
                cmd = self.commands.get_nowait()
            except queue.Empty:
                return
            if cmd is not None and cmd[0] != "refresh":
                self._run_command(*cmd)

    def _loop(self):
        while not self._stopping.is_set():
            self._read()
            working = self.state.values.get("status") in self.spec["working"] | self.spec["error"]
            wait = self.FAST if working or not self.state.online else self.SLOW
            deadline = time.monotonic() + wait
            while not self._stopping.is_set():
                try:
                    cmd = self.commands.get(timeout=max(0.05, deadline - time.monotonic()))
                except queue.Empty:
                    break
                if cmd is None:
                    return
                kind, arg = cmd
                if kind == "refresh":
                    break
                self._run_command(kind, arg)
                time.sleep(0.8)              # l'appareil change d'état un peu après
                break


def finish_links(timeout: float = 3.0):
    """En quittant : laisse partir les commandes déjà demandées (réglage changé juste avant « Quitter »)."""
    deadline = time.monotonic() + timeout
    links = [t for t in threading.enumerate() if isinstance(t, VacuumLink)]
    while time.monotonic() < deadline and any(t.pending() for t in links):
        time.sleep(0.05)
