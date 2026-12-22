"""Explicit local handoff for named, non-password single-line drafts.

Keep this state in the trusted UI process. It is never embedded in intent or deltas.
"""

from .widget_intent import PROFILE, validate_records

import json
import os
import sqlite3
import stat


class Drafts:
    def __init__(self, records, allowed):
        records = validate_records(records)
        self.revision = records["application"]["revision"]
        self.app_id = records["application"]["app_id"]
        self.allowed = frozenset(allowed)
        nodes = records["intent"]["extensions"][PROFILE]["nodes"]
        if not self.allowed <= {
            n["id"]
            for n in nodes
            if n["role"] == "text-input"
            and n["visible"]
            and n["enabled"]
            and not n["id"].startswith("widget-")
        }:
            raise ValueError("explicit visible entry IDs required")
        self.values = {}

    def capture(self, records, widgets):
        self._check(records, widgets)
        values = {}
        for key, w in widgets.items():
            if hasattr(w, "get_visibility"):
                text = w.get_text()
                bounds = w.get_selection_bounds() or (w.get_position(),) * 2
                focus = w.get_root().get_focus() if w.get_root() else None
                focused = bool(focus and (focus == w or focus.is_ancestor(w)))
            else:
                text = w.text()
                focused = w.hasFocus()

                def point(n):
                    return len(text.encode("utf-16-le")[: 2 * n].decode("utf-16-le"))

                start = point(
                    w.selectionStart() if w.hasSelectedText() else w.cursorPosition()
                )
                bounds = (start, start + len(w.selectedText()))
            if len(text) > 65536:
                raise ValueError("draft too large")
            values[key] = (text, *bounds, focused)
        self.values = values

    def _check(self, records, widgets):
        if (
            validate_records(records)["application"]["revision"] != self.revision
            or widgets.keys() != self.allowed
        ):
            raise ValueError("stale draft scope")
        for key, w in widgets.items():
            if hasattr(w, "get_visibility"):
                if (
                    w.get_name() != key
                    or not w.get_visibility()
                    or not w.is_sensitive()
                    or not w.get_visible()
                ):
                    raise PermissionError("private or inactive field")
            elif (
                w.objectName() != key
                or w.echoMode() != w.Normal
                or not w.isEnabled()
                or not w.isVisible()
            ):
                raise PermissionError("private or inactive field")

    def restore(self, records, widgets):
        self._check(records, widgets)
        if self.values.keys() != self.allowed:
            raise ValueError("no matching drafts")
        for key, w in widgets.items():
            gtk = hasattr(w, "get_visibility")
            text = self.values[key][0]
            if gtk:
                if len(text) > (w.get_max_length() or 65535):
                    raise ValueError("draft too long")
            elif len(text.encode("utf-16-le")) // 2 > w.maxLength():
                raise ValueError("draft too long")
            existing = w.get_text() if gtk else w.text()
            if existing and existing != self.values[key][0]:
                raise ValueError("conflicting draft")
        for key, w in widgets.items():
            text, start, end, focused = self.values[key]
            if hasattr(w, "get_visibility"):
                w.set_text(text)
                if focused:
                    w.grab_focus()
                w.select_region(start, end)
            else:

                def units(n):
                    return len(text[:n].encode("utf-16-le")) // 2

                w.setText(text)
                if focused:
                    w.setFocus()
                w.setSelection(units(start), units(end) - units(start))
            if (w.get_text() if hasattr(w, "get_visibility") else w.text()) != text:
                raise ValueError("destination truncated draft")
        self.values.clear()


