"""Carte de l'aspirateur (cliquable : une pièce cliquée est choisie / retirée) et connexion au compte Xiaomi.

La carte vient de la dernière sauvegarde (backend/vacuum_maps.py) : le nettoyage par pièce marche sans le cloud ;
« Actualiser » la redemande par le compte Xiaomi (seul usage du cloud de Xiaomi, à la demande)."""

from __future__ import annotations

import datetime
import os
import math
import threading
import time
from typing import Callable, Optional

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from ..backend import dreame_map as dm  # noqa: E402
from ..backend import xiaomi_cloud as xc  # noqa: E402
from ..i18n import decimal, tr  # noqa: E402
from ..settings import settings  # noqa: E402
from .common import DialogWindow, combo_row  # noqa: E402


def room_label(room: dm.Room) -> str:
    if room.name:
        return room.name
    return {
        0: tr("Pièce {n}"), 1: tr("Salon"), 2: tr("Chambre"), 3: tr("Bureau"), 4: tr("Cuisine"),
        5: tr("Salle à manger"), 6: tr("Salle de bain"), 7: tr("Balcon"), 8: tr("Couloir"), 9: tr("Buanderie"),
        10: tr("Dressing"), 12: tr("Bureau"), 15: tr("Chambre"),
    }.get(room.type, tr("Pièce {n}")).format(n=room.id)


def mode_labels() -> list[str]:
    return [tr("Aspiration"), tr("Lavage"), tr("Aspiration et lavage")]


def water_labels() -> list[str]:
    return [tr("Niveau {n}").format(n=n) for n in (1, 2, 3)]


def run_bg(fn: Callable, done: Callable):
    def work():
        try:
            res, err = fn(), None
        except Exception as e:      # noqa: BLE001 — rendu à l'interface
            res, err = None, e
        GLib.idle_add(lambda: (done(res, err), False)[1])
    threading.Thread(target=work, daemon=True).start()



ZONE_RGB = (0.22, 1.0, 0.08)             # vert fluo des zones tracées
WALL_RGB = (0.9, 0.12, 0.12)             # murs virtuels et zones interdites : rouge, comme Xiaomi Home
NO_MOP_RGB = (0.62, 0.3, 0.95)           # zones sans lavage : violet
SPLIT_RGB = (1.0, 0.55, 0.0)             # ligne de division : orange
DRAW_MODES = ("zones", "edit", "restrict")   # modes où le bouton gauche TRACE (rectangle ou ligne)

