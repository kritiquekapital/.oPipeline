# .oPipeline Toolkit

PowerShell + Python tooling for maintaining a large Serato DJ library.

You tag and crate in Serato. The pipeline reads those crates and tags, then
moves your audio files into matching folders on disk and builds a searchable
spreadsheet of the whole library. It can also download, clean up filenames,
find duplicates, and run a health check.

**Windows only.** It needs PowerShell and a Serato library (`_Serato_\Subcrates`).

---

## What it does

- **Refresh + Move.** Rescans your Serato crates, reads Genre/Color/BPM/Key
  straight from the file tags, and moves each file into a folder that matches
  its crate (`Parent\Sub\track.mp3`).
- **Undo last move.** Reverses everything from the last move, with no
  manual cleanup.
- **Metadata sheet.** `output\V1_Track_Metadata.xlsx` lists every track with
  its bucket, genre, Serato color (filled in as the cell color), BPM, key and path.
- **Reconcile.** Merges a fresh refresh into your own working master
  spreadsheet. It previews first, backs up your file, and never deletes rows.
- **Download.** Wraps yt-dlp and scdl for SoundCloud, YouTube, Bandcamp
  and most other sites yt-dlp supports.
- **Clean filenames.** Strips download-site suffixes and fixes
  underscore-spaced names. Always shows a dry run first.
- **Duplicate finder.** Flags the same filename in two places, or the same
  Artist + Title under different filenames. Report only.
- **Health check.** Shows per-bucket genre/color coverage, plus missing BPM
  and key counts.
- **Search.** Look up a track without opening Excel, from the sheet or a
  SQLite cache.

Nothing destructive happens without a dry run and a yes from you. Ambiguous
tracks (one file filed into two unrelated crates) are flagged and skipped,
never guessed.

---

## Setup

1. **Install Python 3.8+** from <https://python.org>. On the Windows installer,
   check **"Add python.exe to PATH"**.
2. **Unzip** the release somewhere permanent, e.g. `E:\Music\oPipeline\`.
   Don't run it from Downloads; it writes its settings and output next to itself.
3. **Double-click `Run-Pipeline.bat`.**
   - If pandas/openpyxl are missing, it offers to install them
     (or run `pip install -r requirements.txt` yourself).
   - The first launch opens **Settings**. Set at least:
     - **Library root folder**: where your audio files actually live
     - **Serato Subcrates folder**: usually `<drive>:\_Serato_\Subcrates`
4. **Run Sheet Tools > Refresh sheet only** once to test the whole chain.
   - The first refresh downloads **TagLibSharp** (a small .NET tag library)
     into `lib\`. It needs internet once and is reused after that.
   - If PowerShell refuses to run the script, open PowerShell (not as admin) and run
     `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then try again.

If that comes back clean, you're set up.

---

## Menu

```
[1] Pipeline        changes files on disk
    [1] Download from URL      yt-dlp / scdl, drops into Incoming
    [2] Clean filenames        suffix cleanup, dry run first
    [3] Move files             uses the LAST refresh's crate data
    [4] Refresh + Move         rescans Serato first, then moves
    [5] Undo last move         reverses the last applied move
    [6] Reconcile into master  merges the last refresh into your own .xlsx

[2] Sheet Tools     never touches audio files
    [1] Refresh sheet only     crates -> tags/colors -> metadata sheet
    [2] Library health check   coverage report, no rescan
    [3] Duplicate finder       same filename / same Artist+Title

[3] Search & Logs
    [1] View last run logs     unmatched / ambiguous / errors
    [2] Search library         look up a track

[4] Database        SQLite cache: stats, fast search, rebuild
[5] Settings
[6] Check Updates   new pipeline release + upgrades Python packages
```

`[B]` Back and `[Q]` Quit work inside every submenu.

---

## Settings