class DraftStore:
    """Opt-in SQLite persistence for drafts in a trusted local directory.

    SQLite consistency is not encryption; draft text is stored in plaintext.
    """

    def __init__(self, path, principal, app_id):
        self.path = os.fspath(path)
        self.app_id = app_id
        if (
            not isinstance(principal, str)
            or not principal
            or not isinstance(app_id, str)
            or not app_id
        ):
            raise ValueError("principal and app_id must be non-empty strings")
        self.scope = json.dumps(
            [principal, app_id], ensure_ascii=False, separators=(",", ":")
        )
        fd = os.open(
            self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600
        )
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or info.st_nlink != 1
                or info.st_mode & 0o077
            ):
                raise PermissionError("store must be an owner-owned regular file")
        finally:
            os.close(fd)
        self._db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=DELETE")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS drafts(scope TEXT PRIMARY KEY, version INTEGER NOT NULL, payload TEXT)"
        )

    @staticmethod
    def _navigation(value):
        if value is None:
            return None
        if (
            not isinstance(value, (list, tuple))
            or len(value) > 64
            or any(
                not isinstance(x, str)
                or not x
                or len(x) > 128
                or not x.isascii()
                or any(not (c.isalnum() or c in "._:-") for c in x)
                for x in value
            )
        ):
            raise ValueError("navigation must contain bounded stable IDs")
        return list(value)

    def _version(self):
        row = self._db.execute(
            "SELECT version FROM drafts WHERE scope=?", (self.scope,)
        ).fetchone()
        return row[0] if row else 0

    def save(self, drafts, expected_version, navigation):
        if (
            not isinstance(drafts, Drafts)
            or type(expected_version) is not int
            or expected_version < 0
        ):
            raise ValueError("invalid drafts or expected version")
        nav = self._navigation(navigation)
        if drafts.app_id != self.app_id:
            raise PermissionError("wrong application")
        if drafts.values.keys() != drafts.allowed:
            raise ValueError("draft set does not match allowed names")
        payload = json.dumps(
            {
                "revision": drafts.revision,
                "allowed": sorted(drafts.allowed),
                "values": drafts.values,
                "navigation": nav,
            },
            separators=(",", ":"),
        )
        self._db.execute("BEGIN IMMEDIATE")
        try:
            current = self._version()
            if current != expected_version:
                raise ValueError("draft store version conflict")
            existing = self._db.execute(
                "SELECT payload FROM drafts WHERE scope=?", (self.scope,)
            ).fetchone()
            if existing and existing[0]:
                old = json.loads(existing[0])
                if old["revision"] != drafts.revision or old["allowed"] != sorted(
                    drafts.allowed
                ):
                    raise PermissionError("preserve previous draft scope")
            version = current + 1
            self._db.execute(
                "INSERT INTO drafts VALUES(?,?,?) ON CONFLICT(scope) DO UPDATE SET version=excluded.version,payload=excluded.payload",
                (self.scope, version, payload),
            )
            self._db.execute("COMMIT")
            return version
        except BaseException:
            self._db.execute("ROLLBACK")
            raise

    def load(self, drafts):
        if not isinstance(drafts, Drafts):
            raise TypeError("drafts must be Drafts")
        if drafts.app_id != self.app_id:
            raise PermissionError("wrong application")
        row = self._db.execute(
            "SELECT version,payload FROM drafts WHERE scope=?", (self.scope,)
        ).fetchone()
        if not row or row[1] is None:
            return (row[0] if row else 0), None
        data = json.loads(row[1])
        if data.get("revision") != drafts.revision or data.get("allowed") != sorted(
            drafts.allowed
        ):
            raise PermissionError("draft scope mismatch")
        values = data.get("values")
        if not isinstance(values, dict) or set(values) != drafts.allowed:
            raise ValueError("invalid stored draft set")
        for value in values.values():
            if (
                not isinstance(value, list)
                or len(value) != 4
                or not isinstance(value[0], str)
                or len(value[0]) > 65536
                or any(type(x) is not int or x < 0 for x in value[1:3])
                or not value[1] <= value[2] <= len(value[0])
                or type(value[3]) is not bool
            ):
                raise ValueError("invalid stored draft value")
        drafts.values = {k: tuple(v) for k, v in values.items()}
        return row[0], self._navigation(data.get("navigation"))

    def clear(self, expected_version):
        if type(expected_version) is not int or expected_version < 0:
            raise ValueError("invalid expected version")
        self._db.execute("BEGIN IMMEDIATE")
        try:
            current = self._version()
            if current != expected_version:
                raise ValueError("draft store version conflict")
            version = current + 1
            self._db.execute(
                "INSERT INTO drafts VALUES(?,?,NULL) ON CONFLICT(scope) DO UPDATE SET version=excluded.version,payload=NULL",
                (self.scope, version),
            )
            self._db.execute("COMMIT")
            return version
        except BaseException:
            self._db.execute("ROLLBACK")
            raise

    def close(self):
        self._db.close()
