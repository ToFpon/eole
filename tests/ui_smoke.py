"""Interface d'Éole sur une session jetable (tests/demo.py) : vrai protocole miIO contre un faux X20+
(tests/fake_miio.py), carte fabriquée (tests/test_dreame_map.py), faux compte Xiaomi. Doit finir par
« Aucune erreur. »

    xvfb-run -a python3.12 tests/ui_smoke.py
    dbus-run-session -- xvfb-run -a python3.12 tests/ui_smoke.py     # + vrais appels D-Bus (Mentor)
    LANGUAGE=en … ; LANGUAGE=de …
"""

import base64
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import demo  # noqa: E402

TMP = tempfile.mkdtemp(prefix="eole-ui-")
ENV = demo.setup(TMP)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gio, GLib  # noqa: E402

from eole import features  # noqa: E402
from eole.app import EoleApp  # noqa: E402
from eole.i18n import tr  # noqa: E402
from eole.settings import settings  # noqa: E402
from eole.ui import notify  # noqa: E402

errors: list = []
app = EoleApp()
steps = []
notes = []
FAKE = [None]
PREFS = [None]
notify.Notifier.send = lambda self, nid, title, body, icon, transient=False, urgent=False: \
    notes.append((nid, title, body, urgent))                    # pas de serveur de notifications ici


def step(fn):
    steps.append(fn)
    return fn


class Wait:
    def __init__(self, seconds=0.3, until=None):
        self.seconds, self.until = seconds, until


def check(cond, msg):
    if cond:
        print("✓", msg)
    else:
        errors.append("ÉCHEC : " + msg)
        print("✗", msg)


CRITICALS = []
_err_r, _err_w = os.pipe()
_err_orig = os.dup(2)
os.dup2(_err_w, 2)


def _tee():
    with os.fdopen(_err_r, "rb", 0) as f:
        for line in iter(f.readline, b""):
            os.write(_err_orig, line)
            if (b"-CRITICAL **" in line or b"-WARNING **" in line) and b"a11y" not in line:
                CRITICALS.append(line.decode("utf-8", "replace").strip())


threading.Thread(target=_tee, daemon=True).start()