| Setting | What it does |
|---|---|
| Library root folder | Where your audio lives. Refresh and Move scan all of it, recursively. |
| Incoming folder | Optional drop zone for new downloads, and the default folder for Clean filenames. Blank = library root. |
| Serato Subcrates folder | Where Serato keeps its `.crate` files. |
| Crate prefix | Only include crates whose filename starts with this, e.g. `V1` if your library lives under one parent crate. Blank = all crates. |
| Folder prefix | Optional decoration added to the front of top-level bucket folders that Move creates (and stripped back off in the sheet). Blank = plain crate names. |
| Master spreadsheet | Your working `.xlsx` for Reconcile (needs a `Library` sheet). Optional. |
| Extensions | File types to scan. Default `.mp3`. Serato colors are only decoded from ID3 tags. |
| Download format | `mp3` (default) / `wav` / `flac` / `m4a` / `opus` / `aac` / `best` (no re-encode). |
| Max workers | Parallel crate parsing, 2–8. |

You can paste paths with or without quotes.

---

## Where new downloads go

No special folder is required. Refresh and Move scan your entire library
root. A new file just sits in "unmatched" (never moved, never guessed at)
until you've crated it in Serato.

If you want a staging area, set **Incoming folder**. Download saves there, and
Clean filenames looks there by default.

## Downloading

Needs **yt-dlp** (it offers to install it) and **ffmpeg** on PATH
(<https://ffmpeg.org/download.html>, which you install yourself). SoundCloud
links fall back to **scdl** if yt-dlp fails. Sites change often, so if downloads
start failing, run **Check Updates**, which upgrades yt-dlp.

Only download audio you have the rights to.

## Reconciling into your master spreadsheet

Refresh only ever writes a throwaway snapshot to `output\`. If you keep your
own working spreadsheet, set it in Settings and use **Pipeline > Reconcile**:

- Rows match by **File Name**.
- Fields that Serato or your tags own (Artist, Title, Bucket, Genre, Color,
  Hex, BPM, Key, Grouping, Comment, Path) are overwritten. You edit those in
  Serato, not Excel.
- New filenames are appended. Filenames missing from the refresh are listed,
  **never deleted**.
- Ambiguous tracks are left exactly as they were.
- It writes `output\V1_reconciled_preview.xlsx` first. Only after you confirm
  does it back up your file (`name.bak-YYYYMMDD_HHMMSS.xlsx`) and replace it.

Expected layout: a `Library` sheet with File Name, Artist, Title,
Bucket (Parent), Bucket (Sub, a formula), Genre, Color, BPM, Key, Grouping,
Comment, Path, Hex in columns A–M.

## Checking the color names

Serato doesn't store names for its 20 track colors. The names here are
matched by hue order. To check them against your own library, copy
`anchors.example.json` to `anchors.json` and list a few tracks whose color
you know. Each refresh then prints an expected-vs-decoded table.

## Updating

**[6] Check Updates** compares your version to the latest
[GitHub release](https://github.com/kritiquekapital/.oPipeline/releases)
and offers to open the download page. It also checks pandas, openpyxl,
yt-dlp and scdl, and upgrades any that are out of date.

To update the pipeline itself, unzip the new release over your folder. Your
`pipeline_config.json`, `anchors.json` and `output\` are kept.

---

## Folder layout

```
oPipeline\
  Run-Pipeline.bat           double-click this
  pipeline.py                menu / entry point
  Export-DJColorSheet.ps1    reads tags + decodes Serato colors
  requirements.txt
  anchors.example.json
  pipeline_config.json       your settings (created on first run)
  lib\
    crates.py      Serato .crate parser
    sheet.py       metadata sheet builder
    mover.py       file mover + undo
    suffix.py      filename cleaner
    library.py     health check, search, duplicates
    reconcile.py   merge into your master spreadsheet
    downloader.py  yt-dlp / scdl wrapper
    database.py    SQLite cache
    TagLibSharp.dll  (downloaded on first refresh)
  output\                    everything generated lands here
```

## Credits

- Serato tag format reverse-engineering: [Holzhaus/serato-tags](https://github.com/Holzhaus/serato-tags)
- [TagLibSharp](https://github.com/mono/taglib-sharp) (LGPL-2.1), downloaded at runtime, not bundled
- [yt-dlp](https://github.com/yt-dlp/yt-dlp), [scdl](https://github.com/scdl-org/scdl)

## License

MIT. See [LICENSE](LICENSE).

Built by **.oCam**.
