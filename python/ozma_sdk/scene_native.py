"""Native retained scene widgets for GTK4 and Qt5."""

import time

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
        self._timer = None
        self._load_toolkit()
        self.root = self._make_root()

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
            cr.move_to(0, node["height"])
            cr.show_text(node.get("text", ""))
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
                    painter.drawText(0, node["height"], node["text"])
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
