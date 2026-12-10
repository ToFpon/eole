"""Fenêtre principale d'Éole : en-tête (ajouter un aspirateur, menu), puis la page des aspirateurs (`ui/vacuum.py` :
une carte par aspirateur — état, commandes, carte et pièces, réglages, station, entretien), ou l'accueil
« Aucun aspirateur ». La fenêtre porte le lien avec les aspirateurs : en arrière-plan, elle est CACHÉE, jamais
détruite (app.window_closing)."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from .. import APP_ID, APP_NAME, features  # noqa: E402
from ..backend import models  # noqa: E402
from ..backend import vacuum as vb  # noqa: E402
from ..i18n import tr  # noqa: E402
from ..settings import settings  # noqa: E402
from .common import toast  # noqa: E402

ICON = "eole-vacuum"

# statuts du X20+ : nettoyage en cours / revenu sur sa base (ui/vacuum_map.MapSection en a les mêmes)
CLEANING = {1, 7, 12}
BACK = {2, 6, 8, 13}
ERROR = 4


WIDE_SP = 1000                               # deux colonnes au-delà (carte | liste)


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=APP_NAME, icon_name=APP_ID,
                         default_width=settings["window_width"], default_height=settings["window_height"])
        if settings["window_maximized"]:
            self.maximize()
        self.set_size_request(360, 480)
        self.vacuum_page = None
        self.notifier = None
        self._cleaning: dict = {}                # aspirateur → un nettoyage a été vu (pour « Nettoyage terminé »)

        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.add_button = Gtk.Button(icon_name="list-add-symbolic", tooltip_text=tr("Ajouter un aspirateur…"))
        self.add_button.connect("clicked", lambda *_: self.add_vacuum())
        header.pack_start(self.add_button)
        menu = Gio.Menu()
        menu.append(tr("Préférences"), "app.preferences")
        menu.append(tr("À propos d'Éole"), "app.about")
        menu.append(tr("Quitter"), "app.quit")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, primary=True,
                                       tooltip_text=tr("Menu principal")))
        view.add_top_bar(header)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        empty = Adw.StatusPage(icon_name=ICON, title=tr("Aucun aspirateur"))
        empty.set_description(tr("Éole pilote votre aspirateur robot Xiaomi en local, avec son token, et affiche sa "
                                 "carte par votre compte Xiaomi. Pris en charge : {models}.").format(
            models=", ".join(models.label(m) for m in models.MODELS)))
        add = Gtk.Button(label=tr("Ajouter un aspirateur…"), halign=Gtk.Align.CENTER,
                         css_classes=["pill", "suggested-action"])
        add.connect("clicked", lambda *_: self.add_vacuum())
        empty.set_child(add)
        self.stack.add_named(empty, "empty")
        self.toast_overlay = Adw.ToastOverlay(child=self.stack)
        view.set_content(self.toast_overlay)
        self.set_content(view)
        self.connect("close-request", self._closing)
        # deux colonnes (carte à gauche, liste à droite) à partir de WIDE_SP de large, demande de Tof
        self.wide = False
        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(f"min-width: {WIDE_SP}sp"))
        bp.connect("apply", lambda *_: self._set_wide(True))
        bp.connect("unapply", lambda *_: self._set_wide(False))
        self.add_breakpoint(bp)
        self.reload_vacuums()
        if getattr(app, "imported", False) and self.vacuum_page is not None:
            GLib.timeout_add(600, lambda: (toast(self, tr("Aspirateur repris d'Euryclée")), False)[1])

    # ------------------------------------------------ aspirateurs
    def reload_vacuums(self):
        """Page des aspirateurs (re)construite d'après xiaomi.json ; l'accueil s'il n'y en a aucun."""
        if self.vacuum_page is not None:
            self.vacuum_page.stop()
            self.stack.remove(self.vacuum_page)
            self.vacuum_page = None
        if [c for c in vb.load_configs() if vb.supported(c.model)]:
            from .vacuum import VacuumPage
            self.vacuum_page = VacuumPage(self)
            self.vacuum_page.set_wide(self.wide)
            self.stack.add_named(self.vacuum_page, "vacuums")
            self.stack.set_visible_child_name("vacuums")
        else:
            self.stack.set_visible_child_name("empty")
        self.get_application().tray_changed()

    def _set_wide(self, wide: bool):
        self.wide = wide
        if self.vacuum_page is not None:
            self.vacuum_page.set_wide(wide)

    def add_vacuum(self):
        from .vacuum import AddVacuumDialog
        self.add_dialog = AddVacuumDialog(self, self.reload_vacuums)
        self.add_dialog.present()

    def vacuum_changed(self, card, before: vb.VacuumState, state: vb.VacuumState):
        """État lu (toutes les 5 à 20 s) : icône de la barre, et notifications — nettoyage terminé (le robot a
        nettoyé puis est revenu sur sa base), erreur. Seulement si la fenêtre n'est pas au premier plan."""
        self.get_application().tray_changed()
        old, new = before.values.get("status"), state.values.get("status")
        key = card.config.id
        if new in CLEANING:
            self._cleaning[key] = True
        if old == new or not features.enabled("notify") or self.is_active():
            if new in BACK:
                self._cleaning[key] = False
            return
        if new in BACK and self._cleaning.get(key):
            self._notify(key + ":done", tr("Nettoyage terminé"),
                         tr("« {name} » est revenu sur sa base").format(name=card.config.name))
        elif new == ERROR:
            fault = state.values.get("fault")
            self._notify(key + ":error", tr("« {name} » a besoin d'aide").format(name=card.config.name),
                         tr("Erreur n° {n}").format(n=fault) if fault else tr("L'aspirateur signale une erreur"),
                         urgent=True)
        if new in BACK:
            self._cleaning[key] = False

    def _notify(self, nid: str, title: str, body: str, urgent: bool = False):
        if self.notifier is None:
            from .notify import Notifier
            self.notifier = Notifier(self.get_application())
        self.notifier.send(nid, title, body, APP_ID, urgent=urgent)

    # ------------------------------------------------ fermeture
    def _closing(self, *_):
        w, h = self.get_default_size()
        maximized = self.is_maximized()
        if not maximized:
            settings["window_width"], settings["window_height"] = w, h
        settings["window_maximized"] = maximized
        if self.get_application().window_closing():
            return True                          # cachée : Éole continue en arrière-plan
        if self.vacuum_page is not None:
            self.vacuum_page.stop()
        return False
