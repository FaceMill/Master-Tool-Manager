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

**The unloaded (standard) tools library** (optional). A second library per machine for the
tools you keep for it that aren't in the changer right now, for example *"VF2 – Standard"*.
Here a tool's T-number is its **home pocket**. Tools move between the two libraries rather
than being deleted: unloading a tool moves it into the unloaded library, and loading a
standard tool moves it back, into its home pocket if that is empty.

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

The add-in never suggests overwriting, moving or unloading a Permanent tool. You can still
choose to, and every such option says **PERMANENT** in capitals.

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
   - **Unloaded (standard) tools library** (optional): an empty library for tools you keep
     for this machine that aren't loaded. It must be a different library from the
     loaded-tools library.
   - **Fusion machine** (optional): the machine chosen in Fusion's setups that this machine
     is, for example *HAAS Mini Mill*. The list shows the machines the open document's
     setups use. When it's set, the Job tab ticks only the setups on that machine.
   - **Pockets**: the size of the tool changer. Choosing a Fusion machine with a tool count
     fills it in when it's empty; when it's different, a **Use *n* (from …)** button offers it.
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
and checks the document against the active machine straight away. It shows one table: every
tool the job uses, its status, and an **Action** dropdown.

| Status | Meaning | Actions offered |
|---|---|---|
| 🟢 **In machine** | Loaded exactly as programmed | None needed |
| 🟠 **In machine, details differ** | Loaded, but the number, offsets, description or presets differ (listed under the status) | **Use the machine's version** · **Update machine library from the job** · Renumber only |
| 🟡 **Same cutter, different holder/stick-out** | The cutter is loaded, but in a different assembly | **Use the machine's T*n* instead** · **Add to machine library as T*n*** · Renumber only |
| 🔵 **Standard tool, not loaded** | Not loaded, but it is in the machine's unloaded library | **Load standard tool as T*n*** · Renumber only |
| 🔴 **Not in machine** | Not loaded | **Add to machine library as T*n*** · **Add to unloaded library** · Renumber only |
| ⚪ **Not used by any operation** | In the document's tool list, but nothing cuts with it | **Remove from job** |

Every tool the job uses also offers **Put in machine library as T*n***, where T*n* is the
job's own number (unless the machine already has it there). Use it when the job is right and
the machine should follow it. The option says what else changes:
- *overwrites T*n* …*: another tool is in that pocket. It moves to the unloaded library if the
  machine has one; otherwise it is removed (it stays in the backup).
- *moves from T*m**: the same tool is in another pocket. That entry is removed, because one
  tool can't be in two pockets.
- *PERMANENT*: the pocket involved is marked Permanent.
- *above the n pockets*: the number is higher than the machine's pocket count.

The dropdowns show short labels. Once you choose an option, the line under the dropdown
says everything it will do. Options that overwrite, move or remove a tool in a Permanent
pocket, or remove a tool from the machine library, start with ⚠ and their line is in red.

Tools that already match the machine are folded under *n tool(s) already in the machine,
nothing to do* below the table, so the tools that need a decision come first.

1. Choose an action for each tool that needs one. Every dropdown starts on **Leave as is**.
   Click **Use suggestions** (above the Action column) to set every row to the usual choice,
   or back to *Leave as is* where there's none: *Use the machine's version* for
   tools that differ, *Load standard tool* for standard tools, and *Add to machine library*
   for other tools that aren't loaded. It never picks *Put in machine library as T*n**,
   *Remove from job*, or anything marked PERMANENT.
2. Click **Apply**. If any choice writes a library or is marked ⚠, a summary of those
   changes asks you to confirm first. Everything you chose is then done in one go, and the
   result (including backup files and any warnings) stays under the tabs until you close it
   with ✕:
   - **Use the machine's version** replaces the job's tool with the one in the loaded
     library on every operation that uses it. Presets (feeds and speeds) are kept by name.
   - **Update machine library from the job** writes the job's version over the library's,
     keeping its pocket number.
   - **Add to machine library as T*n*** adds the tool to the loaded library in the next free
     pocket.
   - **Add to machine library in a pocket you choose…** and **Load standard tool into a
     pocket you choose…** show a second dropdown of the machine's empty pockets. Pockets
     marked Permanent say so, and a pocket you've already picked for another tool says
     which one. It starts on a standard tool's home pocket, or the job's own T-number, if
     that pocket is empty. The job's tool is renumbered to match, with H/D set by the
     machine's offset rule.
   - **Put in machine library as T*n*** writes the job's tool into that pocket, as described
     above. The job itself doesn't change.
   - **Load standard tool as T*n*** moves the tool from the unloaded library into its home
     pocket, or into the first empty pocket if home is taken (the option says so). It isn't
     offered when every pocket is full.
   - **Add to unloaded library** saves the job's tool as a new standard tool, with the job's
     number as its home pocket. Nothing is loaded.
   - **Remove from job** deletes an unused tool from the document's tool list. Click
     **Select all unused** (above the Action column, shown when there are unused tools) to
     mark every unused tool at once. Tools that operations use
     can't be removed, only replaced.
   - After any of these, the job's tool has the same T-number as its pocket in the machine,
     so you never need to renumber separately. **Renumber only** is there for when you just
     want the numbers fixed.