class MapView(Gtk.DrawingArea):
    """Carte dessinée (cairo), à la proportion de la carte ; pièces choisies vives, les autres pâlies."""

    def __init__(self, on_toggle: Callable[[int], None], on_zone: Optional[Callable[[tuple], None]] = None):
        super().__init__(hexpand=True, content_height=380)
        self.map: Optional[dm.MapData] = None
        self.selected: set = set()
        # « rooms » : clic = pièce ; « zones » : glisser = rectangle ; « edit » : clic = pièce à modifier, glisser =
        # ligne de division ; « restrict » : glisser = mur (ligne) ou zone interdite / sans lavage (rectangle)
        self.mode = "rooms"
        self.zones: list = []            # rectangles (x1, y1, x2, y2) en cases de l'image
        self.draw_kind = "wall"          # en mode « restrict » : wall, no_go, no_mop
        self.restricted = ([], [], [])   # murs, zones interdites, sans lavage (mm) montrés sur la carte
        self.split_line = None           # ligne de division tracée (cases de l'image)
        self.on_shape: Optional[Callable[[str, tuple], None]] = None     # (sorte, cases) en fin de tracé
        self._drag = None                # rectangle / ligne en cours de tracé
        self._drag_line = False
        self._surface = None
        self.on_toggle = on_toggle
        self.on_zone = on_zone
        self.on_view_changed: Optional[Callable[[], None]] = None
        self.locked = False              # nettoyage en cours : ni pièce ni zone à choisir
        self.on_locked: Optional[Callable[[], None]] = None
        self.show_path = True            # tracé du dernier nettoyage : seulement dans son mode
        self.set_draw_func(self._draw)
        click = Gtk.GestureClick()
        click.connect("released", self._clicked)
        self.add_controller(click)
        # zoom à la molette (autour du pointeur) et déplacement en glissant (demande de Tof) : bouton gauche en mode
        # Pièces, bouton du milieu ou droit dans les deux modes (en mode Zones, le gauche trace les rectangles)
        self.zoom = 1.0
        self.pan = [0.0, 0.0]
        self._pointer = (0.0, 0.0)
        self._panning = None
        self._moved = False
        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        scroll.connect("scroll", self._scrolled)
        self.add_controller(scroll)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, y: setattr(self, "_pointer", (x, y)))
        self.add_controller(motion)
        drag = Gtk.GestureDrag(button=0)
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag_update)
        drag.connect("drag-end", self._drag_end)
        self.add_controller(drag)
        self.set_cursor(Gdk.Cursor.new_from_name("pointer"))

    def set_mode(self, mode: str):
        self.mode = mode
        self._drag = None
        self.set_cursor(Gdk.Cursor.new_from_name(self._cursor_name()))
        self._surface = None
        self.queue_draw()

    def set_locked(self, locked: bool):
        if locked != self.locked:
            self.locked = locked
            self._drag = None if self.mode == "zones" else self._drag
            self.set_cursor(Gdk.Cursor.new_from_name(self._cursor_name()))
            self.queue_draw()

    def set_show_path(self, show: bool):
        if show != self.show_path:
            self.show_path = show
            self.queue_draw()

    def _cursor_name(self) -> str:
        if self.locked and self.mode in ("rooms", "zones"):
            return "not-allowed"
        return "crosshair" if self.mode in DRAW_MODES else "pointer"

    def set_restricted(self, walls: list, no_go: list, no_mop: list):
        self.restricted = (list(walls), list(no_go), list(no_mop))
        self.queue_draw()

    def set_split_line(self, line):
        self.split_line = line
        self.queue_draw()

    def set_zones(self, zones: list):
        self.zones = list(zones)
        self.queue_draw()

    def _to_cells(self, x, y) -> tuple:
        scale, ox, oy = self._layout(self.get_width(), self.get_height())
        m = self.map
        return (max(0.0, min(m.width, (x - ox) / scale)), max(0.0, min(m.height, (y - oy) / scale)))

    MAX_ZOOM = 8.0

    def _scrolled(self, _controller, _dx, dy):
        if self.map is None or not dy:
            return False
        self.zoom_at(self._pointer, 1.25 ** (-dy))
        return True                       # la page ne défile pas pendant qu'on zoome sur la carte

    def zoom_at(self, point: tuple, factor: float):
        old = self.zoom
        new = max(1.0, min(self.MAX_ZOOM, old * factor))
        if new == old:
            return
        width, height = self.get_width(), self.get_height()
        scale, ox, oy = self._layout(width, height)
        x, y = point
        cx, cy = (x - ox) / scale, (y - oy) / scale           # case sous le pointeur : elle y reste
        self.zoom = new
        if new == 1.0:
            self.pan = [0.0, 0.0]
        else:
            base, bx, by = self._layout(width, height, raw=True)
            self.pan = [x - cx * base * new - bx, y - cy * base * new - by]
        self.queue_draw()
        if self.on_view_changed is not None:
            self.on_view_changed()

    def reset_view(self):
        self.zoom, self.pan = 1.0, [0.0, 0.0]
        self.queue_draw()
        if self.on_view_changed is not None:
            self.on_view_changed()

    def _drag_begin(self, gesture, x, y):
        if self.map is None:
            return
        button = gesture.get_current_button() if gesture is not None else 1
        self._moved = False
        refused = self.locked and self.mode == "zones" and button == 1
        if refused and self.on_locked is not None:
            self.on_locked()
        if self.mode not in DRAW_MODES or button != 1 or refused:
            if self.zoom > 1.0:
                self._panning = (x, y, list(self.pan))
                self.set_cursor(Gdk.Cursor.new_from_name("grabbing"))
            return
        cx, cy = self._to_cells(x, y)
        self._drag = [cx, cy, cx, cy]
        self._drag_line = self.mode == "edit" or (self.mode == "restrict" and self.draw_kind == "wall")
        self._drag_start = (x, y)

    def _drag_update(self, gesture, dx, dy):
        if abs(dx) + abs(dy) > 4:
            self._moved = True
        if self._panning is not None:
            _x, _y, pan = self._panning
            self.pan = [pan[0] + dx, pan[1] + dy]
            self.queue_draw()
            return
        if self._drag is None:
            return
        x0, y0 = self._drag_start
        self._drag[2], self._drag[3] = self._to_cells(x0 + dx, y0 + dy)
        self.queue_draw()

    def _drag_end(self, gesture, dx, dy):
        if self._panning is not None:
            self._panning = None
            self.set_cursor(Gdk.Cursor.new_from_name(self._cursor_name()))
            return
        if self._drag is None:
            return
        self._drag_update(gesture, dx, dy)
        x1, y1, x2, y2 = self._drag
        self._drag = None
        self.queue_draw()
        min_cells = dm.MIN_ZONE_MM / self.map.grid
        if self._drag_line:
            if math.hypot(x2 - x1, y2 - y1) >= min_cells and self.on_shape is not None:
                self.on_shape("split" if self.mode == "edit" else "wall", (x1, y1, x2, y2))
            return
        if abs(x2 - x1) < min_cells or abs(y2 - y1) < min_cells:
            return
        rect = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
        if self.mode == "zones" and self.on_zone is not None:
            self.on_zone(rect)
        elif self.mode == "restrict" and self.on_shape is not None:
            self.on_shape(self.draw_kind, rect)

    def set_map(self, m: Optional[dm.MapData]):
        self.map = m
        self._surface = None
        self.zoom, self.pan = 1.0, [0.0, 0.0]
        if m is not None:
            self._fit_height()
        self.queue_draw()

    tall = False                     # deux colonnes : carte plus grande (`VacuumCard.set_wide`)

    def set_tall(self, tall: bool):
        self.tall = tall
        if self.map is not None:
            self._fit_height()

    def _fit_height(self):
        m = self.map
        width, most = (820, 600) if self.tall else (560, 520)
        self.set_content_height(max(240, min(most, int(width * m.height / max(1, m.width)))))

    def set_live(self, robot: tuple, path: list):
        """Position et tracé du nettoyage en cours, sans toucher au zoom, à la sélection ni à l'image."""
        if self.map is None:
            return
        self.map.robot, self.map.path = robot, path
        self.queue_draw()

    alert = False                    # il attend de l'aide : cerclé de rouge

    def set_alert(self, alert: bool):
        if alert != self.alert:
            self.alert = alert
            self.queue_draw()

    def set_selected(self, selected: set):
        self.selected = set(selected)
        self._surface = None
        self.queue_draw()

    def _make_surface(self):
        m = self.map
        rgba = dm.rgba(m, frozenset(self.selected) if self.mode in ("rooms", "edit") else frozenset())
        bgra = bytearray(len(rgba))
        bgra[0::4], bgra[1::4], bgra[2::4], bgra[3::4] = rgba[2::4], rgba[1::4], rgba[0::4], rgba[3::4]
        stride = cairo.ImageSurface.format_stride_for_width(cairo.FORMAT_ARGB32, m.width)
        if stride != m.width * 4:
            rows = bytearray(stride * m.height)
            for y in range(m.height):
                rows[y * stride:y * stride + m.width * 4] = bgra[y * m.width * 4:(y + 1) * m.width * 4]
            bgra = rows
        self._surface = cairo.ImageSurface.create_for_data(bgra, cairo.FORMAT_ARGB32, m.width, m.height, stride)

    def _layout(self, width, height, raw: bool = False):
        """(échelle, décalage x, décalage y) ; `raw` : sans le zoom ni le déplacement (carte entière centrée)."""
        m = self.map
        scale = min(width / m.width, height / m.height)
        ox = (width - m.width * scale) / 2
        oy = (height - m.height * scale) / 2
        if raw or self.zoom == 1.0:
            return scale, ox, oy
        return scale * self.zoom, ox + self.pan[0], oy + self.pan[1]

    def _draw(self, _area, cr, width, height):
        m = self.map
        if m is None:
            return
        if self._surface is None:
            self._make_surface()
        scale, ox, oy = self._layout(width, height)
        cr.save()
        cr.translate(ox, oy)
        cr.scale(scale, scale)
        cr.set_source_surface(self._surface, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_NEAREST)
        cr.paint()
        cr.restore()
        self._draw_path(cr, m, scale, ox, oy)
        # base et robot (le robot seulement si sa position est connue, orienté pendant un nettoyage)
        marks = [(m.charger, (0.25, 0.7, 0.35), 5, False)]
        if m.has_robot:
            marks.append((m.robot, (0.95, 0.95, 0.95), 7 if m.path else 6, bool(m.path)))
        for (x_mm, y_mm, angle), rgb, radius, heading in marks:
            x, y = self._point(m, x_mm, y_mm)
            if 0 <= x < m.width and 0 <= y < m.height:
                px, py = ox + x * scale, oy + y * scale
                if self.alert and radius > 5:
                    cr.arc(px, py, radius * 2.4, 0, 6.2832)
                    cr.set_source_rgba(*WALL_RGB, 0.35)
                    cr.fill_preserve()
                    cr.set_source_rgb(*WALL_RGB)
                    cr.set_line_width(2.5)
                    cr.stroke()
                cr.arc(px, py, radius, 0, 6.2832)
                cr.set_source_rgb(*rgb)
                cr.fill_preserve()
                cr.set_source_rgb(0.2, 0.2, 0.22)
                cr.set_line_width(1.5)
                cr.stroke()
                if heading:                       # trait vers l'avant (angle en degrés, y du robot vers le haut)
                    a = math.radians(angle)
                    cr.move_to(px, py)
                    cr.line_to(px + math.cos(a) * radius * 1.9, py - math.sin(a) * radius * 1.9)
                    cr.set_line_width(2.5)
                    cr.stroke()
        self._draw_restricted(cr, m, scale, ox, oy)
        lines = []
        if self.mode == "edit" and self.split_line is not None:
            lines.append((self.split_line, SPLIT_RGB, []))
        if self._drag is not None and self._drag_line:
            lines.append((self._drag, SPLIT_RGB if self.mode == "edit" else WALL_RGB, [6, 4]))
        for (x1, y1, x2, y2), rgb, dash in lines:
            self._line(cr, ox + x1 * scale, oy + y1 * scale, ox + x2 * scale, oy + y2 * scale, rgb, dash)
        # zones tracées (et celle en cours)
        rects = [(z, str(i + 1)) for i, z in enumerate(self.zones)] if self.mode == "zones" else []
        if self._drag is not None and not self._drag_line and self.mode == "zones":
            rects.append((self._drag, ""))
        if self._drag is not None and not self._drag_line and self.mode == "restrict":
            x1, y1, x2, y2 = self._drag
            self._rect(cr, ox + min(x1, x2) * scale, oy + min(y1, y2) * scale, abs(x2 - x1) * scale,
                       abs(y2 - y1) * scale, NO_MOP_RGB if self.draw_kind == "no_mop" else WALL_RGB, [6, 4])
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        for (x1, y1, x2, y2), label in rects:
            rx, ry = ox + min(x1, x2) * scale, oy + min(y1, y2) * scale
            rw, rh = abs(x2 - x1) * scale, abs(y2 - y1) * scale
            # vert fluo (demande de Tof : le bleu se perdait sur les pièces), liseré sombre dessous : lisible
            # sur toutes les couleurs de pièces
            cr.rectangle(rx, ry, rw, rh)
            cr.set_source_rgba(*ZONE_RGB, 0.30)
            cr.fill_preserve()
            cr.set_dash([6, 4] if not label else [])
            cr.set_source_rgba(0, 0, 0, 0.55)
            cr.set_line_width(4.5)
            cr.stroke_preserve()
            cr.set_source_rgb(*ZONE_RGB)
            cr.set_line_width(2.5)
            cr.stroke()
            cr.set_dash([])
            if label:
                cr.set_font_size(14)
                ext = cr.text_extents(label)
                cr.arc(rx + 12, ry + 12, 10, 0, 6.2832)
                cr.set_source_rgb(*ZONE_RGB)
                cr.fill_preserve()
                cr.set_source_rgba(0, 0, 0, 0.55)
                cr.set_line_width(1.5)
                cr.stroke()
                cr.set_source_rgb(0, 0, 0)
                cr.move_to(rx + 12 - ext.width / 2 - ext.x_bearing, ry + 12 + ext.height / 2)
                cr.show_text(label)
        # noms des pièces
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(12)
        for room in m.rooms.values():
            if room.cells < 40:
                continue
            text = room_label(room)
            ext = cr.text_extents(text)
            cx, cy = ox + room.center[0] * scale, oy + room.center[1] * scale
            x, y = cx - ext.width / 2 - ext.x_bearing, cy + ext.height / 2
            cr.set_source_rgba(1, 1, 1, 0.75)
            cr.rectangle(x + ext.x_bearing - 4, y + ext.y_bearing - 3, ext.width + 8, ext.height + 6)
            cr.fill()
            cr.set_source_rgb(0.12, 0.12, 0.14)
            cr.move_to(x, y)
            cr.show_text(text)

    @staticmethod
    def _line(cr, x1, y1, x2, y2, rgb, dash):
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.move_to(x1, y1)
        cr.line_to(x2, y2)
        cr.set_dash([])
        cr.set_source_rgba(0, 0, 0, 0.5)
        cr.set_line_width(5.5)
        cr.stroke_preserve()
        cr.set_dash(dash)
        cr.set_source_rgb(*rgb)
        cr.set_line_width(3)
        cr.stroke()
        cr.set_dash([])
        cr.set_line_cap(cairo.LINE_CAP_BUTT)

    @staticmethod
    def _rect(cr, x, y, w, h, rgb, dash):
        cr.rectangle(x, y, w, h)
        cr.set_source_rgba(*rgb, 0.28)
        cr.fill_preserve()
        cr.set_dash(dash)
        cr.set_source_rgb(*rgb)
        cr.set_line_width(2)
        cr.stroke()
        cr.set_dash([])

    def mm_rect_to_image(self, r) -> tuple:
        m = self.map
        ax, ay = m.to_image(r[0], r[1])
        bx, by = m.to_image(r[2], r[3])
        return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)

    def _draw_restricted(self, cr, m, scale, ox, oy):
        """Murs virtuels (rouge), zones interdites (rouge) et sans lavage (violet), montrés dans tous les modes."""
        walls, no_go, no_mop = self.restricted
        for rects, rgb in ((no_go, WALL_RGB), (no_mop, NO_MOP_RGB)):
            for r in rects:
                x1, y1, x2, y2 = self.mm_rect_to_image(r)
                self._rect(cr, ox + x1 * scale, oy + y1 * scale, (x2 - x1) * scale, (y2 - y1) * scale, rgb, [])
        for w in walls:
            ax, ay = m.to_image(w[0], w[1])
            bx, by = m.to_image(w[2], w[3])
            self._line(cr, ox + ax * scale, oy + ay * scale, ox + bx * scale, oy + by * scale, WALL_RGB, [])

    # trait fin rouge, sans bande (demande de Tof : la bande blanche de la largeur du robot brouillait la carte ;
    # le trait seul, comme sur le rendu de sa vraie carte, est plus lisible)
    PATH_RGB = (0.92, 0.1, 0.1)

    @staticmethod
    def _point(m: dm.MapData, x_mm: float, y_mm: float) -> tuple:
        """Position dessinée (robot, tracé) : la case k couvre [k, k + 1[ et a son centre à k + ½ (dreame-vacuum,
        `to_img(original=True)` : origine décalée d'une demi-case)."""
        x, y = m.to_image(x_mm, y_mm)
        return x + 0.5, y + 0.5

    def _draw_path(self, cr, m: dm.MapData, scale: float, ox: float, oy: float):
        """Tracé du nettoyage en cours : le chemin du centre du robot, trait fin rouge."""
        if not m.path or not self.show_path:
            return
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        for _mode, pts in m.path:
            for i, (x_mm, y_mm) in enumerate(pts):
                x, y = self._point(m, x_mm, y_mm)
                (cr.move_to if i == 0 else cr.line_to)(ox + x * scale, oy + y * scale)
            cr.set_source_rgb(*self.PATH_RGB)
            cr.set_line_width(max(1.2, min(2.0, scale * 0.25)))
            cr.stroke()
        cr.set_line_cap(cairo.LINE_CAP_BUTT)

    def _clicked(self, _gesture, _n, x, y):
        m = self.map
        if m is None or self.mode not in ("rooms", "edit") or self._moved:   # fin d'un glisser : pas un clic
            self._moved = False
            return
        scale, ox, oy = self._layout(self.get_width(), self.get_height())
        rid = dm.room_at(m, (x - ox) / scale, (y - oy) / scale)
        if rid is not None:
            self.on_toggle(rid)


