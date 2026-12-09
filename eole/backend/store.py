"""Fichiers d'Éole, tous privés (0600, dossier 0700) : xiaomi.json (aspirateurs : le token est un SECRET),
xiaomi-cloud.json (session du compte Xiaomi, jamais le mot de passe), cartes sauvegardées.

Écriture sûre partout : nom caché dans le même dossier, fsync, `os.replace`.

Reprise d'Euryclée (l'aspirateur y vivait jusqu'à la 0.10) : au premier lancement, si Éole n'a encore rien et
qu'Euryclée a ces fichiers, ils sont COPIÉS (jamais déplacés : une ancienne Euryclée peut encore s'en servir)."""

from __future__ import annotations

import json
import os
import shutil
import tempfile


def config_dir() -> str:
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "eole")


def data_dir() -> str:
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "eole")


def write_private(path: str, data: bytes, mode: int = 0o600):
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".eole-", dir=folder)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:
        dfd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def read_json(path: str):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


# ------------------------------------------------ reprise d'Euryclée
def _euryclee_config() -> str:
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "euryclee")


def _euryclee_maps() -> str:
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "euryclee",
                        "maps")


def import_from_euryclee() -> bool:
    """Copie aspirateurs, session Xiaomi et cartes d'Euryclée si Éole n'a encore aucun aspirateur. Renvoie vrai si
    des aspirateurs ont été repris."""
    mine = os.path.join(config_dir(), "xiaomi.json")
    theirs = os.path.join(_euryclee_config(), "xiaomi.json")
    if os.path.exists(mine) or not isinstance(read_json(theirs), list) or not read_json(theirs):
        return False
    for name in ("xiaomi.json", "xiaomi-cloud.json"):
        src = os.path.join(_euryclee_config(), name)
        try:
            with open(src, "rb") as fh:
                write_private(os.path.join(config_dir(), name), fh.read())
        except OSError:
            pass
    src_maps = _euryclee_maps()
    dst_maps = os.path.join(data_dir(), "maps")
    if os.path.isdir(src_maps):
        os.makedirs(dst_maps, mode=0o700, exist_ok=True)
        for name in sorted(os.listdir(src_maps)):
            src = os.path.join(src_maps, name)
            dst = os.path.join(dst_maps, name)
            if name.endswith(".json") and os.path.isfile(src) and not os.path.islink(src) and not os.path.exists(dst):
                try:
                    shutil.copyfile(src, dst)
                    os.chmod(dst, 0o600)
                except OSError:
                    pass
    return True