3. **Regenerate** if a banner says toolpaths are out of date.
4. Post as usual.

Above the table, a line shows how many pockets are free and which pockets to unload first
(least used first; hover for the tools' names), and any number problems that the rows don't
already show. When a job tool's number is a pocket that holds another tool, its row says so,
e.g. "T2 in the machine holds 0.0300" SEM 2FL". A new number above the machine's pocket count
says *(above pocket count)* and is never suggested. To check only some setups, open **Setups** and
untick the others.

**Setups on different machines.** A document can have setups on different machines, for
example OP1 on a horizontal and OP2 on a mill. The Job tab checks one machine at a time:
- Choose the machine with **Machine** at the top of the Job tab. When a document's setups
  use more than one Fusion machine, each setup shows its machine, and a machine that isn't
  linked yet asks once which Fusion machine it is (also settable on the machine form).
- Only that machine's setups (and setups with no machine) are ticked. A line names the
  setups left out; switch machine to check them.
- A tool used by both machines' setups can't have two T-numbers. When a choice renumbers
  it, the setups left out first get their own copy of the tool, keeping the old number
  and their presets; the line under the dropdown says so. **Use the machine's version**
  moves only the ticked setups' operations; the others keep the tool they have. Revert
  undoes both.

If two choices would put tools in the same pocket, or change the same library tool,
nothing is applied and the message names both; change one, or apply them one at a time.

Both libraries are backed up before every change. **Revert** (in the banner under the
tabs) undoes the document side of an Apply. Library changes are restored from the backup;
see [section 7](#7-undoing-changes-revert-and-backups).

The Job tab refreshes after every change and when you switch documents. A library read in
the last minute isn't read again; if you've just edited the loaded library in Fusion's Tool
Library dialog, click **↻ Re-check**. If the library changed in a way that alters an
option you chose, Apply is refused and asks you to Re-check.

---

## 5. The palette in detail

The palette has four tabs (**Job**, **Machine**, **Tools** and **Where used**) and a **⚙**
button for Settings.

### Job
See [section 4](#4-everyday-workflow-getting-a-job-ready-for-a-machine). Tools used only by
unticked setups aren't listed. Your choices are kept while you
stay on the same document, and cleared after Apply. Only one job tool can update a given
library tool; if two match, merge them first in **Tools → Duplicates**.

### Machine
- The pocket table lists each tool (T-number, diameter, stick-out and holder), whether its
  pocket is **Permanent** or **Job**, and its buttons. **Where used (*n*)** shows how many
  indexed files use the tool: (0) means none do, and no number means it isn't known yet.
  Like Where used, it counts files with the same holder and stick-out, or, when there are
  none, files with the same cutter in any holder (the button's tooltip says which).
- Above it: the empty pockets, as ranges (T11–T15), tools numbered above the pocket count,
  and numbers used twice in the library. Without an unloaded library there's no **Unload**;
  the line about tools above the pocket count says where to choose one.
- **Unload** (when the machine has an unloaded library) moves a tool to the unloaded
  library, with its pocket as its home. A Permanent tool asks for confirmation in stronger
  words.
- **Standard tools, not loaded** lists the unloaded library by home pocket. **Load → T*n***
  moves a tool back into its home pocket, or the first empty pocket if home is taken.
  When every pocket is full it shows *No free pocket*: unload a tool first.
- **Edit machine** changes the machine's settings, including its offset rule and unloaded
  library.

### Tools
Less frequent jobs, chosen with the buttons at the top:
- **Duplicates:** finds tools that are copies of the same tool, in the document or in a
  library. For each group, choose which copy to **Keep**. The others' operations move onto
  it, presets kept, and the unused copies are removed. In a library, the extra copies are
  simply removed (after a backup). A group of copies with different T-numbers used on different machines
  starts unticked: they're usually kept apart on purpose, one per machine.
- **Replace a tool:** choose a tool in the document and a replacement from the document or
  any library (the list starts empty and leaves out the tool being replaced), then choose
  the setups to apply it to. The setups that use the tool start ticked. Operations move to the new tool and
  keep their presets.
- **Compare:** compare any two of the active document, another open document, a tool
  library, a tool library JSON file, or an earlier version of the active document (see
  [section 8](#8-where-used-and-indexing)). Results are grouped as *Only in A*, *Only in
  B*, *In both, with differences* (each differing field is shown) and *Identical*. The
  palette remembers your last choice for each document.
- **Renumber library:** starts on the machine's library. Closes gaps, numbering a library's tools 1…n in their current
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

On the Machine tab, the file count on **Where used (*n*)** comes from the index, and so does the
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