class LoginDialog:
    """Connexion au compte Xiaomi : identifiants, puis code de vérification ou captcha si Xiaomi les demande.
    `on_done(cloud)` une fois connecté (session gardée dans un fichier privé, jamais le mot de passe)."""

    SERVERS = [("de", "Europe"), ("cn", "中国 / China"), ("us", "United States"), ("ru", "Россия"),
               ("sg", "Singapore"), ("in", "India")]

    def __init__(self, parent, on_done: Callable[[xc.XiaomiCloud], None], cloud_class=xc.XiaomiCloud):
        self.on_done = on_done
        self.cloud_class = cloud_class
        self.cloud: Optional[xc.XiaomiCloud] = None
        self.step = "login"
        self.win = DialogWindow(title=tr("Compte Xiaomi"), content_width=480, content_height=520,
                                transient_for=parent)
        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        cancel = Gtk.Button(label=tr("Annuler"))
        cancel.connect("clicked", lambda *_: self.win.close())
        header.pack_start(cancel)
        self.go = Gtk.Button(label=tr("Se connecter"), css_classes=["suggested-action"])
        self.go.connect("clicked", lambda *_: self.next())
        header.pack_end(self.go)
        self.spinner = Gtk.Spinner()
        header.pack_end(self.spinner)
        view.add_top_bar(header)
        page = Adw.PreferencesPage()
        g = Adw.PreferencesGroup(description=tr(
            "Seulement pour la carte : l'aspirateur ne la donne pas en local. Le mot de passe n'est jamais gardé ; "
            "Éole garde une clé de session dans un fichier privé."))
        self.user = Adw.EntryRow(title=tr("Courriel, téléphone ou identifiant Xiaomi"))
        self.password = Adw.PasswordEntryRow(title=tr("Mot de passe"))
        self.server = combo_row(tr("Serveur"), [n for _c, n in self.SERVERS])
        for row in (self.user, self.password, self.server):
            g.add(row)
        page.add(g)
        self.code_group = Adw.PreferencesGroup(visible=False)
        self.captcha = Gtk.Picture(can_shrink=False, halign=Gtk.Align.CENTER, visible=False, margin_bottom=8)
        self.code_group.set_header_suffix(None)
        self.code = Adw.EntryRow(title=tr("Code"))
        self.code.connect("entry-activated", lambda *_: self.next())
        self.code_group.add(self.code)
        page.add(self.code_group)
        self.error = Gtk.Label(css_classes=["error"], wrap=True, margin_start=12, margin_end=12, margin_bottom=12)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.set_vexpand(True)
        box.append(page)
        box.append(self.captcha)
        box.append(self.error)
        view.set_content(box)
        self.win.set_child(view)

    def present(self):
        self.win.present()

    def _busy(self, busy: bool):
        self.go.set_sensitive(not busy)
        self.spinner.set_spinning(busy)
        if busy:
            self.error.set_label("")

    def _message(self, err) -> str:
        if isinstance(err, xc.CloudError):
            if err.code == "network":
                return tr("Pas de connexion aux serveurs de Xiaomi ({msg})").format(msg=err.msg)
            if err.code == "auth":
                return tr("Compte ou mot de passe refusé")
            if err.code == "2fa":
                return tr("Code refusé ou expiré ({msg})").format(msg=err.msg)
            return tr("Réponse inattendue de Xiaomi ({msg})").format(msg=err.msg)
        return str(err)

    def next(self):
        if self.step == "login":
            user, password = self.user.get_text().strip(), self.password.get_text()
            if not user or not password:
                self.error.set_label(tr("Donnez le compte et le mot de passe"))
                return
            self.cloud = self.cloud_class(self.SERVERS[self.server.get_selected()][0])
            self._busy(True)
            run_bg(lambda: self.cloud.login(user, password), self._logged)
        elif self.step == "captcha":
            code = self.code.get_text().strip()
            self._busy(True)
            run_bg(lambda: self.cloud.answer_captcha(self.user.get_text().strip(), self.password.get_text(), code),
                   self._logged)
        elif self.step == "2fa":
            code = self.code.get_text().strip()
            if not code:
                return
            self._busy(True)
            run_bg(lambda: (self.cloud.verify_code(code), "ok")[1], self._logged)

    def _logged(self, state, err):
        self._busy(False)
        if err is not None:
            self.error.set_label(self._message(err))
            return
        if state == "ok":
            try:
                self.cloud.save_session()
            except OSError:
                pass
            self.password.set_text("")
            self.win.close()
            self.on_done(self.cloud)
        elif state == "captcha":
            self.step = "captcha"
            self.code_group.set_visible(True)
            self.code_group.set_title(tr("Recopiez les caractères de l'image"))
            self.code.set_text("")
            try:
                tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(self.cloud.captcha_png or b""))
                self.captcha.set_paintable(tex)
                self.captcha.set_visible(True)
            except GLib.Error:
                self.captcha.set_visible(False)
            self.go.set_label(tr("Valider"))
        elif state == "2fa":
            self.step = "2fa"
            self._busy(True)
            run_bg(self.cloud.send_code, self._code_sent)

    def _code_sent(self, dest, err):
        self._busy(False)
        self.code_group.set_visible(True)
        self.captcha.set_visible(False)
        self.go.set_label(tr("Valider"))
        if err is not None:
            self.error.set_label(self._message(err))
            return
        self.code_group.set_title(tr("Xiaomi a envoyé un code à {dest}").format(dest=dest))
        self.code.set_text("")
        self.code.grab_focus()


class HeaderRow(Gtk.Box):
    """Ligne des modes : [titre] modes [boutons], modes centrés dans la place qui reste. Même usage qu'un
    Gtk.CenterBox (`get/set_start_widget`, `get/set_end_widget`), sans réserver de place en double."""

    def __init__(self, center):
        super().__init__(spacing=12, margin_bottom=6)
        self._start = self._end = None
        center.set_hexpand(True)
        self.append(center)
        self.center = center

    def get_start_widget(self):
        return self._start

    def get_end_widget(self):
        return self._end

    def set_start_widget(self, w):
        if self._start is not None:
            self.remove(self._start)
        self._start = w
        if w is not None:
            self.prepend(w)

    def set_end_widget(self, w):
        if self._end is not None:
            self.remove(self._end)
        self._end = w
        if w is not None:
            self.append(w)


