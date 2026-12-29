"""Commandes D-Bus d'Éole, pour Mentor (l'assistant vocal, appli à part) et tout script. Reprises d'Euryclée (qui
portait l'aspirateur jusqu'à sa 0.10), MÊMES méthodes et mêmes réponses : Mentor s'adresse à Éole comme il
s'adressait à Euryclée.

Nom sur le bus : celui de l'application (io.github.eole.Eole, tenu par GApplication), objet
`/io/github/eole/Eole/Control`, interface `io.github.eole.Control`. Aspirateurs et pièces se désignent par leur
identifiant OU leur nom (casse et accents ignorés).

  Describe() → s                         JSON : {"vacuums": [{id, name, status, rooms: [{id, name}]}]}
  Vacuum(s vacuum, s action) → (b, s)    start, stop (pause), dock, locate ; « » = le premier aspirateur
  VacuumRooms(s vacuum, as rooms) → (b, s)    nettoyer ces pièces (noms ou numéros de la carte)
  ShowWindow()
Le texte (s) est un message en clair pour l'utilisateur, dans la langue d'Éole.
"""

from __future__ import annotations

import json
import unicodedata

from gi.repository import Gio, GLib

from .i18n import tr

PATH = "/io/github/eole/Eole/Control"
IFACE = "io.github.eole.Control"
XML = f"""<node><interface name="{IFACE}">
  <method name="Describe"><arg type="s" direction="out"/></method>
  <method name="Vacuum"><arg type="s" name="vacuum" direction="in"/><arg type="s" name="action" direction="in"/>
    <arg type="b" direction="out"/><arg type="s" direction="out"/></method>
  <method name="VacuumRooms"><arg type="s" name="vacuum" direction="in"/><arg type="as" name="rooms" direction="in"/>
    <arg type="b" direction="out"/><arg type="s" direction="out"/></method>
  <method name="ShowWindow"/>
</interface></node>"""
VACUUM_ACTIONS = ("start", "stop", "dock", "locate")


def folded(text: str) -> str:
    """Comparaison des noms : casse, accents et espaces en trop ignorés."""
    text = unicodedata.normalize("NFKD", text or "")
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).casefold().split())


def find(items, key: str, name_of, id_of):
    """Élément d'identifiant `key`, sinon de nom `key` (replié)."""
    for it in items:
        if id_of(it) == key:
            return it
    want = folded(key)
    for it in items:
        if folded(name_of(it)) == want:
            return it
    return None


class Control:
    def __init__(self, app):
        self.app = app
        self.conn = None
        self.reg = 0

    def register(self, conn: Gio.DBusConnection):
        info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
        try:
            self.reg = conn.register_object(PATH, info, self._call, None, None)
            self.conn = conn
        except GLib.Error:
            self.reg = 0

    def unregister(self):
        if self.conn is not None and self.reg:
            self.conn.unregister_object(self.reg)
        self.conn, self.reg = None, 0

    # ------------------------------------------------ accès à la fenêtre (même cachée, elle tient tout)
    @property
    def win(self):
        return self.app.ensure_window()

    def _cards(self) -> list:
        page = self.win.vacuum_page
        return list(page.cards.values()) if page is not None else []

    def _vacuum(self, key: str):
        cards = self._cards()
        if not key:
            return cards[0] if cards else None
        return find(cards, key, lambda c: c.config.name, lambda c: c.config.id)

    # ------------------------------------------------ méthodes
    def describe(self) -> dict:
        from .ui.vacuum_map import room_label
        vacuums = []
        for card in self._cards():
            ms = getattr(card, "map_section", None)
            m = ms.map if ms is not None else None
            rooms = [{"id": rid, "name": room_label(r)} for rid, r in sorted(m.rooms.items())] if m else []
            vacuums.append({"id": card.config.id, "name": card.config.name,
                            "status": card.state.values.get("status") if card.state else None, "rooms": rooms})
        return {"vacuums": vacuums}

    def vacuum(self, key: str, action: str) -> tuple:
        card = self._vacuum(key)
        if card is None:
            return False, tr("Aucun aspirateur") if not key else tr("Aspirateur inconnu : « {0} »").format(key)
        if action not in VACUUM_ACTIONS:
            return False, tr("Action inconnue : « {0} »").format(action)
        if card.state.online is False:
            return False, tr("« {0} » est injoignable").format(card.config.name)
        mode, resume = card.main_action()
        card.page.command(card, "action", resume if action == "start" and mode == "resume" else action)
        return True, {"start": tr("« {0} » : nettoyage lancé"), "stop": tr("« {0} » : en pause"),
                      "dock": tr("« {0} » : retour à la base"), "locate": tr("« {0} » : où es-tu ?")
                      }[action].format(card.config.name)

    def vacuum_rooms(self, key: str, rooms: list) -> tuple:
        from .ui.vacuum_map import room_label
        card = self._vacuum(key)
        if card is None:
            return False, tr("Aucun aspirateur") if not key else tr("Aspirateur inconnu : « {0} »").format(key)
        if card.state.online is False:
            return False, tr("« {0} » est injoignable").format(card.config.name)
        ms = getattr(card, "map_section", None)
        m = ms.map if ms is not None else None
        if m is None or not m.rooms:
            return False, tr("Pas encore de carte : ouvrez Éole et actualisez la carte")
        if ms.locked():
            return False, tr("« {0} » nettoie déjà : mettez-le en pause ou arrêtez-le d'abord").format(card.config.name)
        ids, unknown = [], []
        items = [(rid, room_label(r)) for rid, r in m.rooms.items()]
        for want in rooms:
            hit = find(items, want, lambda x: x[1], lambda x: str(x[0]))
            (ids.append(hit[0]) if hit else unknown.append(want))
        if unknown or not ids:
            return False, tr("Pièce inconnue : {0}").format(", ".join(f"« {u} »" for u in unknown) or "—")
        ms.rooms_mode.set_active(True)           # le bouton suit : l'écran montre bien le mode « Pièces »
        ms.selected = set(ids)
        ms._sync()
        ms.clean()
        names = ", ".join(n for rid, n in items if rid in ids)
        return True, tr("« {0} » : nettoyage de {1}").format(card.config.name, names)

    # ------------------------------------------------ D-Bus
    def _call(self, _conn, _sender, _path, _iface, method, params, inv):
        try:
            args = params.unpack()
            if method == "Describe":
                inv.return_value(GLib.Variant("(s)", (json.dumps(self.describe(), ensure_ascii=False),)))
            elif method == "Vacuum":
                inv.return_value(GLib.Variant("(bs)", self.vacuum(*args)))
            elif method == "VacuumRooms":
                inv.return_value(GLib.Variant("(bs)", self.vacuum_rooms(args[0], list(args[1]))))
            elif method == "ShowWindow":
                self.app.show_window()
                inv.return_value(None)
            else:
                inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
        except Exception as e:                           # noqa: BLE001 — jamais d'appelant laissé sans réponse
            inv.return_dbus_error("io.github.eole.Error", str(e))
