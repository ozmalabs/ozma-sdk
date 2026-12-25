"""Native retained scene widgets for GTK4 and Qt5."""

import time
from collections import OrderedDict

from .temporal import Timeline, validate_timeline
from .scene import validate_scene, Sequence
from copy import deepcopy


class NativeScene:
    """Display and update an already validated ``org.ozma.scene/1`` scene."""

    def __init__(self, toolkit, scene):
        if toolkit not in ("gtk4", "qt5"):
            raise ValueError("toolkit must be 'gtk4' or 'qt5'")
        if not isinstance(scene, dict) or scene.get("schema") != "org.ozma.scene/1":
            raise ValueError("unsupported scene")
        scene = validate_scene(scene)
        self.toolkit, self.scene = toolkit, scene
        self.nodes = {node["id"]: node for node in scene["nodes"]}
        self.children = {None: []}
        for n in self.nodes.values():
            self.children.setdefault(n["parent"], []).append(n)
        self._generation = 0
        self._raster_cache = OrderedDict()
        self._cache_bytes = 0
        self._cache_hits = 0
        self._timer = None
        self._load_toolkit()
        self.root = self._make_root()

    def cache_stats(self):
        """Return raster cache counters for this view."""
        return {
            "hits": self._cache_hits,
            "entries": len(self._raster_cache),
            "bytes": self._cache_bytes,
        }

    def _cached_raster(self, key, make):
        value = self._raster_cache.get(key)
        if value is not None:
            self._cache_hits += 1
            self._raster_cache.move_to_end(key)
            return value[0]
        value, size = make()
        if size <= 4 * 1024 * 1024:
            while self._raster_cache and self._cache_bytes + size > 4 * 1024 * 1024:
                _, (_, old_size) = self._raster_cache.popitem(last=False)
                self._cache_bytes -= old_size
            self._raster_cache[key] = (value, size)
            self._cache_bytes += size
        return value

    def _load_toolkit(self):
        if self.toolkit == "gtk4":
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import GLib, Gtk

            self._gtk, self._glib = Gtk, GLib
        else:
            from PyQt5 import QtCore, QtGui, QtWidgets

            self._app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
            self._qt, self._qtcore, self._qtgui = QtWidgets, QtCore, QtGui

    def _make_root(self):
        if self.toolkit == "gtk4":
            root = self._gtk.DrawingArea()
            root.set_content_width(self.scene["width"])
            root.set_content_height(self.scene["height"])
            root.set_draw_func(self._draw_gtk)
            return root

        class Canvas(self._qt.QWidget):
            def paintEvent(widget, event):
                self._paint_qt(event)

        root = Canvas()
        root.setFixedSize(self.scene["width"], self.scene["height"])
        return root

    def _ordered(self):
        return self.children[None]

    def _draw_gtk(self, area, cr, width, height, data=None):
        for node in self._ordered():
            self._paint_node(cr, node, 1)

    def _paint_node(self, cr, node, alpha):
        alpha *= node["opacity"]
        cr.save()
        cr.translate(node["x"], node["y"])
        cr.rotate(node.get("rotation", 0) * 3.141592653589793 / 180)
        scale = node.get("scale", 1)
        cr.scale(scale, scale)
        cr.set_source_rgba(*self._rgba(node.get("color", "#000000")), alpha)
        if node["kind"] == "text":

            def glyphs():
                import cairo

                ctx = cairo.Context(
                    cairo.RecordingSurface(cairo.CONTENT_COLOR_ALPHA, None)
                )
                ctx.move_to(0, 0)
                ctx.text_path(node["text"])
                path = ctx.copy_path()
                return path, max(64, sum(64 for _ in path))

            path = self._cached_raster(("glyphs", node["text"]), glyphs)
            cr.save()
            cr.translate(0, node["height"])
            cr.append_path(path)
            cr.fill()
            cr.restore()
        elif (
            node["kind"] in ("rect", "ellipse")
            and node.get("scale", 1) == 1
            and node.get("rotation", 0) == 0
            and node["width"] > 0
            and node["height"] > 0
            and node["width"] * node["height"] * 4 <= 4 * 1024 * 1024
        ):
            key = (
                "gtk",
                node["kind"],
                node["width"],
                node["height"],
                node.get("color", "#000000"),
            )

            def create():
                import cairo

                w, h = int(node["width"]), int(node["height"])
                surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
                ctx = cairo.Context(surface)
                ctx.set_source_rgba(*self._rgba(node.get("color", "#000000")), 1)
                if node["kind"] == "ellipse":
                    ctx.save()
                    ctx.translate(w / 2, h / 2)
                    ctx.scale(w / 2, h / 2)
                    ctx.arc(0, 0, 1, 0, 2 * 3.141592653589793)
                    ctx.restore()
                else:
                    ctx.rectangle(0, 0, w, h)
                ctx.fill()
                return surface, w * h * 4

            raster = self._cached_raster(key, create)
            cr.set_source_surface(raster, 0, 0)
            cr.paint_with_alpha(alpha)
        elif node["kind"] == "ellipse":
            cr.save()
            cr.translate(node["width"] / 2, node["height"] / 2)
            cr.scale(node["width"] / 2, node["height"] / 2)
            cr.arc(0, 0, 1, 0, 2 * 3.141592653589793)
            cr.restore()
            cr.fill()
        else:
            cr.rectangle(0, 0, node["width"], node["height"])
            cr.fill()
        for child in self.children.get(node["id"], []):
            self._paint_node(cr, child, alpha)
        cr.restore()

    @staticmethod
    def _rgba(color):
        color = color.lstrip("#")
        return tuple(int(color[i : i + 2], 16) / 255 for i in (0, 2, 4))

    def _paint_qt(self, event):
        painter = self._qtgui.QPainter(self.root)
        try:

            def draw(node, alpha):
                alpha *= node["opacity"]
                painter.save()
                painter.translate(node["x"], node["y"])
                painter.rotate(node.get("rotation", 0))
                painter.scale(node.get("scale", 1), node.get("scale", 1))
                color = self._qtgui.QColor(node.get("color", "#000000"))
                color.setAlphaF(alpha)
                painter.setBrush(color)
                painter.setPen(color)
                rect = self._qtcore.QRectF(0, 0, node["width"], node["height"])
                if node["kind"] == "text":
                    text_key = ("qt-text", node.get("text", ""), color.name())

                    def make_text():
                        static = self._qtgui.QStaticText(node.get("text", ""))
                        static.setTextFormat(self._qtcore.Qt.PlainText)
                        return static, max(1, len(node.get("text", "")) * 16)

                    static = self._cached_raster(text_key, make_text)
                    painter.drawStaticText(
                        0, node["height"] - painter.fontMetrics().ascent(), static
                    )
                elif (
                    node["kind"] in ("rect", "ellipse")
                    and node.get("scale", 1) == 1
                    and node.get("rotation", 0) == 0
                    and node["width"] > 0
                    and node["height"] > 0
                    and node["width"] * node["height"] * 4 <= 4 * 1024 * 1024
                ):
                    key = (
                        "qt",
                        node["kind"],
                        node["width"],
                        node["height"],
                        color.name(),
                    )

                    def create():
                        w, h = int(node["width"]), int(node["height"])
                        pix = self._qtgui.QPixmap(w, h)
                        pix.fill(self._qtgui.QColor(0, 0, 0, 0))
                        p = self._qtgui.QPainter(pix)
                        p.setPen(self._qtcore.Qt.NoPen)
                        p.setBrush(self._qtgui.QColor(node["color"]))
                        r = self._qtcore.QRectF(0, 0, w, h)
                        p.drawEllipse(r) if node["kind"] == "ellipse" else p.drawRect(r)
                        p.end()
                        return pix, w * h * 4

                    pix = self._cached_raster(key, create)
                    painter.setOpacity(alpha)
                    painter.drawPixmap(0, 0, pix)
                    painter.setOpacity(1)
                elif node["kind"] == "ellipse":
                    painter.drawEllipse(rect)
                else:
                    painter.drawRect(rect)
                for child in self.children.get(node["id"], []):
                    draw(child, alpha)
                painter.restore()

            for node in self._ordered():
                draw(node, 1)
        finally:
            painter.end()

    def apply(self, changes):
        for target, props in changes.items():
            if target not in self.nodes:
                raise ValueError("unknown node")
            validate_timeline(
                dict(
                    schema="org.ozma.temporal/1",
                    durationMs=1,
                    easing="linear",
                    tracks=[
                        {"target": target, "property": k, "from": v, "to": v}
                        for k, v in props.items()
                    ],
                )
            )
        dirty = False
        for target, props in changes.items():
            node = self.nodes[target]
            if any(node[k] != v for k, v in props.items()):
                node.update(props)
                dirty = True
        if dirty:
            if self.toolkit == "gtk4":
                self.root.queue_draw()
            else:
                self.root.update()
        return {
            key: {
                prop: self.nodes[key][prop]
                for prop in properties
                if prop in self.nodes[key]
            }
            for key, properties in changes.items()
            if key in self.nodes
        }

    def retarget(self, spec, reduced_motion=False):
        spec = deepcopy(spec)
        for track in spec["tracks"]:
            track["from"] = self.nodes[track["target"]][track["property"]]
        self.play(spec, reduced_motion)

    def play(self, spec, reduced_motion=False, *, fps=60):
        if type(fps) != int or not 1 <= fps <= 240:
            raise ValueError("invalid frame rate")
        timeline = (
            Sequence(self.scene, spec)
            if type(spec) == list
            else Timeline(spec, self.nodes)
        )
        duration = (
            timeline.duration
            if isinstance(timeline, Sequence)
            else timeline.spec["durationMs"]
        )
        self.stop()
        generation = self._generation
        started = time.monotonic()
        if reduced_motion:
            self.apply(timeline.changes(0, reduced_motion=True))
            return

        def tick():
            if generation != self._generation:
                return False
            elapsed = (time.monotonic() - started) * 1000
            self.apply(timeline.changes(elapsed))
            if elapsed >= duration and self.toolkit == "gtk4":
                self._timer = None
            return elapsed < duration

        self.apply(timeline.changes(0))
        interval = round(1000 / fps)
        if self.toolkit == "gtk4":
            self._timer = self._glib.timeout_add(interval, tick)
        else:
            timer = self._qtcore.QTimer(self.root)
            timer.setInterval(interval)
            timer.timeout.connect(lambda: timer.stop() if not tick() else None)
            self._timer = timer
            timer.start()

    def stop(self):
        self._generation += 1
        if self._timer is not None:
            if self.toolkit == "gtk4":
                self._glib.source_remove(self._timer)
            else:
                self._timer.stop()
                self._timer.deleteLater()
            self._timer = None