class MapSection(Gtk.Box):
    """Carte + pièces + « Nettoyer les pièces choisies » dans la carte d'un aspirateur."""

    def __init__(self, page, card):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        # `self` = la carte et ses modes ; `self.side` = la liste du mode choisi (pièces, zones, modifier,
        # interdits) et son bouton : à droite de la carte quand la fenêtre est large (`VacuumCard.set_wide`,
        # demande de Tof), dessous sinon
        self.side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        from ..backend import vacuum_maps as vm
        self.vm = vm
        self.page, self.card = page, card
        self.map: Optional[dm.MapData] = None
        self.map_path = ""
        self.selected: set = set()
        self.edit_room: Optional[int] = None     # pièce choisie en mode Modifier
        self.split_line = None                   # ligne de division (cases de l'image)
        self.walls: list = []                    # murs virtuels / zones interdites / sans lavage en cours (mm)
        self.no_go: list = []
        self.no_mop: list = []
        self._restrict_base = ([], [], [])       # ceux du robot, avant ces changements
        self._restrict_sent = None               # ceux de la demande en cours
        self._restrict_wait = False              # carte du moment demandée avant d'enregistrer
        self._changes: dict = {}                 # réglages de pièces pas encore envoyés : {(pièce, réglage): valeur}
        self._live_refused = False               # session Xiaomi refusée : le suivi n'insiste pas
        self.restrict_dirty = False              # changés ici, pas encore enregistrés dans l'aspirateur
        self._pending_rename = None
        self._save_id = 0
        self._quiet = False
        self._live_id = 0
        self._live_busy = False
        self.located = False                    # position du robot reçue depuis qu'il est sorti
        self._asked = False                      # … demandée, pour un robot déjà en panne à l'ouverture d'Éole
        self.launched = None                     # nettoyage lancé d'ici : (« rooms » / « zones », lesquelles)
        self.seen_cleaning = False

        self.group = Adw.PreferencesGroup(title=tr("Carte et pièces"))
        self.tools = tools = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self.spinner = Gtk.Spinner()
        tools.append(self.spinner)
        self.refresh_button = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat"],
                                         tooltip_text=tr("Actualiser la carte (compte Xiaomi)"))
        self.refresh_button.connect("clicked", lambda *_: self.refresh())
        tools.append(self.refresh_button)
        menu = Gtk.MenuButton(icon_name="view-more-symbolic", css_classes=["flat"], tooltip_text=tr("Plus"))
        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=6, margin_bottom=6,
                          margin_start=6, margin_end=6)
        for label, fn in ((tr("Ouvrir le dossier des sauvegardes"), self.open_backups),
                          (tr("Se déconnecter du compte Xiaomi"), self.logout)):
            b = Gtk.Button(label=label, css_classes=["flat"])
            b.get_child().set_xalign(0)
            b.connect("clicked", lambda b, fn=fn: (menu.popdown(), fn()))
            pop_box.append(b)
        menu.set_popover(Gtk.Popover(child=pop_box))
        tools.append(menu)
        self.group.set_header_suffix(tools)
        self.connect_row = Adw.ActionRow(
            title=tr("Afficher la carte et nettoyer pièce par pièce"),
            subtitle=tr("L'aspirateur ne donne sa carte que par votre compte Xiaomi ; ensuite, le nettoyage des "
                        "pièces passe en local"))
        b = Gtk.Button(label=tr("Se connecter…"), valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: self.login())
        self.connect_row.add_suffix(b)
        self.group.add(self.connect_row)
        self.append(self.group)

        self.view = MapView(self.toggle, self.add_zone)
        self.view.on_shape = self.add_shape
        self.view.on_locked = self.tell_locked
        self._told = -math.inf                         # dernier rappel « nettoyage en cours »
        self._opened = False                     # carte déjà redemandée depuis l'ouverture d'Éole
        self._loaded_at = -math.inf                    # dernière carte reçue par `refresh`
        self._job = False                        # nettoyage en cours à la lecture d'avant
        overlay = Gtk.Overlay(child=self.view)
        zoom_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, halign=Gtk.Align.END,
                           valign=Gtk.Align.START, margin_top=8, margin_end=8)
        for icon, tip, fn in (
                ("zoom-in-symbolic", tr("Zoomer (molette)"), lambda: self.view.zoom_at(self._center(), 1.5)),
                ("zoom-out-symbolic", tr("Dézoomer"), lambda: self.view.zoom_at(self._center(), 1 / 1.5)),
                ("zoom-fit-best-symbolic", tr("Carte entière"), lambda: self.view.reset_view())):
            zb = Gtk.Button(icon_name=icon, tooltip_text=tip, css_classes=["circular", "osd"])
            zb.connect("clicked", lambda _b, fn=fn: fn())
            zoom_box.append(zb)
        overlay.add_overlay(zoom_box)
        self.frame = frame = Gtk.Frame(child=overlay, css_classes=["card"])
        self.map_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        modes = Gtk.Box(css_classes=["linked"], halign=Gtk.Align.CENTER)
        self.rooms_mode = Gtk.ToggleButton(label=tr("Pièces"), active=True)
        self.zones_mode = Gtk.ToggleButton(label=tr("Zones"), group=self.rooms_mode)
        self.edit_mode = Gtk.ToggleButton(label=tr("Modifier"), group=self.rooms_mode,
                                          tooltip_text=tr("Renommer, fusionner ou diviser les pièces"))
        self.restrict_mode = Gtk.ToggleButton(label=tr("Interdits"), group=self.rooms_mode,
                                              tooltip_text=tr("Murs virtuels et zones interdites"))
        for button, mode in ((self.rooms_mode, "rooms"), (self.zones_mode, "zones"), (self.edit_mode, "edit"),
                             (self.restrict_mode, "restrict")):
            button.connect("toggled", lambda b, mode=mode: b.get_active() and self.set_mode(mode))
            modes.append(button)
        # ligne des modes ; en deux colonnes, « Carte et pièces » et ses boutons y viennent aussi (demande de Tof :
        # une ligne de gagnée) — `_place_header`
        # Gtk.Box et pas Gtk.CenterBox : un CenterBox réserve à droite la largeur du titre pour centrer les modes, la
        # page demandait plus que le seuil des deux colonnes (vu chez Tof : « AdwToolbarView exceeds … width »)
        self.header_row = HeaderRow(modes)
        self.header_title = Gtk.Label(label=tr("Carte et pièces"), css_classes=["heading"], xalign=0)
        self.wide = False
        self.map_box.append(self.header_row)
        self.map_box.append(frame)
        self.date = Gtk.Label(css_classes=["dim-label", "caption"], xalign=0)
        self.map_box.append(self.date)
        self.append(self.map_box)

        self.rooms_group = Adw.PreferencesGroup(
            title=tr("Pièces"), description=tr("Cochez les pièces à nettoyer, ou cliquez dessus sur la carte"))
        self.side.append(self.rooms_group)
        self.room_rows: dict = {}
        self.mode = "rooms"
        self.zones: list = []            # rectangles en cases de l'image
        self.zone_rows: list = []
        self.zones_group = Adw.PreferencesGroup(
            title=tr("Zones"), description=tr("Tracez des rectangles sur la carte en glissant ({n} au plus)").format(
                n=dm.MAX_ZONES), visible=False)
        clear = Gtk.Button(label=tr("Tout effacer"), css_classes=["flat"], valign=Gtk.Align.CENTER)
        clear.connect("clicked", lambda *_: self.clear_zones())
        self.zones_group.set_header_suffix(clear)
        self.zones_clear = clear
        from .vacuum import mop_labels, suction_labels
        self.zone_suction = combo_row(tr("Aspiration"), suction_labels(), 1)
        self.zones_group.add(self.zone_suction)
        # Débit d'eau des zones (demande de Tof : on ne voyait pas lequel partait) : mêmes libellés que le réglage
        # général, proposé d'après lui à chaque passage en mode Zones tant qu'on n'y a pas touché (`_zone_water_set`).
        self.zone_water = combo_row(tr("Débit d'eau de la serpillière"), mop_labels(), 1)
        self._zone_water_set = False
        self._zone_water_quiet = False
        self.zone_water.connect("notify::selected", self._zone_water_changed)
        self.zones_group.add(self.zone_water)
        self.zone_passes = Adw.SpinRow.new_with_range(1, 2, 1)       # X20+ : 2 au plus, comme Xiaomi Home
        self.zone_passes.set_title(tr("Passages"))
        self.zones_group.add(self.zone_passes)
        self.side.append(self.zones_group)
        self._build_edit()
        self._build_restrict()
        self.clean_button = Gtk.Button(label=tr("Nettoyer les pièces choisies"), halign=Gtk.Align.CENTER,
                                       css_classes=["pill", "suggested-action"])
        self.clean_button.connect("clicked", lambda *_: self.clean())
        self.side.append(self.clean_button)
        from ..backend import vacuum as vb
        found = vm.latest(card.config.ip, alone=len(vb.load_configs()) < 2)
        self.set_map(*(found if found else (None, "")))

    def set_wide(self, wide: bool):
        self.wide = wide
        self._place_header()

    def _place_header(self):
        """Deux colonnes et carte affichée : titre à gauche, modes au centre, actualiser / menu à droite, sur UNE
        ligne ; sinon le titre et les boutons restent en tête du groupe (« Se connecter… » sans carte)."""
        inline = self.wide and self.map is not None and bool(self.map.rooms)
        if inline == (self.header_row.get_start_widget() is not None):
            self.group.set_visible(not inline)
            return
        if inline:
            self.group.set_header_suffix(None)
            self.header_row.set_start_widget(self.header_title)
            self.header_row.set_end_widget(self.tools)
        else:
            self.header_row.set_start_widget(None)
            self.header_row.set_end_widget(None)
            self.group.set_header_suffix(self.tools)
        self.group.set_visible(not inline)

    def _center(self) -> tuple:
        return self.view.get_width() / 2, self.view.get_height() / 2

    # ------------------------------------------------ carte
    def set_map(self, m: Optional[dm.MapData], path: str = ""):
        self.map, self.map_path = m, path
        has = m is not None and bool(m.rooms)
        self.connect_row.set_visible(not has)
        self.map_box.set_visible(has)
        self.side.set_visible(has)
        self._place_header()
        if hasattr(self.card, "align_side"):
            self.card.align_side()
        self.rooms_group.set_visible(has and self.mode == "rooms")
        self.zones_group.set_visible(has and self.mode == "zones")
        self.edit_group.set_visible(has and self.mode == "edit")
        self.restrict_group.set_visible(has and self.mode == "restrict")
        if self.zones and (m is None or (m.left, m.top, m.width, m.height) != getattr(self, "_zones_frame", None)):
            self.zones = []                  # tracées sur une autre carte : elles ne veulent plus rien dire
            self._fill_zones()
        if m is not None:
            self._zones_frame = (m.left, m.top, m.width, m.height)
        self.clean_button.set_visible(has and self.mode in ("rooms", "zones"))
        self.refresh_button.set_visible(True)
        self.view.set_map(m if has else None)
        self.edit_room = self.edit_room if m is not None and self.edit_room in m.rooms else None
        self.split_line = None
        self.view.set_split_line(None)
        if m is not None and not self.restrict_dirty:
            self._load_restricted((m.walls, m.no_go, m.no_mop))
        if m is not None:
            m.cleanset = self._with_changes(m.cleanset)      # réglés ici entre-temps : pas perdus
        self._fill_restrict()
        self._sync_edit()
        opened = {rid for rid, row in self.room_rows.items() if row[0].get_expanded()}
        for row in self.room_rows.values():
            self.rooms_group.remove(row[0])
        self.room_rows = {}
        if not has:
            return
        stamp = os.path.basename(path)[6:21] if path else ""
        try:
            when = datetime.datetime.strptime(stamp, "%Y%m%d-%H%M%S").strftime("%d/%m/%Y %H:%M")
        except ValueError:
            when = ""
        self.date.set_label(tr("Carte du {when}").format(when=when) if when else "")
        self.selected &= set(m.rooms)

        def order(rid):
            cs = m.cleanset.get(rid)
            return (cs[3] if cs and len(cs) > 3 and isinstance(cs[3], int) else 99, rid)
        for rid in sorted(m.rooms, key=order):
            rs = dm.room_settings(m.cleanset.get(rid))
            row = Adw.ExpanderRow()
            row.set_use_markup(False)
            row.set_title(room_label(m.rooms[rid]))
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER, active=rid in self.selected)
            check.connect("toggled", lambda c, rid=rid: None if self._quiet else self.toggle(rid, c.get_active()))
            row.add_prefix(check)
            from .vacuum import suction_labels
            mode = combo_row(tr("Mode"), mode_labels(), rs["mode"])
            mode.connect("notify::selected", lambda r, *_, rid=rid: self._setting(rid, "mode", r.get_selected()))
            row.add_row(mode)
            suction = combo_row(tr("Aspiration"), suction_labels(), rs["suction"])
            suction.connect("notify::selected", lambda r, *_, rid=rid: self._setting(rid, "suction", r.get_selected()))
            row.add_row(suction)
            water = combo_row(tr("Sortie d'eau pour le lavage"), water_labels(), rs["water"] - 1)
            water.connect("notify::selected", lambda r, *_, rid=rid: self._setting(rid, "water", r.get_selected() + 1))
            row.add_row(water)
            spin = Adw.SpinRow.new_with_range(1, 2, 1)
            spin.set_title(tr("Passages"))
            spin.set_value(rs["passes"])
            spin.connect("notify::value", lambda r, *_, rid=rid: self._setting(rid, "passes", int(r.get_value())))
            row.add_row(spin)
            row.set_expanded(rid in opened)
            self.rooms_group.add(row)
            self.room_rows[rid] = (row, check, {"mode": mode, "suction": suction, "water": water, "passes": spin})
            self._summary(rid)
        self._sync()

    def _setting(self, rid, key, value):
        """Réglage d'une pièce changé dans Éole : gardé, puis ENREGISTRÉ dans l'aspirateur 1 s après le dernier
        changement (Xiaomi Home les relit dans la carte de l'aspirateur)."""
        if self._quiet or self.map is None:
            return
        self.map.cleanset[rid] = dm.set_room_setting(self.map.cleanset.get(rid), key, value)
        self._changes[(rid, key)] = value
        self._summary(rid)
        if self._save_id:
            GLib.source_remove(self._save_id)
        self._save_id = GLib.timeout_add(1000, self._save_cleanset)

    def _save_cleanset(self):
        self._save_id = 0
        self._fresh(self._send_cleanset)
        return False

    def _with_changes(self, cleanset: dict) -> dict:
        out = dict(cleanset)
        for (rid, key), value in self._changes.items():
            out[rid] = dm.set_room_setting(out.get(rid), key, value)
        return out

    def _send_cleanset(self, now: Optional[dm.MapData] = None):
        """TOUS les réglages partent ensemble : seuls ceux changés ici remplacent ceux que le robot a maintenant
        (`now`) — une vieille carte ramenait en arrière les pièces réglées entre-temps dans Xiaomi Home."""
        if self.map is None or not self._changes:
            return
        old = self.map.cleanset
        self.map.cleanset = self._with_changes(now.cleanset if now is not None and now.cleanset else old)
        self._changes = {}
        self.page.command(self.card, "cleanset", dict(self.map.cleanset))
        if self.map.cleanset != old:
            self.set_map(self.map, self.map_path)

    def _fresh(self, then: Callable):
        """Carte que le robot a MAINTENANT (sans sauvegarde), puis `then(carte)` ; `then(None)` sans compte Xiaomi ou
        si elle n'arrive pas."""
        cloud = self._cloud()
        if cloud is None:
            then(None)
            return
        c = self.card.config
        port = int(os.environ.get("EOLE_MIIO_PORT") or 54321)
        run_bg(lambda: self.vm.fetch(cloud, c.ip, c.token, c.model, wait=self.LIVE_WAIT, port=port, save=False),
               lambda res, err: then(res[0] if err is None and res and res[0].rooms else None))

    def flush(self):
        """Éole se ferme : ce qui attend part tel quel, sans redemander la carte."""
        if self._save_id:
            GLib.source_remove(self._save_id)
            self._save_id = 0
        self._send_cleanset()
        if self._restrict_wait:
            self._send_restricted()

    def _summary(self, rid):
        from .vacuum import suction_labels
        from ..i18n import ntr
        rs = dm.room_settings(self.map.cleanset.get(rid))
        parts = [mode_labels()[rs["mode"]], suction_labels()[rs["suction"]]]
        if rs["mode"] != 0:
            parts.append(water_labels()[rs["water"] - 1])
        parts.append(ntr("{n} passage", "{n} passages", rs["passes"]).format(n=rs["passes"]))
        row, _check, widgets = self.room_rows[rid]
        row.set_subtitle(" · ".join(parts))
        widgets["water"].set_visible(rs["mode"] != 0)              # aspiration seule : pas d'eau

    def toggle(self, rid: int, on: Optional[bool] = None):
        if self.mode == "edit":                  # clic sur la carte en mode Modifier : la pièce à modifier
            self.edit_room = rid
            self._sync_edit()
            return
        if self.locked():
            self.tell_locked()
            self._sync()                         # la case revient comme elle était
            return
        on = (rid not in self.selected) if on is None else on
        if on:
            self.selected.add(rid)
        else:
            self.selected.discard(rid)
        self._sync()

    def _sync(self):
        self._quiet = True
        for rid, (_row, check, _w) in self.room_rows.items():
            check.set_active(rid in self.selected)
        self._quiet = False
        self.view.set_selected({self.edit_room} if self.mode == "edit" and self.edit_room is not None
                               else set() if self.mode == "edit" else self.selected)
        self.view.set_zones(self.zones)
        from ..i18n import ntr
        if self.mode == "zones":
            n = len(self.zones)
            label = ntr("Nettoyer {n} zone", "Nettoyer {n} zones", n).format(n=n) if n else tr("Nettoyer les zones")
        else:
            n = len(self.selected)
            label = (ntr("Nettoyer {n} pièce", "Nettoyer {n} pièces", n).format(n=n) if n
                     else tr("Nettoyer les pièces choisies"))
        locked = self.locked()
        self.clean_button.set_sensitive(n > 0 and self.card.state.online is True and not locked)
        self.clean_button.set_label(label)
        self.view.set_locked(locked)
        for _row, check, _w in self.room_rows.values():
            check.set_sensitive(not locked)
        for w in (self.zones_clear, *(row.trash for row in self.zone_rows)):
            w.set_sensitive(not locked)
        self.rooms_group.set_description(self.locked_text() if locked else tr(
            "Cochez les pièces à nettoyer, ou cliquez dessus sur la carte"))
        self.zones_group.set_description(self.locked_text() if locked else tr(
            "Tracez des rectangles sur la carte en glissant ({n} au plus)").format(n=dm.MAX_ZONES))

    # ------------------------------------------------ pendant un nettoyage, on ne choisit pas d'autres pièces (Tof)
    def locked(self) -> bool:
        from ..backend import vacuum as vb
        return self.card.state.online is True and vb.busy(self.card.spec, self.card.state.values)

    @staticmethod
    def locked_text() -> str:
        return tr("Nettoyage en cours : « Pause » ou « Arrêter » d'abord")

    def tell_locked(self):
        from .common import toast
        if time.monotonic() - self._told > 4:    # une notification à la fois, même en cliquant dix fois
            self._told = time.monotonic()
            toast(self, self.locked_text())

    # ------------------------------------------------ zones
    def set_mode(self, mode: str):
        self.mode = mode
        self.view.set_mode(mode)
        if mode == "zones":
            self._sync_zone_water()
        self.rooms_group.set_visible(mode == "rooms" and bool(self.room_rows))
        self.zones_group.set_visible(mode == "zones")
        self.edit_group.set_visible(mode == "edit")
        self.restrict_group.set_visible(mode == "restrict")
        self.restrict_actions.set_visible(self.restrict_dirty and mode == "restrict")
        self.clean_button.set_visible(mode in ("rooms", "zones") and self.map is not None)
        self._sync()
        self._sync_edit()
        self._sync_path()

    def add_zone(self, rect: tuple):
        from .common import toast
        if self.locked():                        # commencée avant que le nettoyage ne parte
            self.tell_locked()
            return
        if len(self.zones) >= dm.MAX_ZONES:
            toast(self, tr("{n} zones au plus").format(n=dm.MAX_ZONES))
            return
        self.zones.append(rect)
        self._fill_zones()

    def remove_zone(self, index: int):
        if 0 <= index < len(self.zones):
            del self.zones[index]
            self._fill_zones()

    def clear_zones(self):
        self.zones = []
        self._fill_zones()

    def _fill_zones(self):
        for row in self.zone_rows:
            self.zones_group.remove(row)
        self.zone_rows = []
        m = self.map
        for i, (x1, y1, x2, y2) in enumerate(self.zones):
            w, h = (x2 - x1) * m.grid / 1000, (y2 - y1) * m.grid / 1000
            row = Adw.ActionRow(title=tr("Zone {n}").format(n=i + 1),
                                subtitle=tr("{w} × {h} m").format(w=decimal(w, 1), h=decimal(h, 1)))
            b = Gtk.Button(icon_name="user-trash-symbolic", css_classes=["flat"], valign=Gtk.Align.CENTER,
                           tooltip_text=tr("Retirer cette zone"))
            b.connect("clicked", lambda b, i=i: self.remove_zone(i))
            row.add_suffix(b)
            row.trash = b
            self.zones_group.add(row)
            self.zone_rows.append(row)
        self._sync()

    def _zone_water_changed(self, *_):
        if not self._zone_water_quiet:
            self._zone_water_set = True

    def _sync_zone_water(self):
        """Débit proposé pour les zones = le réglage général « Débit d'eau de la serpillière » (Faible / Moyen /
        Élevé = mop_mode 1 / 2 / 3), tant que l'utilisateur n'a pas choisi lui-même ; ligne cachée sans serpillière,
        comme le réglage général."""
        v = self.card.state.values
        self.zone_water.set_visible(v.get("waterbox", 1) != 0 or "mop_mode" in v)
        if self._zone_water_set:
            return
        mop = v.get("mop_mode")
        if isinstance(mop, int) and 1 <= mop <= 3:
            self._zone_water_quiet = True
            self.zone_water.set_selected(mop - 1)
            self._zone_water_quiet = False

    def default_water(self) -> int:
        """Eau des zones envoyée au robot : niveau choisi (0-2) + 2, le même cran de décalage que les réglages par
        pièce (dreame-vacuum : water_volume + 1). Avant : la valeur la plus courante des réglages par pièce, à
        défaut mop_mode SANS décalage (un cran de moins que voulu), sans rien montrer."""
        return self.zone_water.get_selected() + 2

    def zone_list(self) -> list:
        m = self.map
        out = []
        for x1, y1, x2, y2 in self.zones:
            ax, ay = dm.image_to_mm(m, x1, y2)        # coin bas gauche (y du robot vers le haut)
            bx, by = dm.image_to_mm(m, x2, y1)
            out.append((ax, ay, bx, by, int(self.zone_passes.get_value()), self.zone_suction.get_selected(),
                        self.default_water()))
        return out

    def selects(self) -> list:
        m = self.map
        out = []
        for rid in [r for r in self.room_rows if r in self.selected]:     # ordre de la liste = ordre de l'appli
            rs = dm.room_settings(m.cleanset.get(rid))
            out.append((rid, rs["passes"], rs["suction"], rs["water"] + 1))   # eau gardée avec un cran de décalage
        return out

    def clean(self):
        if self.locked():
            self.tell_locked()
            return
        if self.mode == "zones":
            zones = self.zone_list()
            if zones:
                self.launched = ("zones", list(self.zones))
                self.seen_cleaning = False
                self.page.command(self.card, "zones", zones)
            return
        selects = self.selects()
        if selects:
            self.launched = ("rooms", set(self.selected))
            self.seen_cleaning = False
            self.page.command(self.card, "rooms", selects)

    # robot en mouvement (nettoyage, retour à la base, vers le lavage, cartographie, nettoyage à distance)
    LIVE = {1, 5, 7, 10, 11, 12, 23}
    LIVE_SECONDS = 8

    def _sync_live(self, status):
        """Suivi en direct (demande de Tof, comme Xiaomi Home) : pendant que le robot bouge, la carte du moment est
        redemandée toutes les LIVE_SECONDS secondes (par le compte Xiaomi, sans sauvegarde) pour sa position et le
        tracé ; seulement si la carte est affichée. Une dernière fois à l'arrêt (tracé final)."""
        live = status in self.LIVE and not self._live_refused and self.map is not None and bool(self.map.rooms) and self._cloud() is not None
        if live and not self._live_id:
            self._live_id = GLib.timeout_add_seconds(self.LIVE_SECONDS, self._live_tick)
            self._live_tick()
        elif not live and self._live_id:
            GLib.source_remove(self._live_id)
            self._live_id = 0
            self._live_tick(force=True)
        if self.card.follow.trouble is None:
            self._asked = False
            if not live:
                self.located = False            # rentré : sa dernière position ne dit plus où il est
        elif not (self.located or self._asked or self.map is None):
            self._asked = True                   # Éole s'est ouvert après la panne : où est-il ?
            self._live_tick(force=True)

    def robot_room(self) -> str:
        """Nom de la pièce où il est, d'après la dernière position reçue ; « » si l'on ne sait pas."""
        m = self.map
        if m is None or not self.located or not m.has_robot:
            return ""
        room = m.rooms.get(dm.room_at(m, *m.to_image(*m.robot[:2])))
        return room_label(room) if room is not None else ""

    def _cloud(self):
        if self.page.cloud is None:
            self.page.cloud = xc.XiaomiCloud.from_saved()
        return self.page.cloud

    def _live_tick(self, force: bool = False):
        if self._live_busy or (not force and not self.get_mapped()):
            return True
        cloud = self._cloud()
        if cloud is None:
            return True
        c = self.card.config
        port = int(os.environ.get("EOLE_MIIO_PORT") or 54321)
        self._live_busy = True
        run_bg(lambda: self.vm.fetch(cloud, c.ip, c.token, c.model, wait=self.LIVE_WAIT, port=port, save=False),
               self._live_fetched)
        return True

    LIVE_WAIT = 2.0

    def _live_fetched(self, res, err):
        self._live_busy = False
        if isinstance(err, xc.CloudError) and err.code == "auth":
            self._live_refused = True        # « Actualiser » le dira ; pas une demande refusée toutes les 8 s
            self.stop_live()
        if err is not None or res is None:
            return                           # pas de message : le suivi réessaie au prochain tour
        m = res[0]
        cur = self.map
        if cur is None:
            return
        if (m.left, m.top, m.width, m.height, m.grid) == (cur.left, cur.top, cur.width, cur.height, cur.grid):
            self.view.set_live(m.robot, m.path)
        elif not self.zones and m.rooms:     # sans pièces (relevé tout juste commencé) : l'ancienne reste
            self.set_map(m, self.map_path)   # le robot a agrandi la carte : on la reprend entière
        else:
            return
        self.located = m.has_robot
        self.card.show_state()               # « Dans « Cuisine » · Depuis 15:42 »

    def stop_live(self):
        if self._live_id:
            GLib.source_remove(self._live_id)
            self._live_id = 0

    def state_changed(self, status):
        self._sync_edit()
        if self.mode == "zones":
            self._sync_zone_water()
        if hasattr(self, "restrict_save"):
            self._sync_restrict_save()
        self._state_changed(status)

    def _state_changed(self, status):
        """Suivi en direct de la carte (`_sync_live`) ; le nettoyage lancé d'ici a-t-il commencé ?"""
        spec, values = self.card.spec, self.card.state.values
        job = self.job()
        if status in spec["cleaning"]:
            self.seen_cleaning = True
            task = values.get("task")
            if isinstance(task, int) and task not in spec.get("task_over", ()):
                kind = "zones" if task in spec["task_zones"] else "rooms"
            else:
                kind = self.launched[0] if self.launched else "rooms" if not self._job else self.path_kind()
            if kind != self.path_kind():         # le tracé d'avant n'est pas le sien
                if self.map is not None:
                    self.view.set_live(self.map.robot, [])
                settings["path_kinds"] = {**settings["path_kinds"], self.card.config.id: kind}
        self._job = job
        self._sync_path()
        self._sync_live(status)

    # ------------------------------------------------ à qui est le tracé ? (Tof : celui des pièces n'a rien à faire en
    # mode Zones une fois le nettoyage fini, et inversement)
    def job(self) -> bool:
        """Nettoyage pas fini, en pause compris."""
        from ..backend import follow
        spec, values = self.card.spec, self.card.state.values
        left = follow.pending(spec, values)
        return left if left is not None else values.get("status") in spec["cleaning"] | spec["paused"]

    def path_kind(self) -> str:
        """Dernier nettoyage : « rooms » (maison entière comprise) ou « zones »."""
        return "zones" if settings["path_kinds"].get(self.card.config.id) == "zones" else "rooms"

    def _sync_path(self):
        self.view.set_show_path(self.job() or self.mode not in ("rooms", "zones") or self.mode == self.path_kind())

    def job_over(self, event: str):
        """Nettoyage lancé d'ici fini (`Follow.feed`) : ses pièces sont décochées toutes seules (demande de Tof).
        Interrompu, robot coincé ou reposé à la main : elles restent choisies, un clic les relance."""
        if event not in ("done", "back", "carried") or not (self.launched and self.seen_cleaning):
            return
        kind, what = self.launched
        self.launched = None
        if event == "done":
            if kind == "rooms":
                self.selected -= what
            else:
                self.zones = [z for z in self.zones if z not in what]
                self._fill_zones()
            self._sync()


    # ------------------------------------------------ modifier la carte (demande de Tof, comme l'« Éditeur de zone »
    # de Xiaomi Home) : renommer, fusionner, diviser — action locale 6.2, formes de dreame-vacuum
    def _build_edit(self):
        self.edit_group = Adw.PreferencesGroup(
            title=tr("Modifier la carte"), visible=False,
            description=tr("Cliquez sur une pièce pour la choisir ; pour la diviser, tracez une ligne qui la "
                           "traverse. Les changements sont enregistrés dans l'aspirateur : Xiaomi Home les voit aussi."))
        self.edit_room_row = Adw.ActionRow()
        self.edit_room_row.set_use_markup(False)
        self.rename_button = Gtk.Button(label=tr("Renommer…"), valign=Gtk.Align.CENTER)
        self.rename_button.connect("clicked", lambda *_: self.ask_rename())
        self.edit_room_row.add_suffix(self.rename_button)
        self.edit_group.add(self.edit_room_row)
        self.merge_row = Adw.ComboRow(title=tr("Fusionner avec"))
        self.merge_button = Gtk.Button(label=tr("Fusionner…"), valign=Gtk.Align.CENTER)
        self.merge_button.connect("clicked", lambda *_: self.ask_merge())
        self.merge_row.add_suffix(self.merge_button)
        self.merge_ids: list = []
        self._merge_choices = None
        self.edit_group.add(self.merge_row)
        self.split_row = Adw.ActionRow(title=tr("Diviser"))
        self.split_button = Gtk.Button(label=tr("Diviser…"), valign=Gtk.Align.CENTER)
        self.split_button.connect("clicked", lambda *_: self.ask_split())
        self.split_row.add_suffix(self.split_button)
        self.edit_group.add(self.split_row)
        self.side.append(self.edit_group)

    def _busy_robot(self) -> bool:
        """Robot en mouvement : la carte n'est pas modifiée (Xiaomi Home refuse aussi pendant un nettoyage)."""
        return self.card.state.values.get("status") in self.LIVE

    def _sync_edit(self):
        if not hasattr(self, "edit_group"):
            return
        m = self.map
        room = m.rooms.get(self.edit_room) if m is not None and self.edit_room is not None else None
        usable = room is not None and self.card.state.online is True and not self._busy_robot()
        if room is None:
            self.edit_room_row.set_title(tr("Aucune pièce choisie"))
            self.edit_room_row.set_subtitle(tr("Cliquez sur une pièce de la carte"))
        else:
            self.edit_room_row.set_title(room_label(room))
            self.edit_room_row.set_subtitle(tr("Pendant un nettoyage, la carte ne se modifie pas")
                                            if self._busy_robot() else "")
        self.rename_button.set_sensitive(usable)
        # voisines d'après la carte (« nei_id ») ; inconnues : toutes les autres pièces (le robot refusera)
        others = []
        if room is not None:
            others = [r for r in (room.neighbors or sorted(m.rooms)) if r != room.id and r in m.rooms]
        choices = [(r, room_label(m.rooms[r])) for r in others]
        if choices != self._merge_choices:       # refaite à chaque relecture, la liste revenait à la 1re pièce
            self._merge_choices = choices
            self.merge_ids = others
            self.merge_row.set_model(Gtk.StringList.new([name for _r, name in choices]))
        self.merge_row.set_sensitive(usable and bool(others))
        self.merge_button.set_sensitive(usable and bool(others))
        line = self.split_line is not None
        self.split_row.set_subtitle(tr("Ligne tracée : elle coupera la pièce en deux") if line
                                    else tr("Tracez une ligne qui traverse la pièce, en glissant sur la carte"))
        self.split_button.set_sensitive(usable and line)
        if self.mode == "edit":
            self.view.set_selected({self.edit_room} if self.edit_room is not None else set())

    def ask_rename(self):
        from .common import alert
        room = self.map.rooms.get(self.edit_room) if self.map else None
        if room is None:
            return
        entry = Gtk.Entry(text=room_label(room), activates_default=True, max_length=24)
        rid = room.id

        def answer(r):
            name = entry.get_text().strip()
            if r == "rename" and name and name != room_label(room):
                self.rename(rid, name)
        alert(self, tr("Renommer « {name} »").format(name=room_label(room)), "",
              responses=(("cancel", tr("Annuler")), ("rename", tr("Renommer"))), default="rename",
              suggested="rename", callback=answer, extra=entry)
        from .common import focus_later
        focus_later(entry)

    def rename(self, rid: int, name: str):
        self._pending_rename = (rid, name)
        self.page.command(self.card, "mapedit", ("rename", dm.rename_params(self.map, rid, name)))

    def ask_merge(self):
        from .common import alert
        m = self.map
        i = self.merge_row.get_selected()
        if m is None or self.edit_room not in m.rooms or not 0 <= i < len(self.merge_ids):
            return
        a, b = self.edit_room, self.merge_ids[i]
        alert(self, tr("Fusionner « {a} » et « {b} » ?").format(a=room_label(m.rooms[a]), b=room_label(m.rooms[b])),
              tr("Les deux pièces n'en feront plus qu'une. Pour revenir en arrière, il faudra la diviser de nouveau."),
              responses=(("cancel", tr("Annuler")), ("merge", tr("Fusionner"))), default="merge", suggested="merge",
              callback=lambda r: r == "merge" and self.merge(a, b))

    def merge(self, a: int, b: int):
        self.page.command(self.card, "mapedit", ("merge", dm.merge_params(self.map, a, b)))

    def ask_split(self):
        from .common import alert
        m = self.map
        if m is None or self.edit_room not in m.rooms or self.split_line is None:
            return
        rid, line = self.edit_room, self.split_line
        alert(self, tr("Diviser « {name} » ?").format(name=room_label(m.rooms[rid])),
              tr("La pièce sera coupée en deux le long de la ligne tracée ; la nouvelle pièce recevra un nom par "
                 "défaut."),
              responses=(("cancel", tr("Annuler")), ("split", tr("Diviser"))), default="split", suggested="split",
              callback=lambda r: r == "split" and self.split(rid, line))

    def split(self, rid: int, line: tuple):
        m = self.map
        ax, ay = dm.image_to_mm(m, line[0], line[1])
        bx, by = dm.image_to_mm(m, line[2], line[3])
        self.page.command(self.card, "mapedit", ("split", dm.split_params(m, rid, (ax, ay, bx, by))))

    # ------------------------------------------------ murs virtuels et zones interdites (« vw »)
    def _build_restrict(self):
        self.restrict_group = Adw.PreferencesGroup(
            title=tr("Murs virtuels et zones interdites"), visible=False,
            description=tr("Le robot ne franchit pas un mur virtuel et n'entre pas dans une zone interdite ; une zone "
                           "sans lavage est seulement aspirée. Choisissez quoi tracer, puis glissez sur la carte."))
        kinds = Gtk.Box(css_classes=["linked"], valign=Gtk.Align.CENTER)
        self.kind_buttons = {}
        first = None
        for kind, label in (("wall", tr("Mur")), ("no_go", tr("Zone interdite")), ("no_mop", tr("Sans lavage"))):
            b = Gtk.ToggleButton(label=label, group=first, active=first is None)
            first = first or b
            b.connect("toggled", lambda b, kind=kind: b.get_active() and setattr(self.view, "draw_kind", kind))
            kinds.append(b)
            self.kind_buttons[kind] = b
        # sur une ligne à elle, pas en bout de titre : à côté de la description, ces trois boutons imposaient leur
        # largeur à la colonne de droite et la carte rétrécissait (vu chez Tof, deux colonnes)
        draw_row = Adw.ActionRow(title=tr("Tracer"))
        draw_row.add_suffix(kinds)
        self.restrict_group.add(draw_row)
        self.restrict_rows: list = []
        self.restrict_empty = Adw.ActionRow(title=tr("Aucun mur virtuel ni zone interdite"))
        self.restrict_group.add(self.restrict_empty)
        self.side.append(self.restrict_group)
        # FlowBox : les deux boutons passent l'un sous l'autre si la colonne est étroite (deux colonnes, 440 px)
        self.restrict_actions = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, halign=Gtk.Align.CENTER,
                                            column_spacing=12, row_spacing=8, max_children_per_line=2,
                                            visible=False)
        self.restrict_cancel = Gtk.Button(label=tr("Annuler les changements"), css_classes=["pill"])
        self.restrict_cancel.connect("clicked", lambda *_: self.cancel_restricted())
        self.restrict_save = Gtk.Button(label=tr("Enregistrer dans l'aspirateur"),
                                        css_classes=["pill", "suggested-action"])
        self.restrict_save.connect("clicked", lambda *_: self.save_restricted())
        self.restrict_actions.append(self.restrict_cancel)
        self.restrict_actions.append(self.restrict_save)
        self.side.append(self.restrict_actions)

    def add_shape(self, kind: str, cells: tuple):
        from .common import toast
        m = self.map
        if m is None:
            return
        if kind == "split":
            self.split_line = cells
            self.view.set_split_line(cells)
            crossed = dm.room_crossed(m, cells)
            if crossed is not None:
                self.edit_room = crossed
            self._sync_edit()
            return
        if len(self.walls) + len(self.no_go) + len(self.no_mop) >= dm.MAX_WALLS:
            toast(self, tr("{n} murs et zones au plus").format(n=dm.MAX_WALLS))
            return
        x1, y1, x2, y2 = cells
        if kind == "wall":
            ax, ay = dm.image_to_mm(m, x1, y1)
            bx, by = dm.image_to_mm(m, x2, y2)
            self.walls.append([int(round(ax)), int(round(ay)), int(round(bx)), int(round(by))])
        else:
            ax, ay = dm.image_to_mm(m, x1, y2)        # coin bas gauche (y du robot vers le haut)
            bx, by = dm.image_to_mm(m, x2, y1)
            (self.no_go if kind == "no_go" else self.no_mop).append(
                [int(round(ax)), int(round(ay)), int(round(bx)), int(round(by))])
        self.restrict_dirty = True
        self._fill_restrict()

    def remove_shape(self, kind: str, index: int):
        items = {"wall": self.walls, "no_go": self.no_go, "no_mop": self.no_mop}[kind]
        if 0 <= index < len(items):
            del items[index]
            self.restrict_dirty = True
            self._fill_restrict()

    def _fill_restrict(self):
        if not hasattr(self, "restrict_group"):
            return
        for row in self.restrict_rows:
            self.restrict_group.remove(row)
        self.restrict_rows = []
        for kind, items, title in (("wall", self.walls, tr("Mur virtuel {n}")),
                                   ("no_go", self.no_go, tr("Zone interdite {n}")),
                                   ("no_mop", self.no_mop, tr("Zone sans lavage {n}"))):
            for i, it in enumerate(items):
                if kind == "wall":
                    sub = tr("{len} m").format(len=decimal(math.hypot(it[2] - it[0], it[3] - it[1]) / 1000, 1))
                else:
                    sub = tr("{w} × {h} m").format(w=decimal(abs(it[2] - it[0]) / 1000, 1),
                                                    h=decimal(abs(it[3] - it[1]) / 1000, 1))
                row = Adw.ActionRow(title=title.format(n=i + 1), subtitle=sub)
                b = Gtk.Button(icon_name="user-trash-symbolic", css_classes=["flat"], valign=Gtk.Align.CENTER,
                               tooltip_text=tr("Retirer"))
                b.connect("clicked", lambda b, kind=kind, i=i: self.remove_shape(kind, i))
                row.add_suffix(b)
                self.restrict_group.add(row)
                self.restrict_rows.append(row)
        self.restrict_empty.set_visible(not self.restrict_rows)
        self.view.set_restricted(self.walls, self.no_go, self.no_mop)
        self.restrict_actions.set_visible(self.restrict_dirty and self.mode == "restrict")
        self._sync_restrict_save()

    def _sync_restrict_save(self):
        self.restrict_save.set_sensitive(self.card.state.online is True and not self._busy_robot()
                                         and not self._restrict_wait)

    def _load_restricted(self, shapes: tuple):
        self._restrict_base = tuple(list(s) for s in shapes)
        self.walls, self.no_go, self.no_mop = (list(s) for s in shapes)

    def cancel_restricted(self):
        m = self.map
        self._load_restricted((m.walls, m.no_go, m.no_mop) if m else ([], [], []))
        self.restrict_dirty = False
        self._fill_restrict()

    def save_restricted(self):
        """« vw » remplace TOUT : la carte du moment d'abord, pour garder les murs ajoutés dans Xiaomi Home."""
        self._restrict_wait = True
        self._sync_restrict_save()
        self._fresh(self._send_restricted)

    def _send_restricted(self, now: Optional[dm.MapData] = None):
        if not self._restrict_wait:              # déjà parti (Éole se fermait)
            return
        self._restrict_wait = False
        if now is not None and now.has_vw:
            theirs = (now.walls, now.no_go, now.no_mop)
            self.walls, self.no_go, self.no_mop = (dm.merge_shapes(b, mine, t) for b, mine, t in zip(
                self._restrict_base, (self.walls, self.no_go, self.no_mop), theirs))
            self._restrict_base = tuple(list(t) for t in theirs)
        self._restrict_sent = (list(self.walls), list(self.no_go), list(self.no_mop))
        self._fill_restrict()
        self.page.command(self.card, "mapedit", ("restricted", dm.restricted_params(self.walls, self.no_go,
                                                                                    self.no_mop)))

    def edited(self, what: str):
        """Modification acceptée par l'aspirateur : appliquée ici, puis la carte est redemandée (le robot la refait :
        fusion / division changent les pièces)."""
        from .common import toast
        m = self.map
        if what == "rename" and self._pending_rename and m is not None:
            rid, name = self._pending_rename
            self._pending_rename = None
            if rid in m.rooms:
                m.rooms[rid].name = name
                self.set_map(m, self.map_path)
            toast(self, tr("Pièce renommée"))
        elif what == "restricted":
            sent, self._restrict_sent = self._restrict_sent or (self.walls, self.no_go, self.no_mop), None
            if m is not None:
                m.walls, m.no_go, m.no_mop = (list(s) for s in sent)
            self._restrict_base = tuple(list(s) for s in sent)
            # tracé entre la demande et la réponse : pas dans l'aspirateur, reste à enregistrer
            self.restrict_dirty = tuple(sent) != (self.walls, self.no_go, self.no_mop)
            self._fill_restrict()
            toast(self, tr("Murs virtuels et zones interdites enregistrés dans l'aspirateur"))
        else:
            self.split_line = None
            self.view.set_split_line(None)
            toast(self, tr("Carte modifiée : elle va être actualisée"))
        if (self.page.cloud or xc.XiaomiCloud.from_saved()) is not None:
            GLib.timeout_add_seconds(self.REFETCH_SECONDS, lambda: (self.refresh(), False)[1])

    REFETCH_SECONDS = 5

    # ------------------------------------------------ compte Xiaomi
    def login(self, then_refresh: bool = True):
        dlg = LoginDialog(self.get_root(), lambda cloud: self._logged(cloud, then_refresh),
                          cloud_class=getattr(self.page, "cloud_class", xc.XiaomiCloud))
        self.page.login_dialog = dlg
        dlg.present()

    def _logged(self, cloud, then_refresh):
        self.page.cloud = cloud
        self._live_refused = False
        if then_refresh:
            self.refresh()

    AGAIN_S = 60

    def opened(self, again: bool = False):
        """Éole s'ouvre (ou sa fenêtre revient : `again`) et l'aspirateur répond : carte et réglages des pièces relus tout
        seuls (demande de Tof), sans rien dire si ça ne marche pas. Une ligne de division en cours n'est pas perdue."""
        if self._opened and not again or self.split_line is not None:
            return
        self._opened = True
        if time.monotonic() - self._loaded_at > self.AGAIN_S and self.refresh_button.get_sensitive() \
                and self._cloud() is not None:
            self.refresh(quiet=True)

    def refresh(self, quiet: bool = False):
        cloud = self.page.cloud or xc.XiaomiCloud.from_saved()
        if cloud is None:
            self.login()
            return
        self.page.cloud = cloud
        c = self.card.config
        port = int(os.environ.get("EOLE_MIIO_PORT") or 54321)
        self.spinner.set_spinning(True)
        self.refresh_button.set_sensitive(False)
        run_bg(lambda: self.vm.fetch(cloud, c.ip, c.token, c.model, port=port, auto=quiet),
               lambda res, err: self._fetched(res, err, quiet))

    def _fetched(self, res, err, quiet: bool = False):
        from .common import toast
        self.spinner.set_spinning(False)
        self.refresh_button.set_sensitive(True)
        if err is not None:
            if quiet:                            # rien demandé : l'ancienne carte et sa date restent, « Actualiser » le dira
                self._live_refused |= isinstance(err, xc.CloudError) and err.code == "auth"
            elif isinstance(err, xc.CloudError) and err.code == "auth":
                self.page.cloud = None
                xc.XiaomiCloud.forget()
                toast(self, tr("Session Xiaomi expirée : reconnectez-vous"))
                self.login()
            elif isinstance(err, xc.CloudError):
                toast(self, tr("Carte pas reçue ({msg})").format(msg=err.msg or err.code))
            else:
                toast(self, tr("Carte illisible ({msg})").format(msg=str(err)))
            return
        self._live_refused = False
        self._loaded_at = time.monotonic()
        m, path = res
        if not m.rooms and self.map is not None and self.map.rooms:
            if not quiet:
                toast(self, tr("Carte reçue sans pièces : l'ancienne reste affichée"))
            return
        if quiet and (self.zones and self._zones_frame != (m.left, m.top, m.width, m.height) or self.split_line):
            return                               # des zones tracées sur l'ancienne : on ne les efface pas de nous-mêmes
        self.set_map(m, path)
        if not quiet:
            toast(self, tr("Carte à jour, sauvegardée"))

    def logout(self):
        from .common import toast
        xc.XiaomiCloud.forget()
        self.page.cloud = None
        toast(self, tr("Déconnecté du compte Xiaomi (les cartes sauvegardées restent)"))

    def open_backups(self):
        from gi.repository import Gio
        os.makedirs(self.vm.maps_dir(), mode=0o700, exist_ok=True)
        try:
            Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(self.vm.maps_dir()).get_uri(), None)
        except GLib.Error:
            pass
