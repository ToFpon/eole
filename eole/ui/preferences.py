"""Préférences (Adw.PreferencesWindow : vraie fenêtre, le thème du système s'y applique) : Général (style, langue,
lancement à l'ouverture de session), Aspirateurs (liste, ajouter, retirer), Fonctionnalités."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from .. import autostart, features  # noqa: E402
from ..backend import models  # noqa: E402
from ..backend import vacuum as vb  # noqa: E402
from ..i18n import LANGUAGE_NAMES, tr  # noqa: E402
from ..settings import settings  # noqa: E402
from .common import combo_row  # noqa: E402


def apply_theme():
    Adw.StyleManager.get_default().set_color_scheme({
        "light": Adw.ColorScheme.FORCE_LIGHT,
        "dark": Adw.ColorScheme.FORCE_DARK,
    }.get(settings["theme"], Adw.ColorScheme.DEFAULT))


def _choice(title: str, key: str, labels: list[str], values: list, subtitle: str = "") -> Adw.ComboRow:
    cur = settings[key]
    row = combo_row(title, labels, values.index(cur) if cur in values else 0, subtitle)
    row.connect("notify::selected", lambda r, *_: settings.__setitem__(key, values[r.get_selected()]))
    return row


class PreferencesWindow(Adw.PreferencesWindow):
    def __init__(self, parent=None):
        super().__init__(title=tr("Préférences"), search_enabled=False, default_width=640, default_height=600,
                         transient_for=parent)
        self.main = parent
        self.add(self._general())
        self.add(self._vacuums())
        self.add(self._features())

    def _general(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=tr("Général"), icon_name="preferences-system-symbolic", name="general")
        look = Adw.PreferencesGroup(title=tr("Apparence"))
        theme = _choice(tr("Style"), "theme", [tr("Comme le système"), tr("Clair"), tr("Sombre")],
                        ["system", "light", "dark"])
        theme.connect("notify::selected", lambda *_: apply_theme())
        look.add(theme)
        codes = list(LANGUAGE_NAMES)
        look.add(_choice(tr("Langue"), "language", [tr("Comme le système")] + [LANGUAGE_NAMES[c] for c in codes[1:]],
                         codes, tr("Appliquée au prochain démarrage")))
        page.add(look)
        start = Adw.PreferencesGroup(title=tr("Démarrage"))
        self.autostart_row = Adw.SwitchRow(
            title=tr("Lancer à l'ouverture de session"), active=autostart.enabled(),
            subtitle=tr("Sans fenêtre, avec son icône dans la barre du haut : les notifications arrivent et Mentor "
                        "peut lancer l'aspirateur"))
        self.autostart_row.connect("notify::active", lambda r, *_: autostart.set_enabled(r.get_active()))
        start.add(self.autostart_row)
        page.add(start)
        return page

    # ------------------------------------------------ aspirateurs
    def _vacuums(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=tr("Aspirateurs"), icon_name="eole-vacuum-symbolic", name="vacuums")
        g = Adw.PreferencesGroup(
            title=tr("Aspirateurs Xiaomi"),
            description=tr("En local, avec le token de l'aspirateur. Pris en charge : {models}.").format(
                models=", ".join(models.label(m) for m in models.MODELS)))
        add = Gtk.Button(label=tr("Ajouter…"), valign=Gtk.Align.CENTER, css_classes=["flat"])
        add.connect("clicked", lambda *_: self._add_vacuum())
        g.set_header_suffix(add)
        self.vacuum_group = g
        self.vacuum_rows: list = []
        self._fill_vacuums()
        page.add(g)
        return page

    def _fill_vacuums(self):
        for r in self.vacuum_rows:
            self.vacuum_group.remove(r)
        self.vacuum_rows = []
        configs = vb.load_configs()
        for c in configs:
            r = Adw.ActionRow(subtitle=f"{c.ip} · {models.label(c.model)}")
            r.set_use_markup(False)
            r.set_title(c.name)
            b = Gtk.Button(label=tr("Retirer"), valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda b, c=c: self._remove_vacuum(c))
            r.add_suffix(b)
            self.vacuum_group.add(r)
            self.vacuum_rows.append(r)
        if not configs:
            r = Adw.ActionRow(title=tr("Aucun aspirateur"))
            self.vacuum_group.add(r)
            self.vacuum_rows.append(r)

    def _add_vacuum(self):
        from .vacuum import AddVacuumDialog
        self.add_vacuum_dialog = AddVacuumDialog(self, self._vacuums_changed)
        self.add_vacuum_dialog.present()

    def _remove_vacuum(self, c):
        vb.save_configs([x for x in vb.load_configs() if x.ip != c.ip])
        self._vacuums_changed()

    def _vacuums_changed(self):
        self._fill_vacuums()
        if self.main is not None:
            self.main.reload_vacuums()

    # ------------------------------------------------ fonctionnalités
    def _features(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=tr("Fonctionnalités"), icon_name="application-x-addon-symbolic",
                                   name="features")
        group = Adw.PreferencesGroup(description=tr("Chaque fonctionnalité s'active ou se coupe tout de "
                                                    "suite, sans redémarrer Éole"))
        self.feature_rows = {}
        for f in features.FEATURES:
            row = Adw.SwitchRow(title=f.title, subtitle=f.description, active=features.enabled(f.id))
            row.add_prefix(Gtk.Image(icon_name=f.icon))
            if features.blocked(f.id):                  # composant absent : grisée, la raison reste lisible
                row.set_active(False)
                row.set_subtitle(f.description + "\n⚠ " + f.missing)
                row.set_sensitive(False)
            row.connect("notify::active", lambda r, *_, fid=f.id: features.set_enabled(fid, r.get_active()))
            self.feature_rows[f.id] = row
            group.add(row)
        page.add(group)
        return page
