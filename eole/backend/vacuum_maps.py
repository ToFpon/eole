"""Cartes de l'aspirateur : téléchargement par le compte Xiaomi (xiaomi_cloud.py), SAUVEGARDE de chaque carte
dans ~/.local/share/eole/maps (fichiers privés), et relecture de la dernière sauvegarde au démarrage — le
nettoyage par pièce marche ensuite sans le cloud (les numéros de pièces sont dans la carte gardée).
"""

from __future__ import annotations

import glob
import json
import os
import time
from typing import Optional

from . import dreame_map, miio, store
from . import xiaomi_cloud as xc


AUTO = ".auto"


def maps_dir() -> str:
    return os.path.join(store.data_dir(), "maps")


def save_backup(model: str, object_name: str, key: Optional[str], text: str, ip: str = "",
                auto: bool = False) -> str:
    """`auto` : reprise toute seule à l'ouverture d'Éole ; la précédente de ce robot laisse sa place."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = os.path.join(maps_dir(), f"carte-{stamp}{AUTO if auto else ''}.json")
    old = [p for p in backups() if auto and p.endswith(AUTO + ".json") and (store.read_json(p) or {}).get("ip") == ip]
    data = {"model": model, "object": object_name, "key": key, "data": text, "saved": stamp, "ip": ip}
    store.write_private(path, json.dumps(data).encode())
    for p in old:
        if p != path:
            os.unlink(p)
    return path


def backups() -> list[str]:
    return sorted(glob.glob(os.path.join(maps_dir(), "carte-*.json")))


def load_backup(path: str) -> tuple[dreame_map.MapData, dict]:
    data = store.read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("data"), str):
        raise dreame_map.MapError("backup")
    return dreame_map.decode(data["data"], data.get("key"), data.get("model") or "xiaomi.vacuum.c102gl"), data


def latest(ip: str = "", alone: bool = True) -> Optional[tuple[dreame_map.MapData, str]]:
    """Dernière carte sauvegardée qui se décode, avec ses pièces (et son fichier), sinon None. Plusieurs aspirateurs
    (`alone` faux) : seulement une carte de CELUI-LÀ — les pièces et les murs de l'autre ne valent rien pour lui."""
    for path in reversed(backups()):
        try:
            m, data = load_backup(path)
        except Exception:                    # noqa: BLE001 — une sauvegarde abîmée n'empêche pas Éole de s'ouvrir
            continue
        if m.rooms and (alone or data.get("ip") == ip):
            return m, path
    return None


def ask_upload(ip: str, token: str, port: int = miio.PORT):
    """Demande à l'aspirateur (en LOCAL) de déposer sa carte sur le cloud ; erreurs ignorées (on prendra la
    dernière carte du cloud)."""
    try:
        miio.Device(ip, token, port=port, timeout=6).send("action", {
            "did": "call-6-1", "siid": 6, "aiid": 1,
            "in": [{"piid": 2, "value": json.dumps({"req_type": 1, "frame_type": "I", "force_type": 1},
                                                   separators=(",", ":"))}]})
        return True
    except miio.MiioError:
        return False


def fetch(cloud: xc.XiaomiCloud, ip: str, token: str, model: str, wait: float = 4.0,
          port: int = miio.PORT, save: bool = True, auto: bool = False) -> tuple[dreame_map.MapData, str]:
    """Carte à jour : demandée à l'aspirateur, téléchargée, SAUVEGARDÉE (sauf `save` faux : suivi en direct
    pendant un nettoyage, une carte toutes les quelques secondes), décodée → (carte, fichier)."""
    dev = cloud.find_device(ip, model, token)
    if dev is None:
        raise xc.CloudError("api", "device not in account")
    did, uid = str(dev.get("did")), str(dev.get("uid") or cloud.user_id)
    if ask_upload(ip, token, port) and wait:
        time.sleep(wait)
    result = cloud.device_property(uid, did, "6.3")
    object_name = ""
    if isinstance(result, list) and result and isinstance(result[0], dict):
        try:
            object_name = json.loads(result[0].get("value") or "[]")[0]
        except (ValueError, IndexError, TypeError):
            object_name = ""
    if not object_name:
        object_name = f"{uid}/{did}/0"
    name, key = dreame_map.split_key(object_name)
    url = cloud.interim_file_url(name)
    if not url:
        raise xc.CloudError("api", "no map url")
    text = cloud.download(url).decode("utf-8", "replace")
    path = save_backup(model, name, key, text, ip, auto) if save else ""
    return dreame_map.decode(text, key, model), path
