# Master Tool Manager: User Guide

Master Tool Manager is an add-in for Autodesk Fusion's Manufacture workspace. It keeps a
record of the tools **loaded in each of your machines**, and helps you keep CAM documents
and tool libraries consistent with it. It handles T-numbers, duplicate tools, tool
replacements, and updates in both directions between documents and libraries.

This guide covers installation, setting up a machine, everyday use, and what to do when
something goes wrong.

---

## Contents
1. [Install](#1-install)
2. [Key ideas](#2-key-ideas)
3. [Set up a machine](#3-set-up-a-machine)
4. [Everyday workflow: getting a job ready for a machine](#4-everyday-workflow-getting-a-job-ready-for-a-machine)
5. [The palette in detail](#5-the-palette-in-detail)
6. [Offset (H/D) rules](#6-offset-hd-rules)
7. [Undoing changes: Revert and backups](#7-undoing-changes-revert-and-backups)
8. [Where used and indexing](#8-where-used-and-indexing)
9. [Settings](#9-settings)
10. [Where your data is stored](#10-where-your-data-is-stored)
11. [Troubleshooting](#11-troubleshooting)
12. [FAQ](#12-faq)

---

## 1. Install

You need Autodesk Fusion from **April 2026 or later**, on Windows or macOS.

1. Download the add-in: on the GitHub page click **Code → Download ZIP** and unzip it, or
   clone the repository.
2. **Name the folder exactly `Master Tool Manager`.** Fusion only loads an add-in whose
   folder name matches its `.py` and `.manifest` files. A downloaded ZIP or a clone is
   often named `master-tool-manager-main` or similar, so rename it.
3. In Fusion, open **Utilities → Add-Ins → Scripts and Add-Ins**.
4. On the **Add-Ins** tab, click the **+** icon and choose the `Master Tool Manager` folder.
5. Select it and click **Run**. Tick **Run on Startup** to load it every time Fusion starts.
6. Switch to the **Manufacture** workspace and click **Manage → Tool Manager**. A palette
   opens, docked on the right.

To update later, replace the folder's contents with the new version, then **Stop** and
**Run** the add-in, or restart Fusion.

---

## 2. Key ideas

**The loaded-tools library.** For each machine you keep one ordinary Fusion tool library
that lists exactly what is in that machine's tool changer, for example *"VF2 – Loaded"*.
In this library a tool's **T-number is its pocket**. It is a normal Fusion library, so you
can still open and edit it in Fusion's own Tool Library dialog. Use a **Cloud** library if
other people or computers need to see it.

**Same tool or not.** Fusion gives every copy of a tool its own internal ID, so the add-in
decides whether two tools are the same by comparing them:
1. Its own ID, which it stores on tools it has handled.
2. The cutter's geometry: type, diameter, flutes, lengths, radius, angles.
3. Product ID and vendor.
4. Description, as a last resort (this can be turned off).

Two tools count as **the same physical tool** only when the cutter, the **holder** and the
**length below holder** (stick-out) all match. A 6 mm end mill in a shrink-fit holder is
not the same as one in an ER collet, because the machine needs different offsets.

**Numbering rule.** A tool that is already in the machine keeps its pocket number. Any
other tool gets the **next free number** that isn't used in the machine, in the order the
program first uses the tools. There are no reserved number ranges.

**Permanent and Job tools.** Each pocket is marked as either:
- **Permanent**: stays in the machine, such as a face mill or spot drill.
- **Job**: can be swapped out. When a job needs room, the load plan suggests unloading
  Job tools first, least used first.

---

## 3. Set up a machine

1. **Create the loaded-tools library** in Fusion's Tool Library (Manufacture → Manage →
   Tool Library). Make a new Local or Cloud library and add the tools currently in the
   machine, each with its pocket as the T-number. A quick way to start is to copy tools
   from an existing library or from a job that has just run.
2. Open the Tool Manager palette. The first time, it opens on the **Machine** tab with the
   add-machine form. Later, use **Add machine** on the Machine tab.
3. Fill in:
   - **Name**: for example *Haas VF2*.
   - **Loaded-tools library**: choose the library from step 1. Read-only libraries, such
     as Fusion's samples, aren't listed. If you've just created it, click **↻ Refresh list**.
   - **Pockets**: the size of the tool changer. If the open document's setup has a machine
     with a tool count, a **Use …** button fills it in for you.
   - **Offsets (H/D)**: how this machine numbers length and diameter offsets. See
     [section 6](#6-offset-hd-rules).
4. Click **Save**.
5. In the pocket table, set each tool's **Status** to *Permanent* or *Job*.

The header at the top of the palette always shows the active machine, its pocket count
and its offset rule. If you have several machines, choose the active one on the Machine
tab.

---

## 4. Everyday workflow: getting a job ready for a machine

Open the job's document in the Manufacture workspace. The palette opens on the **Job** tab
and checks the document against the active machine straight away. The page reads as a
checklist, and each step shows a badge: a green ✓ when there's nothing to do, or a count
when there is.

1. **Tools in the machine.** Each tool the job uses is coloured:
   - 🟢 **Loaded**: it's in the machine, exactly as programmed.
   - 🟠 **Loaded, but differs**: it's in the machine, but something differs, such as the
     number, offsets, description or presets. The differences are listed.
   - 🟡 **Near**: the same cutter is loaded, but with a different holder or stick-out.
   - 🔴 **Not loaded**.

   Underneath, the **load plan** shows how many pockets are free, which Job tools to
   unload (least used first) and which pocket each missing tool should go in. To check
   only some setups, open **Setups** at the top and untick the others.
2. **Tool numbers.** A preview of the renumbering is already shown. Loaded tools take
   their pocket number, new tools take the next free numbers, and H and D follow your
   machine's offset rule. Untick anything you don't want changed, then click **Apply to
   document**.
3. **Regenerate** if a banner says toolpaths are out of date. Renumbering alone doesn't
   invalidate toolpaths, but changes to tool geometry do.
4. **Sync with loaded library.** Click this step to open it. Once the new tools are
   physically loaded, tick them under **Document → Library** and click **Update library**.
   The library is backed up first.
5. Post as usual.

The Job tab refreshes itself after every change, and when you switch documents. To
save time, a library that was read in the last minute isn't read again. If you've just
edited the loaded library in Fusion's Tool Library dialog, click **↻ Re-check**. If
something looks wrong after an apply, click **Revert** in the banner under the tabs. See
[section 7](#7-undoing-changes-revert-and-backups).

---

## 5. The palette in detail

The palette has four tabs (**Job**, **Machine**, **Tools** and **Where used**) and a **⚙**
button for Settings.

### Job
The three steps in [section 4](#4-everyday-workflow-getting-a-job-ready-for-a-machine).
More detail:
- **Tools in the machine:** tools that aren't used by any operation are ignored.
  **Number problems** lists conflicts, such as two different tools sharing a T-number, or
  a tool whose H/D break the machine's offset rule.
- **Tool numbers:** each change is shown as old → new T/H/D, with the reason (*in
  machine*, *next free* or *H/D only*). Nothing changes until you click **Apply**.
- **Sync with loaded library:** matching tools are paired up.
  - **Library → Document** replaces the document's tool with the library's version on
    every operation that uses it. Each operation keeps its preset (feeds and speeds) by
    name. If the new tool has no preset with that name, you're warned and the default
    preset is used.
  - **Document → Library** updates the matching library tool with the document's version,
    or adds tools the library doesn't have. *Keep library T#* keeps the library's
    numbering. Only one document tool can update a given library tool; if two match,
    merge them first in **Tools → Duplicates**.

### Machine
- The pocket table lists T-number, tool, diameter (Ø), stick-out, holder, **Status**
  (Permanent or Job) and **Files**, which is how many indexed files use the tool.
- It also lists empty pockets, tools numbered above the pocket count, and numbers used
  twice in the library.
- **Edit machine** changes the machine's settings, including its offset rule.

### Tools
Less frequent jobs, chosen with the buttons at the top:
- **Duplicates:** finds tools that are copies of the same tool, in the document or in a
  library. For each group, choose which copy to **Keep**. The others' operations move onto
  it, presets kept, and the unused copies are removed. In a library, the extra copies are
  simply removed (after a backup).
- **Replace a tool:** choose a tool in the document and a replacement from the document or
  any library, then choose the setups to apply it to. Operations move to the new tool and
  keep their presets.
- **Compare:** compare any two of the active document, another open document, a tool
  library, a tool library JSON file, or an earlier version of the active document (see
  [section 8](#8-where-used-and-indexing)). Results are grouped as *Only in A*, *Only in
  B*, *In both, with differences* (each differing field is shown) and *Identical*. The
  palette remembers your last choice for each document.
- **Renumber library:** closes gaps, numbering a library's tools 1…n in their current
  order, and fixes H/D that break the machine's rule. Changes are refused if they would
  leave two tools with the same number.

### Where used
See [section 8](#8-where-used-and-indexing).

### ⚙ Settings
See [section 9](#9-settings).

---

## 6. Offset (H/D) rules

Machines differ in how they number tool length (H) and diameter (D) offsets, so each
machine has its own rule. Set it in **Machine → Edit machine → Offsets (H/D)**.

| Rule | When renumbering | What gets flagged |
|---|---|---|
| **H and D = T** | H and D are set to the new T-number | Tools where H or D differ from T |
| **Fixed offset from T** | H = T + *n*, D = T + *m*. For example, on a control with a shared offset table, D = T + 50 | Tools that break the pattern |
| **Independent** | H and D are left alone | Nothing. H/D differences aren't reported anywhere |
| **Copy from loaded library** | H and D are copied from the matching tool in the loaded library. Tools that aren't loaded get H = D = T | Tools whose H/D differ from the loaded copy |

Use **Copy from loaded library** when offsets were assigned by hand at the machine and
don't follow a pattern. The loaded library then becomes the record of them.

**Check your post-processor.** Many posts have their own setting that forces H (and
sometimes D) to equal the T-number, whatever the tool says. On those machines the
document's H and D never reach the NC code. Set the machine's rule to match how its post
behaves.

---

## 7. Undoing changes: Revert and backups

**Document changes** (renumber, sync to document, merge duplicates, replace) can be undone
with the **Revert** button that appears in the banner under the tabs after each change.

- **Don't use Ctrl+Z / Cmd+Z for these changes.** Fusion records each tool update as a
  separate undo step, and its Undo puts the operations back but not the document's tool
  library, which leaves the two disagreeing. Revert restores both together.
- Revert only undoes the **most recent** change.
- Revert is only offered while the document is **exactly as that change left it**. If you
  have since edited tools or operations yourself, Revert is refused rather than undoing
  your own edits.

**Library changes** (sync to library, library renumbering, removing duplicates from a
library) can't be undone in Fusion. Before every library write, the add-in saves a
**timestamped JSON backup** of the whole library. To restore one, open Fusion's Tool
Library and import the backup file (right-click a library location → Import), or copy
the tools you need back from it.

Backups are kept here:
- macOS: `~/Library/Application Support/MasterToolManager/backups/`
- Windows: `%APPDATA%\MasterToolManager\backups\`

---

## 8. Where used and indexing

**Where used** answers "which of our files use this tool?". It reads from an **index**
that the add-in builds from your Fusion files.

- **Choose projects:** on the Where used tab, open the **Index** section (it's open
  already until something has been indexed) and, under *Projects to scan*, tick the
  projects to include.
- **Save & index changed files** saves your choice and scans the chosen projects. Each
  file that changed since the last scan is opened hidden, read, and closed again; nothing
  is modified or saved. Unchanged files are skipped, so later scans are quick. A progress
  dialog lets you cancel.
- **Re-index all** scans every file again, changed or not.
- **Index this document** indexes the active document straight away. It must be saved
  first.
- Every time you **save** a document while the add-in is running, it's indexed
  automatically.

On the Machine tab, the **Files** column comes from the index, and so does the
least-used order in the load plan. A **Where used** button next to a tool lists the files
that use it, with their setups, operation counts and T-numbers, and an **Open** button.

**Earlier versions for Compare.** Fusion can't open an earlier version of a file while
that file is open. So each time a document is saved or indexed, the add-in keeps a copy
of its tool list for that version, called a snapshot. Compare can only offer versions
that have a snapshot; versions saved before you installed the add-in are greyed out.

---

## 9. Settings

Click **⚙** at the right of the tabs. **Back** returns to where you were.

- **Holder and length below holder must match:** when ticked (the default), tools in
  different holders or with different stick-out are different tools. Untick it to match
  on the cutter alone.
- **Stick-out tolerance (mm):** how close two stick-outs must be to count as equal
  (default 0.05 mm).

Under **Advanced**:
- **Fall back to matching by description:** allows matching on the description when
  nothing else matches.
- **Report T/H/D number differences:** when unticked, numbering differences aren't listed
  as differences in Job and Compare.
- **Without a machine: length and diameter offsets follow the T number:** the offset rule
  used when no machine is involved, and by machines saved before they had their own rule.

---

## 10. Where your data is stored

Everything the add-in keeps is in one folder on your computer:

| | macOS | Windows |
|---|---|---|
| Folder | `~/Library/Application Support/MasterToolManager/` | `%APPDATA%\MasterToolManager\` |

- `settings.json`: machines, offset rules, matching options and chosen projects.
- `tool_index.sqlite`: the Where used index and the version snapshots.
- `backups/`: JSON backups made before each library change.

Your loaded-tools libraries are ordinary Fusion tool libraries, stored wherever you
created them (Local or Cloud). The add-in also writes a small ID onto tools it handles,
inside the tool itself.

The index can be deleted at any time and rebuilt with **Re-index all**. Version
snapshots can't be rebuilt, though, so back up `tool_index.sqlite` if you rely on
comparing versions.

---

## 11. Troubleshooting

| Problem | What to do |
|---|---|
| The add-in doesn't appear in Scripts and Add-Ins, or won't run | Check the folder is named exactly `Master Tool Manager` and contains `Master Tool Manager.py` and `Master Tool Manager.manifest`. |
| No **Tool Manager** button | It's in the **Manufacture** workspace under **Manage**. Make sure the add-in is running. |
| "Open a document that has Manufacture setups first" | The active document has no CAM setups. Open the job, or switch to the right document tab. |
| A new library doesn't appear in the list | Click **↻ Refresh list** next to the library choice in the machine form. |
| Revert says the document changed | Something was edited after the last change, so Revert won't run. Fix the remaining differences by hand, or use the Job tab's steps again. |
| "Only one document tool can update each library tool" | Two document tools match the same library tool. Merge them in **Tools → Duplicates**, or tick only one. |
| An earlier version is greyed out in Compare | No snapshot exists for that version. Snapshots are taken when a file is saved or indexed while the add-in is running. |
| "The document is still uploading" | The file was just saved for the first time. Wait a few seconds and try again. |
| Posted code still shows the old H or D | Your post-processor may force H/D from the T-number. Check its properties and your machine's offset rule. |
| Something else | Create an empty file named `.debug` in the add-in folder and restart the add-in. Extra messages then appear in Fusion's **Text Commands** window. Include them when you report the problem. |

---

## 12. FAQ

**Does the add-in change my files when it indexes them?**
No. Files are opened hidden, read and closed without saving.

**Can several people share machines and the index?**
The loaded-tools libraries can be shared today: make them Cloud libraries. Settings and
the index are stored on each computer for now. Options for a shared database are being
considered; see `docs/SHARED_DATABASE.md`.

**Does it work with Fusion's own Renumber command?**
You don't need both. The Job tab numbers tools in the order the program uses them
and respects what's loaded in the machine, which Fusion's Renumber doesn't.

**Will it overwrite tools in Fusion's sample libraries?**
No. Read-only libraries are never offered as write targets.
