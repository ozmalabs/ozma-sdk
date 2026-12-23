"""Private, application-independent program settings."""


class LayoutSettings:
    """Persist a principal's layout preference in a supplied SQLite database."""

    _LAYOUTS = frozenset(("native", "office", "docs"))

    def __init__(self, db, principal_for_session, authorize):
        self.db = db
        self.principal_for_session = principal_for_session
        self.authorize = authorize
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS program_layout_settings (
                principal TEXT PRIMARY KEY,
                layout TEXT NOT NULL CHECK (layout IN ('native', 'office', 'docs')),
                version INTEGER NOT NULL CHECK (version >= 1)
            )"""
        )

    def _actor(self, session, action):
        actor = self.principal_for_session(session)
        if (
            type(actor) != str
            or not actor.strip()
            or len(actor) > 256
            or self.authorize(actor, action) is not True
        ):
            raise PermissionError("not authorized")
        return actor

    def read(self, session):
        actor = self._actor(session, "read")
        row = self.db.execute(
            "SELECT layout, version FROM program_layout_settings WHERE principal = ?",
            (actor,),
        ).fetchone()
        if row is None:
            return {"layout": "native", "version": 0}
        return {"layout": row[0], "version": row[1]}

    def write(self, session, layout, expected_version):
        actor = self._actor(session, "write")
        if type(layout) != str or layout not in self._LAYOUTS:
            raise ValueError("unsupported layout")
        if type(expected_version) is not int or not 0 <= expected_version < 2**63 - 1:
            raise ValueError("expected_version must be a non-negative integer")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if expected_version == 0:
                cursor = self.db.execute(
                    "INSERT OR IGNORE INTO program_layout_settings(principal, layout, version) VALUES (?, ?, 1)",
                    (actor, layout),
                )
            else:
                cursor = self.db.execute(
                    "UPDATE program_layout_settings SET layout = ?, version = version + 1 WHERE principal = ? AND version = ?",
                    (layout, actor, expected_version),
                )
            if cursor.rowcount != 1:
                self.db.rollback()
                raise ValueError("stale settings version")
            row = self.db.execute(
                "SELECT layout, version FROM program_layout_settings WHERE principal = ?",
                (actor,),
            ).fetchone()
            self.db.commit()
            return {"layout": row[0], "version": row[1]}
        except BaseException:
            self.db.rollback()
            raise