@step
def aspirateur(win):
    """Aspirateur Xiaomi en local : vrai protocole miIO contre un faux X20+, faux token."""
    from fake_miio import TOKEN, FakeVacuum
    from eole.backend import vacuum as vb
    from eole.ui.preferences import PreferencesWindow
    check(win.vacuum_page is None and win.stack.get_visible_child_name() == "empty",
          "sans aspirateur : page d'accueil « Aucun aspirateur »")
    fake = FAKE[0] = FakeVacuum()
    os.environ["EOLE_MIIO_PORT"] = str(fake.port)
    if True:
        p = PreferencesWindow(win)
        p.present()
        yield Wait(0.3)
        p._add_vacuum()
        dlg = p.add_vacuum_dialog
        dlg.fill("   NAME:     Xiaomi X20+\n   ID:   1\n   IP:       127.0.0.1\n"
                 f"   TOKEN:    {TOKEN}\n   MODEL:    xiaomi.vacuum.c102gl\n")
        check(dlg.name.get_text() == "Xiaomi X20+" and dlg.token.get_text() == TOKEN,
              "aspirateur : sortie de l'extracteur collée dans les champs")
        dlg.ip.set_text("127.0.0.300")
        check(not dlg.save() and dlg.error.get_label(), "aspirateur : adresse IP invalide refusée")
        dlg.ip.set_text("127.0.0.1")
        check(dlg.save(), "aspirateur : ajouté")
        yield Wait(0.3)
        check(os.stat(vb.xiaomi_path()).st_mode & 0o777 == 0o600, "aspirateur : token dans un fichier privé (0600)")
        check(win.vacuum_page is not None and win.stack.get_visible_child_name() == "vacuums",
              "aspirateur : sa page remplace l'accueil")
        card = next(iter(win.vacuum_page.cards.values()))
        yield Wait(6, until=lambda: card.state.online is True)
        check(card.status.get_label() == tr("En charge") and "87" in card.sub.get_label(),
              f"aspirateur : état et pile lus ({card.status.get_label()} / {card.sub.get_label()})")
        check(card.levels["filter"][2].get_label() == "88 %", "aspirateur : entretien (filtre)")
        card.buttons["start"].emit("clicked")
        yield Wait(6, until=lambda: fake.props[(2, 1)] == 1 and card.state.values.get("status") == 1)
        check(card.status.get_label() == tr("Aspire"), "aspirateur : « Nettoyer » envoyé, état relu")
        # station : « Lancer » devient « Arrêter » pendant l'action (lavage : pause puis « Reprendre »)
        st = card.station
        check(all(b.get_label() == tr("Lancer") for b in st.values()), "station : trois « Lancer » au repos")
        st["dry"].emit("clicked")
        yield Wait(6, until=lambda: card.state.values.get("status") == 8)
        check(st["dry"].get_label() == tr("Arrêter") and st["dry"].has_css_class("destructive-action"),
              "station : séchage lancé, bouton « Arrêter »")
        st["dry"].emit("clicked")
        yield Wait(6, until=lambda: card.state.values.get("status") == 6)
        check(st["dry"].get_label() == tr("Lancer"), "station : séchage arrêté (stop-dry)")
        st["wash_mop"].emit("clicked")
        yield Wait(6, until=lambda: card.state.values.get("status") == 9)
        check(st["wash_mop"].get_label() == tr("Pause"), "station : lavage lancé, « Pause » (il se reprend)")
        st["wash_mop"].emit("clicked")
        yield Wait(6, until=lambda: card.state.values.get("status") == 21)
        check(st["wash_mop"].get_label() == tr("Reprendre"), "station : lavage en pause, « Reprendre »")
        st["wash_mop"].emit("clicked")
        yield Wait(6, until=lambda: card.state.values.get("status") == 9)
        st["empty_dust"].emit("clicked")
        yield Wait(6, until=lambda: card.state.values.get("status") == 22)
        check(st["empty_dust"].get_label() == tr("Arrêter") and st["wash_mop"].get_label() == tr("Lancer"),
              "station : vidage lancé, « Arrêter »")
        st["empty_dust"].emit("clicked")
        yield Wait(6, until=lambda: card.state.values.get("status") == 3)
        card.buttons["start"].emit("clicked")
        yield Wait(6, until=lambda: card.state.values.get("status") == 1)
        card.suction.set_selected(3)
        yield Wait(6, until=lambda: fake.props[(2, 3)] == 3)
        check(fake.props[(2, 3)] == 3, "aspirateur : aspiration « Maximum » envoyée")
        fake.silent = True
        win.vacuum_page.links[card.config.id].refresh()
        yield Wait(15, until=lambda: card.state.online is False)
        check(card.status.get_label() == tr("Injoignable") and not card.buttons["start"].get_sensitive(),
              "aspirateur débranché : injoignable, boutons grisés")
        # carte et pièces : sans carte, proposition de connexion ; faux compte Xiaomi (code de vérification)
        sec = card.map_section
        check(sec.connect_row.get_visible() and not sec.map_box.get_visible(),
              "carte : connexion au compte Xiaomi proposée")
        from test_dreame_map import make_map
        from eole.backend import dreame_map as dmap, vacuum_maps

        class FakeCloud:
            def __init__(self, country="de"):
                self.country, self.codes = country, []

            def login(self, user, password):
                return "2fa"

            def send_code(self):
                return "t***@exemple.fr"

            def verify_code(self, code):
                self.codes.append(code)

            def save_session(self):
                pass

        def fake_fetch(cloud, ip, token, model, wait=0, port=0, **_k):
            text, key = dmap.split_key(make_map(rism=True))
            path = vacuum_maps.save_backup(model, "obj", key, text)
            return dmap.decode(text, key, model), path
        old_fetch = vacuum_maps.fetch
        vacuum_maps.fetch = fake_fetch
        try:
            win.vacuum_page.cloud_class = FakeCloud
            sec.login()
            dlg = win.vacuum_page.login_dialog
            dlg.user.set_text("tof@exemple.fr")
            dlg.password.set_text("secret")
            dlg.next()
            yield Wait(3, until=lambda: dlg.step == "2fa" and dlg.code_group.get_visible())
            check(dlg.step == "2fa" and "t***@" in (dlg.code_group.get_title() or ""),
                  "connexion : code de vérification demandé")
            dlg.code.set_text("123456")
            dlg.next()
            yield Wait(5, until=lambda: sec.map_box.get_visible())
            check(sec.map_box.get_visible() and len(sec.room_rows) == 2 and dlg.cloud.codes == ["123456"],
                  "connexion validée : carte reçue, 2 pièces")
        finally:
            vacuum_maps.fetch = old_fetch
        check(vacuum_maps.latest() is not None, "carte sauvegardée (relue au prochain démarrage)")
        check([r for r in sec.room_rows][0] == 2, "pièces dans l'ordre de l'appli (cleanset)")
        check(sec.room_rows[1][0].get_title() == "Séjour" and sec.room_rows[2][0].get_title() == tr("Cuisine"),
              "pièces : nom de l'appli, sinon d'après le type")
        fake.silent = False
        win.vacuum_page.links[card.config.id].refresh()
        yield Wait(8, until=lambda: card.state.online is True)
        fake.at(6)                       # sur sa base avant le lancement
        win.vacuum_page.links[card.config.id].refresh()
        yield Wait(6, until=lambda: card.state.values.get("status") == 6)
        sec.toggle(1)
        sec.room_rows[2][1].set_active(True)
        yield Wait(0.2)
        check(sec.selected == {1, 2} and sec.clean_button.get_sensitive(), "pièces choisies (carte et cases)")
        sec.clean_button.emit("clicked")
        yield Wait(6, until=lambda: fake.rooms is not None)
        sel = json.loads(fake.rooms[1]["value"])["selects"] if fake.rooms else None
        check(fake.rooms and fake.rooms[0]["value"] == 18 and sel == [[2, 1, 1, 3, 1], [1, 2, 2, 4, 2]],
              f"nettoyage par pièce envoyé en local ({sel})")
        link = win.vacuum_page.links[card.config.id]
        yield Wait(6, until=lambda: card.state.values.get("status") == 1)
        check(sec.selected == {1, 2} and card.state.values.get("status") == 1,
              "pièces restées cochées pendant le nettoyage")
        fake.at(6)                       # revenu à la base, en charge
        link.refresh()
        yield Wait(6, until=lambda: not sec.selected)
        check(not sec.selected and not sec.clean_button.get_sensitive(), "nettoyage fini : pièces décochées toutes seules")
        # suivi en direct pendant un nettoyage (demande de Tof, comme Xiaomi Home) : position + tracé, sans
        # sauvegarde, zoom et sélection gardés ; arrêté au retour sur la base
        live_calls = []

        def live_fetch(cloud, ip, token, model, wait=0, port=0, save=True, **_k):
            live_calls.append(save)
            n = len(live_calls)
            text, key = dmap.split_key(make_map(rism=True, tr=f"S0,0L{50 * n},0L0,50W100,100L50,0",
                                                robot=(50 * n, 50, 90)))
            return dmap.decode(text, key, model), ""
        old_fetch = vacuum_maps.fetch
        vacuum_maps.fetch = live_fetch
        backups_before = len(vacuum_maps.backups())
        sec.LIVE_SECONDS = 1
        try:
            sec.view.zoom = 1.5
            fake.at(1)                   # repart nettoyer
            link.refresh()
            yield Wait(8, until=lambda: len(live_calls) >= 2 and sec.view.map.path)
            m = sec.view.map
            check(m.path and m.path[0][0] == "S" and m.has_robot and m.robot[0] == 50 * len(live_calls) or
                  m.robot[0] == 50 * (len(live_calls) - 1),
                  f"suivi en direct : tracé et position ({len(live_calls)} cartes, robot {m.robot})")
            check(sec.view.zoom == 1.5 and sec._live_id, "suivi : zoom gardé, minuteur actif")
            check(not any(live_calls) and len(vacuum_maps.backups()) == backups_before,
                  "suivi : aucune sauvegarde de carte")
            fake.at(6)                   # revenu sur sa base
            link.refresh()
            yield Wait(8, until=lambda: not sec._live_id)
            n = len(live_calls)
            yield Wait(2.5)
            check(not sec._live_id and len(live_calls) <= n + 1, "retour sur la base : suivi arrêté")
            sec.view.zoom = 1.0
        finally:
            vacuum_maps.fetch = old_fetch
        # réglages par pièce : changés dans Euryclée → enregistrés dans l'aspirateur (action 6.2)
        widgets = sec.room_rows[1][2]
        check(widgets["mode"].get_selected() == 2 and widgets["water"].get_selected() == 2
              and widgets["suction"].get_selected() == 2 and widgets["passes"].get_value() == 2,
              "réglages de la pièce lus (aspiration et lavage, Fort, Niveau 3, 2 passages)")
        widgets["suction"].set_selected(3)
        widgets["passes"].set_value(1)
        yield Wait(6, until=lambda: fake.map_updates)
        sent = json.loads(fake.map_updates[-1][0]["value"])["customeClean"] if fake.map_updates else None
        check(len(fake.map_updates) == 1 and sent == [[1, 3, 4, 1, 2, 0], [2, 1, 3, 1, 2, 0]],
              f"réglages enregistrés dans l'aspirateur, une seule fois ({sent})")
        widgets["mode"].set_selected(0)
        yield Wait(0.2)
        check(not widgets["water"].get_visible() and tr("Aspiration") in sec.room_rows[1][0].get_subtitle(),
              "aspiration seule : pas de réglage d'eau")
        # zoom à la molette autour du pointeur, déplacement en glissant, retour à la carte entière
        view = sec.view
        w, h = view.get_width(), view.get_height()
        s0, ox0, oy0 = view._layout(w, h)
        px, py = ox0 + 2 * s0, oy0 + 1 * s0                # case (2, 1) sous le pointeur
        view._pointer = (px, py)
        view._scrolled(None, 0, -2)
        s1, ox1, oy1 = view._layout(w, h)
        check(view.zoom > 1.4 and abs((px - ox1) / s1 - 2) < 0.01 and abs((py - oy1) / s1 - 1) < 0.01,
              f"zoom à la molette autour du pointeur (×{view.zoom:.2f})")
        view._drag_begin(None, px, py)
        view._drag_update(None, 30, -20)
        view._drag_end(None, 30, -20)
        view._clicked(None, 1, px + 30, py - 20)            # fin du glisser : pas un clic sur une pièce
        s2, ox2, oy2 = view._layout(w, h)
        check(abs(ox2 - ox1 - 30) < 0.01 and abs(oy2 - oy1 + 20) < 0.01 and sec.selected == set(),
              "carte déplacée en glissant, sans choisir de pièce")
        view.reset_view()
        check(view.zoom == 1.0 and view._layout(w, h) == (s0, ox0, oy0), "retour à la carte entière")
        # zones : rectangle tracé à la souris (glisser simulé), nettoyage envoyé en millimètres
        sec.zones_mode.set_active(True)
        yield Wait(0.3)
        check(sec.zones_group.get_visible() and not sec.rooms_group.get_visible() and sec.view.mode == "zones",
              "mode Zones : groupe des zones, pas de pièces")
        view = sec.view
        old_min, dmap.MIN_ZONE_MM = dmap.MIN_ZONE_MM, 100      # carte d'essai de 30 × 20 cm : zone de 10 cm au moins
        scale, ox, oy = view._layout(view.get_width(), view.get_height())
        view._drag_begin(None, ox + 0.2 * scale, oy + 0.2 * scale)
        view._drag_end(None, 5.6 * scale, 3.6 * scale)
        view._drag_begin(None, ox + 1 * scale, oy + 1 * scale)
        view._drag_end(None, 1 * scale, 1 * scale)            # trop petit (50 mm) : ignoré
        dmap.MIN_ZONE_MM = old_min
        yield Wait(0.2)
        check(len(sec.zones) == 1 and len(sec.zone_rows) == 1 and sec.clean_button.get_sensitive(),
              f"zone tracée à la souris, la trop petite ignorée ({len(sec.zones)})")
        # débit d'eau des zones (demande de Tof) : proposé d'après le réglage général, puis choisi et envoyé
        mop = card.state.values.get("mop_mode")
        check(sec.zone_water.get_visible() and (not isinstance(mop, int) or sec.zone_water.get_selected() == mop - 1),
              f"débit d'eau des zones montré, d'après le réglage général ({mop}, {sec.zone_water.get_selected()})")
        sec.zone_water.set_selected(2)                       # Élevé
        fake.rooms = None
        fake.at(6)
        link.refresh()
        yield Wait(6, until=lambda: card.state.values.get("status") == 6)
        sec.clean_button.emit("clicked")
        yield Wait(6, until=lambda: fake.rooms is not None)
        areas = json.loads(fake.rooms[1]["value"])["areas"] if fake.rooms else None
        check(fake.rooms and fake.rooms[0]["value"] == 19 and areas and len(areas[0]) == 7
              and areas[0][0] < areas[0][2] and areas[0][1] < areas[0][3],
              f"nettoyage de zone envoyé en local ({areas})")
        check(areas and areas[0][6] == 4, f"débit « Élevé » envoyé pour la zone (eau 4 : {areas})")
        yield Wait(6, until=lambda: card.state.values.get("status") == 1)
        fake.at(6)
        link.refresh()
        yield Wait(6, until=lambda: not sec.zones)
        check(not sec.zones, "nettoyage fini : zones effacées toutes seules")
        sec.rooms_mode.set_active(True)
        # Mentor : nettoyer une pièce désignée par son nom
        fake.rooms = None
        ok, msg = app.control.vacuum_rooms("", ["sejour"])
        yield Wait(6, until=lambda: fake.rooms is not None)
        sel = json.loads(fake.rooms[1]["value"])["selects"] if fake.rooms else None
        check(ok and sel and [x[0] for x in sel] == [1], f"Mentor : « séjour » nettoyé par son nom ({msg}, {sel})")
        check(app.control.vacuum_rooms("", ["Garage"])[0] is False, "Mentor : pièce inconnue refusée")
        fake.at(6)
        link.refresh()
        yield Wait(6, until=lambda: not sec.selected)
        # volume de la voix (7.1) : curseur lu, puis envoyé 400 ms après le dernier mouvement
        check(card.volume_row.get_visible() and card.volume.get_value() == 60, "volume lu (60 %)")
        card.volume.set_value(70)
        card.volume.set_value(80)
        yield Wait(4, until=lambda: fake.props.get((7, 1)) == 80)
        check(fake.props.get((7, 1)) == 80 and card.volume_lab.get_label() == "80 %", "volume envoyé une fois : 80 %")
        # modifier la carte (demande de Tof) : renommer, fusionner, diviser — action locale 6.2
        refetched = []
        sec.refresh = lambda: refetched.append(1)
        sec.REFETCH_SECONDS = 1
        sec.edit_mode.set_active(True)
        yield Wait(0.3)
        check(sec.edit_group.get_visible() and not sec.clean_button.get_visible() and sec.view.mode == "edit",
              "mode Modifier : groupe de l'éditeur, pas de bouton Nettoyer")
        sec.toggle(1)
        check(sec.edit_room == 1 and sec.rename_button.get_sensitive() and sec.view.selected == {1}
              and not sec.split_button.get_sensitive(), "pièce choisie sur la carte ; Diviser attend une ligne")
        n0 = len(fake.map_updates)
        sec.rename(1, "Séjour bleu")
        yield Wait(6, until=lambda: len(fake.map_updates) > n0)
        sent = json.loads(fake.map_updates[-1][0]["value"]) if len(fake.map_updates) > n0 else {}
        yield Wait(3, until=lambda: sec.map.rooms[1].name == "Séjour bleu")
        check(sent.get("nsr", {}).get("1", {}).get("type") == 0 and "mapid" in sent
              and base64.b64decode(sent["nsr"]["1"]["name"]).decode() == "Séjour bleu"
              and sec.map.rooms[1].name == "Séjour bleu", f"pièce renommée dans l'aspirateur ({sent})")
        yield Wait(3, until=lambda: refetched)
        check(refetched, "carte redemandée après la modification")
        n0 = len(fake.map_updates)
        sec.merge(1, 2)
        yield Wait(6, until=lambda: len(fake.map_updates) > n0)
        sent = json.loads(fake.map_updates[-1][0]["value"]) if len(fake.map_updates) > n0 else {}
        check(sent.get("msr") == [1, 2], f"fusion envoyée ({sent})")
        view = sec.view
        old_min, dmap.MIN_ZONE_MM = dmap.MIN_ZONE_MM, 100
        scale, ox, oy = view._layout(view.get_width(), view.get_height())
        view._drag_begin(None, ox + 4.5 * scale, oy + 0.2 * scale)     # ligne verticale dans la pièce de droite
        view._drag_end(None, 0, 3.6 * scale)
        yield Wait(0.2)
        check(sec.split_line is not None and sec.edit_room == 2 and sec.split_button.get_sensitive(),
              f"ligne de division tracée : pièce traversée choisie ({sec.edit_room})")
        n0 = len(fake.map_updates)
        sec.split(sec.edit_room, sec.split_line)
        yield Wait(6, until=lambda: len(fake.map_updates) > n0)
        sent = json.loads(fake.map_updates[-1][0]["value"]) if len(fake.map_updates) > n0 else {}
        d = sent.get("dsrid") or []
        check(len(d) == 5 and d[4] == 2 and d[0] == d[2] and d[1] != d[3], f"division envoyée en mm ({sent})")
        yield Wait(3, until=lambda: sec.split_line is None)
        # murs virtuels et zones interdites : tracés, puis enregistrés d'un coup (« vw » remplace l'ensemble)
        sec.restrict_mode.set_active(True)
        yield Wait(0.3)
        check(sec.restrict_group.get_visible() and len(sec.walls) == 1 and len(sec.no_go) == 1
              and len(sec.restrict_rows) == 2 and not sec.restrict_empty.get_visible()
              and not sec.restrict_actions.get_visible() and sec.view.restricted[0] == sec.walls,
              "mode Interdits : mur et zone de la carte lus et montrés")
        view._drag_begin(None, ox + 0.5 * scale, oy + 2 * scale)          # mur
        view._drag_end(None, 4 * scale, 0)
        sec.kind_buttons["no_go"].set_active(True)
        view._drag_begin(None, ox + 0.2 * scale, oy + 0.2 * scale)        # zone interdite
        view._drag_end(None, 2.5 * scale, 2.5 * scale)
        sec.kind_buttons["no_mop"].set_active(True)
        view._drag_begin(None, ox + 3.2 * scale, oy + 0.2 * scale)        # zone sans lavage
        view._drag_end(None, 2.5 * scale, 2.5 * scale)
        dmap.MIN_ZONE_MM = old_min
        yield Wait(0.2)
        check(len(sec.walls) == 2 and len(sec.no_go) == 2 and len(sec.no_mop) == 1 and len(sec.restrict_rows) == 5
              and sec.restrict_actions.get_visible(), "mur, zone interdite, zone sans lavage tracés")
        sec.remove_shape("no_mop", 0)
        check(not sec.no_mop and len(sec.restrict_rows) == 4, "zone retirée de la liste")
        n0 = len(fake.map_updates)
        sec.save_restricted()
        yield Wait(6, until=lambda: len(fake.map_updates) > n0)
        sent = json.loads(fake.map_updates[-1][0]["value"]).get("vw", {}) if len(fake.map_updates) > n0 else {}
        r = (sent.get("rect") or [[0, 0, 0, 0]])[0]
        r = (sent.get("rect") or [[0, 0, 0, 0]])[-1]
        check(len(sent.get("line", [])) == 2 and sent.get("rect", [None])[0] == [-100, -100, 0, 50, 9]
              and len(sent.get("rect", [])) == 2 and sent.get("mop") == [] and r[0] < r[2] and r[1] < r[3],
              f"murs et zones enregistrés, ceux d'avant gardés tels quels ({sent})")
        yield Wait(3, until=lambda: not sec.restrict_dirty)
        check(not sec.restrict_dirty and not sec.restrict_actions.get_visible()
              and sec.map.walls == sec.walls, "enregistré : plus de changements en attente")
        sec.rooms_mode.set_active(True)
        p.close()
        PREFS[0] = p
    yield Wait(0.2)


