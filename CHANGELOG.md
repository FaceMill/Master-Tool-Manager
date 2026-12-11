# Changelog

## 0.1.0 (2026-12-11)
First public release.

- Machines with a loaded-tools library, pocket count, Permanent/Job status and a per-machine
  H/D offset rule (H = D = T, fixed offset from T, independent, copy from loaded library).
- Reconcile a job against a machine, with a load/unload plan.
- Numbering: conflict detection, renumbering a document to the machine in program order,
  closing gaps in a library.
- Sync in both directions between documents and libraries, keeping presets by name.
- Duplicate detection and merging; tool replacement for chosen setups.
- Compare between documents, libraries, JSON files and earlier document versions.
- Where-used index of chosen projects, updated on save; version snapshots.
- Revert for document changes; JSON backups before every library change.
