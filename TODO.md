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
- Writes to Hub tool libraries (no Hub libraries were available for testing).
- Fusion once sat idle for about a minute right after a Document → Library write, probably
  waiting on a dialog. It didn't happen again; watch for it.
- Posting NC code in tests needs an output folder Fusion can write to (it hung writing to a
  temp folder).