@step
def deux_colonnes(win):
    """Fenêtre large (demande de Tof) : la carte à gauche, la liste du mode (pièces, zones…) à droite ; étroite :
    la liste revient sous la carte. Le point de rupture est essayé en vrai, puis forcé (Xvfb sans gestionnaire de
    fenêtres ne redimensionne pas toujours)."""
    from gi.repository import Adw, Graphene, Gtk
    page = win.vacuum_page
    if page is None or not page.cards:
        print("(pas d'aspirateur : deux colonnes sautées)")
        return
    card = next(iter(page.cards.values()))
    side = card.map_section.side
    win.set_default_size(1300, 900)
    yield Wait(2, until=lambda: win.wide)
    print(f"(point de rupture {'déclenché' if win.wide else 'pas déclenché ici, forcé'})")
    if not win.wide:
        win._set_wide(True)
    yield Wait(0.3)
    yield Wait(0.5)
    ok, pt = card.map_section.frame.compute_point(side, Graphene.Point())
    check(card.map_row.get_orientation() == Gtk.Orientation.HORIZONTAL and page.clamp.get_maximum_size() > 640,
          "fenêtre large : la liste des pièces à droite de la carte")
    check(ok and abs(pt.y) < 4,
          f"la liste commence à la hauteur de la carte (écart {pt.y if ok else '?'} px)")
    # vu chez Tof : « AdwToolbarView exceeds … width: requested 1078 px » en passant d'une disposition à l'autre —
    # en deux colonnes, la page ne doit JAMAIS demander plus que le seuil (WIDE_SP), même texte agrandi
    from eole.ui.window import WIDE_SP
    gs = Gtk.Settings.get_default()
    dpi0 = gs.props.gtk_xft_dpi
    for scale in (1.0, 1.25):
        gs.props.gtk_xft_dpi = int(96 * 1024 * scale)
        yield Wait(0.4)
        need = win.get_content().measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        parts = {n: w.measure(Gtk.Orientation.HORIZONTAL, -1)[0] for n, w in (
            ("ligne des modes", card.map_section.header_row), ("carte", card.map_section),
            ("liste", card.side_clamp), ("boutons", card.button_box), ("carte | liste", card.map_row))}
        check(need <= WIDE_SP * scale, f"deux colonnes, texte à {int(scale * 100)} % : largeur minimale {need} px "
                                       f"≤ seuil {int(WIDE_SP * scale)} px ({parts})")
    gs.props.gtk_xft_dpi = dpi0
    yield Wait(0.3)
    # fenêtre juste au-dessus du seuil (là où Tof voyait l'avertissement) : aucun « exceeds » (compté par _tee)
    before = len(CRITICALS)
    for width in (WIDE_SP + 4, WIDE_SP + 20, WIDE_SP + 60):
        win.set_default_size(width, 900)
        yield Wait(0.4)
    check(len(CRITICALS) == before, f"juste au-dessus du seuil : pas de contenu plus large que la fenêtre "
                                    f"({CRITICALS[before:][:1]})")
    win.set_default_size(1300, 900)
    yield Wait(0.4)
    sec = card.map_section
    check(sec.header_row.get_start_widget() is sec.header_title and sec.header_row.get_end_widget() is sec.tools
          and not sec.group.get_visible(),
          "fenêtre large : « Carte et pièces », les modes et actualiser / menu sur une seule ligne")
    sec = card.map_section
    widths = {"rooms": (sec.view.get_width(), card.side_clamp.get_width())}
    for name, mode, group in (("zones", sec.zones_mode, sec.zones_group), ("edit", sec.edit_mode, sec.edit_group),
                              ("restrict", sec.restrict_mode, sec.restrict_group)):
        mode.set_active(True)
        if name == "restrict":
            sec.restrict_actions.set_visible(True)       # « Annuler / Enregistrer » : les plus larges
        if name == "edit":                               # noms longs dans « Fusionner avec » (chez Tof : Salle à manger)
            old_merge = sec.merge_row.get_model()
            sec.merge_row.set_model(Gtk.StringList.new(["Salle à manger et salon du rez-de-chaussée", "Ch1"]))
        yield Wait(0.4)
        widths[name] = (sec.view.get_width(), card.side_clamp.get_width())
        if name == "edit":
            sec.merge_row.set_model(old_merge)
        check(group.get_parent() is side and group.get_visible(), f"à droite aussi : {group.get_title()}")
    # vu chez Tof : en « Modifier » et « Interdits », la liste s'élargissait et la carte rétrécissait
    sec.restrict_actions.set_visible(sec.restrict_dirty)
    check(len(set(widths.values())) == 1 and all(w[1] <= card.SIDE_WIDTH for w in widths.values()),
          f"la carte et la liste gardent leur largeur dans les quatre modes (carte, liste : {widths})")
    card.map_section.rooms_mode.set_active(True)
    win.set_default_size(640, 800)
    yield Wait(2, until=lambda: not win.wide)
    if win.wide:
        win._set_wide(False)
    yield Wait(0.3)
    check(card.map_row.get_orientation() == Gtk.Orientation.VERTICAL and side.get_margin_top() == 0
          and card.map_section.get_next_sibling() is card.side_clamp and page.clamp.get_maximum_size() == 640,
          "fenêtre étroite : la liste revient sous la carte")
    check(sec.header_row.get_start_widget() is None and sec.group.get_visible() and sec.tools.get_parent() is not None
          and sec.tools.get_ancestor(Adw.PreferencesGroup) is sec.group,
          "fenêtre étroite : le titre et ses boutons reviennent en tête du groupe")


