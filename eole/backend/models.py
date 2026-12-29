"""Modèles d'aspirateurs pris en charge par Éole. AJOUTER UN MODÈLE (un utilisateur qui a le sien) :

1. Sa spécification MIoT sur https://home.miot-spec.com/s/<modèle> : numéros de service / propriété (siid / piid)
   et d'action (siid / aiid) — statut, aspiration, pile, durées, entretien, actions nettoyer / pause / base…
   La copier dans un dictionnaire comme X20 (mêmes clés : l'interface ne montre que ce qu'un modèle déclare).
2. Les valeurs d'états propres au modèle (`working`, `cleaning`, `docked`…, `station`) et de sa charge (`on_base`,
   `off_base` : sans elle, on ne sait pas s'il est rentré) : d'après la spécification, puis vérifiées chez
   l'utilisateur (un statut inconnu s'affiche « État N », rien ne casse ; ~/.local/share/eole/journal.txt les note).
3. Carte (Dreame et Xiaomi « c1xx », comme le X20+) : `map_iv` = clé du modèle dans la table DEVICE_INFO de
   dreame-vacuum (Tasshack) — sans elle, la carte ne se déchiffre pas ; `map: False` si le modèle n'a pas de
   carte de ce type (l'onglet reste utile : état, commandes, réglages).
4. L'ajouter à MODELS, puis un test (tests/fake_miio.py imite le X20+ : y ajouter ses valeurs) et faire essayer
   par son propriétaire. Noter dans CLAUDE.md ce qui a été validé chez lui.
"""

# xiaomi.vacuum.c102gl (Xiaomi Robot Vacuum X20+), spécification « urn:miot-spec-v2:device:vacuum:0000A006:
# xiaomi-c102gl:1 » lue sur miot-spec.org le 01/12/2026.
X20 = {
    "props": {
        "status": (2, 1), "fault": (2, 2), "suction": (2, 3),
        "battery": (3, 1), "charging": (3, 2),
        "clean_time": (4, 2), "mop_mode": (4, 5), "waterbox": (4, 6), "child_lock": (4, 27),
        "brush_main": (9, 2), "brush_side": (10, 2), "filter": (11, 1), "mop": (18, 1),
        "volume": (7, 1), "total_time": (12, 2), "total_count": (12, 3),
        "task": (4, 7),                   # tâche en cours (`task_over`…, plus bas)
        # seulement notés au journal (backend/follow.py)
        "detail": (4, 1), "resume": (4, 17), "faults": (4, 18), "cancel": (4, 30),
    },
    "actions": {
        # « stop » n'est qu'une PAUSE malgré son nom (stop-sweeping, vu chez Tof) ; « end » (stop-clean) abandonne la
        # tâche : c'est le « stop » de dreame-vacuum, dont 2.2 est le « pause »
        "start": (2, 1), "stop": (2, 2), "end": (4, 2), "dock": (3, 1), "locate": (7, 1),
        "empty_dust": (2, 4), "wash_mop": (2, 6), "dry": (2, 8), "stop_dry": (2, 9),
    },
    "suction": [0, 1, 2, 3],          # Silencieux, Standard, Fort, Maximum
    "mop_mode": [1, 2, 3],            # Faible, Moyen, Élevé
    "working": {1, 5, 7, 9, 10, 11, 12, 21, 22, 23},     # il bouge, ou la station s'occupe de lui
    "cleaning": {1, 7, 12},                              # aspire, lave le sol, les deux
    "docked": {6, 8, 13},                                # rentré : en charge, séchage de la serpillière, chargé
    "idle": {2}, "paused": {3}, "error": {4},            # arrêté, sur sa base ou n'importe où ailleurs
    # tâche (4.7, valeurs de dreame-vacuum) : 0 finie, 11 retour en pause sans nettoyage ; toute autre valeur, un
    # nettoyage reste à finir — même sur la base, à laver sa serpillière ou à se recharger
    "task_over": {0, 11}, "task_docking": {11, 16, 17, 18}, "task_zones": {2, 7, 14, 18},
    "on_base": {1, 3}, "off_base": {2, 5},               # charge (3.2) : 1 en charge, 2 non, 5 y retourne ; 3 chargé
    # Station : (action, état(s) où elle tourne, action qui l'arrête, état(s) en pause, action qui reprend).
    # Séchage : arrêt propre (2.9). Vidage : stop-sweeping (2.2). Lavage : 2.2 le met en PAUSE (état 21
    # « WashingMopPause ») ; l'arrêter pour de bon : le bouton « Arrêter » du haut (`vacuum.stop_action`).
    "station": {
        "empty_dust": ({22}, "stop", set(), None),
        "wash_mop": ({9, 10}, "stop", {21}, "wash_mop"),
        "dry": ({8}, "stop_dry", set(), None),
    },
}


def _with_meta(spec: dict, **meta) -> dict:
    return {**spec, **meta}


MODELS = {
    "xiaomi.vacuum.c102gl": _with_meta(X20, label="Xiaomi Robot Vacuum X20+", map=True,
                                       map_iv="OFULk9To37qRdXY3"),      # validé chez Tof (tout)
}


def label(model: str) -> str:
    spec = MODELS.get(model)
    return spec.get("label", model) if spec else model


def supported(model: str) -> bool:
    return model in MODELS
