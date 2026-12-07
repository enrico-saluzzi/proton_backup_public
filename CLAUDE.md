# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

Standalone scripts that back up, verify and maintain a Proton Drive library
(Drive files and the Photos section) by talking to Proton **only** through
the official `proton-drive` CLI, never through the macOS File Provider mount
(far too slow to enumerate large trees). Not an installable package: each
script is run directly (`./script.py ...`). The README documents every
script and the workflows; each script has a detailed header and `--help`.

This repo is public and MIT licensed (c) Enrico Saluzzi. Every script starts
with the `Author:` / `Copyright` / `SPDX-License-Identifier: MIT` header:
keep it on new files. Code, comments, messages and docs are in English.
Never commit personal data: emails, home paths, album names, statistics
about a real archive.

## Commands

No build, standard library only. Minimum check after a change:

```bash
python3 -m py_compile some-script.py
./some-script.py --help
python3 -m unittest discover -s tests -v
```

Unit tests live in `tests/` (unittest, no pytest), one file per module:
`test_protonlib.py` (configuration and profiles), `test_drive_compare.py`,
`test_file_backup.py`, `test_photo_backup.py`, `test_photo_compare.py`,
`test_photo_prune.py`, `test_photo_redate.py`. Each test loads the script fresh with
`HOME` set to a temporary folder and talks to a fake `proton-drive` written
by the test. Add a test with every change to a covered script, and a test
file when a script gains real logic.

Running a script for real needs an authenticated Proton account and real
data. To verify a change without touching Proton, run the scripts against
synthetic data in a scratch folder, passing `--cli` a small fake
`proton-drive` executable that answers the subcommands the script uses
(`filesystem list/download/trash/rename`, `photo timeline/download/upload`,
`album list/photos/add-photo`) from a JSON state file.
`photo-redate.py --apply` also takes `--exiftool`, which can point to a stub.
`tests/helpers.py` has both for the tests: `photos_cli()` (timeline, upload,
album add-photo, trash, rename) and `fake_exiftool()`.
Run those tests with `HOME` set to a scratch folder: the Drive scan always
writes to `~/drive-sync-logs`, where the user's real scans live.
Exercise the whole chain when a change touches a shared file format.

## Architecture

### Shared module: `protonlib.py`

Not a script: helpers used by several scripts (`human`, `sha1_of`, `nfc`,
`as_local`/`FORBIDDEN_CHARS`, `run_cli`, `DEFAULT_CLI`), the Drive scan, and
the configuration file and profiles (`read_config`, `choose_profile`,
`run_setup`, ...). A new setting goes in `PROFILE_SETTINGS`. Scripts do
`import protonlib`, which works from any working directory because Python
puts the running script's directory on `sys.path`. Put anything useful to
more than one script here instead of copying it.

### Data pipeline: who writes what for whom

Scripts share state through files, so order matters:

```
protonlib.scan_drive() -> ~/drive-sync-logs/<root>.tsv (path, size, mtime, sha1,
                   flag); called by file-backup.py and drive-compare.py at
                   start. A scan writes <tsv>.partial and replaces <tsv>
                   only when complete (scan_complete() tells which); an
                   interrupted one keeps .partial/.state/.queue and resumes
                   (within 24 h). A complete scan younger than an hour gets a
                   --reuse-scan hint and a 10 s pause in a terminal. <tsv>.lock
                   (pid) allows one scan per root at a time; a lock whose
                   process is gone is taken over.

config.ini      -> ~/.config/proton-backup/config.ini (or --config): profiles
                   [<script> <name>] for every script; photo-prune.py and
                   photo-redate.py take dest from [photo-backup <name>]
                   (PROFILE_BASE), their own sections are optional;
                   [DEFAULT] shared. Read and written through protonlib
                   (PROFILE_SETTINGS declares every setting, its default and
                   its help); --setup rewrites the whole file with comments,
                   through a symlink if there is one.

drive-compare.py -> reads its profile and
                   ignore-<profile>.txt (appended by the review); writes one
                   report drive-compare-<profile>-<timestamp>.txt and, when
                   there's something to copy, copy-to-proton-*.sh

photo-backup.py -> .proton-photo-inventory.json (timeline), .proton-photo-state.txt
                   (uids downloaded), .proton-photo-map.json (uid -> local file,
                   matched by sha1), .proton-albums.json (with --albums)
                   -> photo-prune.py, photo-redate.py

photo-redate.py -> redate-plan.json -> photo-redate.py --apply (reupload-state.json)
photo-redate.py --places FILE -> geotag-plan.json -> --apply (geotag-state.json);
                   both re-upload through reupload(), into every album of the photo

photo-compare.py -> reads the timeline itself (`photo timeline -d -j`, saved
                   to ~/drive-sync-logs/proton-photo-timeline.json, reused with
                   --reuse-scan) or takes one with --inventory; it
                   doesn't depend on a photo backup
```