@step
def arrete_en_route(win):
    """Vu chez Tof : coincé par un obstacle, le robot finit « En attente » là où il est, et Éole annonçait « Nettoyage
    terminé, revenu sur sa base ». Raison, heure et pièce restent affichées ; notifications ; pièces gardées."""
    from test_dreame_map import make_map
    from eole.backend import dreame_map as dmap, vacuum as vb, vacuum_maps
    from eole.ui import window
    fake, page = FAKE[0], win.vacuum_page
    card = next(iter(page.cards.values()))
    sec, link, name = card.map_section, page.links[card.config.id], card.config.name
    withdrawn, front = [], [True]

    def to(status, fault=0, **more):
        seen = card.state.seen
        fake.at(status, fault, **more)
        link.refresh()
        return Wait(8, until=lambda: card.state.seen > seen and card.state.values.get("status") == status)

    def shown() -> tuple:
        return card.status.get_label(), card.sub.get_label(), card.status.has_css_class("error")

    def located(*_a, **_k):
        text, key = dmap.split_key(make_map(rism=True, robot=(200, 0, 0)))
        return dmap.decode(text, key, card.config.model), ""
    old = win.is_active, window.HELP_DELAY_MS, notify.Notifier.withdraw, vacuum_maps.fetch, page.cloud
    win.is_active, window.HELP_DELAY_MS = (lambda: front[0]), 1200
    notify.Notifier.withdraw = lambda self, nid: withdrawn.append(nid)
    vacuum_maps.fetch, page.cloud = located, object()
    kitchen, stuck = tr("Cuisine"), tr("Coincé : il ne peut plus avancer")
    try:
        yield to(6)
        sec.rooms_mode.set_active(True)
        for rid in {1, 2} - sec.selected:
            sec.toggle(rid)
        sec.clean()
        yield Wait(8, until=lambda: card.state.values.get("status") == 1)
        notes.clear()
        card.follow.AWAY_S = 3600
        yield to(2)
        check(shown()[0] == tr("En attente hors de sa base") and not shown()[2], "en attente dehors : dit tel quel, sans alerte")
        yield to(1)
        hours = {time.strftime("%H:%M")}
        yield to(4, 18)
        hours.add(time.strftime("%H:%M"))
        what, more, red = shown()
        check((what, red) == (stuck, True) and tr("Dégagez-le, puis relancez-le.") in more, f"coincé : dit en clair ({what})")
        yield Wait(6, until=lambda: notes)
        place = [f"{tr('Dans « {room} »').format(room=kitchen)} · {tr('Depuis {time}').format(time=t)} · " for t in hours]
        check(any(p in shown()[1] for p in place), f"… avec la pièce et l'heure ({shown()[1]!r})")
        check(sec.view.alert, "… et entouré de rouge sur la carte")
        check(len(notes) == 1 and name in notes[0][1] and stuck in notes[0][2] and kitchen in notes[0][2] and notes[0][3],
              f"… notifié même fenêtre au premier plan, avec la pièce ({notes})")
        yield to(2)
        check(shown()[0] == stuck, "il se met en attente en oubliant sa panne : Éole, non")
        card.follow.AWAY_S = 0
        yield to(2)
        what, more, red = shown()
        check((what, red) == (tr("Arrêté hors de sa base"), True) and stuck in more and kitchen in more,
              f"il a renoncé : arrêté hors de sa base, raison gardée ({more!r})")
        check(tr("Arrêté hors de sa base") in app.tray_text(), f"icône de la barre : {app.tray_text()}")
        yield Wait(6, until=lambda: len(notes) == 2)
        check(len(notes) == 2 and notes[1][0] == notes[0][0] and tr("« {name} » est arrêté hors de sa base").format(
            name=name) == notes[1][1] and stuck in notes[1][2], f"… notifié, à la place de la première ({notes[1:]})")
        page._apply(card.config.id, vb.VacuumState(dict(card.state.values), False, "timeout", card.state.seen))
        what, more, red = shown()
        check((what, red) == (tr("Injoignable"), False) and kitchen in more and tr("Dernier état connu : « {what} »").format(
            what=tr("Arrêté hors de sa base")) in more, f"batterie vide : injoignable, et où il est resté ({more!r})")
        withdrawn.clear()
        front[0] = False
        yield to(6)
        check(shown() == (tr("En charge"), tr("Batterie {pct} %").format(pct=87), False) and withdrawn and not sec.view.alert,
              f"reposé sur sa base : tout s'efface ({shown()})")
        yield Wait(1.5)
        check(len(notes) == 2, f"… et pas de « Nettoyage terminé » ({notes[2:]})")
        check(sec.selected == {1, 2}, "… pièces pas nettoyées : elles restent choisies")
        # relancé, il va au bout
        sec.clean()
        yield Wait(8, until=lambda: card.state.values.get("status") == 1)
        yield to(2, away=True)
        check(shown()[0] == tr("Arrêté hors de sa base"), "arrêté sans donner de raison")
        yield to(1)
        yield to(5)
        notes.clear()
        yield to(6)
        check([n[1] for n in notes] == [tr("Nettoyage terminé")] and not sec.selected,
              f"relancé, rentré : nettoyage terminé notifié une fois, pièces décochées ({notes})")
        # rentré seul, sans avoir fini
        yield to(1)
        yield to(4, 47)
        check(shown()[0] == tr("Passage bloqué"), "passage bloqué")
        yield to(5)
        yield Wait(1.5)
        notes.clear()                            # dégagé avant le délai : aucune notification d'aide
        yield to(6)
        check([n[2] for n in notes] == [tr("Le nettoyage avait été interrompu.")], f"rentré sans avoir fini : dit ({notes})")
        notes.clear()
        front[0] = True
        yield to(1)
        yield to(6)
        check(not notes, "nettoyage terminé, fenêtre au premier plan : on le voit, pas de notification")
        front[0] = False
        yield to(2)
        yield to(6)
        check(not notes and shown()[0] == tr("En charge"), "en attente sur sa base, sans avoir nettoyé : rien")
        yield to(4, 230)
        check(shown()[0] == tr("Erreur n° {n}").format(n=230), "panne inconnue : son numéro")
        yield to(6)
        features.set_enabled("notify", False)
        yield to(1)
        yield to(6)
        yield to(1)
        yield to(4, 18)
        yield Wait(1.5)
        check(not notes, f"notifications coupées : rien ({notes})")
        features.set_enabled("notify", True)
        yield to(6)
        journal = open(os.path.join(os.environ["XDG_DATA_HOME"], "eole", "journal.txt")).read()
        check("status=4 fault=18 charging=2" in journal and "status=2 fault=0 charging=2" in journal and "127.0.0.1" not in journal,
              "journal des états du robot")
    finally:
        win.is_active, window.HELP_DELAY_MS, notify.Notifier.withdraw, vacuum_maps.fetch, page.cloud = old
        del card.follow.AWAY_S
    yield Wait(0.1)


