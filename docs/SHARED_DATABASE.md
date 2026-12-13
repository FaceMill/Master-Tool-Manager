# Proposal: a shared database

Status: **options for discussion, not decided.**

Today each computer keeps its own data in `MasterToolManager/` in the user's app-data folder:
`settings.json` (machines, offset rules, options), `tool_index.sqlite` (where-used index and
version snapshots) and `backups/`. This proposal covers ways for several computers or
people to share it.

## What needs sharing

| Data | Shared today? | Notes |
|---|---|---|
| Loaded-tools libraries | **Yes**, if they are Fusion Cloud libraries | Fusion already handles access and syncing. No change needed. |
| Machines and offset rules (`settings.json`) | No | Small, rarely changed, and should be the same for everyone. |
| Where-used index (`files`, `usage` tables) | No | Can be rebuilt, but rebuilding means opening every file. Fusion file IDs (`urn:…`) are the same for everyone in a hub, so entries from different computers can be merged. |
| Version snapshots (`snapshots` table) | No | **Can't be rebuilt.** A snapshot exists only on the computer that saved that version. This is the strongest reason to share. |
| Library backups | No | Useful to share, but they are just files. |

## Constraints

- **Fusion's Python has only the standard library.** That includes `sqlite3`, `urllib`,
  `ssl` and `json`. Database drivers such as `psycopg` would have to be bundled with the
  add-in, so HTTP-based services are much easier to use than direct database connections.
- **Several writers.** Two people can save documents at the same moment.
- **Offline use.** Shop computers are not always online. Fusion itself needs the internet,
  but often a flaky connection.
- **Privacy.** File and project names often include customer names. Tool data is usually
  not sensitive.

## Options

### A. A synced folder, with one index file per computer *(recommended first step)*
Point the add-in's data folder at a shared or synced folder: Dropbox, OneDrive, Google
Drive, iCloud Drive or a network share.
- `settings.json` is shared by everyone.
- Each computer writes **only its own** index file, for example
  `index/<computer-name>.sqlite`. Two computers never write the same database file, which
  sync tools and network shares can't handle safely for SQLite.
- When reading, the add-in opens every computer's index file read-only and combines them.
  For each Fusion file it uses the newest version found. Snapshots from all files are
  combined.
- Backups go to the shared `backups/` folder.

| Pros | Cons |
|---|---|
| No server, no accounts, nothing to pay | Sync delay of seconds to minutes |
| Works offline; syncs when back online | Two people editing machines at the same moment: last save wins (rare) |
| Standard library only; about 150–250 lines of change | Each computer indexes the files it opens, so some work is repeated |
| Also covers "one person, several computers" | The sync service sees file and project names |

### B. One SQLite file on a network share *(not recommended)*
Simple to set up, but SQLite's file locking is unreliable on SMB and NFS shares, and on
sync folders. Two writers can corrupt the database. Option A gets the same result safely.

### C. A small self-hosted server
A small web service on a shop PC or NAS, for example in Docker, with Postgres or SQLite
behind it. The add-in talks to it over HTTPS with `urllib`.

| Pros | Cons |
|---|---|
| One source of truth, updated immediately | Someone has to run, back up and update the server |
| Proper handling of several writers; access tokens per user | The add-in needs a local cache for offline use |
| Data stays on your premises | About 2–3 times the work of option A, including the server |

### D. A hosted backend (Supabase, Cloudflare D1, Turso)
The same as C, but the database is a hosted service with an HTTPS API. All three have
free tiers.

| Pros | Cons |
|---|---|
| No server to maintain; immediate updates | Data, including file names, is stored by a third party |
| HTTPS from the standard library; access rules per user | An account and API keys to manage and distribute |
| Grows from one shop to several sites | Depends on the provider's pricing and availability |

### E. Store it in your Fusion hub
Two parts of Fusion's hub could hold shared data: **Hub tool libraries** for the
loaded-tool libraries, and **ordinary files in a hub project** for everything else.

**Hub tool libraries** (Fusion's replacement for Cloud libraries) are a good home for each
machine's loaded-tool library:
- Every member of the hub sees the same library, and Autodesk says Hub libraries stop two
  people overwriting each other's edits to the same tool. Old Cloud libraries let the last
  save win.
- The add-in needs no new storage code: a Hub library is just another library URL
  (`hub://<hub>/<name>`). Checked on 11 Dec 2026: the API lists the Hub location
  (`hub://` → `hub://PFI`) on this account, but **creating a library there through the API
  failed** (`importToolLibrary` → "Failed to load library to import"; the same call works for
  Local libraries). Hub libraries would have to be created in Fusion's Tool Library dialog;
  whether the add-in can then update them is still untested.
- The add-in's own tool tag (`MTM.id`) is stored in the tool's JSON, so it travels with the
  library: a tag written by the add-in survived a library save and reload (tested on a
  Local library).
- Limits: they only hold tools; libraries have no field for other data; the API has no
  event when a library changes (the add-in would re-read it); Hub libraries are not yet
  enabled for every account.

**Files in a hub project** could hold the settings (machines, offset rules,
Permanent/Job status) as a small JSON file, uploaded with `DataFolder.uploadFile` and
read back with `DataFile.download`:
- Uses existing Autodesk accounts and project permissions; no other service.
- Each upload creates a new version, which doubles as history. Edits are last-writer-wins,
  so the add-in should check the file has not changed since it read it before uploading.
- Upload is asynchronous and cannot run inside a command; there is no change event.

**The where-used index is a poor fit** for either: a database file in the hub cannot be
written by several computers at once. Each computer can upload its own index file (as in
option A), but every update makes a new cloud version and syncing is slow.

| Data | Fit |
|---|---|
| Loaded-tool libraries | **Good**: use Hub tool libraries (Cloud libraries as a fallback) |
| Machines, offset rules, Permanent/Job status | Fair: a JSON file in a hub project |
| Where-used index | Poor: keep it per computer, or use option A, C or D |

## Recommendation

1. **Put loaded-tool libraries in Hub tool libraries** where the account has them (option E).
   This needs no new code if the add-in can update a Hub library created in Fusion; that
   still needs testing (the API could not create one).
2. **Build option A now** for settings and the index. It needs little code, has no running costs and works offline.
   It also covers both "one person, several computers" and small teams.
3. Put the storage behind a small interface: read the index, write my index, read and
   write settings. Option C or D can then be added later without touching the rest of
   the add-in.
4. Move to **C** or **D** only if you need immediate updates, many users, or several
   sites. Choose **C** if data must stay on your premises; otherwise **D** is less work.

## Questions to settle before building

- Is it just one person on several computers, or a team? If a team, roughly how many?
- Are file and project names OK to store with a sync service or a hosted provider?
- Which sync service or network share is already in use at the shop?
- Who may change machines and offset rules: everyone, or a few people?
