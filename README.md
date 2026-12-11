# Master Tool Manager

An add-in for **Autodesk Fusion** (Manufacture workspace) that manages the CAM tools
**loaded in your machines**, and keeps documents and tool libraries consistent with them.

- **Reconcile a job against a machine.** See which of the job's tools are already loaded,
  loaded but different, or missing, with a load plan: which Job tools to unload and which
  pocket each new tool goes in.
- **Number tools to match the machine.** Loaded tools keep their pocket; new tools get the
  next free number, in the order the program uses them. Each machine has its own H/D offset
  rule: H = D = T, a fixed offset such as D = T + 50, independent, or copied from the loaded
  library.
- **Sync in both directions.** Push library changes into a document (presets kept by name),
  or push document tools into a library (backed up first).
- **Merge duplicate tools and replace tools,** keeping each operation's preset.
- **Compare tool lists** between documents, libraries, JSON files and earlier versions of a
  document.
- **Where used.** Index chosen projects and find every file that uses a tool.
- **Safe changes.** Every change is previewed first. Document changes can be undone with
  **Revert**, and libraries are backed up before every write.

Tools count as the same physical tool only when the cutter, the **holder** and the **length
below holder** all match.

## Requirements
- Autodesk Fusion, April 2026 or later (the add-in needs `ToolLibrary.updateTool` and
  `DocumentToolLibrary.update`).
- macOS or Windows. So far it has been tested on macOS with Fusion build 2707.

## Install
1. Download this repository (**Code → Download ZIP**) and unzip it, or clone it.
2. **Rename the folder to exactly `Master Tool Manager`.** Fusion only loads an add-in whose
   folder name matches its `.py` and `.manifest` files.
3. In Fusion: **Utilities → Add-Ins → Scripts and Add-Ins → Add-Ins tab → +**, then choose
   the folder.
4. Click **Run**. Tick **Run on Startup** to load it every time Fusion starts.
5. In the **Manufacture** workspace, click **Manage → Tool Manager**.

## Documentation
- **[User guide](docs/USER_GUIDE.md):** setting up machines, the everyday workflow, each
  tab, offset rules, Revert and backups, troubleshooting.
- **[Development](docs/DEVELOPMENT.md):** code layout, tests, and notes on the Fusion API.
- **[Shared database proposal](docs/SHARED_DATABASE.md):** options for sharing settings and
  the index between computers.
- **[Changelog](CHANGELOG.md)** and **[TODO](TODO.md)**.

## Status
Version 0.1, early release. The core logic is covered by unit tests, and nearly every
feature has been exercised in Fusion through its API (open checks are listed in
[TODO](TODO.md)). Hands-on use on real jobs is just starting, so
check the preview before applying, and report anything odd via
[Issues](../../issues).

## Contributing
Bug reports and pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). The tests
run without Fusion:

```
python3 -m unittest discover -s tests
```

## License
[MIT](LICENSE) © 2026 FaceMill

## Acknowledgements and disclaimer
Inspired by the tool features of *Focus CAM Tool List Compare*, *Advanced Tool Library* and
Kings Mountain Labs' *Fusion-Essentials*. No code from those projects is included.

This project is not affiliated with or endorsed by Autodesk. Autodesk and Fusion are
trademarks of Autodesk, Inc.