@step
def coherence(win):
    """Les cinq points de Tof (29/12/2026) : lavage en route, carte relue à l'ouverture, pause ou arrêt, pièces et zones
    fermées pendant un nettoyage, tracé dans son mode."""
    from test_dreame_map import make_map
    from eole.backend import dreame_map as dmap, vacuum_maps
    fake, page = FAKE[0], win.vacuum_page
    card = next(iter(page.cards.values()))
    sec, link = card.map_section, page.links[card.config.id]
    calls, asked = [], []

    def to(status, **more):
        seen = card.state.seen
        fake.at(status, **more)
        link.refresh()
        return Wait(8, until=lambda: card.state.seen > seen and card.state.values.get("status") == status)

    def click(name, status):
        card.buttons[name].emit("clicked")
        return Wait(8, until=lambda: card.state.values.get("status") == status)

    def fetch(*_a, save=True, auto=False, **_k):
        calls.append((save, auto))
        text, key = dmap.split_key(make_map(rism=True, tr="S0,0L50,0", robot=(50, 0, 0)))
        path = vacuum_maps.save_backup(card.config.model, "obj", key, text, card.config.ip, auto) if save else ""
        return dmap.decode(text, key, card.config.model), path

    def main() -> str:
        return card.buttons["start"].text.get_label()
    old = win.is_active, vacuum_maps.fetch, page.cloud
    refresh, answer = sec.__dict__.pop("refresh", None), fake._answer
    fake._answer = lambda method, params: (asked.append((params["siid"], params["aiid"])) if method == "action" else None,
                                           answer(method, params))[1]
    win.is_active, vacuum_maps.fetch, page.cloud = (lambda: False), fetch, object()
    try:
        yield to(6)
        # carte relue toute seule, une seule sauvegarde gardée
        sec._opened, sec._loaded_at = False, float("-inf")
        n = len(vacuum_maps.backups())
        yield to(6)
        yield Wait(6, until=lambda: (True, True) in calls and sec.refresh_button.get_sensitive())
        check(calls == [(True, True)] and sec.map_path.endswith(".auto.json"), f"ouverture : carte relue toute seule ({calls})")
        yield to(6)
        sec.opened(again=True)
        check(len(calls) == 1, "… une fois, pas à chaque lecture ni en rouvrant la fenêtre aussitôt")
        sec._loaded_at = float("-inf")
        time.sleep(1.1)                          # le nom des sauvegardes est à la seconde
        page.shown_again()
        yield Wait(6, until=lambda: len(calls) == 2 and sec.refresh_button.get_sensitive())
        check(len(calls) == 2 and len(vacuum_maps.backups()) == n + 1, "fenêtre rouverte : relue, sauvegarde remplacée, pas empilée")
        # pièces : lancement, puis plus rien à choisir
        sec.rooms_mode.set_active(True)
        for rid in {1, 2} ^ sec.selected:
            sec.toggle(rid)
        sec.toggle(2)
        check(main() == tr("Nettoyer") and not card.buttons["stop"].get_sensitive(), "au repos : Nettoyer, rien à arrêter")
        sec.clean()
        yield Wait(8, until=lambda: card.state.values.get("status") == 1)
        check(main() == tr("Pause") and card.buttons["stop"].get_tooltip_text() == tr("Arrêter le nettoyage"),
              "nettoyage : Pause et Arrêter")
        sec.toggle(2)
        rows = [r[1].get_sensitive() for r in sec.room_rows.values()]
        check(sec.selected == {1} and not any(rows) and not sec.clean_button.get_sensitive()
              and sec.rooms_group.get_description() == sec.locked_text() and sec._told > 0, "pièce cliquée pendant le nettoyage : refusé, et dit")
        check(not app.control.vacuum_rooms("", ["sejour"])[0], "… à Mentor aussi")
        check(sec.view.show_path, "tracé montré pendant le nettoyage")
        sec.zones_mode.set_active(True)
        sec.view._drag_begin(None, 10, 10)
        check(sec.view._drag is None and sec.view.show_path, "zone : pas de rectangle pendant un nettoyage ; tracé en direct gardé")
        sec.add_zone((0, 0, 3, 3))
        check(not sec.zones, "… ni par un rectangle commencé juste avant")
        sec.rooms_mode.set_active(True)
        # il rentre laver sa serpillière, puis repart
        notes.clear()
        for status in (10, 6, 9, 6):
            yield to(status, task=3)
        check(not notes and sec.selected == {1} and tr("Le nettoyage n'est pas fini") in card.sub.get_label(),
              f"rentré laver sa serpillière : pas de « Nettoyage terminé » ({notes}, {card.sub.get_label()!r})")
        check(main() == tr("Reprendre"), "… sur sa base, nettoyage à finir : Reprendre")
        yield to(1, task=3)
        # pause, reprise, arrêt
        yield click("start", 3)
        check(main() == tr("Reprendre") and asked[-1] == (2, 2) and tr("« Reprendre » continue ce nettoyage, « Arrêter » "
              "l'abandonne") in card.sub.get_label() and sec.room_rows[2][1].get_sensitive(), "pause : Reprendre, et l'on peut choisir")
        yield click("start", 1)
        check(asked[-1] == (2, 1), "repris")
        yield click("stop", 2)
        check(asked[-1] == (4, 2) and main() == tr("Nettoyer") and not card.buttons["stop"].get_sensitive()
              and card.status.get_label() == tr("En attente hors de sa base"), f"arrêté pour de bon ({asked[-1]})")
        card.follow.AWAY_S = 0
        yield to(2)
        yield to(2)
        check(card.follow.trouble is None and not card.follow.away, "arrêté d'ici : pas de « a besoin d'aide »")
        del card.follow.AWAY_S
        yield click("dock", 5)
        check(main() == tr("Pause") and card.buttons["stop"].get_tooltip_text() == tr("Arrêter le retour à la base"), "retour à la base : Pause, Arrêter")
        yield click("start", 3)
        yield click("start", 5)
        check(asked[-1] == (3, 1), "retour en pause, repris : il rentre, il ne nettoie pas")
        yield to(6)
        check([n[2] for n in notes] == [tr("Le nettoyage avait été interrompu.")] and sec.selected == {1},
              f"rentré : interrompu, pas « terminé » ; pièces gardées ({notes})")
        card.station["dry"].emit("clicked")
        yield Wait(8, until=lambda: card.state.values.get("status") == 8)
        items = dict(app.tray_items())
        check(items[app.TRAY_STOP]["label"].unpack() == tr("Arrêter le séchage de la serpillière"), "icône de la barre : arrêter le séchage")
        app.tray_activate(app.TRAY_STOP)
        yield Wait(8, until=lambda: card.state.values.get("status") == 6)
        check(asked[-1] == (2, 9), "séchage arrêté par son propre arrêt")
        # le tracé reste dans son mode
        sec.clean()
        yield Wait(8, until=lambda: card.state.values.get("status") == 1 and sec.view.map.path)
        yield to(6)
        yield Wait(4, until=lambda: not sec._live_busy)
        seen = {}
        for name, button in (("rooms", sec.rooms_mode), ("zones", sec.zones_mode), ("restrict", sec.restrict_mode)):
            button.set_active(True)
            seen[name] = sec.view.show_path
        check(seen == {"rooms": True, "zones": False, "restrict": True}, f"pièces nettoyées : pas de tracé en mode Zones ({seen})")
        sec.zones_mode.set_active(True)
        sec.add_zone((0, 0, 3, 3))
        sec.clean()
        yield Wait(8, until=lambda: card.state.values.get("status") == 1)
        yield to(6)
        shown = sec.view.show_path
        sec.rooms_mode.set_active(True)
        check(shown and not sec.view.show_path and settings["path_kinds"] == {card.config.id: "zones"},
              "zones nettoyées : pas de tracé en mode Pièces, retenu pour la prochaine ouverture")
    finally:
        win.is_active, vacuum_maps.fetch, page.cloud = old
        del fake._answer
        if refresh is not None:
            sec.refresh = refresh
    yield Wait(0.1)


