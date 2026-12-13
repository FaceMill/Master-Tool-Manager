# Changelog

## Unreleased
Simpler palette. No features removed.

- Four tabs instead of nine: **Job**, **Machine**, **Tools** and **Where used**, plus a ⚙
  button for Settings.
- New **Job** tab: one table of the job's tools, each with an action dropdown (use the
  machine's version, update or add to the machine library, or renumber only), and one
  **Apply** for everything. Syncing keeps T-numbers matched to pockets, so no separate
  renumbering step. Dropdowns start on *Leave as is*; **Use suggestions** fills in the usual
  choices. Document changes undo with one Revert; the library is backed up first.
- **Tools** groups Duplicates, Replace, Compare and library renumbering.
- The palette opens on Job when a CAM document and a machine are ready, and on a welcome +
  add-machine form the first time.
- Settings: rarely used options moved under *Advanced*.
- The Revert and out-of-date banners sit under the tabs instead of covering the page.
- "Refresh libraries" moved next to the library choice in the machine form.
- The Job and Machine tabs reuse a library read for up to a minute; Cloud libraries took
  1-9 s to read each time. Anything that writes reads fresh, and Apply is refused if the
  fresh read would change what an option said. Tools-tab previews, whose results drive
  library writes, always read fresh. **↻ Re-check** on the Job tab clears the cache.
- A slow reply no longer draws over a tab you have since switched to.
- Fixed: merging duplicates failed with "Document already contains tool" when a merged
  copy wasn't used by any operation.
- Fixed: a stray "null" on the Duplicates panel.
- Job tab lists tools that no operation uses, with **Remove from job**, and a **Select all
  unused** button to clear them out in one Apply (Revert brings them back).
- Fixed: replacing a tool with a library tool (Sync to document, Replace, the Job tab's "Use
  the machine's version") gave every operation its own copy of the new tool. It is now added
  to the document once and shared.
- Fixed: presets were sometimes not restored by Revert, or setting one gave the operation a
  new copy of its tool. The preset is now taken from the tool being assigned.
- Job tab: every tool offers **Put in machine library as T*n*** at the job's own number,
  even if that overwrites the pocket. The same tool in another pocket is moved, and the tool
  it overwrites goes to the unloaded library.
- Optional **unloaded (standard) tools library** per machine. Its T-numbers are home
  pockets. The Machine tab can **Unload** a tool into it and **Load** one back. The Job tab
  recognises standard tools and offers **Load standard tool as T*n*** (home pocket if free),
  plus **Add to unloaded library**.
- Job tab: **Add to machine library in a pocket you choose…** and **Load standard tool into
  a pocket you choose…** add a second dropdown listing the machine's empty pockets. Apply is
  refused if the pocket is no longer empty, or if two tools pick the same pocket.
- Setups on different machines: each machine can be linked to the Fusion machine its
  setups use. The Job tab has a machine picker, labels each setup with its machine, and
  ticks only the chosen machine's setups. Renumbering a tool that setups on another
  machine also use first gives those setups their own copy at the old number; **Use the
  machine's version** moves only the ticked setups. Tools → Duplicates leaves copies used
  on different machines with different numbers unticked.
- Job tab layout: short dropdown labels, with the full effect of the chosen option under
  it (in red for ⚠ risky options); tools with nothing to do are folded away; Apply asks to
  confirm library writes and risky changes; results stay under the tabs until closed
  instead of disappearing after a few seconds.
- Slow library reads and writes show how long they have been running. Unload is styled as
  a warning action, and changing a pocket's Permanent/Job status confirms it.
- Options that overwrite, move or unload a Permanent tool are labelled PERMANENT and never
  picked by Use suggestions.
- From a third review, of chosen actions, Where used and the machine form:
  - Fixed: every Cloud library was listed twice in library dropdowns (Fusion reports it under
    Cloud and Network/Cloud with the same address).
  - **Where used (*n*)** on the Machine tab counts as Where used does: when no file has the
    same holder and stick-out, it counts files with the same cutter. It said (0) for a tool
    Where used then found.
  - **Use suggestions** sets every row: its suggestion, or *Leave as is*. It used to keep
    earlier picks on rows without a suggestion.
  - The Job tab opens the setups list when none is ticked, since its message says to tick one.
  - Machine form: Pockets starts empty for a new machine and is filled from the chosen Fusion
    machine; the per-machine **Use …** buttons are replaced by one for the chosen machine.
  - Where used lists setups and T-numbers with spaces after the commas.
- From a second review with real data:
  - Fixed: Compare printed "null" under an empty section (e.g. *Identical (0)*).
  - Job tab: a job tool numbered into a pocket that holds another tool says so on its row
    ("T2 in the machine holds …") instead of only in the folded number problems; "unload
    first" lists pocket numbers, with the names on hover; a new number above the pocket
    count says *(above pocket count)* and is never suggested; the machine's tool is named
    only when its name differs; the Action dropdowns are one width.
  - Machine tab: when tools sit above the pocket count and there's no unloaded library, the
    note says where to choose one (there's no Unload without it).
  - Replace a tool: the new tool starts unchosen and can't be the tool replaced; the setups
    that use the tool start ticked; the stick-out is labelled.
  - Renumber library starts on the machine's library. Compare's Where used buttons stay on
    one line.
- Layout, from a review at the palette's real width:
  - Machine tab: the pocket tables fit the palette (the Unload button was cut off), each
    tool shown on one cell with its diameter, stick-out and holder; the file count moved
    onto **Where used (*n*)**; empty pockets show as ranges; no scroll box inside the page.
  - Job tab: **Use suggestions** and **Select all unused** sit above the Action column
    (Select all unused only when there are unused tools); the pocket count has its own
    line; setups left out are grouped by machine; a linked machine's setup summary doesn't
    repeat its name; the folded and main tables line up.
  - Job tab number problems leave out what the rows already show. "T36 here is X, but the
    machine has X in T36" now says "a different X" when the names match.
  - Holders that share a name but differ in shape say "same name, different holder shape".
  - A tab that fails to load shows the error and a **Retry** button instead of staying on
    "Loading…".
- Fixed: a tool added to the document could be taken for another one. Fusion doesn't
  always add a tool at the end of the document's list, and operations being moved to the
  new tool could go to a different tool (seen in Fusion when copying a spot drill: its
  operations landed on an end mill). The new tool is now found by its ID. Affects Replace,
  Sync to document, and the Job tab's "Use the machine's version".
- Fixed: when the machine's version of a tool had the same internal ID as the job's (the
  job's tool was first copied from that library), Revert kept the machine's version and the
  job's own presets were lost. The machine's copy now gets an ID of its own. "Use the
  machine's version" also names any presets the machine's version lacks.
- Two job tools can take the same machine tool ("Use the machine's version") in one Apply;
  they share one document copy.
- Load is refused, and Load standard tool isn't offered, when every pocket is full. Two
  standard tools with the same home pocket are given different pockets.
- A tool overwritten by "Put in machine library" is copied to the unloaded library from a
  standalone copy, not from the library being rewritten. Without an unloaded library the
  option says the tool is removed (it stays in the backup).
- If the document part of an Apply fails, the toast still reports the library changes
  already made and their backups.
- Replacing a tool only in setups that don't use it no longer adds an unused copy.
- Fusion gives an operation its own copy of its tool when it is set to some presets (seen
  with a drilling preset). Apply and Revert now remove the tool entry this leaves unused.
- Job tab: two choices aimed at the same pocket or library tool are refused before anything
  is written.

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