`photo-compare.py` matches local photos to Proton Photos by sha1, then by
capture time (Dropbox Camera Uploads file name or EXIF), one Proton photo per
local file. Matching "in any time zone" was tested on real data and rejected:
it produced coincidental matches at offsets like +2h15.

These file names and JSON keys are a contract between scripts and with
existing backups on users' disks: changing one means updating every reader,
and it breaks incremental state for existing users.

`.proton-photo-map.json` is the key piece. It's built on content (sha1), not
names, because the CLI renames duplicates and identical content can exist
under several uids; among identical copies, a photo is paired with the copy
bearing its own name. `photo-backup.py` rebuilds it on every run and keeps the
last known path of photos deleted from the backup but still on Proton:
`photo-prune.py --from-missing` relies on those paths not existing, and also
reads `photos-deleted-locally.txt`, so both scripts see the same photos even
when one was deleted before the map remembered it.

There are six scripts on purpose, one per user goal: `file-backup.py` and
`drive-compare.py` for Drive; `photo-backup.py`, `photo-redate.py`,
`photo-prune.py` and `photo-compare.py` for Photos. Each runs as a single
command (the Drive scan is internal). Add options to them rather than new
scripts, and put logic shared by several of them in `protonlib.py`.

### Safety conventions to preserve

These are consequences of real failures, not style:

- **Never `shell=True`, never command strings**: always argument lists,
  through `protonlib.run_cli`.
- **`stdin=subprocess.DEVNULL` on every CLI call** (`run_cli` does it): a
  command asking for confirmation otherwise hangs, or exits 0 having done
  nothing.
- **Don't trust exit codes**: verify the effect (files that appeared, their
  sha1, the new uid on the timeline), never just `returncode == 0`.
- **Verify by content (sha1)** whenever a hash is available, not by name,
  size or file count.
- **NFC only for comparing, never for calling the CLI**: Proton returns NFD
  names on macOS and answers "Node not found" to the NFC form. `nfc()` is for
  dictionary keys; keep the original path for `run_cli` arguments.
- **`as_local()`** when comparing a remote path with a local file: the CLI
  replaces `:` and other characters when writing to disk.
- **Dry-run by default**: anything that deletes or trashes requires
  `--apply`, shows the list first, and refuses to leave an album empty.
  One exception, local only: `file-backup.py` and `photo-backup.py` with
  `cleanup = yes` (the default) keep the backup in step with Proton without
  asking, through the shared helpers at the end of `protonlib.py`. They
  delete a file (or an album link) only when the same content (sha1) stays
  in the backup, move the rest to `deleted_dir/<date>/` (default
  `deleted/files` / `deleted/photos` next to the backup folder, so both
  backups on one disk share one `deleted` folder), which they never empty, run only after every download
  succeeded, and stop when more than 10% of the backup would go.
- **Resumable**: every long operation writes a state file and resumes from
  it. A new phase needs its own checkpoint.
- **Write state and saved inventories with `protonlib.write_json`** (or a
  `.partial` file then `os.replace`): an interrupted write must leave the
  previous version, never a truncated file another script can't read.
- **One reuse option, `--reuse-scan`**, for anything slow read from Proton
  (Drive scan, Photos timeline, album list), with `protonlib.suggest_reuse`
  before reading it again.
- **Read-only unless stated**: the header's SAFETY section says what a script
  can touch; keep it accurate.
- **Uploads go through a generated script, never run by the tools**: the
  user reviews it first. Drive files are copied into the folder synced by
  the Proton Drive app (`drive-compare.py`): a missing file never
  overwrites anything, and only a file whose newer version the user chose
  (`winner = folder`/`newer`, or `c` in the review) replaces Proton's, which
  keeps the old one in its version history; photos go through `photo upload`
  (`protonlib.write_upload_script`), since Photos isn't a folder. Both
  scripts must skip files that are empty at run time (online-only
  placeholders read as 0 bytes and would be uploaded empty) and must run on
  macOS bash 3.2.
- **When in doubt, report missing**: a false "present" loses data when the
  old copy is deleted; a false "missing" costs a duplicate. One deliberate
  exception, asked for by the user: `drive-compare.py` matches an online-only
  placeholder to a moved file on Proton by name (there's no content to hash),
  and the report counts those matches separately so they stay visible.