@step
def commandes_mentor(win):
    """Les méthodes D-Bus que Mentor appelait chez Euryclée, maintenant chez Éole (mêmes noms, mêmes réponses)."""
    d = app.control.describe()
    v = d["vacuums"][0] if d.get("vacuums") else {}
    check(v.get("name") == "Xiaomi X20+" and len(v.get("rooms", [])) >= 2,
          f"Describe : l'aspirateur et ses pièces ({v})")
    ok, msg = app.control.vacuum("", "locate")
    check(ok and "Xiaomi X20+" in msg, f"Vacuum locate ({msg})")
    check(app.control.vacuum("Inconnu", "start")[0] is False, "aspirateur inconnu refusé")
    check(app.control.vacuum("", "danse")[0] is False, "action inconnue refusée")
    conn = app.get_dbus_connection()
    if conn is None:
        print("  (pas de bus de session : appels D-Bus réels sautés)")
        return
    res = []
    from eole.control import IFACE, PATH
    conn.call("io.github.eole.Eole", PATH, IFACE, "Describe", None, GLib.VariantType("(s)"),
              Gio.DBusCallFlags.NONE, 3000, None, lambda c, r: res.append(c.call_finish(r).unpack()[0]))
    yield Wait(3, until=lambda: res)
    check(res and json.loads(res[0])["vacuums"], "Describe par le vrai bus de session")


