"""Add-in settings stored as JSON in the user's app-data folder."""

import copy
import json
import os
import sys
import uuid

DEFAULTS = {
    "version": 1,
    "active_machine": None,
    # [{"id", "name", "library_url", "unloaded_library_url" (optional: standard tools not
    #   loaded; their T-number is their home pocket), "fusion_machine" (optional: the
    #   Fusion machine, "vendor model", whose setups this machine runs), "pockets", "offsets",
    #   "status": {"<T>": "permanent"|"job"}}]
    "machines": [],
    "match": {
        "match_assembly": True,
        "stickout_tol": 0.05,
        "use_description": True,
        "compare_numbers": True,
    },
    "renumber": {"offsets_follow": True},
    "index": {"projects": []},   # [{"id", "name"}] chosen hub projects
}


def app_data_dir(name="MasterToolManager"):
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    elif os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.path.expanduser("~/.config")
    return os.path.join(base, name)


def _merge(base, extra):
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Settings:
    def __init__(self, folder=None):
        self.folder = folder or app_data_dir()
        os.makedirs(self.folder, exist_ok=True)
        self.path = os.path.join(self.folder, "settings.json")
        self.data = copy.deepcopy(DEFAULTS)
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    self.data = _merge(DEFAULTS, json.load(f))
            except (OSError, ValueError):
                pass

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2)
        os.replace(tmp, self.path)

    # --- machines -------------------------------------------------------
    def machine(self, machine_id=None):
        mid = machine_id or self.data.get("active_machine")
        for m in self.data["machines"]:
            if m["id"] == mid:
                return m
        return self.data["machines"][0] if self.data["machines"] else None

    def upsert_machine(self, m):
        m = dict(m)
        m.setdefault("id", uuid.uuid4().hex[:8])
        m.setdefault("status", {})
        for i, old in enumerate(self.data["machines"]):
            if old["id"] == m["id"]:
                self.data["machines"][i] = _merge(old, m)
                break
        else:
            self.data["machines"].append(m)
        if not self.data.get("active_machine"):
            self.data["active_machine"] = m["id"]
        self.save()
        return m

    def delete_machine(self, machine_id):
        self.data["machines"] = [m for m in self.data["machines"] if m["id"] != machine_id]
        if self.data.get("active_machine") == machine_id:
            self.data["active_machine"] = self.data["machines"][0]["id"] if self.data["machines"] else None
        self.save()

    @property
    def backups_dir(self):
        p = os.path.join(self.folder, "backups")
        os.makedirs(p, exist_ok=True)
        return p

    @property
    def index_path(self):
        return os.path.join(self.folder, "tool_index.sqlite")
