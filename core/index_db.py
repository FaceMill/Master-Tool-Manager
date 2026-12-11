"""SQLite index of which Fusion files use which tools (Indexer / Locator)."""

import json
import os
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    file_id     TEXT PRIMARY KEY,
    name        TEXT,
    path        TEXT,
    project     TEXT,
    version     INTEGER,
    indexed_at  REAL,
    has_cam     INTEGER
);
CREATE TABLE IF NOT EXISTS usage (
    file_id      TEXT,
    setup        TEXT,
    operation    TEXT,
    number       INTEGER,
    description  TEXT,
    cutter_key   TEXT,
    assembly_key TEXT,
    mtm_id       TEXT
);
CREATE INDEX IF NOT EXISTS usage_file ON usage(file_id);
CREATE INDEX IF NOT EXISTS usage_cutter ON usage(cutter_key);
CREATE INDEX IF NOT EXISTS usage_asm ON usage(assembly_key);
CREATE TABLE IF NOT EXISTS snapshots (
    file_id     TEXT,
    version     INTEGER,
    saved_at    REAL,
    tools       TEXT,
    PRIMARY KEY (file_id, version)
);
"""


class IndexDB:
    def __init__(self, path):
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self):
        self.conn.close()

    def file_version(self, file_id):
        r = self.conn.execute("SELECT version FROM files WHERE file_id=?", (file_id,)).fetchone()
        return None if r is None else r["version"]

    def upsert_file(self, file_id, name, path, project, version, usage_rows, has_cam=True):
        """usage_rows: [{setup, operation, number, description, cutter_key, assembly_key, mtm_id}]"""
        with self.conn:
            self.conn.execute("DELETE FROM usage WHERE file_id=?", (file_id,))
            self.conn.execute(
                "INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?)",
                (file_id, name, path, project, version, time.time(), 1 if has_cam else 0))
            self.conn.executemany(
                "INSERT INTO usage VALUES (?,?,?,?,?,?,?,?)",
                [(file_id, r.get("setup"), r.get("operation"), r.get("number"), r.get("description"),
                  r.get("cutter_key"), r.get("assembly_key"), r.get("mtm_id")) for r in usage_rows])

    def remove_file(self, file_id):
        with self.conn:
            self.conn.execute("DELETE FROM usage WHERE file_id=?", (file_id,))
            self.conn.execute("DELETE FROM files WHERE file_id=?", (file_id,))
            self.conn.execute("DELETE FROM snapshots WHERE file_id=?", (file_id,))

    # Tool-list snapshots per file version. Fusion cannot open an earlier
    # version of a file that is already open (it returns the open document), so
    # version compare reads these instead.
    def save_snapshot(self, file_id, version, tools):
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO snapshots VALUES (?,?,?,?)",
                              (file_id, version, time.time(), json.dumps(tools)))

    def snapshot(self, file_id, version):
        r = self.conn.execute("SELECT tools FROM snapshots WHERE file_id=? AND version=?",
                              (file_id, version)).fetchone()
        return None if r is None else json.loads(r["tools"])

    def has_snapshot(self, file_id, version):
        return self.conn.execute("SELECT 1 FROM snapshots WHERE file_id=? AND version=?",
                                 (file_id, version)).fetchone() is not None

    def is_current(self, file_id, version):
        """True when this file version is fully indexed (with a snapshot if it has CAM)."""
        r = self.conn.execute("SELECT version, has_cam FROM files WHERE file_id=?", (file_id,)).fetchone()
        if r is None or r["version"] != version:
            return False
        return not r["has_cam"] or self.has_snapshot(file_id, version)

    def snapshot_versions(self, file_id):
        return [r["version"] for r in self.conn.execute(
            "SELECT version FROM snapshots WHERE file_id=? ORDER BY version", (file_id,))]

    def where_used(self, assembly_key=None, cutter_key=None, mtm_id=None):
        """Files using a tool, most specific key first. Returns list of dicts."""
        conds, args = [], []
        if mtm_id:
            conds.append("u.mtm_id=?")
            args.append(mtm_id)
        if assembly_key:
            conds.append("u.assembly_key=?")
            args.append(assembly_key)
        elif cutter_key:
            conds.append("u.cutter_key=?")
            args.append(cutter_key)
        if not conds:
            return []
        sql = ("SELECT f.file_id, f.name, f.path, f.project, f.version, "
               "GROUP_CONCAT(DISTINCT u.setup) AS setups, COUNT(*) AS ops, "
               "GROUP_CONCAT(DISTINCT u.number) AS numbers "
               "FROM usage u JOIN files f ON f.file_id=u.file_id WHERE (" + " OR ".join(conds) + ") "
               "GROUP BY f.file_id ORDER BY f.project, f.path, f.name")
        return [dict(r) for r in self.conn.execute(sql, args)]

    def usage_counts(self):
        """{assembly_key: number of files using it}"""
        rows = self.conn.execute(
            "SELECT assembly_key, COUNT(DISTINCT file_id) AS n FROM usage GROUP BY assembly_key")
        return {r["assembly_key"]: r["n"] for r in rows}

    def stats(self):
        f = self.conn.execute("SELECT COUNT(*) AS n, MAX(indexed_at) AS t FROM files").fetchone()
        u = self.conn.execute("SELECT COUNT(DISTINCT assembly_key) AS n FROM usage").fetchone()
        return {"files": f["n"], "last_indexed": f["t"], "tools": u["n"]}