@step
def arriere_plan(win):
    from eole import autostart, tray
    check(features.enabled("background") and app.tray is not None, "arrière-plan : icône préparée")
    items = dict(app.tray_items())
    check(items[app.TRAY_STATE]["label"].unpack() == app.tray_text() and "Xiaomi X20+" in app.tray_text()
          and app.TRAY_START in items and app.TRAY_DOCK in items,
          f"menu de l'icône : « {app.tray_text()} », Nettoyer, Retour à la base, Afficher, Quitter")
    old = tray.bar_present
    tray.bar_present = lambda: True                       # pas de barre AppIndicator sous Xvfb
    try:
        win.close()
        yield Wait(0.3)
        check(app.window is win and not win.get_visible() and win.vacuum_page is not None,
              "fermer = cacher : fenêtre gardée, lien avec l'aspirateur ouvert")
        FAKE[0].at(6)
        app.tray_activate(app.TRAY_DOCK)
        yield Wait(6, until=lambda: FAKE[0].props[(2, 1)] == 5)
        check(FAKE[0].props[(2, 1)] == 5, "icône : « Retour à la base » fenêtre cachée")
        app.show_window()
        yield Wait(0.3)
        check(win.get_visible(), "« Afficher Éole » : la fenêtre revient")
        features.set_enabled("background", False)
        yield Wait(0.1)
        check(app.tray is None and not app.window_closing(), "fonctionnalité coupée : fermer = quitter")
        features.set_enabled("background", True)
        app._quitting = False
    finally:
        tray.bar_present = old
    autostart.set_enabled(True)
    text = open(autostart.path(), encoding="utf-8").read()
    check("--background" in text and "Exec=" in text, "lancement à l'ouverture de session : --background")
    autostart.set_enabled(False)
    check(not os.path.exists(autostart.path()), "lancement à l'ouverture de session retiré")


