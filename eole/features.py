"""Fonctionnalités facultatives d'Éole, toutes désactivables sans redémarrage.

Chaque fonctionnalité se consulte au moment de l'usage (enabled(id)), jamais à l'import :
Préférences → Fonctionnalités l'active ou la coupe tout de suite. (Repris de Sirène.)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .i18n import tr
from .settings import settings


@dataclass(frozen=True)
class Feature:
    id: str
    title: str
    description: str
    icon: str
    default: bool = True
    available: Optional[Callable[[], bool]] = None    # composant indispensable présent ? (sinon grisée)
    missing: str = ""                                 # ce qu'il faut installer


FEATURES = [
    Feature("background", tr("Arrière-plan"),
            tr("Fermer la fenêtre laisse Éole dans la barre du haut : l'état de l'aspirateur, les commandes de "
               "Mentor (l'assistant vocal) et les notifications continuent"),
            "go-bottom-symbolic"),
    Feature("notify", tr("Notifications"),
            tr("Prévenir quand un nettoyage est fini ou que l'aspirateur signale une erreur, si la fenêtre n'est "
               "pas au premier plan"),
            "preferences-system-notifications-symbolic"),
]

BY_ID = {f.id: f for f in FEATURES}


def enabled(fid: str) -> bool:
    f = BY_ID.get(fid)
    if f is None:
        return False
    value = settings["features"].get(fid, f.default)
    return value if isinstance(value, bool) else f.default     # « "no" » écrit à la main ne vaut pas vrai


def blocked(fid: str) -> bool:
    f = BY_ID.get(fid)
    return f is not None and f.available is not None and not f.available()


def set_enabled(fid: str, value: bool):
    feats = dict(settings["features"])
    feats[fid] = bool(value)
    settings["features"] = feats
