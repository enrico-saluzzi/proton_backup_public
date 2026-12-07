#!/usr/bin/env python3
# Author: Enrico Saluzzi
# Copyright (c) 2026 Enrico Saluzzi
# SPDX-License-Identifier: MIT
"""
photo-redate.py - Fix the date of scanned photos on Proton, using the albums,
or give photos a place, from a table of dates and places (--places).

WHY
  Prints photographed or scanned years later have a capture date that is
  technically right (when the button was pressed) but semantically wrong: on
  Proton's timeline they land in the year of the scan, not of the event. A
  2003 holiday shows up in 2019. The right information lives in the albums,
  which you built by hand.

TWO STEPS
  1. PLAN (default): for every album whose name starts with a year
     ("2003 - Holiday in Rome"), compare that year with the capture date of
     each photo and plan a correction for those that don't match. The new
     date takes the day and month of the MOST RECENT photo of the album that
     already has the right year, so the corrected photos group on the
     timeline next to the others of the same event (January 1st if none has
     the right year). The plan is printed and saved as redate-plan.json.
     Nothing is changed. Albums that start with a year but deliberately hold
     photos from other years (e.g. "2023 - Christmas" with old family
     photos) can be left out with --exclude or --exclude-file.

  2. --apply: applies the SAVED plan, i.e. the one you reviewed. Proton
     places photos using DateTimeOriginal but has no command to edit the
     metadata of a photo already uploaded, so for each photo it:
       0. reads the timeline BEFORE uploading, to recognize the new uploads
          by difference (sha1 alone can't: photos may share the same content)
       1. copies the local file into a work folder and fixes its EXIF dates
          with exiftool
       2. uploads the corrected copy (`photo upload -c rename`)
       3. reads the timeline again and finds each new uid by sha1, among the
          photos that weren't there before
       4. adds the new photo back to every album that held the old one
       5. moves the old version to Proton's trash
       6. restores the original file name on the new copy (--skip-rename
          to skip)
     The original is trashed ONLY after the new copy has been uploaded,
     found and put back in its albums; Proton's trash has no expiry. Every
     step is saved in reupload-state.json: an interruption neither loses
     work nor creates duplicates, just run --apply again.

  Needs a photo backup made with photo-backup.py --albums (timeline, album
  list and the uid -> file map), and exiftool for --apply
  (brew install exiftool).

PLACES (--places FILE)
  Photos from a camera without GPS, or from a phone with location turned
  off, have no place, so apps with a map (e.g. a self-hosted gallery reading
  the backup) can't show them. For a trip the places are easy to tell from
  the dates. --places FILE plans that instead of dates, and --apply
  --places FILE re-uploads the photos the same way, with the place written
  by exiftool and the capture date untouched. The file, one per trip:

      album 2019 - Japan
      clock +7 DSC-RX100
      # from (local date and time)   latitude   longitude   place
      2019-04-02                     35.6762    139.6503    Tokyo
      2019-04-08 14:00               35.0116    135.7681    Kyoto

  album   the photos to work on: every photo of these albums (repeatable);
          the exclusions don't apply
  clock   hours to add to a camera's clock to get the local time, by the
          EXIF Model: a camera left on the time of home. Without it, a
          camera's clock is taken as local time.
  rows    each place holds from its date (and time, 00:00 if none) until
          the next row; photos taken before the first row get no place.
          Latitude and longitude in decimal degrees, south and west negative.

  Photos that already have a place are left alone, and videos are skipped
  (see LIMITS). The plan reads the dates with exiftool, so it needs it too;
  it's saved as geotag-plan.json, the progress of --apply in
  geotag-state.json.

LIMITS
  - Videos are skipped: Proton ignores the QuickTime date tags and places a
    re-uploaded video at its upload date. --include-video tries anyway.
  - Editing an album moves it to the top of the album list on Proton, and
    there's no way to change that order.
  - The CLI exits 0 even when an upload does nothing: that's why the new
    photo is looked for on the timeline instead of trusting the exit code.

PROFILES
  The backup folder comes from the photo-backup.py profile of the same name
  ([photo-backup <name>] in ~/.config/proton-backup/config.ini, or --config):
  ./photo-redate.py ssd works on its dest, and with a single photo-backup
  profile ./photo-redate.py is enough. An optional [photo-redate <name>]
  section holds this script's own settings (exclude, exclude_file, wait,
  timeout); create it with ./photo-redate.py --setup ssd. A folder path works
  too. Command-line options override the profile.

USAGE
  ./photo-redate.py                                    # plan, with the only profile
  ./photo-redate.py --apply --limit 5                  # try a few
  ./photo-redate.py --apply
  ./photo-redate.py /path/to/backup/proton-photos --exclude-file excluded.txt
  ./photo-redate.py --places japan.txt             # plan the places
  ./photo-redate.py --places japan.txt --apply

  Afterwards, run photo-backup.py again to bring the backup in line.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta

import protonlib

ALBUM_MAP = ".proton-albums.json"
INVENTORY = ".proton-photo-inventory.json"
PHOTO_MAP = ".proton-photo-map.json"
PLAN = "redate-plan.json"
STATE = "reupload-state.json"
PLACES_PLAN = "geotag-plan.json"
PLACES_STATE = "geotag-state.json"
VIDEO_EXT = (".mov", ".mp4", ".m4v", ".avi", ".3gp")
EXIF_BATCH = 200


SCRIPT = "photo-redate"
HELP = {k: h for k, _, h in protonlib.PROFILE_SETTINGS[SCRIPT]}


def parse_args():
    p = argparse.ArgumentParser(
        description="Fix the date of scanned photos on Proton, using the albums.",
        epilog="Settings: ~/.config/proton-backup/config.ini (see config.example.ini). "
               "The backup folder comes from the photo-backup profile of the same name.")
    p.add_argument("target", nargs="?",
                   help="a photo-backup profile (optional when there's only one), "
                        "or the photo backup folder")
    p.add_argument("--setup", action="store_true",
                   help="create or change this script's settings for the profile TARGET")
    p.add_argument("--config", default=protonlib.CONFIG_PATH,
                   help="configuration file (default ~/.config/proton-backup/config.ini)")
    g = p.add_argument_group("settings (override the profile)")
    g.add_argument("--exclude", help="album names to leave alone, comma-separated")
    g.add_argument("--exclude-file",
                   help="file with one album name per line (# for comments)")
    g.add_argument("--wait", type=int,
                   help="with --apply: seconds to wait before looking for the uploads "
                        "(default 20)")
    g.add_argument("--timeout", type=int, help="timeout per CLI call, in seconds (default 600)")
    p.add_argument("--places", metavar="FILE",
                   help="give photos a place from this table of dates and places, "
                        "instead of fixing dates (see PLACES in the header)")
    p.add_argument("--max-print", type=int, default=40)
    p.add_argument("--apply", action="store_true",
                   help="apply the saved plan on Proton (re-upload, re-add, trash)")
    p.add_argument("--limit", type=int, default=0, help="with --apply: handle at most N photos")
    p.add_argument("--include-video", action="store_true",
                   help="with --apply: try videos too (Proton ignores their dates)")
    p.add_argument("--skip-rename", action="store_true",
                   help="with --apply: don't restore the original name on the new copy")
    p.add_argument("--work", default=None,
                   help="with --apply: work folder (default: _reupload in the backup folder)")
    p.add_argument("--exiftool", default="exiftool")
    p.add_argument("--cli", default=protonlib.DEFAULT_CLI)
    a = p.parse_args()
    a.config = os.path.expanduser(a.config)
    if a.places:
        a.places = os.path.expanduser(a.places)
    return a


def resolve_settings(a):
    """Settings for this run, copied onto `a` (a.dest, a.excluded, a.wait,
    a.timeout, a.work)."""
    cfg = protonlib.read_config(a.config)
    name = protonlib.choose_profile(cfg, SCRIPT, a.target, a.config)
    s = protonlib.load_settings(cfg, SCRIPT, name)
    if name is None:
        s["dest"] = a.target
        where = "defaults and command line"
    else:
        where = (f"profile [photo-backup {name}]"
                 + (f" and [{SCRIPT} {name}]" if cfg.has_section(f"{SCRIPT} {name}") else "")
                 + f" in {a.config}")
        if not s["dest"]:
            sys.exit(f"ERROR: [photo-backup {name}] in {a.config} has no dest. "
                     f"Run: ./photo-backup.py --setup {name}")
    for k in ("exclude", "exclude_file", "wait", "timeout"):
        v = getattr(a, k)
        if v is not None:
            s[k] = str(v)
    protonlib.check_settings(s, where)

    a.profile, a.where = name, where
    a.dest = os.path.expanduser(s["dest"])
    if not os.path.isdir(a.dest):
        sys.exit(f"ERROR: {a.dest} doesn't exist ({where}). Is the disk plugged in?")
    a.wait, a.timeout = s["wait"], s["timeout"]
    a.work = os.path.expanduser(a.work) if a.work else os.path.join(a.dest, "_reupload")
    excluded = set(x.strip() for x in s["exclude"].split(",") if x.strip())
    if s["exclude_file"]:
        path = os.path.expanduser(s["exclude_file"])
        if not os.path.isfile(path):
            sys.exit(f"ERROR: exclude_file {path} doesn't exist or isn't a file ({where})")
        with open(path, encoding="utf-8") as f:
            excluded |= set(l.strip() for l in f if l.strip() and not l.startswith("#"))
    a.excluded = excluded
    return a


def setup_questions(cur):
    new = {}
    for k in ("exclude", "exclude_file", "wait", "timeout"):
        print("")
        print(f"  {HELP[k]}")
        if k in ("exclude", "exclude_file"):
            while True:
                v = protonlib.ask(k, cur[k] or "none")
                v = "" if v == "none" else v
                if k == "exclude" or not v or os.path.isfile(os.path.expanduser(v)):
                    break
                print(f"    {v} doesn't exist")
            new[k] = v
            continue
        new[k] = protonlib.ask(k, cur[k], minimum=protonlib.SETTING_MINIMUM.get(k))
    return new



def is_video(name):
    return (name or "").lower().endswith(VIDEO_EXT)


def load_json(a, name, required_by):
    path = os.path.join(a.dest, name)
    if not os.path.exists(path):
        sys.exit(f"ERROR: {name} is missing. Run {required_by} first.")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# --- 1. plan -----------------------------------------------------------------

def make_plan(a):
    albums = load_json(a, ALBUM_MAP, "photo-backup.py --albums")
    inv = {(x.get("uid") or x.get("nodeUid")): x
           for x in load_json(a, INVENTORY, "photo-backup.py")}
    photo_map = load_json(a, PHOTO_MAP, "photo-backup.py")

    plan, skipped, no_reference = [], [], []
    for al in albums:
        name = al["name"]
        m = re.match(r"^\s*(19\d{2}|20\d{2})\b", name)
        if not m:
            continue
        if name in a.excluded:
            skipped.append(name)
            continue
        target = m.group(1)
        inside, outside = [], []
        for u in al["photos"]:
            x = inv.get(u)
            if not x:
                continue
            ts = (x.get("photo") or {}).get("captureTime") or ""
            (inside if ts[:4] == target else outside).append((u, ts, x))
        if not outside:
            continue
        # day/month of the most recent photo that already has the right year
        if inside:
            ref = max(inside, key=lambda t: t[1])[1]
            month_day, time_of_day = ref[5:10], ref[11:19] or "12:00:00"
        else:
            month_day, time_of_day = "01-01", "12:00:00"
            no_reference.append(name)
        for u, ts, x in outside:
            plan.append({
                "uid": u, "album": name,
                "file_name": (x.get("name") or {}).get("value"),
                "current_date": ts,
                "new_date": f"{target}-{month_day}T{time_of_day}Z",
                "exif": f"{target}:{month_day.replace('-', ':')} {time_of_day}",
                "local_file": photo_map.get(u),
            })

    print("")
    print(f"  Albums examined      : {len(albums)}")
    print(f"  Albums excluded      : {len(skipped)}")
    for s in skipped:
        print(f"     {s}")
    print(f"  Photos to redate     : {len(plan)}")
    no_file = [p for p in plan if not p["local_file"]]
    if no_file:
        print(f"  Without a local file : {len(no_file)} (can't be fixed)")
    videos = [p for p in plan if is_video(p["file_name"])]
    if videos:
        print(f"  Videos               : {len(videos)} (skipped by --apply, see LIMITS)")
    if no_reference:
        print("  Albums with no photo of the right year (January 1st is used):")
        for s in no_reference:
            print(f"     {s}")

    print("")
    print(f"{'ALBUM':<44} {'PHOTOS':>6}  NEW DATE")
    print("-" * 78)
    for name, n in sorted(Counter(p["album"] for p in plan).items()):
        d = next(p["new_date"][:10] for p in plan if p["album"] == name)
        print(f"{name[:44]:<44} {n:>6}  {d}")
    print("")
    print("EXAMPLES (first rows of the plan)")
    print("-" * 78)
    for p in plan[:a.max_print]:
        print(f"  {p['current_date'][:10]} -> {p['new_date'][:10]}  "
              f"{(p['file_name'] or '?')[:34]:<34} [{p['album'][:24]}]")
    if len(plan) > a.max_print:
        print(f"  ... and {len(plan) - a.max_print} more")

    out = os.path.join(a.dest, PLAN)
    protonlib.write_json(out, plan, ensure_ascii=False, indent=1)
    print("")
    print(f"  Plan saved: {out}")
    print("  NOTHING was changed. Review the plan, then run again with --apply.")
    return 0


# --- 2. places ---------------------------------------------------------------

ROW = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:\s+(\d{1,2}:\d{2}))?\s+(-?\d+(?:\.\d+)?)\s+"
                 r"(-?\d+(?:\.\d+)?)\s+(\S.*)$")


def read_places(path):
    """(albums, clocks {model: hours}, rows [(start, lat, lon, place)] by start)."""
    if not os.path.isfile(path):
        sys.exit(f"ERROR: the places file {path} doesn't exist")
    albums, clocks, rows = [], {}, []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            where = f"{path}, line {n}"
            if line.startswith("album "):
                albums.append(protonlib.nfc(line[len("album "):].strip()))
                continue
            if line.startswith("clock "):
                parts = line.split(None, 2)
                try:
                    hours = float(parts[1])
                except (IndexError, ValueError):
                    hours = None
                if hours is None or len(parts) < 3:
                    sys.exit(f"ERROR: {where}: write 'clock <hours> <camera model>', "
                             f"e.g. 'clock +7 DSC-RX100'")
                clocks[parts[2].strip()] = hours
                continue
            m = ROW.match(line)
            if not m:
                sys.exit(f"ERROR: {where}: not a row 'YYYY-MM-DD [HH:MM] latitude "
                         f"longitude place': {line}")
            day, hm, lat, lon, place = m.groups()
            try:
                start = datetime.strptime(f"{day} {hm or '00:00'}", "%Y-%m-%d %H:%M")
            except ValueError:
                sys.exit(f"ERROR: {where}: not a valid date or time: {line}")
            lat, lon = float(lat), float(lon)
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                sys.exit(f"ERROR: {where}: latitude must be within -90..90 and "
                         f"longitude within -180..180")
            rows.append((start, lat, lon, place.strip()))
    if not albums:
        sys.exit(f"ERROR: {path} names no album: add a line 'album <name>'")
    if not rows:
        sys.exit(f"ERROR: {path} has no place rows")
    starts = [r[0] for r in rows]
    if len(set(starts)) != len(starts):
        sys.exit(f"ERROR: {path}: two places start at the same date and time")
    return albums, clocks, sorted(rows)


def place_at(rows, when):
    """The row in force at `when`, or None before the first one."""
    found = None
    for r in rows:
        if r[0] <= when:
            found = r
        else:
            break
    return found


def gps_tags(lat, lon):
    return [f"-GPSLatitude={abs(lat)}", f"-GPSLatitudeRef={'N' if lat >= 0 else 'S'}",
            f"-GPSLongitude={abs(lon)}", f"-GPSLongitudeRef={'E' if lon >= 0 else 'W'}"]


def read_exif(a, files):
    """{file: {"date", "model", "gps"}} read with exiftool, in batches."""
    out = {}
    for i in range(0, len(files), EXIF_BATCH):
        batch = files[i:i + EXIF_BATCH]
        try:
            r = subprocess.run([a.exiftool, "-j", "-n", "-DateTimeOriginal", "-CreateDate",
                                "-Model", "-GPSLatitude", "-GPSLongitude"] + batch,
                               capture_output=True, text=True)
        except FileNotFoundError:
            sys.exit(f"ERROR: '{a.exiftool}' not found: brew install exiftool")
        try:
            items = json.loads(r.stdout or "[]")
        except ValueError:
            sys.exit(f"ERROR: exiftool gave no readable answer: {(r.stderr or '')[:200]}")
        for x in items:
            d = str(x.get("DateTimeOriginal") or x.get("CreateDate") or "")
            try:
                when = datetime.strptime(d[:19], "%Y:%m:%d %H:%M:%S")
            except ValueError:
                when = None
            out[x.get("SourceFile")] = {
                "date": when, "model": str(x.get("Model") or "").strip(),
                "gps": x.get("GPSLatitude") not in (None, "")
                and x.get("GPSLongitude") not in (None, "")}
    return out


def make_places_plan(a):
    names, clocks, rows = read_places(a.places)
    albums = load_json(a, ALBUM_MAP, "photo-backup.py --albums")
    photo_map = load_json(a, PHOTO_MAP, "photo-backup.py")
    inv_path = os.path.join(a.dest, INVENTORY)
    inv = {}
    if os.path.exists(inv_path):
        with open(inv_path, encoding="utf-8") as f:
            inv = {(x.get("uid") or x.get("nodeUid")): x for x in json.load(f)}

    by_name = {}
    for al in albums:
        by_name.setdefault(protonlib.nfc(al["name"]), []).append(al)
    uids, missing_albums = [], []
    for n in names:
        found = by_name.get(n, [])
        if not found:
            missing_albums.append(n)
        for al in found:
            uids += al.get("photos", [])
    if missing_albums:
        sys.exit("ERROR: no album named " + ", ".join(repr(n) for n in missing_albums)
                 + f" in {ALBUM_MAP}")
    uids = list(dict.fromkeys(uids))

    skipped = Counter()
    local = {}
    for u in uids:
        p = photo_map.get(u)
        if not p or not os.path.exists(p):
            skipped["no file in the backup"] += 1
        else:
            local[u] = p
    exif = read_exif(a, sorted(set(local.values())))

    plan, models = [], Counter()
    for u, path in local.items():
        file_name = ((inv.get(u) or {}).get("name") or {}).get("value") or os.path.basename(path)
        x = exif.get(path) or {}
        if is_video(file_name):
            skipped["videos (see LIMITS)"] += 1
            continue
        if x.get("gps"):
            skipped["already with a place"] += 1
            continue
        if not x.get("date"):
            skipped["no capture date"] += 1
            continue
        shift = clocks.get(x["model"], 0)
        models[(x["model"] or "?", shift)] += 1
        when = x["date"] + timedelta(hours=shift)
        r = place_at(rows, when)
        if r is None:
            skipped["taken before the first place"] += 1
            continue
        plan.append({"uid": u, "file_name": file_name, "local_file": path,
                     "taken": x["date"].strftime("%Y-%m-%d %H:%M"),
                     "local_time": when.strftime("%Y-%m-%d %H:%M"),
                     "place": r[3], "from": r[0].strftime("%Y-%m-%d %H:%M"),
                     "latitude": r[1], "longitude": r[2],
                     "tags": gps_tags(r[1], r[2])})
    plan.sort(key=lambda p: p["local_time"])

    print("")
    print(f"  Albums       : {', '.join(names)}")
    print(f"  Photos       : {len(uids)}")
    print(f"  To geotag    : {len(plan)}")
    for k, n in sorted(skipped.items()):
        print(f"  Skipped      : {n} {k}")
    unknown = sorted(set(clocks) - {m for m, _ in models})
    print("")
    print("  CAMERAS (clock: hours added to get the local time)")
    for (m, shift), n in sorted(models.items(), key=lambda t: -t[1]):
        print(f"    {m:<28} {n:>5}   clock {shift:+g}h")
    for m in unknown:
        print(f"    WARNING: clock for {m!r}, but no photo is from that camera")

    print("")
    print(f"  {'LOCAL DAY':<12} {'PLACE':<28} PHOTOS  (local times)")
    print("  " + "-" * 64)
    days = defaultdict(list)
    for p in plan:
        days[(p["local_time"][:10], p["place"])].append(p["local_time"][11:])
    for (day, place), times in sorted(days.items(), key=lambda t: (t[0][0], min(t[1]))):
        print(f"  {day:<12} {place[:28]:<28} {len(times):>5}  ({min(times)}-{max(times)})")
    print("")
    print("  PLACES")
    for start, lat, lon, place in rows:
        n = sum(1 for p in plan if p["from"] == f"{start:%Y-%m-%d %H:%M}")
        print(f"    from {start:%Y-%m-%d %H:%M}  {place:<24} {lat:>9.4f} {lon:>10.4f}  {n:>5}")

    out = os.path.join(a.dest, PLACES_PLAN)
    protonlib.write_json(out, plan, ensure_ascii=False, indent=1)
    print("")
    print(f"  Plan saved: {out}")
    print("  NOTHING was changed. Review the plan, then run again with --apply.")
    return 0


# --- 3. apply ----------------------------------------------------------------

def load_state(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def reupload(a, todo, albums, state_path):
    """Replace photos on Proton with corrected copies of their backup files.

    Proton has no command to edit the metadata of an uploaded photo, so for
    every item of `todo` ({"uid", "file_name", "local_file", "tags"}):
      0. the timeline is read BEFORE uploading, to recognize the new uploads
         by difference (sha1 alone can't: photos may share the same content)
      1. the local file is copied to a.work and `exiftool <tags>` fixes it
      2. the copy is uploaded (`photo upload -c rename`)
      3. the timeline is read again and each new uid found by sha1, among
         the photos that weren't there before
      4. the new photo goes back into EVERY album that held the old one
         (`albums`, the .proton-albums.json list)
      5. the old version is moved to Proton's trash
      6. the new copy gets the original name back (unless a.skip_rename)
    The old version is trashed ONLY once the new one is uploaded, found and
    in its albums. Every step is saved in `state_path`, keyed by the old
    uid: an interruption neither loses work nor creates duplicates, running
    again resumes. Uses a.cli, a.timeout, a.wait, a.work, a.exiftool,
    a.skip_rename. Returns (exit code, state).
    """
    st = load_state(state_path)

    def save():
        protonlib.write_json(state_path, st, ensure_ascii=False, indent=1)

    def cli(cmd):
        return protonlib.run_cli(a.cli, cmd, a.timeout)

    albums_of = {}
    for al in albums:
        for u in al.get("photos", []):
            albums_of.setdefault(u, []).append(al)
    os.makedirs(a.work, exist_ok=True)

    # phase 0: the timeline BEFORE the uploads, to recognize new uids by difference
    print("  PHASE 0: reading the timeline before uploading")
    r = protonlib.run_timeline(a.cli, details=False)
    if r.returncode != 0:
        sys.exit(f"ERROR in the initial read: {(r.stderr or r.stdout)[:200]}")
    uids_before = {x.get("nodeUid") or x.get("uid") for x in json.loads(r.stdout)}
    print(f"  {len(uids_before)} photos already present")

    # phases 1-2: prepare and upload
    print("")
    print("  PHASE 1-2: EXIF correction and upload")
    uploaded = []
    # uploaded by an earlier run but not found yet: never uploaded again (that
    # could make a duplicate), looked for again on the whole timeline
    earlier = {p["uid"] for p in todo
               if st.get(p["uid"], {}).get("phase") in ("uploaded", "not_found")}
    for i, p in enumerate(todo, 1):
        u = p["uid"]
        rec = st.setdefault(u, {})
        if rec.get("phase") in ("found", "in_album"):
            continue                       # uploaded and found by an earlier run
        if rec.get("phase") == "not_found":
            rec["phase"] = "uploaded"
        src = p.get("local_file")
        if not src or not os.path.exists(src):
            rec.update(phase="error", error="local file missing")
            continue
        dst = os.path.join(a.work, os.path.basename(src))
        try:
            if rec.get("phase") not in ("prepared", "uploaded"):
                shutil.copy2(src, dst)
                r = subprocess.run([a.exiftool, "-overwrite_original"] + p["tags"] + [dst],
                                   capture_output=True, text=True)
                if r.returncode != 0:
                    rec.update(phase="error", error=(r.stderr or "")[:200])
                    continue
                rec.update(phase="prepared", file=dst, sha1=protonlib.sha1_of(dst))
                save()
            if rec.get("phase") == "prepared":
                r = cli(["photo", "upload", "-c", "rename", rec["file"]])
                output = ((r.stdout or "") + (r.stderr or "")).lower()
                # the CLI exits 0 even when it uploads nothing
                if "conflict" in output or "strategy" in output:
                    rec.update(phase="error", error="unresolved upload conflict")
                    save()
                    continue
                if r.returncode != 0:
                    rec.update(phase="error", error=(r.stderr or r.stdout or "")[:200])
                    save()
                    continue
                rec.update(phase="uploaded")
                save()
            uploaded.append(u)
        except Exception as e:
            rec.update(phase="error", error=str(e)[:200])
            save()
        protonlib.status(f"{i}/{len(todo)} prepared and uploaded", i, len(todo))
    protonlib.status_end()
    errs = [p["uid"] for p in todo if st.get(p["uid"], {}).get("phase") == "error"]
    print(f"  Uploaded: {len(uploaded)}   errors: {len(errs)}")
    pending = [p for p in todo if st.get(p["uid"], {}).get("phase") in ("found", "in_album")]
    if not uploaded and not pending:
        print("  No upload succeeded: stopping.")
        return 1, st

    # phase 3: find the new uids by sha1, among the photos that weren't there
    if uploaded:
        print("")
        if a.wait:
            print(f"  waiting {a.wait}s for Proton to index the uploads...")
            time.sleep(a.wait)
        print("  PHASE 3: reading the timeline again to find the new photos")
        r = protonlib.run_timeline(a.cli, expected=len(uids_before))
        if r.returncode != 0:
            print("  ERROR while re-reading: the photos are uploaded but not matched.")
            print("  Run --apply again: it will resume from here.")
            return 1, st
        appeared, anywhere = {}, {}
        old = {p["uid"] for p in todo}
        for x in json.loads(r.stdout):
            u2 = x.get("uid") or x.get("nodeUid")
            h = ((x.get("activeRevision") or {}).get("claimedDigests") or {}).get("sha1")
            if not h or u2 in old:
                continue
            anywhere.setdefault(h, []).append(u2)
            if u2 not in uids_before:
                appeared.setdefault(h, []).append(u2)
        if not appeared:
            print("  WARNING: no new photo on the timeline. The uploads didn't go")
            print("  through, or Proton hasn't indexed them yet. Nothing was trashed.")
            print("  Run --apply again with a larger --wait.")
        found, assigned = 0, set()
        for u in uploaded:
            rec = st[u]
            pool = anywhere if u in earlier else appeared
            cand = [c for c in (pool.get(rec.get("sha1")) or []) if c not in assigned]
            if cand:
                rec.update(new_uid=cand[0], phase="found")
                rec.pop("error", None)
                assigned.add(cand[0])
                found += 1
            else:
                rec.update(phase="not_found", error="no new uid with this content: "
                       "run --apply again later")
        save()
        print(f"  New photos found: {found}/{len(uploaded)}")

    # phase 4: back into every album that held the old version
    print("")
    print("  PHASE 4: adding the photos back to their albums")
    in_album = 0
    for p in todo:
        rec = st.get(p["uid"], {})
        if rec.get("phase") != "found":
            continue
        done = rec.setdefault("albums_done", [])
        for al in albums_of.get(p["uid"], []):
            if al["uid"] in done:
                continue
            r = cli(["album", "add-photo", f"/albums/{al['uid']}", f"/photos/{rec['new_uid']}"])
            if r.returncode == 0:
                done.append(al["uid"])
            else:
                rec["error"] = f"{al['name']}: " + (r.stderr or r.stdout or "")[:180]
        if all(al["uid"] in done for al in albums_of.get(p["uid"], [])):
            rec["phase"] = "in_album"
            rec.pop("error", None)
            in_album += 1
        save()
    print(f"  Added back: {in_album}")

    # phase 5: trash the old versions
    print("")
    print("  PHASE 5: trashing the old versions")
    trashed = 0
    for p in todo:
        rec = st.get(p["uid"], {})
        if rec.get("phase") != "in_album":
            continue
        r = cli(["filesystem", "trash", f"/photos/{p['uid']}"])
        if r.returncode == 0:
            rec["phase"] = "done"
            trashed += 1
        else:
            rec["error"] = (r.stderr or r.stdout or "")[:200]
        save()
    print(f"  Trashed: {trashed}")

    # phase 6: with -c rename the new copy got an altered name, because the
    # old one still existed; now that it's trashed, the name is free again
    print("")
    if a.skip_rename:
        print("  PHASE 6: skipped (--skip-rename)")
    else:
        print("  PHASE 6: restoring the original names")
        renamed = 0
        for p in todo:
            rec = st.get(p["uid"], {})
            if rec.get("phase") != "done" or rec.get("renamed") or not p.get("file_name"):
                continue
            r = cli(["filesystem", "rename", f"/photos/{rec['new_uid']}", p["file_name"]])
            if r.returncode == 0:
                rec["renamed"] = True
                renamed += 1
            else:
                rec["rename_error"] = (r.stderr or r.stdout or "")[:150]
            save()
        print(f"  Renamed: {renamed}")

    print("")
    print("=" * 60)
    for k, n in sorted(Counter(v.get("phase", "?") for v in st.values()).items()):
        print(f"  {n:>5}  {k}")
    print("=" * 60)
    problems = [(u, v) for u, v in st.items() if v.get("phase") != "done" and v.get("error")]
    if problems:
        print("")
        print("  To review:")
        for u, v in problems[:10]:
            print(f"    {u[-12:]}  {v.get('phase')}  {v.get('error', '')[:70]}")
    print("")
    print("  The old versions are in Proton's trash, recoverable.")
    return 0, st


def apply_plan(a):
    """Apply the saved plan: the dates, or the places with --places."""
    if a.places:
        plan = load_json(a, PLACES_PLAN, "photo-redate.py --places FILE (without --apply) "
                                         "to make the plan")
        state_path = os.path.join(a.dest, PLACES_STATE)
        videos = []
    else:
        plan = load_json(a, PLAN, "photo-redate.py (without --apply) to make the plan")
        state_path = os.path.join(a.dest, STATE)
        videos = [p for p in plan if is_video(p.get("file_name"))]
        if not a.include_video:
            plan = [p for p in plan if not is_video(p.get("file_name"))]
        for p in plan:
            p["tags"] = [f"-AllDates={p['exif']}"]
            if is_video(p.get("file_name")):
                p["tags"] += [f"-QuickTime:CreateDate={p['exif']}",
                              f"-QuickTime:ModifyDate={p['exif']}"]
    albums = load_json(a, ALBUM_MAP, "photo-backup.py --albums")
    st = load_state(state_path)
    todo = [p for p in plan if st.get(p["uid"], {}).get("phase") != "done"]
    if a.limit:
        todo = todo[:a.limit]

    print("")
    print(f"  Plan        : {len(plan)} photos"
          + (f" ({len(videos)} videos skipped)" if videos and not a.include_video else ""))
    print(f"  Already done: {sum(1 for p in plan if st.get(p['uid'], {}).get('phase') == 'done')}")
    print(f"  To handle   : {len(todo)}")
    print(f"  Work folder : {a.work}")
    print("")
    if not todo:
        print("  Nothing to do.")
        return 0
    rc, _ = reupload(a, todo, albums, state_path)
    if rc == 0:
        print("  Now bring the backup in line:  ./photo-backup.py"
              + (f" {a.dest} --albums" if a.profile is None else ""))
    return rc


def main():
    a = parse_args()
    if a.setup:
        return protonlib.run_setup(a.config, SCRIPT, a.target, setup_questions)
    resolve_settings(a)
    print(f"  Backup : {a.dest}   ({a.where})")
    if a.apply:
        return apply_plan(a)
    return make_places_plan(a) if a.places else make_plan(a)


if __name__ == "__main__":
    sys.exit(main())
