"""Capture de la fenêtre sur une session jetable (tests/demo.py) avec un faux X20+ (vrai protocole miIO, faux
token) et la carte d'un faux appartement (tests/demo_map.py), sous Xvfb :

    xvfb-run -a -s "-screen 0 1400x1100x24" python3.12 tools/screenshot.py SORTIE.png [--dark] [--size=LxH]
        [--empty] [--map [--live]] [--rooms=1,2 | --zones | --edit | --restrict] [--mapzoom=2] [--scroll=PX]
        [--stuck[=PANNE]] [--prefs=general|vacuums|features] [--delay=MS]
"""

import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import demo  # noqa: E402

opts = dict(a[2:].split("=", 1) if "=" in a else (a[2:], "1") for a in sys.argv[2:] if a.startswith("--"))
demo.setup(tempfile.mkdtemp(prefix="eole-shot-"))
_size = opts.get("size", "640x900").split("x")
os.makedirs(os.path.join(os.environ["XDG_CONFIG_HOME"], "eole"), exist_ok=True)
with open(os.path.join(os.environ["XDG_CONFIG_HOME"], "eole", "settings.json"), "w") as _fh:
    json.dump({"window_width": int(_size[0]), "window_height": int(_size[1]), "imported_euryclee": True}, _fh)
_fake_vac = None
if "empty" not in opts:                  # faux X20+ (vrai protocole miIO), faux token
    from fake_miio import TOKEN, FakeVacuum
    from eole.backend import vacuum as _vb
    _fake_vac = FakeVacuum()
    _fake_vac.at(6 if "rooms" in opts or "zones" in opts else 1)     # pièces et zones : fermées pendant un nettoyage
    os.environ["EOLE_MIIO_PORT"] = str(_fake_vac.port)
    _vb.save_configs([_vb.VacuumConfig("Xiaomi X20+", "127.0.0.1", TOKEN, "xiaomi.vacuum.c102gl")])
    if "map" in opts:                    # carte de démonstration (faux appartement) déjà sauvegardée
        import demo_map
        from eole.backend import vacuum_maps as _vm
        _vm.save_backup("xiaomi.vacuum.c102gl", "demo", "demo",
                        demo_map.map_text(english=os.environ.get("LANGUAGE", "").startswith("en"),
                                          live="live" in opts))

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from eole.app import EoleApp  # noqa: E402

out = sys.argv[1]
app = EoleApp()


def shoot(win):
    target = getattr(app, "_shot_target", None) or win
    snap = Gtk.WidgetPaintable.new(target)
    width, height = target.get_width(), target.get_height()
    s = Gtk.Snapshot()
    snap.snapshot(s, width, height)
    tex = target.get_native().get_renderer().render_texture(s.to_node(), None)
    tex.save_to_png(out)
    print(out, width, "x", height)
    app._quitting = True
    app.quit()
    return False


def _sections(win):
    page = win.vacuum_page
    return [card.map_section for card in page.cards.values()] if page is not None else []


def ready(win):
    if "prefs" in opts:
        from eole.ui.preferences import PreferencesWindow
        p = PreferencesWindow(win)
        p.set_default_size(int(_size[0]), int(_size[1]))
        p.set_visible_page_name(opts["prefs"])
        p.present()
        app._shot_target = p
    if "zones" in opts:                  # mode Zones avec deux rectangles
        def zones():
            for sec in _sections(win):
                sec.zones_mode.set_active(True)
                sec.add_zone((8, 8, 40, 30))
                sec.add_zone((66, 6, 92, 26))
            return False
        GLib.timeout_add(1500, zones)
    if "edit" in opts or "restrict" in opts:     # mode Modifier (ligne de division) / Interdits
        def edit():
            for sec in _sections(win):
                if "edit" in opts:
                    sec.edit_mode.set_active(True)
                    sec.add_shape("split", (80, 8, 80, 48))
                else:
                    sec.restrict_mode.set_active(True)
                    sec.add_shape("wall", (34, 30, 34, 56))
                    sec.add_shape("no_go", (66, 56, 82, 72))
                    sec.add_shape("no_mop", (40, 6, 58, 22))
            return False
        GLib.timeout_add(1500, edit)
    if "mapzoom" in opts:
        def mapzoom():
            for sec in _sections(win):
                sec.view.zoom_at(sec._center(), float(opts["mapzoom"]))
            return False
        GLib.timeout_add(int(opts.get("delay", "1800")) - 500, mapzoom)
    if "rooms" in opts:
        def pick():
            for sec in _sections(win):
                for rid in opts["rooms"].split(","):
                    sec.toggle(int(rid), True)
            return False
        GLib.timeout_add(1500, pick)
    if "stuck" in opts:                  # coincé en plein nettoyage, puis « En attente » là où il est (`--map --live`)
        fault = 18 if opts["stuck"] == "1" else int(opts["stuck"])
        steps = iter([(4, fault), (2, 0), (2, 0)])

        def stuck():
            step = next(steps, None)
            if step is not None:
                _fake_vac.at(*step)
                for card in win.vacuum_page.cards.values():
                    card.follow.AWAY_S = 0
                    card.map_section.located = "live" in opts
                    win.vacuum_page.links[card.config.id].refresh()
            return step is not None
        GLib.timeout_add(500, stuck)
    if "scroll" in opts:
        def scroll():
            if win.vacuum_page is not None:
                win.vacuum_page.get_vadjustment().set_value(float(opts["scroll"]))
            return False
        GLib.timeout_add(int(opts.get("delay", "1800")) - 300, scroll)
    GLib.timeout_add(int(opts.get("delay", "1800")), shoot, win)
    return False


def start(_a, win):
    if "dark" in opts:
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    if getattr(app, "_started", False):
        return
    app._started = True
    GLib.timeout_add(600, ready, win)


app.connect("window-added", start)
app.run([sys.argv[0]])
if _fake_vac is not None:
    _fake_vac.close()
