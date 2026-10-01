PIPELINE FAQs + GUIDE
=======================

FIRST-TIME SETUP (new machine / new user)
  1. Install Python 3 from https://python.org if it isn't already installed.
     On the Windows installer, check "Add python.exe to PATH". If you skip
     that, `python` won't be recognized later and you'll need to reinstall
     or add it to PATH by hand.
  2. Unzip this folder wherever you want it to live long-term, e.g.
     E:\Music\V1_Pipeline\. Don't run it straight out of Downloads or a
     temp folder, since it writes its config and output next to itself.
  3. Double-click Run-Pipeline.bat.
       - First launch checks for the Python packages it needs (pandas,
         openpyxl) and will offer to install them for you right there if
         they're missing. Say yes, or run `pip install pandas openpyxl`
         yourself first if you'd rather.
  4. Once the menu appears, go to [9] Settings and set:
       - V1 root          -- the real folder your audio files live in
       - Crate folder      -- your Serato "_Serato_\Subcrates" folder
       - Incoming folder   -- optional, see below
  5. Run [5] Refresh sheet only once to test the whole chain end to end.
       - The FIRST time this runs, the color/genre step needs to download
         TagLibSharp (a small .NET library). This needs an internet
         connection and only happens once. It's downloaded into
         lib\TagLibSharp.dll next to Export-DJColorSheet.ps1 and reused on
         every run after that.
       - If PowerShell refuses to run the script at all (a blank/instant
         failure), your execution policy may be blocking it. Run-Pipeline.bat
         already launches it with -ExecutionPolicy Bypass for this one
         script, so this is rare, but if it still happens: open PowerShell
         as yourself (not admin) and run:
             Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
         then try again.
  6. If that comes back clean, you're all set up. Everything from here on is
     just using the menu.

WHERE DO NEW DOWNLOADS GO?
  There's no folder the pipeline requires -- Refresh and Move both scan
  your entire V1 root recursively, bucket folders and everything else in
  there alike. A file just needs to be SOMEWHERE under V1 root to be seen;
  it'll sit in "unmatched" (never moved, never guessed at) until you've
  actually crated it in Serato.

  If you want a dedicated drop zone instead of dumping new downloads
  straight into V1 root, set "Incoming folder" in [9] Settings to a
  staging subfolder (e.g. E:\Music\V1\_incoming). That becomes the default
  target for [1] Clean filenames, so you're not re-typing a path or
  running the cleaner over your whole library every time. It doesn't 
  change what Refresh/Move scan (still all of V1 root);
  it's purely a convenience default for where you tell the cleaner to
  look. Leave it blank and it behaves exactly as before (defaults to V1
  root).

RUNNING IT
  Just double-click Run-Pipeline.bat. Menu:
    [1] Pipeline       -- download, clean, move, refresh+move, undo, reconcile
    [2] Sheet Tools    -- refresh sheet, health check, duplicate finder
    [3] Search & Logs  -- view logs, search library
    [4] Settings

  Inside Pipeline:
    [1] Download from URL      -- yt-dlp, drops straight into Incoming
    [2] Clean filenames        -- suffix cleanup, dry-run first, stand-alone
    [3] Move files (last scan) -- uses the LAST refresh's data
    [4] Refresh + Move         -- rescans Serato first, then moves
    [5] Undo last move         -- reverses everything from the last apply
    [6] Reconcile into V1.xlsx -- merges the last refresh into your real
                                   working master (see below)

  Inside Sheet Tools:
    [1] Refresh sheet only     -- crates -> colors -> V1_Track_Metadata.xlsx
    [2] Library health check   -- bucket/genre/color/BPM/Key counts, no rescan
    [3] Duplicate finder       -- same filename or same Artist+Title, read-only

  Inside Search & Logs:
    [1] View last run logs     -- unmatched/ambiguous/errors, in console
    [2] Search library         -- look up a track without opening Excel

  [B] Back and [Q] Quit are available inside every submenu.

DOWNLOADING (option 1)
  Wraps yt-dlp -- covers SoundCloud, YouTube, Bandcamp, and most other
  sites yt-dlp supports.

  Needs yt-dlp (`pip install yt-dlp` -- it'll offer to do this for you)
  and ffmpeg on PATH (get it from https://ffmpeg.org/download.html,
  this one you do need to install yourself). Neither is required unless
  you actually use this option.

  Format defaults to mp3 at highest quality. Change it in [11] Settings
  to wav/flac/m4a/opus/aac, or 'best' to keep the original container with
  no re-encoding at all.

  Downloads land in your configured Incoming folder (or V1 root if
  Incoming isn't set).

RECONCILING INTO YOUR REAL V1.xlsx
  Refresh only ever produces a disposable snapshot in output\. If you keep
  a real working V1.xlsx (with its own Notes/Colors tabs, a live formula
  splitting Sub out of the combined "Parent > Sub" bucket string, manual
  formatting) set its path in [10] Settings, then use [5] Reconcile.

  It matches by File Name and, for the fields Serato/your file tags
  already own (Artist, Title, Bucket, Genre, Color, Color Hex, BPM, Key,
  Grouping, Comment, Path), overwrites the existing row -- these aren't
  things you type into Excel by hand, so overwriting them is safe. A
  filename not yet in your master gets appended as a new row. A filename
  in your master but missing from this refresh is NEVER touched or
  deleted, only listed, since that could just mean the file moved outside
  V1 root or wasn't scanned this run.

  It always writes a PREVIEW file first (output\V1_reconciled_preview.xlsx)
  so you can open and check it before anything real happens. Only if you
  then confirm does it make a timestamped backup of your real V1.xlsx next
  to itself (e.g. V1.bak-20260906_043706.xlsx) and replace the original.
  Ambiguous tracks (flagged by the sheet builder) are never written into
  Bucket -- left exactly as they were in your master, and counted
  separately so you can resolve them by hand.

FOLDER LAYOUT
  V1_Pipeline\
    pipeline.py
    Export-DJColorSheet.ps1
    Run-Pipeline.bat
    pipeline_config.json      (created on first run)
    lib\
      crates.py     -- crate/bucket structure export
      sheet.py      -- metadata sheet builder
      mover.py      -- physical file mover + undo
      suffix.py     -- filename cleaner
      library.py    -- health check + search (read-only, over the last sheet)
      reconcile.py  -- merges a refresh into your real V1.xlsx master
      downloader.py -- yt-dlp wrapper for option 1
    output\                   (everything generated lands here)
