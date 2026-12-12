# Changelog

## Unreleased
Simpler palette. No features removed.

- Four tabs instead of nine: **Job**, **Machine**, **Tools** and **Where used**, plus a ⚙
  button for Settings.
- New **Job** tab joins Reconcile, document Numbering and Sync into one checklist. It runs
  on its own when opened, after each change and when the document changes.
- **Tools** groups Duplicates, Replace, Compare and library renumbering.
- The palette opens on Job when a CAM document and a machine are ready, and on a welcome +
  add-machine form the first time.
- Settings: rarely used options moved under *Advanced*.
- The Revert and out-of-date banners sit under the tabs instead of covering the page.
- "Refresh libraries" moved next to the library choice in the machine form.
- Library reads are reused for previews for up to a minute; Cloud libraries took 1-9 s to
  read each time. Anything that writes still reads fresh, and the add-in's own library
  writes clear the cached copy. **↻ Re-check** on the Job tab clears it too.
- A slow reply no longer draws over a tab you have since switched to.
- Fixed: merging duplicates failed with "Document already contains tool" when a merged
  copy wasn't used by any operation.
- Fixed: a stray "null" on the Duplicates panel.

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
