# proton_backup_public

[![Tests](https://github.com/enrico-saluzzi/proton_backup_public/actions/workflows/tests.yml/badge.svg)](https://github.com/enrico-saluzzi/proton_backup_public/actions/workflows/tests.yml)

Scripts to back up, verify and maintain a **Proton Drive** library (files *and*
Photos) from the command line, built around the official `proton-drive` CLI.

Written by **Enrico Saluzzi** during a migration from Dropbox to Proton Drive
(August 2026), after finding that the macOS desktop client couldn't enumerate
a large archive in reasonable time while the official CLI could. They have
been used since then for a monthly offline backup of a ~44,000-file Drive and
a ~36,000-photo library onto an external SSD.

- Python 3 standard library only: nothing to `pip install`.
- Every long-running script is **interruptible and resumable**.
- Everything that deletes or trashes on Proton is **dry-run by default**.
- Written and tested on **macOS** only. On Linux or Windows, try them on a
  copy first: local paths, disk locations and the generated upload scripts
  (bash) may need some thought there.

> Independent project, not affiliated with or endorsed by Proton AG.

---

## Getting started

1. Get the scripts, with git or as a ZIP (green **Code** button → **Download ZIP**
   on the repository page):

   ```bash
   git clone https://github.com/enrico-saluzzi/proton_backup_public.git
   cd proton_backup_public
   ```

   Keep all the files together: the scripts import `protonlib.py` from next to
   themselves.

2. Install the official Proton Drive CLI, `proton-drive`, and log in:

   ```bash
   proton-drive auth login
   ```

3. Run any script with `--help`: each one also has a detailed header
   explaining why it exists, what it does and what it can touch.

| Requirement | Needed by |
|---|---|
| Python 3.9 or later (`python3 --version`; on macOS it comes with the Command Line Tools) | all scripts |
| The Proton Drive CLI `proton-drive`, logged in | all scripts |
| `exiftool` (`brew install exiftool`) | `photo-redate.py --apply` and `--places`; optional for `photo-compare.py` |

---

## At a glance

Six scripts, one per task: two for Drive files, four for Photos. Each runs as a
single command and does everything it needs by itself.

### Files (Proton Drive)

| Script | What it does |
|---|---|
| [`file-backup.py`](#monthly-backup) | backs up the Drive files to a local disk |
| [`drive-compare.py`](#migrating-from-another-cloud-eg-dropbox) | checks that a folder (e.g. Dropbox, or a copy on a disk) is all on Drive, and copies over what's missing |

Both start by scanning Proton Drive through the CLI: path, size, date and **sha1** of every file. The CLI lists one folder per call, three calls in parallel: count about a second per folder, so **half an hour or more** for a Drive with a few thousand folders. A call that hangs is given up after a minute and tried again, with 2 and then 4 minutes for a folder that is just very big. Before the parallel calls, one listing of the root gets all the time it needs: the CLI first brings its local cache up to date with what changed on Proton, which with a large cache can take minutes ("Proton CLI is updating its local cache"), and cut short it would start over in every call. 

`--root` picks the remote folder (default `/my-files`, the whole Drive). The scan is saved in `~/drive-sync-logs`: if it's interrupted or some folder can't be read, the command stops, and running it again resumes the scan; `--reuse-scan` skips it and uses the last complete one. 

A new scan replaces the last complete one only when it completes, so stopping it never loses the previous scan. When the last complete scan is less than an hour old, the script says so and waits 10 seconds before scanning again: Ctrl-C, then `--reuse-scan`, if nothing changed on Proton since. The two scripts share the scan, so only one can scan a given folder at a time: the second one stops and says to wait and then use
`--reuse-scan`.

Both read their choices from a **profile** in `config.ini`, like every other script: see [Config.ini](#configini).

### Photos (Proton Photos)

| Script | What it does |
|---|---|
| [`photo-backup.py`](#monthly-backup-1) | backs up Photos, in year folders and albums |
| [`photo-compare.py`](#migrating-from-another-cloud-eg-camera-uploads) | checks that a local photo folder (e.g. Camera Uploads) is all in Photos, and writes a script to upload what's missing |
| [`photo-prune.py`](#pruning-photos) | trashes on Proton the photos you deleted from the backup while browsing it |
| [`photo-redate.py`](#fixing-dates-of-scanned-photos), then `--apply` | fixes the date of scanned prints that sit in the wrong year; with [`--places`](#giving-photos-a-place), gives photos without GPS a place |

The photo scripts use profiles too, in the same file: `[photo-backup ssd]`
(the backup folder, the albums) and `[photo-compare camera]` (the folder to
check). `photo-prune.py` and `photo-redate.py` work on the backup of the
`photo-backup` profile with the same name: see [Config.ini](#configini).

Like the Drive scan, what the photo scripts read from Proton is saved and
reusable with the same option, `--reuse-scan`: the timeline and the album
list (`photo-backup.py`, in the backup folder) and the timeline
(`photo-compare.py`, in `~/drive-sync-logs`). The same hint appears when the
saved copy is less than an hour old, and the files are only replaced once
they're written completely.

The Photos section isn't synced by the desktop client and isn't a filesystem
path: it only exists through the CLI's `photo` and `album` commands, which is
what these scripts use. In the backup, photos are matched to local files by
**content** (sha1), not by name: the CLI renames duplicates, and identical
content can exist under several uids.

### Config.ini

All six scripts read their settings from one file,
`~/.config/proton-backup/config.ini` (another one with `--config`).
[`config.example.ini`](config.example.ini) is a complete example, with every
setting explained.

**Profiles.** The file has one section per profile, named
`[<script> <profile>]`. The profile name is yours: it usually names a disk or
a folder (`ssd`, `dropbox`, `camera`). One script can have several profiles,
e.g. `[drive-compare dropbox]` and `[drive-compare disk]` for two folders to
check:

```bash
./drive-compare.py dropbox     # the [drive-compare dropbox] profile
./drive-compare.py             # enough when drive-compare has a single profile
./drive-compare.py ~/Dropbox   # a folder instead of a profile: the defaults apply
```

A profile only needs the settings that differ from the defaults:

```ini
[DEFAULT]
; shared by every profile
proton_root = /my-files

[file-backup ssd]
dest = /Volumes/MyBackupDisk/proton-files

[photo-backup ssd]
dest = /Volumes/MyBackupDisk/proton-photos
albums = yes

[photo-compare camera]
folder = ~/Dropbox/Camera Uploads
tz = Europe/Rome
upload_script = yes
```

**Where each value comes from**, the later winning:

1. the script's default;
2. `[DEFAULT]`, shared by every profile;
3. the profile's section;
4. an option on the command line (`--winner ask`, `--tz Europe/Rome`, ...), for
   that run only: it's never saved.

**`--setup` writes the file.** `./<script>.py --setup NAME` creates the
profile `[<script> NAME]`, or changes it if it exists. It asks one question at
a time, with the current value in brackets: Enter keeps it, Ctrl-C quits
without writing anything. Then it writes the whole file again, with every
setting preceded by its explanation. Comments you added by hand are replaced
by those explanations. If `config.ini` is a symlink (e.g. to a private
repository), it stays one. You can also edit the file by hand: when a script
starts it checks the choices (`yes`/`no`, ...) and the numbers, and stops on
a value it doesn't accept.

**One backup, three scripts.** `photo-prune.py` and `photo-redate.py` work on
the backup made by `photo-backup.py`, so they take its folder from the
`photo-backup` profile with the same name: `./photo-prune.py ssd` uses the
`dest` of `[photo-backup ssd]`. The folder is written in one place. Their own
sections only hold their own settings and are optional. `photo-prune.py` has
no `--setup`: its one setting, `timeout`, is edited by hand.


**What each script can be told.** The defaults are in brackets.

| Section | Setting | What it decides |
|---|---|---|
| `[DEFAULT]` | `proton_root` (`/my-files`) | the Proton folder to work on; `/my-files` is the whole Drive |
| `[drive-compare <name>]` | `folder` | the folder to compare with Drive (e.g. `~/Dropbox`, or a copy on a disk) |
| | `exclude` | top-level subfolders to skip, comma-separated, exact names |
| | `compare_by` (`content`) | `content`: identical files verified by sha1 · `size`: trust name and size |
| | `winner` (`proton`) | same file, different content: `proton` keeps Drive's · `folder` copies the folder's over it · `newer` picks the most recently modified · `ask` lists it among the decisions |
| | `moved`, `proton_only` (`hide`) | files moved on Drive, files only on Drive: `hide` counts them · `list` shows them in the report |
| | `copy_script` (`no`) | `yes`: the copy script also copies the files missing on Drive |
| | `review_max` (`20`) | asks file by file when at most this many need a decision (`0` = never) |
| | `ignore_file` | paths never reported again (default `~/.config/proton-backup/ignore-<profile>.txt`) |
| | `proton_folder` | the folder synced by the Proton Drive app (found automatically) |
| `[file-backup <name>]` | `dest` | the backup folder, e.g. on an external disk |
| | `verify` (`yes`) | recompute the sha1 of every local file: catches a corrupted file of the same size |
| | `cleanup` (`yes`) | the backup follows Drive: what was deleted on Drive is moved to `deleted_dir` |
| | `deleted_dir` | where cleanup moves it, one folder per date (default `deleted/files` next to the backup) |
| | `workers` (`3`), `batch` (`20`), `timeout` (`1800`) | parallel calls while scanning, files per download, seconds per download |
| `[photo-backup <name>]` | `dest` | the photo backup folder, one subfolder per capture year |
| | `albums` (`no`), `album_dir` (`album`) | `yes`: rebuild every album as a folder of hard links, in `album_dir` (same disk) |
| | `cleanup` (`yes`) | the backup follows Photos: deleted photos to `deleted_dir`, extra copies deleted, album folders updated |
| | `deleted_dir` | where cleanup moves them (default `deleted/photos` next to the backup) |
| | `batch` (`5`), `timeout` (`300`) | photos per CLI call, seconds per call |
| `[photo-compare <name>]` | `folder` | the local photo folder to check, with its subfolders |
| | `tz` | time zone of capture times written without one, e.g. `Europe/Rome` (this Mac's) |
| | `tolerance` (`1`) | seconds of tolerance on capture times |
| | `exif` (`yes`) | read the date with `exiftool` when the file name has none |
| | `upload_script` (`no`), `batch` (`20`) | `yes`: also write a script uploading the missing photos, `batch` per command |
| | `album` | the photos also go into this album, created if missing: see [Putting photos in an album](#putting-photos-in-an-album) |
| `[photo-prune <name>]` | `timeout` (`120`) | seconds per CLI call; the backup comes from `[photo-backup <name>]` |
| `[photo-redate <name>]` | `exclude`, `exclude_file` | albums to leave alone: comma-separated, or one per line in a file |
| | `wait` (`20`), `timeout` (`600`) | with `--apply`: seconds before looking for the re-uploaded photos; seconds per call |

---

## Workflows

In the examples, `B` is the backup disk:

```bash
B=/Volumes/MyBackupDisk
```

### Files (Proton Drive)

#### Monthly backup

> **First run:** `./file-backup.py --setup ssd` asks where the backup goes and
> writes the `[file-backup ssd]` profile to `config.ini` (or write the profile by hand: see [Config.ini](#configini)).

Then, every month:

```bash
./file-backup.py
```

- The backup verifies by content by default (`verify = yes`): it recomputes
  the sha1 of every local file, the only check that catches a corrupted file
  of the exact same size. Expect roughly 20 minutes per 150 GB. `--no-verify`
  skips it for one run.
- If the disk isn't plugged in, the script stops instead of creating the
  backup folder on the internal disk. (A folder path given on the command
  line, `./file-backup.py $B/proton-files`, is created if missing.)
- The backup follows Proton instead of keeping old files forever
  (`cleanup = yes`, the default; `cleanup = no` or `--no-cleanup` turns it
  off):
  - a file **moved or renamed** on Proton: its old copy is deleted, once the
    same content (sha1) is in the backup at the new path;
  - a file **deleted** on Proton: it's moved, with its path, to
    `deleted/files/<date>/` next to the backup folder (e.g.
    `/Volumes/Disk/deleted/files` for `/Volumes/Disk/proton-files`; the photo
    backup uses `deleted/photos`), in case the deletion was a mistake.
    Another folder: `deleted_dir` in the profile, needed when the backup
    folder is the root of a disk. The script never empties it; at the end of
    a run it says what it moved there today: delete what you no longer need.

  Folders left empty are removed. The cleanup runs only after every download
  succeeded, and stops if more than 10% of the backup would go (usually a
  wrong folder or `proton_root`): `--force-cleanup` if it's really what you
  want. With `cleanup = no` those files are only listed.
- `--dry-run` shows what would be downloaded and cleaned up.

Note: Proton reports these hashes as `sha1Verified: false`, i.e. declared by
the uploading client, not recomputed by the servers. Verification confirms
the backup matches what Proton *declares* to hold.

#### Migrating from another cloud (e.g. Dropbox)

> **First run:** `./drive-compare.py --setup dropbox` asks for the folder to
> check and writes the `[drive-compare dropbox]` profile to `config.ini`
> (or write the profile by hand: see [Config.ini](#configini)).

Before deleting the old copy, check that nothing in it is missing on Drive
(for the camera folder, see *Photos* below). The same check works later on any
copy of your files, e.g. on a disk.

Then compare whenever you want:

```bash
./drive-compare.py dropbox      # or just ./drive-compare.py with a single profile
```

The profile name is how the folder is called in the report ("Only in
dropbox"). A path works too (`./drive-compare.py ~/Dropbox`): the defaults
apply and the folder is called "folder". Options on the command line
(`--winner ask`, `--exclude "Camera Uploads"`, ...) override the profile.

What it does with each file in the folder:

| Situation | What happens |
|---|---|
| same path on Drive, same content (sha1) | identical, counted |
| same path, different content | decided by `winner`: `proton` keeps Drive's (default), `folder` copies the folder's over it, `newer` picks the most recently modified, `ask` lists it |
| not at that path, but found elsewhere on Drive | moved or renamed, counted (`moved = list` to see them) |
| listed in the ignore file | counted: deleted from Drive on purpose, or a different version where Drive's is kept |
| system files, content of macOS packages | counted (Drive stores a package as one `.pkgf` file) |
| nowhere on Drive | **needs a decision**, with a note if something with that name is in the Proton trash |

Files only on Drive are counted, or listed with `proton_only = list`.

The result is **one report**, `~/drive-sync-logs/drive-compare-<profile>-<timestamp>.txt`:
what needs a decision on top, counts of everything else below. `--details`
appends the full lists to it.

- Moved files are found by sha1 when the file is on disk. An online-only
  placeholder has no content to hash, so it's matched **by name** (and size,
  when the placeholder reports it): the report says how many were matched by
  name only. Make the folder **available offline** for a check by content.
- The **ignore file** (`~/.config/proton-backup/ignore-<profile>.txt`) lists
  paths never reported again: deleted from Drive on purpose, or a different
  version where Drive's is kept. One per line, a folder covers everything
  under it, `*` and `?` work as in the shell.
- The **Proton trash** is read only as a hint: the CLI can't list what's
  inside a trashed folder, and the trash is emptied after a while.
- If at most `review_max` files (default 20) need a decision and you're in a
  terminal, the script asks for each one: **c** copy to Drive (over Drive's
  version, for a different one), **i** ignore forever (added to the ignore
  file: deleted on purpose, or keep Drive's version), **s** skip, **q** stop
  asking. With more
  files there's only the report: a review of hundreds of files never ends.
- If the content landed in a subfolder on Drive (check with
  `proton-drive filesystem list /my-files`), set `proton_root` (or `--root`)
  to it, e.g. `/my-files/Dropbox`.
- `exclude` takes top-level folder names, exact match, and applies to both
  sides.

When there's something to copy (files where the folder wins, files you chose
**c** for, and with `copy_script = yes` every file missing on Drive), the
script also writes `copy-to-proton-<profile>-<timestamp>.sh`: it copies those
files into the folder synced by the Proton Drive app, at the same relative
path, creating subfolders as needed, and the app uploads them in the
background. Missing files never overwrite anything; a file where the folder's
version wins replaces Drive's, which keeps the old one in its version
history. The script is only written, not run: review it, run it, wait for the
app to finish syncing, then compare again.

The Proton Drive folder is found automatically in `~/Library/CloudStorage`
(with `--root /my-files/Work`, its `Work` subfolder). If there are several
(e.g. an old copy with a date in its name, left by a sync reset), the one
linked to the app is used. If it can't be found, pass it with
`proton_folder` (or `--proton-folder`). As a safety check, the script isn't written if none of the
scanned top-level folders exist in the chosen folder.

### Photos (Proton Photos)

#### Monthly backup

> **First run:** `./photo-backup.py --setup ssd` asks for the photo folder,
> whether to build the albums, and where, and writes the `[photo-backup ssd]`
> profile to `config.ini` (or write the profile by hand: see [Config.ini](#configini)).

Then, every month:

```bash
./photo-backup.py
```

The result is two views of the same photos: `proton-photos/<year>/` in
chronological order, and `proton-albums/<album>/` organized like on Proton.

- Downloads go in batches of 5 (`batch`): bigger batches time out often on
  large libraries, and every timeout wastes the whole batch. If many calls
  time out, a shorter `timeout` than the default 300 s can make the run
  faster: a stuck call is given up sooner and retried on the next run.
- `album_dir` must be on the same disk as the photos: the albums are hard
  links. `--no-albums` skips them for one run.
- If the disk isn't plugged in, the script stops instead of creating the
  backup folder on the internal disk.
- The backup follows Proton (`cleanup = yes`, the default; `cleanup = no`
  or `--no-cleanup` turns it off), with the same rules as the file backup:
  - a photo **deleted** on Proton (a local file whose content is no longer
    on Proton, e.g. the old version of a photo re-dated with
    `photo-redate.py`) is moved to `deleted/photos/<date>/<year>/`
    next to the backup folder (`deleted_dir` for another place). A file
    named like a Proton photo that has no file in the backup is kept
    instead: it may be a copy converted by the browser (`--import`);
  - an **extra copy** of a photo already in the backup (same sha1, e.g.
    `IMG_1 (1).jpg` next to `IMG_1.jpg`) is deleted, and album links that
    used it move to the copy that stays;
  - **album folders** lose the photos no longer in their album, and the
    folders of albums deleted on Proton go. These are only links to the
    photo files; one that was the last copy of a photo goes to
    `deleted/photos` instead.

  It runs only after every download succeeded and stops if more than 10%
  of the backup would go (`--force-cleanup`). `--dry-run` shows it, with the
  albums as they were at the last run.
- The summary reports, with a full list next to the photos:
  - photos **deleted from the backup but still on Proton**: deleted on
    purpose, see *Pruning photos*; by accident, run again with
    `--redownload-missing`;
  - **local files that match no Proton photo** (`unrecognized-photos.txt`):
    with cleanup on, only the ones it kept.
- Photos that can't be downloaded through the CLI (typically iOS edits,
  `_modified`) can be downloaded by hand from the web interface and added with
  `--import ~/Downloads`.

#### Migrating from another cloud (e.g. Camera Uploads)

> **First run:** `./photo-compare.py --setup camera` asks for the folder, the
> time zone and whether to write the upload script, and writes the
> `[photo-compare camera]` profile to `config.ini` (or write the profile by hand: see [Config.ini](#configini)).

Typical case: a Dropbox `Camera Uploads` folder, while the same phone also
synced its photos to Proton Photos. Exclude that folder from `drive-compare.py`
and check it against the Photos section instead:

```bash
./photo-compare.py camera    # or just ./photo-compare.py with a single profile
```

(or, without a profile, `./photo-compare.py ~/Dropbox/"Camera Uploads" --upload-script`)

Names can't be compared (Dropbox renames uploads after their capture time,
the phone uploads `IMG_1234.HEIC`), and the bytes often differ too. So photos
are matched by **identical content** when the file is on disk, otherwise by
**capture time** (from the Dropbox file name, which works even on online-only
placeholders, or from EXIF), one Proton photo per local file, same kind
(photo/video). Times without a zone are read in this Mac's time zone (`tz` in
the profile, or `--tz`, to change it).

- Each missing photo comes with a reason. "The Proton photo at that time
  matches another local file" means two local photos share the same second
  (a burst, or a duplicate made by Dropbox): worth a look.
- When in doubt a photo is reported missing: re-uploading costs at worst a
  duplicate, missing it costs the photo. Photos taken in another time zone
  may show up as missing for the same reason.
- The upload script uses `photo upload -c rename` and skips files that are
  empty when it runs: make the folder **available offline** before running it.
- Photo libraries (`.photoslibrary` and the like) are skipped and named: they
  also hold previews and thumbnails. Export the photos first (Photos: File →
  Export → Export Unmodified Original) and compare the exported folder.
- The Proton timeline is saved in `~/drive-sync-logs/proton-photo-timeline.json`;
  `--reuse-scan` reuses it instead of reading it again while you iterate,
  like the Drive scan.

#### Putting photos in an album

> **First run:** `./photo-compare.py --setup wedding` asks for the folder and,
> with the upload script, the album, and writes the `[photo-compare wedding]`
> profile to `config.ini` (or write it by hand, as below).

Photos received from someone else, to go into an album, some of them maybe
already in the library: `album` in the profile (or `--album`) puts every photo
of the folder in that album, the ones uploaded and the ones already there.

```ini
[photo-compare wedding]
folder = ~/Downloads/Wedding photos
upload_script = yes
album = 2026 - Wedding
```

```bash
./photo-compare.py wedding   # writes the script: review it, then run it
```

The script, in one run:

1. creates the album if it doesn't exist;
2. uploads the missing photos;
3. adds to the album the photos already on Proton;
4. runs `photo-compare.py --finish-album`: the CLI doesn't say which uid an
   upload got, so it reads the timeline again, finds the photos just
   uploaded by content and adds them. A photo Proton hasn't indexed yet is
   looked for again a few times, 30 seconds apart; any still missing are
   listed, with the command to run later.

Running the comparison again then says "Every local photo is on Proton, and
in the album." Photos already in the album are left alone, and the album is
matched by its exact name: two albums with that name stop the comparison.
Setting `album` also writes the upload script.

#### Pruning photos

> **First run:** there's no `--setup`: it works on the backup of the
> `photo-backup` profile with the same name, so set that one up first
> ([Monthly backup](#monthly-backup-1)). An optional `[photo-prune ssd]`
> section in `config.ini` only sets the timeout.

Delete the photos you don't want **from the backup, in Finder**, looking at
them (the macOS Trash is your safety net). Then:

```bash
./photo-prune.py --from-missing --dry-run
./photo-prune.py --from-missing --apply
```

It trashes on Proton the photos that the photo backup reports as "deleted from
the backup, still on Proton" (`photos-deleted-locally.txt`). Then run the
monthly photo backup again. Proton's trash has no expiry.

#### Fixing dates of scanned photos

> **First run:** `./photo-redate.py --setup ssd` asks which albums to leave
> alone (`exclude_file`) and writes the `[photo-redate ssd]` profile to
> `config.ini` (or write the profile by hand: see [Config.ini](#configini)). It works on the backup of the
> `photo-backup` profile with the same name.

Prints scanned years later have a capture date that is technically right but
semantically wrong: a 2003 event shows up in 2019. If your albums are named
starting with the year (`2003 - Holiday in Rome`), the albums know better:

```bash
./photo-redate.py                    # plan only
./photo-redate.py --apply --limit 5  # try a few
./photo-redate.py --apply
```

Proton uses `DateTimeOriginal` for the timeline but has no command to edit
metadata, so the only way is to re-upload a corrected copy. `--apply` uses the
plan you reviewed, and is resumable.

- **Videos are skipped**: QuickTime date tags are ignored and a re-uploaded
  video lands at its upload date.
- **Side effect**: editing an album moves it to the top of the album list on
  Proton, and the order can't be changed.
- **Every album**: the corrected copy goes back into every album that held
  the photo, and the old one is trashed only once it's in all of them.

#### Giving photos a place

Photos from a camera without GPS, or from a phone with location turned off,
have no place, and apps with a map (e.g. a self-hosted gallery reading the
backup) leave them out. For a trip the dates tell the places, so write them
in a file, one per trip:

```
album 2019 - Japan
clock +7 DSC-RX100
# from (local date and time)   latitude   longitude   place
2019-04-02                     35.6762    139.6503    Tokyo
2019-04-08 14:00               35.0116    135.7681    Kyoto
```

- `album`: every photo of this album (the line can repeat).
- `clock`: hours to add to a camera's clock to get the local time, by its
  EXIF model, for a camera left on the time of home. The plan lists every
  camera with its photo count, so a wrong clock shows up as photos at 3 a.m.
- Each place holds from its date (and time) until the next row; south and
  west are negative.

```bash
./photo-redate.py --places japan.txt                    # plan, day by day
./photo-redate.py --places japan.txt --apply --limit 5  # try a few
./photo-redate.py --places japan.txt --apply
```

The photos are re-uploaded as for the dates, with the place written by
`exiftool` and the capture date untouched. Photos that already have a place
are left alone, and videos are skipped. Then run the monthly photo backup
again, so the backup gets the new copies.

---

## Files the scripts write

| File | Written by | Used by |
|---|---|---|
| `~/.config/proton-backup/config.ini` (the profiles) | `--setup` of any script, or you | all scripts |
| `~/drive-sync-logs/<root>.tsv` (the last complete Drive scan; `.partial`, `.state`, `.queue` while a scan is under way or interrupted) | `file-backup.py`, `drive-compare.py` | the same, with `--reuse-scan`; the next scan, for its percentage |
| `.proton-photo-inventory.json`, `.proton-photo-state.txt` | `photo-backup.py` | all photo scripts |
| `.proton-photo-map.json` (uid → local file) | `photo-backup.py` | `photo-prune.py`, `photo-redate.py` |
| `.proton-albums.json` | `photo-backup.py --albums` | `photo-prune.py`, `photo-redate.py` |
| `photos-deleted-locally.txt`, `unrecognized-photos.txt`, `photos-not-downloaded.txt` | `photo-backup.py` | you |
| `redate-plan.json`, `reupload-state.json` | `photo-redate.py` | `photo-redate.py --apply` |
| `geotag-plan.json`, `geotag-state.json` | `photo-redate.py --places` | `photo-redate.py --places --apply` |
| `prune-state.json` | `photo-prune.py` | the same, to resume |
| `~/drive-sync-logs/proton-photo-timeline.json` | `photo-compare.py` | `photo-compare.py --reuse-scan` |
| `~/drive-sync-logs/.photo-timeline-count` (photos found by the last timeline read) | every photo script that reads the timeline | the next read, for its percentage |
| `~/.config/proton-backup/ignore-<profile>.txt` | `drive-compare.py` review (`i`), or you | `drive-compare.py` |
| `~/drive-sync-logs/drive-compare-<profile>-<timestamp>.txt` (the report) | `drive-compare.py` | you |
| `~/drive-sync-logs/copy-to-proton-*.sh` | `drive-compare.py`, when there's something to copy | you, after reviewing it |
| `~/drive-sync-logs/photos-upload-*.sh` | `photo-compare.py --upload-script` | you, after reviewing it |

Photo files live in the photo backup folder; Drive inventories, comparison
reports and upload scripts in `~/drive-sync-logs`; your choices in
`~/.config/proton-backup`.

---

## Lessons learned the hard way

**Online-only files report size 0.** Any tool that reads content (`git add`,
`tar`, `cp`, checksums) works on nothing without complaining. It doesn't fail:
it succeeds and produces a false result.

```bash
find FOLDER -type f -not -path '*/.git/*' -size 0 | wc -l
```

**The tool that does the work can't be the one that verifies it.** A check
that compares two sides produced by the same process will happily confirm the
same mistake on both.

**After every bulk operation, count the result with a different command.** It
catches errors that a "successful" output hides.

**CLI commands can exit successfully without doing anything.** `photo upload`
without `-c` asks for confirmation on stdin, uploads nothing, and returns 0.
Verify the effect, never the exit code.

**A sha1 doesn't identify a photo**: the same content can exist several times
under different uids. To recognize a new upload, diff the timeline before and
after.

**Normalize names for comparing, not for calling.** Proton keeps accents in
NFD on macOS: pass it the NFC form and it answers "Node not found".

**macOS doesn't allow `:` in file names** and the CLI replaces it with `_`.
Without accounting for that, the same file is both missing and orphaned.

**Enumerating Proton through the File Provider costs ~70 ms per file** and
gives no hashes. The CLI costs about a second per folder, returns the sha1 of
every file and works on a headless machine: slow too on a large Drive, so the
scan is saved, resumable, and reusable with `--reuse-scan`.

**The Photos section** isn't synced by the client and isn't a filesystem path:
it only exists through `photo timeline`, `photo download` and `album list`,
commands that are present in the CLI but not documented, and may change.

---

## Troubleshooting the macOS client

```bash
ps -Ao pcpu,comm | grep -i fileproviderd     # above 100% = problem
```

- **Logging out and back in from the app** fixes in seconds what a full resync
  fails to fix in hours.
- After logging out from the app, **run `proton-drive auth login` again**: the
  sessions are separate and the CLI otherwise hangs without saying so.
- Don't empty the trash from the web while a resync is running.
- `killall fileproviderd` is harmless: launchd restarts it.

---

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Standard library only. The tests run against temporary folders and a fake
`proton-drive`: they never touch your files or your Proton account.

GitHub Actions runs them on macOS, with Python 3.9 and the latest release, on
every push to `main` and every pull request
([`tests.yml`](.github/workflows/tests.yml)).

---

## License

MIT, see [LICENSE](LICENSE). Copyright (c) 2026 Enrico Saluzzi.

You can use, modify and redistribute these scripts freely, including in
commercial projects, as long as the copyright notice is kept. If they help
you, a mention is appreciated.
