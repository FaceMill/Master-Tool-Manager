# TODO

## To decide

### Shared database
Should settings, the where-used index and the version snapshots be shared between
computers or people, and how? The options and a recommendation are in
[docs/SHARED_DATABASE.md](docs/SHARED_DATABASE.md). In short: start with a synced folder
holding one index file per computer, and add a server or hosted backend later if needed.

## Still to check in Fusion
- Clicking through every palette tab by hand. So far it has been tested by calling the add-in
  directly.
- The batch index progress dialog: its Cancel button, and a file name containing `%`.
- Writes to Hub tool libraries. On 11 Dec 2026 the API could see the Hub location
  (`hub://PFI`) but could not create a library in it (`importToolLibrary` fails with "Failed
  to load library to import"). Next: create a scratch Hub library in Fusion's Tool Library
  dialog, then test that the add-in can read and update it.
- Fusion once sat idle for about a minute right after a Document → Library write, probably
  waiting on a dialog. It didn't happen again; watch for it.
- Posting NC code from a test script: it hung writing to a temp folder, and on 11 Dec 2026
  it opened a dialog and later crashed Fusion. The script deleted the NC program
  straight after `postProcess`, which is the likely cause; let posting finish first.
- The offset rules were checked in Fusion on 11 Dec 2026 (previews, apply, Revert, library
  numbering and posted H codes for all four rules), but only by calling the add-in's code
  directly, not from the palette.
