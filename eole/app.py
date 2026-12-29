"""Point d'entrée d'Éole : une seule instance, une seule fenêtre.

Arrière-plan (fonctionnalité « background », pour Mentor et les notifications) : icône dans la barre du haut
(`tray.py`, repris d'Euryclée / Sirène), fermer la fenêtre la CACHE (`hold()` : le lien avec l'aspirateur continue),
`--background` démarre avec la fenêtre cachée (lancement à l'ouverture de session, `autostart.py`). Commandes
D-Bus pour Mentor : `control.py`. Au premier lancement, les aspirateurs déjà réglés dans Euryclée (≤ 0.10) sont
repris (`backend/store.import_from_euryclee`)."""

from __future__ import annotations

import os
import signal
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, APP_NAME, VERSION  # noqa: E402
from .i18n import tr  # noqa: E402
from .settings import settings  # noqa: E402

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


class EoleApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        GLib.set_application_name(APP_NAME)
        self.add_main_option("background", ord("b"), GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             tr("Démarrer sans fenêtre, dans la barre du haut"), None)
        self.window = None
        self.tray = None
        self.control = None
        self.imported = False                # aspirateurs repris d'Euryclée à ce lancement
        self._held = False
        self._quitting = False

    def do_startup(self):
        Adw.Application.do_startup(self)
        display = Gdk.Display.get_default()
        if display is not None:
            css = Gtk.CssProvider()
            css.load_from_path(os.path.join(DATA_DIR, "base.css"))
            Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            Gtk.IconTheme.get_for_display(display).add_search_path(os.path.join(DATA_DIR, "icons"))
            Gtk.Window.set_default_icon_name(APP_ID)
        from .ui.preferences import apply_theme
        apply_theme()
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda: (self.quit(), False)[1])
        for name, cb, accels in (("preferences", self._prefs, ["<Control>comma"]),
                                 ("about", self._about, []),
                                 ("quit", self._quit, ["<Control>q"])):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda _a, _p, cb=cb: cb())
            self.add_action(a)
            if accels:
                self.set_accels_for_action(f"app.{name}", accels)
        if not settings["imported_euryclee"]:
            from .backend import store
            self.imported = store.import_from_euryclee()
            settings["imported_euryclee"] = True
        settings.connect(self._on_setting)
        self._sync_tray()
        conn = self.get_dbus_connection()
        if conn is not None:
            from .control import Control
            self.control = Control(self)
            self.control.register(conn)

    def do_command_line(self, cmd):
        from . import features
        if cmd.get_options_dict().contains("background") and features.enabled("background"):
            if self.window is None:              # déjà là (lancée par Mentor) : rien à montrer pour autant
                self.ensure_window()             # ouverture de session : lien avec l'aspirateur, fenêtre cachée
                self._hold()
        else:
            self.activate()
        return 0

    def do_activate(self):
        self.show_window()

    def ensure_window(self):
        """La fenêtre porte le lien avec les aspirateurs et la carte : elle existe, même cachée."""
        if self.window is None:
            from .ui.window import MainWindow
            self.window = MainWindow(self)
            self.window.connect("destroy", lambda *_: setattr(self, "window", None))
        return self.window

    def show_window(self):
        win = self.ensure_window()
        again = self._held                       # était en arrière-plan
        win.present()
        self._release()
        if again and win.vacuum_page is not None:
            win.vacuum_page.shown_again()

    def window_closing(self) -> bool:
        """Fenêtre fermée : True = cachée, Éole reste en arrière-plan (s'il y a une barre pour l'icône)."""
        from . import features
        from .tray import bar_present
        if self._quitting or not features.enabled("background"):
            return False
        if not (self.tray is not None and self.tray.registered or bar_present()):
            return False
        self.window.set_visible(False)
        self._hold()
        return True

    def _hold(self):
        if not self._held:
            self.hold()
            self._held = True

    def _release(self):
        if self._held:
            self.release()
            self._held = False

    def _quit(self):
        self._quitting = True
        if self.window is not None:
            self.window.close()
        self._release()
        self.quit()

    def do_shutdown(self):
        from .backend.vacuum import finish_links
        if self.window is not None and self.window.vacuum_page is not None:
            self.window.vacuum_page.stop()       # fin de session : réglages en attente envoyés
        finish_links()
        if self.tray is not None:
            self.tray.hide()
        if self.control is not None:
            self.control.unregister()
        Adw.Application.do_shutdown(self)

    # ------------------------------------------------ icône de la barre
    TRAY_STATE, TRAY_START, TRAY_DOCK, TRAY_SHOW, TRAY_QUIT, TRAY_STOP = 1, 2, 3, 4, 5, 6

    def _on_setting(self, key, _value):
        if key == "features":
            self._sync_tray()

    def _sync_tray(self):
        from . import features
        if features.enabled("background"):
            if self.tray is None:
                from .tray import Tray
                self.tray = Tray(self)
            self.tray.show()
        elif self.tray is not None:
            self.tray.hide()
            self.tray = None
            if self.window is None or not self.window.get_visible():
                self._quitting = True           # plus d'icône : rien ne retient Éole cachée
                self._release()

    def tray_changed(self):
        if self.tray is not None:
            self.tray.update()

    def _first_card(self):
        page = self.window.vacuum_page if self.window is not None else None
        cards = list(page.cards.values()) if page is not None else []
        return cards[0] if cards else None

    def tray_text(self) -> str:
        card = self._first_card()
        if card is None:
            return tr("Aucun aspirateur")
        return card.summary_text()

    def tray_items(self):
        from .tray import SEPARATOR, item
        card = self._first_card()
        out = [(self.TRAY_STATE, item(self.tray_text(), enabled=False)), (10, SEPARATOR)]
        if card is not None:
            from .ui.vacuum import main_look, stop_text
            online, what = card.state.online is True, card.stop_action()
            out += [(self.TRAY_START, item(main_look(card.main_action()[0])[0], enabled=online))]
            if what is not None:
                out += [(self.TRAY_STOP, item(stop_text(what[0]), enabled=online))]
            out += [(self.TRAY_DOCK, item(tr("Retour à la base"), enabled=online))]
        out += [(self.TRAY_SHOW, item(tr("Afficher Éole"))), (11, SEPARATOR),
                (self.TRAY_QUIT, item(tr("Quitter")))]
        return out

    def tray_activate(self, i):
        card = self._first_card()
        if i == self.TRAY_SHOW:
            self.show_window()
        elif i == self.TRAY_QUIT:
            self._quit()
        elif card is not None:
            if i == self.TRAY_START:
                card.go_or_pause()
            elif i == self.TRAY_STOP:
                card.stop_all()
            elif i == self.TRAY_DOCK:
                card.page.command(card, "action", "dock")

    def _prefs(self):
        from .ui.preferences import PreferencesWindow
        PreferencesWindow(self.window).present()

    def _about(self):
        about = Adw.AboutWindow(
            transient_for=self.window, application_name=APP_NAME, application_icon=APP_ID, version=VERSION,
            developer_name="Tof", license_type=Gtk.License.GPL_3_0,
            comments=tr("Votre aspirateur robot Xiaomi, piloté en local, avec sa carte"),
            website="https://github.com/ToFpon/Eole", issue_url="https://github.com/ToFpon/Eole/issues")
        about.add_credit_section(tr("Carte et protocole"), [
            "dreame-vacuum (Tasshack, MIT) https://github.com/Tasshack/dreame-vacuum"])
        about.add_legal_section("dreame-vacuum", "Copyright (c) 2022 Tasshack", Gtk.License.MIT_X11, None)
        about.add_credit_section(tr("Remerciements"), ["Ponce De Leon https://forum.zorin.com/u/Ponce-De-Leon"])
        about.present()


def _process_name(name: str):
    """Nom du processus pour le noyau : « eole » dans le Moniteur système, ps, killall, au lieu de « python3 »
    (le lanceur est `python3 -c …`). Repris d'Odysseus."""
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl(15, ctypes.c_char_p(name.encode()[:15]), 0, 0, 0)     # 15 = PR_SET_NAME
    except (OSError, AttributeError):
        pass


def main(argv=None) -> int:
    if "--version" in (argv or sys.argv[1:]):
        print(f"{APP_NAME} {VERSION}")
        return 0
    _process_name("eole")
    GLib.set_prgname(APP_ID)
    return EoleApp().run(argv if argv is not None else sys.argv)