@step
def chasse_decembre(win):
    """Défauts de la 1.1.1 (décembre 2026), contre le vrai protocole et de fausses cartes."""
    import copy
    from eole.backend import vacuum_maps, xiaomi_cloud as xc
    from eole.ui import vacuum as uv
    fake = FAKE[0]
    card = next(iter(win.vacuum_page.cards.values()))
    sec, page = card.map_section, win.vacuum_page
    link = page.links[card.config.id]
    sec.refresh = lambda: None
    fake.silent = False
    fake.at(6)
    link.refresh()
    yield Wait(9, until=lambda: card.state.online is True and card.state.values.get("status") == 6)
    # liste « Fusionner avec » : le choix ne revient plus à la première pièce à chaque relecture
    m = copy.deepcopy(sec.map)
    m.rooms[3] = copy.deepcopy(m.rooms[2])
    m.rooms[3].id, m.rooms[3].name = 3, "Bureau"
    m.rooms[1].neighbors = (2, 3)
    m.cleanset = {1: [2, 4, 2, 1, 2, 0], 2: [1, 3, 1, 2, 2, 0], 3: [1, 3, 1, 3, 2, 0]}
    sec.set_map(m, sec.map_path)
    sec.edit_mode.set_active(True)
    sec.toggle(1)
    sec.merge_row.set_selected(1)
    card.update(card.state)
    check(sec.merge_row.get_selected() == 1, "fusionner avec : la pièce choisie reste choisie à la relecture suivante")
    # Mentor : le bouton du mode suit ; robot injoignable annoncé
    app.control.vacuum_rooms("", ["Bureau"])
    check(sec.rooms_mode.get_active() and sec.mode == "rooms", "Mentor : l'écran passe vraiment en mode Pièces")
    yield Wait(6, until=lambda: card.state.values.get("status") == 1)
    fake.at(6)
    link.refresh()
    yield Wait(6, until=lambda: card.state.values.get("status") == 6)
    good, card.state = card.state, type(card.state)({}, False)
    check(not app.control.vacuum("", "start")[0] and not app.control.vacuum_rooms("", ["Bureau"])[0],
          "Mentor : aspirateur injoignable, pas de « nettoyage lancé »")
    card.state = good
    # réglages et murs changés entre-temps dans Xiaomi Home : gardés
    robot = copy.deepcopy(m)
    robot.cleanset[2] = [3, 4, 2, 2, 0, 0]
    robot.walls = [list(w) for w in m.walls] + [[900, 0, 900, 700]]
    robot.has_vw = True
    page.cloud = object()
    old_fetch = vacuum_maps.fetch
    vacuum_maps.fetch = lambda *a, **k: (copy.deepcopy(robot), "")
    try:
        n0 = len(fake.map_updates)
        sec.room_rows[1][2]["suction"].set_selected(0)
        yield Wait(6, until=lambda: len(fake.map_updates) > n0)
        sent = json.loads(fake.map_updates[-1][0]["value"]).get("customeClean", [])
        check([1, 0, 4, 2, 2, 0] in sent and [2, 3, 4, 2, 0, 0] in sent,
              f"réglage d'une pièce : ceux des autres, changés dans Xiaomi Home, sont gardés ({sent})")
        n0 = len(fake.map_updates)
        sec.add_shape("wall", (0, 0, 3, 0))
        mine, expected = sec.walls[-1], len(sec.walls) + 1
        sec.save_restricted()
        yield Wait(6, until=lambda: len(fake.map_updates) > n0)
        sent = json.loads(fake.map_updates[-1][0]["value"]).get("vw", {}).get("line", [])
        check([900, 0, 900, 700] in sent and mine in sent and len(sent) == expected,
              f"mur ajouté : celui posé dans Xiaomi Home entre-temps n'est pas effacé ({sent})")
        yield Wait(4, until=lambda: not sec.restrict_dirty)
        # tracé entre l'enregistrement et la réponse du robot
        sec.add_shape("wall", (0, 1, 3, 1))
        sec._restrict_wait = True
        sec._send_restricted()
        sec.add_shape("wall", (0, 2, 3, 2))
        yield Wait(4, until=lambda: sec._restrict_sent is None)
        check(sec.restrict_dirty and len(sec.walls) == len(sec.map.walls) + 1,
              "mur tracé pendant l'enregistrement : reste à enregistrer")
        sec.cancel_restricted()
        # carte du moment sans pièces : l'ancienne reste à l'écran
        empty = copy.deepcopy(robot)
        empty.rooms, empty.width = {}, empty.width + 1
        sec._live_fetched((empty, ""), None)
        check(sec.map_box.get_visible() and sec.map.rooms, "suivi en direct : une carte sans pièces n'efface pas la carte")
        # session Xiaomi refusée : le suivi n'insiste pas
        calls = []

        def refused(*a, **k):
            calls.append(1)
            raise xc.CloudError("auth", "expired")
        vacuum_maps.fetch = refused
        sec.LIVE_SECONDS = 1
        fake.at(1)
        link.refresh()
        yield Wait(6, until=lambda: calls)
        yield Wait(2.5)
        check(len(calls) == 1, f"session refusée : une seule demande, pas une toutes les 8 s ({len(calls)})")
    finally:
        vacuum_maps.fetch = old_fetch
        page.cloud = None
    # commande refusée par le robot ≠ pas de réponse
    said = []
    old_toast, uv.toast = uv.toast, lambda _w, text, *a, **k: said.append(text)
    page._done(card.config.id, "merge", False, "device")
    page._done(card.config.id, "merge", False, "timeout")
    yield Wait(0.3)
    uv.toast = old_toast
    check(len(set(said)) == 2, f"refusé et sans réponse : deux messages ({said})")
    # réglage changé juste avant de fermer (page refaite) : envoyé quand même
    card.volume.set_value(35)
    sec.room_rows[3][2]["passes"].set_value(2)
    n0 = len(fake.map_updates)
    win.reload_vacuums()
    yield Wait(6, until=lambda: fake.props.get((7, 1)) == 35 and len(fake.map_updates) > n0)
    check(fake.props.get((7, 1)) == 35 and len(fake.map_updates) > n0, "réglage changé juste avant de fermer : pas perdu")
    # adresse changée : même token = même aspirateur
    from eole.backend import vacuum as vb
    c = vb.load_configs()[0]
    d = uv.AddVacuumDialog(win, lambda: None)
    for row, text in ((d.name, "X20+ bis"), (d.ip, "127.0.0.2"), (d.token, c.token), (d.model, c.model)):
        row.set_text(text)
    d.save()
    check([x.ip for x in vb.load_configs()] == ["127.0.0.2"], "adresse changée : remplacé, pas ajouté en double")
    vb.save_configs([c])
    yield Wait(0.2)


@step
def retrait(win):
    from eole.ui.preferences import PreferencesWindow
    p = PreferencesWindow(win)
    p.present()
    yield Wait(0.3)
    for name in ("general", "vacuums", "features"):
        p.set_visible_page_name(name)
        yield Wait(0.1)
    card = next(iter(win.vacuum_page.cards.values()))
    p._remove_vacuum(card.config)
    yield Wait(0.3)
    check(win.vacuum_page is None and win.stack.get_visible_child_name() == "empty"
          and app.tray_text() == tr("Aucun aspirateur"), "aspirateur retiré : retour à l'accueil")
    p.close()
    FAKE[0].close()
    os.environ.pop("EOLE_MIIO_PORT", None)


def run_all(win):
    def driver():
        for fn in steps:
            print(f"— {fn.__name__}")
            gen = fn(win)
            if gen is not None and hasattr(gen, "__next__"):
                yield from gen
            yield Wait(0.1)

    it = driver()

    def tick():
        try:
            w = next(it)
        except StopIteration:
            app._quitting = True
            app.quit()
            return False
        except Exception:
            errors.append(traceback.format_exc())
            app._quitting = True
            app.quit()
            return False
        end = time.time() + w.seconds

        def waiting():
            if w.until is None and time.time() < end or w.until is not None and not w.until() \
                    and time.time() < end:
                return True
            GLib.idle_add(tick)
            return False
        GLib.timeout_add(20, waiting)
        return False

    GLib.idle_add(tick)
    return False


started = []


def on_window(_a, w):
    if not started:
        started.append(w)
        GLib.timeout_add(300, run_all, w)


app.connect("window-added", on_window)
app.run([sys.argv[0]])
shutil.rmtree(TMP, ignore_errors=True)
sys.stderr.flush()
time.sleep(0.2)
for line in CRITICALS:
    errors.append("ÉCHEC : avertissement critique de GTK / GLib : " + line)
if not started:
    errors.append("ÉCHEC : la fenêtre ne s'est jamais ouverte (exception au démarrage ?)")
print("\n".join(errors) if errors else "\nAucune erreur.")
sys.exit(1 if errors else 0)
