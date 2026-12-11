# Development

## Layout

```
Master Tool Manager/
  Master Tool Manager.py / .manifest   add-in entry point (folder name must match)
  config.py                            command id prefix, debug flag (.debug file)
  core/        pure Python, no adsk imports: unit-tested without Fusion
    tool_model.py   normalize Tool.toJson() (units → mm, rounding, holder, stick-out)
    identity.py     MTM id / cutter / holder / assembly keys, tool matching
    diff.py         field-by-field differences, grouped comparison
    numbering.py    conflicts, program-order renumbering, library compaction
    offsets.py      per-machine H/D offset rules
    loadplan.py     reconcile a job against a machine, load/unload plan
    duplicates.py   duplicate groups and which copy to keep
    index_db.py     SQLite where-used index and version snapshots
    settings.py     settings.json in the app-data folder
  fusion/      thin wrappers around the Fusion API
    common.py       CAM product, tool JSON, MTM id attribute, T/H/D parameters
    libraries.py    list/load/backup/rebuild tool libraries (read-only ones filtered)
    document.py     document tools, renumber, reassign with preset kept, snapshot/restore
    indexer.py      index open documents, batch-index projects (hidden open)
    machines.py     machine pocket count from setups
  commands/toolManager/
    entry.py        toolbar button, palette, hidden MTM_Apply command, document events
    router.py       palette actions (a_<action>), queued document writes, Revert
  palette/     index.html, app.js, styles.css: the UI (vanilla JS, no build step)
  lib/fusionAddInUtils/   logging and event-handler helpers
  tests/       unittest suite with an in-memory fake of adsk
```

**Message flow.** The palette calls `adsk.fusionSendData(action, json)`. `entry.py` passes
it to `Router.handle`, which calls `a_<action>(**data)` and returns
`{"ok": true, "result": ...}` or `{"error": ...}`. Document writes are queued: the router
stores the change and executes the hidden `MTM_Apply` command, whose execute handler runs
`Router.run_pending()` and then pushes an `applied` message back to the palette with
`palette.sendInfoToHTML`.

**Revert.** Before each queued apply, `document.snapshot()` records every document tool's
parameters (expressions and evaluated values, plus JSON and MTM id) and each operation's
tool guid and preset. After the apply a second snapshot is taken. Revert is offered only
while `document.fingerprint()` of the current state equals the post-apply fingerprint.
`document.restore()` then pairs tools by guid and occurrence, re-adds missing ones,
reassigns operations and removes only tools the apply added.

## Running the tests

```
python3 -m unittest discover -s tests
```

No Fusion needed: `tests/fake_adsk.py` installs a minimal in-memory `adsk` with copy
semantics like Fusion's, so the router flows run end to end. `tests/fixtures/` holds a
two-tool library exported from Fusion.

Create an empty `.debug` file in the add-in folder to send extra log output to Fusion's
**Text Commands** window.

## Testing against real Fusion

Recent Fusion builds expose a local MCP server (by default at `http://127.0.0.1:27182/mcp`)
whose `fusion_mcp_execute` tool runs a Python script inside Fusion. The add-in's live router
can be reached from such a script through `sys.modules` (look for the module whose name
ends in `.commands.toolManager.entry`), which is how the checks below were done.
Use scratch documents and scratch libraries, never production data.

Restarting the add-in from inside a script (calling its `stop()`/`run()`) leaves its
event handlers detached. Use a real Stop/Run in the Scripts and Add-Ins dialog instead.

## Results from real Fusion (build 2707.1.23, December 2026)

| Check | Result |
|---|---|
| Renumbering in place with `DocumentToolLibrary.update` | Changes the posted code (`T2 … H02` became `T17 M06 … G43 H17`). Toolpaths stay valid after a renumber alone. |
| Ctrl/Cmd+Z after an apply | **Not usable.** Each `update` is its own undo step, and undo reverts the operations but not the document tool library. Hence Revert. |
| Revert | Restores the exact earlier state after a renumber, a replace that removed the old tool, and a merge. It is refused after a manual edit and offered again once the edit is undone. It keeps tools added before the apply and restores MTM ids and copies that share a guid. |
| Library writes (`updateTool`, `updateToolLibrary`, rebuild) | Work for Local and Cloud libraries. Hub libraries are untested. |
| MTM id in `Tool.attributes` | Persists in libraries, survives `toJson`/`createFromJson` and `DocumentToolLibrary.update`. |
| Hidden open with `documents.open(file, False)` | About 2–3 s; the active document is unaffected and the CAM product is readable. |
| Opening an earlier version of an open file | Fusion returns the open document instead. Version compare therefore uses snapshots. |
| Palette | Opens docked; every tab's actions were driven against the live add-in. |
| Batch indexing | A project of 8 files: 30 s the first time, 2 s (all skipped) the second. |

## Fusion API behaviours to know about

- `Products.itemByProductType("CAMProductType")` raises an error, rather than returning
  None, when a document has no CAM product.
- `DocumentToolLibrary.update(tool)` only accepts the document's own tool object, not one
  rebuilt with `Tool.createFromJson`.
- After a command ends, Fusion may rewrite a parameter expression without changing its
  value (an offset of `'4'` becomes `tool_number`). Compare evaluated values, not
  expressions.
- When `documentSaved` fires, `dataFile.versionNumber` may still show the previous
  version.
- On a file's first save, `dataFile.id` is a temporary local path until the upload
  finishes, and `dataFile.parentProject` raises `InternalValidationError` for a few
  seconds.
- `app.fireCustomEvent` returns False even when the event is delivered.
- Two document tools can share the same guid.
- `ToolPresets.itemsByName` treats `*` and `?` as wildcards.
- Posting to an output folder under a temp directory can hang; use a normal user folder.

## Releasing

1. Update `version` in `Master Tool Manager.manifest` and add an entry to `CHANGELOG.md`.
2. Run the tests.
3. Tag the release (`git tag v0.x.y`) and attach a ZIP whose top folder is named
   `Master Tool Manager`, so users don't have to rename it.
