#!/usr/bin/env python3
"""
pipeline.py -- .oPipeline Toolkit (DJ library pipeline), interactive console entry point.

Run it with no arguments and it drives you through a menu:
    python pipeline.py

Settings (folder paths) are remembered between runs in pipeline_config.json
sitting next to this script, so you don't retype them every time.
"""

from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import sys
import time
import threading
import itertools
import logging
import shutil
import traceback
from datetime import datetime
from pathlib import Path
from logging.handlers import RotatingFileHandler

sys.path.insert(0, str(Path(__file__).parent))


def _ensure_core_deps():
    """pandas + openpyxl are required by the lib modules at import time.
    Offer to install them (from requirements.txt) before importing anything."""
    missing = []
    for module_name in ('pandas', 'openpyxl'):
        try:
            importlib.import_module(module_name)
        except ImportError:
            missing.append(module_name)
    if not missing:
        return

    print(f"Missing required Python package(s): {', '.join(missing)}")
    ans = input("Install them now with pip? (Y/n): ").strip().lower()
    if ans and not ans.startswith('y'):
        print("Can't continue without them. Run:  pip install -r requirements.txt")
        sys.exit(1)

    req = Path(__file__).parent / 'requirements.txt'
    cmd = [sys.executable, '-m', 'pip', 'install'] + (['-r', str(req)] if req.exists() else missing)
    if subprocess.run(cmd).returncode != 0:
        print("pip install failed. Try running it yourself:  pip install -r requirements.txt")
        sys.exit(1)
    importlib.invalidate_caches()


_ensure_core_deps()
from lib import crates, sheet, mover, suffix, library, reconcile, downloader, database  # noqa: E402

SCRIPT_DIR = Path(__file__).parent.resolve()
CONFIG_PATH = SCRIPT_DIR / 'pipeline_config.json'
OUTPUT_DIR = SCRIPT_DIR / 'output'
VERSION = "1.0.0"
GITHUB_REPO = "kritiquekapital/.oPipeline"
RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases"

DEFAULT_CONFIG = {
    'v1_root': '',
    'incoming_dir': '',
    'crate_dir': '',
    'crate_prefix': '',
    'folder_prefix': '',
    'colorsheet_ps1': str(SCRIPT_DIR / 'Export-DJColorSheet.ps1'),
    'sheet_out': str(SCRIPT_DIR / 'output' / 'V1_Track_Metadata.xlsx'),
    'master_sheet_path': '',
    'extensions': ['.mp3'],
    'suffix_recursive': True,
    'suffix_underscores_to_spaces': False,
    'suffix_extra_markers': [],
    'download_format': 'mp3',
    'downloaders': {
        'ytdlp_installed': False,
        'scdl_installed': False
    },
    'database_path': str(SCRIPT_DIR / 'output' / 'library.db'),
    'last_check': '',
    'max_workers': 4,
}

WIDTH = 64

# --------------------------------------------------------------------------
# Logging Setup
# --------------------------------------------------------------------------

def setup_logging():
    """Setup rotating file logging."""
    log_dir = OUTPUT_DIR / 'logs'
    log_dir.mkdir(parents=True, exist_ok=True)
    
    logger = logging.getLogger('pipeline')
    logger.setLevel(logging.DEBUG)
    
    # Remove existing handlers
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
    
    # Rotating file handler
    file_handler = RotatingFileHandler(
        log_dir / 'pipeline.log',
        maxBytes=5*1024*1024,  # 5MB
        backupCount=3
    )
    file_handler.setLevel(logging.DEBUG)
    
    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.WARNING)
    
    # Format
    formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)
    
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    
    return logger

logger = setup_logging()

# --------------------------------------------------------------------------
# Console UI Helpers
# --------------------------------------------------------------------------

def _enable_ansi_on_windows():
    if os.name == 'nt':
        os.system('')

def banner(title: str):
    print()
    print('=' * WIDTH)
    print(title.center(WIDTH))
    print('=' * WIDTH)
    logger.info(f"Banner: {title}")

def main_banner():
    inner = WIDTH - 2
    motif = ".-~~~-"
    reps = inner // len(motif) + 2
    wave_top = (motif * reps)[:inner]
    wave_bottom = wave_top.replace('.', "'")[::-1]

    print()
    print(' ' + wave_top)
    print('(' + ' ' * inner + ')')
    print('(' + '.oPipeline Toolkit'.center(inner) + ')')
    print('(' + f'v{VERSION}'.center(inner) + ')')
    print('(' + 'by .oCam'.center(inner) + ')')
    print('(' + ' ' * inner + ')')
    print(' ' + wave_bottom)

def rule(char: str = '-'):
    print(char * WIDTH)

def step(n: int, total: int, label: str):
    print(f"\n[{n}/{total}] {label}")
    rule()
    logger.info(f"Step {n}/{total}: {label}")

def kv(label: str, value):
    print(f"  {label:<22} {value}")

_COLOR_OK = sys.stdout.isatty() and not os.environ.get('NO_COLOR')

def _wrap(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _COLOR_OK else text

def red(text: str) -> str:
    return _wrap('91', text)

def yellow(text: str) -> str:
    return _wrap('93', text)

def green(text: str) -> str:
    return _wrap('92', text)

def cyan(text: str) -> str:
    return _wrap('96', text)

# --------------------------------------------------------------------------
# Spinner Class
# --------------------------------------------------------------------------

class Spinner:
    """Show an animated spinner while a task runs."""
    
    def __init__(self, label: str = "Processing"):
        self.label = label
        self._stop = threading.Event()
        self._thread = None
        self.frames = itertools.cycle(['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏'])
    
    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._spin, daemon=True)
        self._thread.start()
        return self
    
    def _spin(self):
        while not self._stop.is_set():
            print(f"\r  {self.label} {next(self.frames)}", end='', flush=True)
            time.sleep(0.1)
    
    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=0.5)
        print(f"\r  {self.label} Done!{' ' * 20}", flush=True)
    
    def __enter__(self):
        return self.start()
    
    def __exit__(self, *exc):
        self.stop()

# --------------------------------------------------------------------------
# Progress Bar
# --------------------------------------------------------------------------

def progress(current: int, total: int, label: str = "Scanning"):
    """Single updating console line."""
    if total <= 0:
        return
    pct = current / total * 100
    end = '\n' if current >= total else ''
    print(f"\r  {label}: {current}/{total} ({pct:5.1f}%)", end=end, flush=True)
    if current >= total:
        logger.info(f"{label} complete: {current}/{total} ({pct:.1f}%)")

# --------------------------------------------------------------------------
# Timer
# --------------------------------------------------------------------------

class Timer:
    def __enter__(self):
        self._start = time.perf_counter()
        return self

    def __exit__(self, *exc):
        self.elapsed = time.perf_counter() - self._start
        logger.info(f"Operation took {self.elapsed:.2f}s")

    def __str__(self):
        return f"{self.elapsed:.1f}s"

# --------------------------------------------------------------------------
# Config Management with Validation
# --------------------------------------------------------------------------

PATH_KEYS = ('v1_root', 'incoming_dir', 'crate_dir', 'colorsheet_ps1', 'sheet_out',
             'master_sheet_path', 'database_path')
OBSOLETE_KEYS = ('sdm_installed',)


def clean_path(value) -> str:
    """Strip whitespace and wrapping quotes -- Windows "Copy as path" pastes
    "E:\\like\\this.xlsx" WITH the quotes, which then never matches a real file."""
    value = str(value or '').strip()
    while len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        value = value[1:-1].strip()
    return value


def load_config() -> dict:
    try:
        if CONFIG_PATH.exists():
            cfg = json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
            merged = {**DEFAULT_CONFIG, **cfg}
            for key in PATH_KEYS:
                merged[key] = clean_path(merged.get(key))
            for key in OBSOLETE_KEYS:
                merged.pop(key, None)
                if isinstance(merged.get('downloaders'), dict):
                    merged['downloaders'].pop(key, None)
            # Fall back to defaults if a saved path was blanked out.
            for key in ('colorsheet_ps1', 'sheet_out', 'database_path'):
                if not merged.get(key):
                    merged[key] = DEFAULT_CONFIG[key]
            return merged
    except Exception as e:
        logger.error(f"Error loading config: {e}")
        print(yellow(f"Warning: Could not load config ({e}). Using defaults."))
    return dict(DEFAULT_CONFIG)

def save_config(cfg: dict):
    """Save config, keeping ONE backup of the previous version (not one per save)."""
    try:
        if CONFIG_PATH.exists():
            backup_path = CONFIG_PATH.with_name(CONFIG_PATH.name + '.bak')
            shutil.copy2(CONFIG_PATH, backup_path)
            logger.info(f"Config backed up to {backup_path}")
        
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding='utf-8')
        logger.info("Config saved")
    except Exception as e:
        logger.error(f"Error saving config: {e}")
        print(red(f"Error saving config: {e}"))

def validate_config(cfg: dict) -> list:
    """Validate config and return list of issues."""
    issues = []
    
    if not cfg.get('v1_root'):
        issues.append("Library root folder is not set")
    elif not Path(cfg['v1_root']).exists():
        issues.append(f"Library root folder doesn't exist: {cfg['v1_root']}")
    
    if not cfg.get('crate_dir'):
        issues.append("Crate folder is not set")
    elif not Path(cfg['crate_dir']).exists():
        issues.append(f"Crate folder doesn't exist: {cfg['crate_dir']}")
    
    master = cfg.get('master_sheet_path')
    if master and not Path(master).is_file():
        issues.append(f"Master spreadsheet doesn't exist: {master}")

    if not cfg.get('extensions'):
        issues.append("No file extensions configured")
    else:
        for ext in cfg['extensions']:
            if not ext.startswith('.'):
                issues.append(f"Extension should start with '.': {ext}")
    
    valid_formats = {'mp3', 'wav', 'flac', 'm4a', 'opus', 'aac', 'best'}
    if cfg.get('download_format') not in valid_formats:
        issues.append(f"Invalid download format: {cfg.get('download_format')}")
    
    return issues

def edit_settings(cfg: dict) -> dict:
    banner("SETTINGS")
    print("Press Enter on any line to keep the current value.\n")
    kv('Output folder (fixed)', OUTPUT_DIR)
    print()

    print("-- Serato / library paths (used by Refresh and Move) --")
    print("   Type 'none' to clear a value. Pasted quotes are stripped automatically.\n")
    # (key, label, kind, shown-when-empty) -- kind: 'dir', 'file', or 'text'
    fields = [
        ('v1_root', 'Library root folder (your actual audio files)', 'dir', '(not set)'),
        ('incoming_dir', 'Incoming/staging folder for new downloads', 'dir', '(same as library root)'),
        ('crate_dir', 'Serato Subcrates folder (e.g. E:\\_Serato_\\Subcrates)', 'dir', '(not set)'),
        ('crate_prefix', 'Only include crates whose filename starts with', 'text', '(all crates)'),
        ('folder_prefix', 'Decorative prefix for bucket folders created by Move', 'text', '(none)'),
        ('master_sheet_path', 'Your working master .xlsx for Reconcile (optional)', 'file', '(not set)'),
    ]
    for key, label, kind, empty_label in fields:
        current = cfg.get(key, '')
        new = input(f"{label}\n  [{current or empty_label}]: ").strip()
        if not new:
            continue
        if new.lower() in ('same', 'none', '-'):
            cfg[key] = ''
            continue
        if kind == 'text':
            cfg[key] = new
            continue
        new = clean_path(new)
        exists = Path(new).is_dir() if kind == 'dir' else Path(new).is_file()
        if not exists:
            print(f"  WARNING: {new} doesn't exist right now -- saving it anyway.")
        cfg[key] = new

    print("\n-- File types to scan --\n")
    current_exts = ', '.join(cfg.get('extensions', ['.mp3']))
    new = input(f"Extensions, comma-separated (e.g. .mp3, .flac, .wav)\n  [{current_exts}]: ").strip()
    if new:
        exts = [e.strip() for e in new.split(',') if e.strip()]
        exts = [e if e.startswith('.') else f'.{e}' for e in exts]
        cfg['extensions'] = exts

    print("\n-- Download format --\n")
    print("  mp3 (default, highest quality) / wav / flac / m4a / opus / best (no re-encode)")
    valid_formats = {'mp3', 'wav', 'flac', 'm4a', 'opus', 'aac', 'best'}
    current = cfg.get('download_format', 'mp3')
    new = input(f"Format\n  [{current}]: ").strip().lower()
    if new:
        if new not in valid_formats:
            print(f"  WARNING: '{new}' isn't valid.")
        cfg['download_format'] = new

    print("\n-- Performance --\n")
    current_workers = cfg.get('max_workers', 4)
    new = input(f"Max parallel workers (2-8)\n  [{current_workers}]: ").strip()
    if new:
        try:
            workers = int(new)
            cfg['max_workers'] = max(2, min(8, workers))
        except ValueError:
            print("  Invalid number, keeping current value.")

    # Show config issues
    issues = validate_config(cfg)
    if issues:
        print("\n" + yellow("Current config issues:"))
        for issue in issues:
            print(f"  {yellow('!')} {issue}")

    save_config(cfg)
    print("\nSaved.")
    return cfg

# --------------------------------------------------------------------------
# Check for Updates
# --------------------------------------------------------------------------

def _version_tuple(v: str) -> tuple:
    nums = re.findall(r'\d+', v or '')
    return tuple(int(n) for n in nums[:3]) + (0,) * (3 - len(nums[:3]))


def _latest_release() -> dict | None:
    """Latest published GitHub Release, or None if the repo has none yet."""
    import urllib.request
    import urllib.error

    req = urllib.request.Request(
        f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
        headers={'Accept': 'application/vnd.github+json', 'User-Agent': f'oPipeline/{VERSION}'},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


# Packages the pipeline uses: required ones always, optional ones only if installed.
CORE_PACKAGES = ['pandas', 'openpyxl']
OPTIONAL_PACKAGES = ['yt-dlp', 'scdl']


def _outdated_packages() -> list[dict]:
    result = subprocess.run([sys.executable, '-m', 'pip', 'list', '--outdated', '--format=json'],
                            capture_output=True, text=True, timeout=180)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or 'pip list failed')
    wanted = {p.lower() for p in CORE_PACKAGES + OPTIONAL_PACKAGES}
    return [p for p in json.loads(result.stdout or '[]') if p['name'].lower() in wanted]


def _missing_core_packages() -> list[str]:
    missing = []
    for module_name in ('pandas', 'openpyxl'):
        try:
            importlib.import_module(module_name)
        except ImportError:
            missing.append(module_name)
    return missing


def check_for_updates(cfg: dict):
    """Check GitHub for a newer pipeline release, then check/upgrade the
    Python packages it depends on (yt-dlp especially goes stale fast --
    sites change and old versions stop downloading)."""
    banner("CHECK FOR UPDATES")

    # 1. Pipeline itself
    print("Pipeline version\n")
    kv('Installed', f"v{VERSION}")
    try:
        with Spinner("Checking GitHub"):
            release = _latest_release()
        if release is None:
            kv('Latest', 'no releases published yet')
        else:
            latest_tag = release.get('tag_name', '')
            kv('Latest', latest_tag)
            if _version_tuple(latest_tag) > _version_tuple(VERSION):
                print(yellow(f"\n  A newer version is available: {latest_tag}"))
                notes = (release.get('body') or '').strip().splitlines()
                for line in notes[:10]:
                    print(f"    {line}")
                url = release.get('html_url') or RELEASES_URL
                print(f"\n  Download: {url}")
                print("  To update: unzip the new release over this folder. Your settings")
                print("  (pipeline_config.json) and output\\ folder are kept.")
                if confirm("\n  Open the download page now?", default_yes=True):
                    import webbrowser
                    webbrowser.open(url)
            else:
                print(green("\n  You're on the latest version."))
    except Exception as e:
        logger.info(f"Release check failed: {e}")
        print(red(f"  Couldn't reach GitHub: {e}"))
        print("  Check your internet connection, or look manually at:")
        print(f"  {RELEASES_URL}")

    # 2. Python dependencies
    print("\nPython packages\n")
    missing = _missing_core_packages()
    if missing:
        print(yellow(f"  Missing required: {', '.join(missing)}"))
        if confirm("  Install them now?", default_yes=True):
            subprocess.run([sys.executable, '-m', 'pip', 'install'] + missing)

    try:
        with Spinner("Checking installed packages"):
            outdated = _outdated_packages()
    except Exception as e:
        logger.info(f"Dependency check failed: {e}")
        print(red(f"  Couldn't check packages: {e}"))
        outdated = None

    if outdated is not None:
        if not outdated:
            print(green("  All pipeline packages are up to date."))
        else:
            for p in outdated:
                kv(p['name'], f"{p['version']}  ->  {p['latest_version']}")
            if confirm(f"\n  Upgrade {len(outdated)} package(s) now?", default_yes=True):
                names = [p['name'] for p in outdated]
                result = subprocess.run([sys.executable, '-m', 'pip', 'install', '--upgrade'] + names)
                if result.returncode == 0:
                    print(green("  Packages upgraded."))
                    logger.info(f"Upgraded packages: {names}")
                else:
                    print(red("  Upgrade failed -- see the pip output above."))

    if not downloader.has_ffmpeg():
        print(yellow("\n  Note: ffmpeg isn't on PATH (only needed for Download)."))
        print("  Get it from https://ffmpeg.org/download.html -- it can't be pip-installed.")

    cfg['last_check'] = datetime.now().isoformat()
    save_config(cfg)

# --------------------------------------------------------------------------
# Step Runners
# --------------------------------------------------------------------------

def do_crate_export(cfg: dict) -> dict | None:
    step(1, 3, "Reading Serato crate structure")
    kv('Crate folder', cfg['crate_dir'])
    kv('Prefix filter', cfg['crate_prefix'])
    try:
        with Timer() as t:
            diag = crates.run(cfg['crate_dir'], cfg['crate_prefix'], OUTPUT_DIR,
                               progress_cb=lambda c, n: progress(c, n, 'Parsing crates'),
                               max_workers=cfg.get('max_workers', 4))
    except Exception as e:
        logger.error(f"Crate export failed: {e}")
        print(red(f"\n  FAILED: {e}"))
        return None
    print(f"\n  Scanned {diag['total_crate_files_found']} .crate file(s), "
          f"included {diag['files_included']}  ({t}).")
    if diag['files_failed_to_parse']:
        print(yellow(f"  WARNING: {diag['files_failed_to_parse']} file(s) failed to parse"))
    print(f"  {diag['track_count']} track entries written")
    return diag

def do_color_export(cfg: dict) -> Path | None:
    step(2, 3, "Reading fresh Genre/Color tags from Serato")
    kv('Scanning', cfg['v1_root'])
    ps1 = cfg['colorsheet_ps1']
    if not Path(ps1).exists():
        print(red(f"\n  FAILED: script not found: {ps1}"))
        return None

    cmd = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ps1,
           '-Root', cfg['v1_root'], '-OutputDir', str(OUTPUT_DIR),
           '-Extensions'] + cfg['extensions']
    
    with Spinner("Exporting colors"):
        with Timer() as t:
            result = subprocess.run(cmd)
    
    if result.returncode != 0:
        print(red(f"\n  FAILED: color export exited with code {result.returncode}"))
        return None
    print(f"  ({t})")

    candidates = sorted(OUTPUT_DIR.glob('DJ_ColorSheet_*.csv'))
    if not candidates:
        print(red("\n  FAILED: no color sheet produced"))
        return None
    return candidates[-1]

def do_sheet_build(cfg: dict, flat_path: str, colorsheet_path: Path) -> dict | None:
    step(3, 3, "Building the metadata sheet")
    out_path = cfg['sheet_out']
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    try:
        with Spinner("Building spreadsheet"):
            with Timer() as t:
                result = sheet.run(flat_path, str(colorsheet_path), out_path, OUTPUT_DIR, is_dir=False,
                                   folder_prefix=cfg.get('folder_prefix', ''))
    except PermissionError as e:
        print(red(f"\n  FAILED: {e}"))
        return None
    except Exception as e:
        logger.error(f"Sheet build failed: {e}")
        print(red(f"\n  FAILED: {e}"))
        return None

    print(f"\n  Saved {result['out_path']}  ({t})")
    kv('Rows', result['rows'])
    kv('Matched to a crate', result['matched'])
    kv('Genre set', result['genre_set'])
    kv('Color set', result['colored'])
    if result['ambiguous']:
        print(yellow(f"  {'Ambiguous (needs review)':<22} {result['ambiguous']}"))
    return result

def refresh_library(cfg: dict):
    banner("REFRESH SHEET (SCAN SERATO + REBUILD SPREADSHEET)")
    diag = do_crate_export(cfg)
    if not diag:
        return None
    colorsheet_path = do_color_export(cfg)
    if not colorsheet_path:
        return None
    result = do_sheet_build(cfg, diag['flat_path'], colorsheet_path)
    
    # Also update database
    if result:
        try:
            db = database.LibraryDB(cfg.get('database_path'))
            db.update_from_sheet(result['out_path'])
            logger.info("Database updated from sheet")
        except Exception as e:
            logger.error(f"Database update failed: {e}")
            print(yellow(f"  Warning: Database update failed: {e}"))
    
    return result

def move_files(cfg: dict):
    banner("MOVE FILES (USING LAST REFRESH)")
    flat_path = OUTPUT_DIR / 'crates_flat.json'
    if not flat_path.exists():
        print("\nNo refresh has been run yet.")
        return

    print(f"Using crate data from: last refresh, {last_refresh_label()}")
    
    print("Running a dry run first -- nothing will be moved yet.\n")
    with Spinner("Analyzing file positions"):
        with Timer() as t:
            dry = mover.run(cfg['v1_root'], str(flat_path), OUTPUT_DIR, extensions=cfg['extensions'], apply=False,
                             progress_cb=lambda c, n: progress(c, n, 'Scanning files'),
                             folder_prefix=cfg.get('folder_prefix', ''))

    kv('Files scanned', f"{dry['files_scanned']}  ({t})")
    kv('Already in place', dry['already_in_place'])
    kv('Planned moves', dry['planned'])
    if dry['unmatched']:
        print(yellow(f"  {'Unmatched (not crated yet)':<22} {dry['unmatched']}"))
    else:
        kv('Unmatched (not crated yet)', 0)
    if dry['ambiguous']:
        print(yellow(f"  {'Ambiguous (skipped)':<22} {dry['ambiguous']}"))
    else:
        kv('Ambiguous (skipped)', 0)
    kv('Conflicts (target exists)', dry['skipped_conflict'])

    if dry['planned'] == 0:
        print("\nNothing to move.")
        return

    print(f"\nFull plan written to {dry['reports']['move_plan.csv']}")
    if confirm(f"\nMove the {dry['planned']} planned file(s) now?"):
        with Spinner("Moving files"):
            with Timer() as t:
                applied = mover.run(cfg['v1_root'], str(flat_path), OUTPUT_DIR, extensions=cfg['extensions'],
                                     apply=True, progress_cb=lambda c, n: progress(c, n, 'Moving files'),
                                     folder_prefix=cfg.get('folder_prefix', ''))
        print(green(f"\nMoved {applied['moved']} of {applied['planned']}.") + f"  ({t})")
        if applied['errors']:
            print(red(f"{applied['errors']} error(s) -- see output/move_errors.txt"))
    else:
        print("\nSkipped -- no files moved.")

# --------------------------------------------------------------------------
# Database Menu
# --------------------------------------------------------------------------

def database_menu(cfg: dict):
    banner("DATABASE TOOLS")
    db_path = cfg.get('database_path')
    
    print(f"Database: {db_path}")
    print()
    
    if not Path(db_path).exists():
        print("No database found. Build it from the latest sheet?")
        if confirm("Build database now?", default_yes=True):
            db = database.LibraryDB(db_path)
            db.build_from_sheet(cfg['sheet_out'])
            print(green("Database built successfully."))
            return
        else:
            return
    
    db = database.LibraryDB(db_path)
    
    print("Database operations:")
    print("  [1] View statistics")
    print("  [2] Search tracks")
    print("  [3] Rebuild from sheet")
    print("  [4] Clear database")
    
    choice = input("\nChoice: ").strip()
    
    if choice == '1':
        stats = db.get_stats()
        print("\nDatabase statistics:")
        for key, value in stats.items():
            if key == 'top_buckets':
                print(f"\n  {'Top Buckets':<20}")
                for bucket in value[:10]:
                    print(f"    {bucket['parent_crate']}: {bucket['count']}")
            elif key == 'top_genres':
                print(f"\n  {'Top Genres':<20}")
                for genre in value[:10]:
                    print(f"    {genre['genre']}: {genre['count']}")
            else:
                kv(key.replace('_', ' ').title(), value)
    
    elif choice == '2':
        term = input("\nSearch term: ").strip()
        if term:
            with Spinner("Searching database"):
                results = db.search(term, limit=20)
            print(f"\n{len(results)} results:")
            for r in results:
                print(f"  {r['filename']} - {r['artist']} ({r.get('parent_crate', 'No bucket')})")
    
    elif choice == '3':
        if confirm("Rebuild database from latest sheet?", default_yes=True):
            with Spinner("Rebuilding database"):
                db.build_from_sheet(cfg['sheet_out'])
            print(green("Database rebuilt."))
    
    elif choice == '4':
        if confirm("Clear ALL data from database?", default_yes=False):
            db.clear()
            print(green("Database cleared."))

# --------------------------------------------------------------------------
# Menu Functions
# --------------------------------------------------------------------------

def download_menu(cfg: dict):
    banner("DOWNLOAD FROM URL")
    print("Supports SoundCloud, YouTube, Bandcamp, and many other sites.")
    print("Paste one or more URLs (separated by newlines or commas).")
    print("Auto-detects batch downloads.\n")
    kv('Format', f"{cfg.get('download_format', 'mp3')}")
    
    # Check available downloaders
    print("\nDownloader status:")
    print(f"  yt-dlp: {'OK' if downloader.is_available() else 'NOT installed'}")
    print(f"  scdl:   {'OK' if downloader.scdl_available() else 'Not installed'}")
    
    # Check if yt-dlp is available
    if not downloader.is_available():
        print("\nyt-dlp is required and not installed.")
        if confirm("Install yt-dlp now?", default_yes=True):
            result = downloader.install_ytdlp()
            if result['success']:
                print(f"  {result['message']}")
                cfg['downloaders'] = cfg.get('downloaders', {})
                cfg['downloaders']['ytdlp_installed'] = True
                save_config(cfg)
            else:
                print(f"  {result['message']}")
                return
        else:
            return
    
    # Check ffmpeg
    if not downloader.has_ffmpeg():
        print("\nWARNING: ffmpeg not found on PATH")
        if not confirm("Continue anyway?", default_yes=False):
            return
    
    # Ask for URLs - supports single or batch
    print("\nEnter URL(s) - one per line, or comma-separated. Press Enter twice to finish:")
    print("(or type 'done' to finish)\n")
    
    urls = []
    while True:
        line = input("> ").strip()
        if not line or line.lower() == 'done':
            break
        # Split by comma if present
        for url in line.split(','):
            url = url.strip()
            if url:
                urls.append(url)
    
    if not urls:
        print("\nNo URLs entered.")
        return
    
    # Deduplicate
    urls = list(dict.fromkeys(urls))
    
    # Determine destination
    dest_dir = cfg.get('incoming_dir') or cfg['v1_root']
    if not Path(dest_dir).is_dir():
        print(f"\nNOTE: Incoming folder doesn't exist: {dest_dir}")
        dest_dir = cfg['v1_root']
    
    print(f"\nDownloading {len(urls)} URL(s) to: {dest_dir}")
    
    # Process downloads
    successful = 0
    failed_urls = []
    
    for i, url in enumerate(urls, 1):
        print(f"\n[{i}/{len(urls)}] {url}")
        
        # Detect link type
        link_type = downloader.detect_link_type(url)
        type_names = {'soundcloud': 'SoundCloud', 'youtube': 'YouTube', 
                      'bandcamp': 'Bandcamp', 'other': 'Other'}
        print(f"  Link type: {type_names.get(link_type, 'Unknown')}")
        
        # Ensure downloaders are installed
        if link_type == 'soundcloud':
            downloader.ensure_downloaders(cfg, link_type)
            save_config(cfg)
        
        # Download
        with Spinner("Downloading"):
            result = downloader.download(url, dest_dir, audio_format=cfg.get('download_format', 'mp3'))
        
        if result['success']:
            successful += 1
            print(green(f"  ✓ Success ({result['downloader']})"))
        else:
            failed_urls.append(url)
            print(red(f"  ✗ Failed"))
            logger.error(f"Download failed for {url}: {result.get('error')}")
            
            # Show attempt details if available
            if result.get('attempts'):
                for attempt in result['attempts']:
                    if not attempt['success']:
                        print(f"    {attempt['downloader']}: FAILED")
    
    # Summary
    print("\n" + "=" * 50)
    print(f"Download Summary:")
    print(f"  Total:    {len(urls)}")
    print(f"  Success:  {green(str(successful))}")
    print(f"  Failed:   {red(str(len(failed_urls)))}")

    if failed_urls:
        print("\nFailed URLs (details in output\\logs\\pipeline.log):")
        for url in failed_urls:
            print(f"  {url}")
    
    print("\nRun Pipeline > Clean filenames next if titles need tidying up.")

def clean_filenames_menu(cfg: dict):
    banner("CLEAN FILENAMES")
    print("(Stand-alone -- doesn't touch Serato, crates, or the sheet.)\n")
    
    default_folder = cfg.get('incoming_dir') or cfg['v1_root']
    if not Path(default_folder).is_dir():
        default_folder = cfg['v1_root']
    
    folder = input(f"Folder to clean (Enter for {default_folder}): ").strip()
    if not folder:
        folder = default_folder
    
    recursive = confirm("Include subfolders?", default_yes=cfg.get('suffix_recursive', True))
    underscores = confirm("Convert underscores to spaces for ALL files?", 
                          default_yes=cfg.get('suffix_underscores_to_spaces', False))
    
    print("\n--- Dry run ---\n")
    with Spinner("Analyzing"):
        result = suffix.run(folder, recursive, underscores,
                           extra_markers=cfg.get('suffix_extra_markers'), apply=False,
                           progress_cb=lambda c, n: progress(c, n, 'Scanning'))
    
    for src, dst in result['planned']:
        print(f"  {Path(src).name}  ->  {Path(dst).name}")
    
    if result['skipped']:
        print(f"\n  {len(result['skipped'])} skipped (target already exists)")
    print(f"\nWould rename {len(result['planned'])} file(s).")
    
    if not result['planned']:
        return
    
    if confirm("\nLooked right? Actually rename now?"):
        with Spinner("Renaming files"):
            with Timer() as t:
                applied = suffix.run(folder, recursive, underscores,
                                      extra_markers=cfg.get('suffix_extra_markers'), apply=True)
        print(green(f"\nRenamed {applied['renamed']} file(s).") + f"  ({t})")

def library_health_check(cfg: dict):
    banner("LIBRARY HEALTH CHECK")
    sheet_path = cfg['sheet_out']
    
    if not Path(sheet_path).exists():
        print("\nNo sheet built yet -- run a Refresh first.")
        return
    
    print("(Reads the last built sheet -- doesn't rescan Serato or files.)\n")
    
    with Spinner("Analyzing library"):
        h = library.health_summary(sheet_path)
    
    kv('Total tracks', h['total'])
    kv('Unmatched to a bucket', h['unmatched'])
    kv('Ambiguous', h['ambiguous'])
    kv('Missing Genre', h['no_genre'])
    kv('Missing Color', h['no_color'])
    kv('Missing BPM', h['no_bpm'])
    kv('Missing Key', h['no_key'])
    
    print("\nBUCKETS NEEDING ATTENTION:")
    for b, n, gpct, cpct in h['bucket_coverage'][:8]:
        flag = '  <-- low coverage' if cpct < 20 and n >= 10 else ''
        print(f"  {n:>4} tracks   genre {gpct:5.1f}%   color {cpct:5.1f}%   {b}{flag}")
    
    print("\nBUCKETS (track count):")
    for name, count in h['buckets'][:20]:
        print(f"  {count:>4}  {name}")
    
    print("\nGENRES (top 10):")
    for name, count in h['genres'][:10]:
        print(f"  {count:>4}  {name}")

def duplicate_finder_menu(cfg: dict):
    banner("DUPLICATE FINDER")
    sheet_path = cfg['sheet_out']
    
    if not Path(sheet_path).exists():
        print("\nNo sheet built yet -- run a Refresh first.")
        return
    
    print("(Read-only -- reports only.)\n")
    
    with Spinner("Finding duplicates"):
        d = library.find_duplicates(sheet_path)
    
    print(f"Same filename in more than one place: {len(d['filename_dupes'])} group(s)")
    for group in d['filename_dupes'][:15]:
        print(f"\n  {group[0]['FileName']}")
        for r in group:
            print(f"      {r['FullPath']}")
    
    print(f"\nSame Artist+Title under different filenames: {len(d['artist_title_dupes'])} group(s)")
    for group in d['artist_title_dupes'][:15]:
        print(f"\n  {group[0]['Artist']} - {group[0]['Title']}")
        for r in group:
            print(f"      {r['FileName']}")

def reconcile_master_menu(cfg: dict):
    banner("RECONCILE INTO YOUR MASTER SPREADSHEET")
    master_path = cfg.get('master_sheet_path')
    
    if not master_path:
        print("\nNo master spreadsheet configured -- set in Settings first.")
        return
    if not Path(master_path).is_file():
        print(f"\nMaster file doesn't exist: {master_path}")
        return
    
    fresh_path = cfg['sheet_out']
    if not Path(fresh_path).is_file():
        print("\nNo fresh sheet yet -- run Refresh first.")
        return
    
    preview_path = OUTPUT_DIR / 'V1_reconciled_preview.xlsx'
    print(f"Master:  {master_path}")
    print(f"Fresh:   {fresh_path}")
    print("\nBuilding preview merge...\n")
    
    try:
        with Spinner("Merging"):
            with Timer() as t:
                result = reconcile.merge(master_path, fresh_path, str(preview_path))
    except Exception as e:
        logger.error(f"Reconcile failed: {e}")
        print(red(f"FAILED: {e}"))
        return
    
    kv('Rows updated', result['updated'])
    kv('New rows appended', result['appended'])
    kv('Ambiguous skipped', len(result['ambiguous_skipped']))
    kv('Time', str(t))
    
    print(f"\nPreview written to {preview_path}")
    if not confirm("\nReplace your master spreadsheet with this merged version now?"):
        print("\nSkipped.")
        return
    
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_path = Path(master_path).with_name(f"{Path(master_path).stem}.bak-{timestamp}{Path(master_path).suffix}")
    
    try:
        shutil.copy2(master_path, backup_path)
        shutil.copy2(preview_path, master_path)
        print(green(f"Done -- {master_path} updated."))
        print(f"Backup saved: {backup_path}")
    except PermissionError:
        print(red(f"\nFAILED: could not overwrite {master_path} -- probably open in Excel."))

def undo_last_move_menu(cfg: dict):
    banner("UNDO LAST MOVE")
    result = mover.undo_last_move(OUTPUT_DIR)
    if not result['available']:
        print("\nNothing to undo.")
        return
    
    print(f"Last apply moved {result['total']} file(s).")
    if not confirm(f"Move all {result['total']} back?"):
        print("\nCancelled.")
        return
    
    print()
    print(green(f"Reverted: {result['reverted']} of {result['total']}"))
    if result['failed']:
        print(red(f"Could not revert {len(result['failed'])}:"))

def refresh_and_move(cfg: dict):
    result = refresh_library(cfg)
    if result is not None:
        move_files(cfg)

# --------------------------------------------------------------------------
# Search & Logs Functions (MOVED BEFORE MENU ITEMS)
# --------------------------------------------------------------------------

def view_logs_menu(cfg: dict):
    banner("VIEW LAST RUN LOGS")
    log_files = [
        ('crates_errors.json', 'Crate files that failed to parse'),
        ('unmatched.txt', 'Files not matched to any crate'),
        ('ambiguous.txt', 'Files skipped for the move'),
        ('ambiguous_matches.csv', 'Rows flagged ambiguous in the sheet'),
        ('skipped_conflict.txt', 'Files skipped -- target already existed'),
        ('move_errors.txt', 'Files that failed to move'),
        ('move_plan.csv', 'Planned moves from last dry run'),
        ('last_move_log.csv', 'Successfully applied moves'),
    ]
    found_any = False
    for filename, label in log_files:
        path = OUTPUT_DIR / filename
        if not path.exists():
            continue
        found_any = True
        content = path.read_text(encoding='utf-8').strip()
        lines = content.splitlines()
        print(f"\n--- {filename} ({label}) ---")
        for line in lines[:30]:
            print(f"  {line}")
        if len(lines) > 30:
            print(f"  ... and {len(lines) - 30} more -- see output/{filename}")
    
    if not found_any:
        print("\nNo logs found -- either nothing's been run yet, or the last runs were clean.")
    
    # Also show recent errors from log file
    log_file = OUTPUT_DIR / 'logs' / 'pipeline.log'
    if log_file.exists():
        print(f"\n--- Recent pipeline.log entries ---")
        content = log_file.read_text(encoding='utf-8').strip().splitlines()
        for line in content[-15:]:
            print(f"  {line}")

def search_library_menu(cfg: dict):
    banner("SEARCH LIBRARY")
    sheet_path = cfg['sheet_out']
    
    if not Path(sheet_path).exists():
        print("\nNo sheet built yet -- run a Refresh first.")
        return
    
    term = input("Search (filename / artist / title): ").strip()
    if not term:
        return
    
    with Spinner("Searching"):
        hits = library.search(sheet_path, term, limit=25)
    
    if not hits:
        print("\nNo matches.")
        return
    
    print(f"\n{len(hits)} match(es):\n")
    for r in hits:
        bucket = r['ParentCrate'] or '(unmatched)'
        sub = f" > {r['SubCrate']}" if r['SubCrate'] else ''
        genre = r['Genre'] or '(none)'
        color = r['ColorName'] or '(not tagged)'
        print(f"  {r['FileName']}")
        print(f"      Artist: {r['Artist'] or '?'}   Bucket: {bucket}{sub}   Genre: {genre}   Color: {color}")

# --------------------------------------------------------------------------
# Helper Functions
# --------------------------------------------------------------------------

def last_refresh_label() -> str:
    flat_path = OUTPUT_DIR / 'crates_flat.json'
    if not flat_path.exists():
        return 'never -- run Refresh first'
    age = datetime.now() - datetime.fromtimestamp(flat_path.stat().st_mtime)
    mins = int(age.total_seconds() // 60)
    if mins < 1:
        return 'just now'
    if mins < 60:
        return f'{mins} min ago'
    hours = mins // 60
    if hours < 24:
        return f'{hours} hr ago'
    return f'{hours // 24} day(s) ago'

def confirm(prompt: str, default_yes: bool = False) -> bool:
    suffix_txt = 'Y/n' if default_yes else 'y/N'
    ans = input(f"{prompt} ({suffix_txt}): ").strip().lower()
    if not ans:
        return default_yes
    return ans.startswith('y')

def pause():
    input("\nPress Enter to return to the menu...")

# --------------------------------------------------------------------------
# Menu Items (NOW DEFINED AFTER ALL FUNCTIONS)
# --------------------------------------------------------------------------

PIPELINE_ITEMS = [
    ('1', 'Download from URL      -- yt-dlp/scdl, drops into Incoming', download_menu),
    ('2', 'Clean filenames        -- rename files (suffixes/prefixes)', clean_filenames_menu),
    ('3', 'Move files (last scan) -- uses the LAST refresh\'s data', move_files),
    ('4', 'Refresh + Move         -- rescan Serato, THEN move', refresh_and_move),
    ('5', 'Undo last move         -- move everything back from the last apply', undo_last_move_menu),
    ('6', 'Reconcile into master -- merge the last refresh into your own .xlsx', reconcile_master_menu),
]

SHEET_ITEMS = [
    ('1', 'Refresh sheet only     -- rescan Serato, rebuild the spreadsheet', refresh_library),
    ('2', 'Library health check   -- bucket/genre/color counts, no rescan', library_health_check),
    ('3', 'Duplicate finder       -- same filename or same Artist+Title', duplicate_finder_menu),
]

SEARCH_ITEMS = [
    ('1', 'View last run logs -- unmatched/ambiguous/errors', view_logs_menu),
    ('2', 'Search library     -- look up a track without opening Excel', search_library_menu),
]

# --------------------------------------------------------------------------
# Menu System
# --------------------------------------------------------------------------

def run_submenu(title: str, subtitle: str, items: list, cfg: dict):
    """Run a submenu with cleaner console output - no repeated banners."""
    while True:
        # Clear screen for cleaner console
        os.system('cls' if os.name == 'nt' else 'clear')
        
        print(f"╔{'═' * 60}╗")
        print(f"║{title.center(60)}║")
        print(f"╚{'═' * 60}╝")
        print(f"\n{subtitle}\n")
        
        for key, label, _ in items:
            print(f"  [{key}] {label}")
        
        print("\n  [B] Back to Main Menu")
        print("  [Q] Quit")
        
        choice = input("\nChoice: ").strip().lower()

        if choice == 'b':
            return
        if choice == 'q':
            print("\nBye.")
            sys.exit(0)

        for key, _, func in items:
            if choice == key:
                # Clear screen before running function
                os.system('cls' if os.name == 'nt' else 'clear')
                try:
                    func(cfg)
                    print("\n" + "─" * 50)
                    input("Press Enter to continue...")
                except KeyboardInterrupt:
                    print("\n\nInterrupted by user.")
                    logger.warning("Operation interrupted by user")
                except Exception as e:
                    logger.error(f"Operation failed: {e}")
                    print(red(f"\nError: {e}"))
                    if cfg.get('debug', False):
                        traceback.print_exc()
                    input("\nPress Enter to continue...")
                break
        else:
            print("\nNot a valid choice.")
            time.sleep(1)


def main():
    _enable_ansi_on_windows()
    
    global cfg
    cfg = load_config()
    
    # First run (or paths never set): go straight to Settings.
    if not cfg.get('v1_root') or not cfg.get('crate_dir'):
        os.system('cls' if os.name == 'nt' else 'clear')
        print(f".oPipeline Toolkit v{VERSION} -- first-time setup")
        print("Set your library and Serato folders. You can change these later in Settings.")
        cfg = edit_settings(cfg)
        input("\nPress Enter to continue...")

    # Validate config
    issues = validate_config(cfg)
    if issues:
        print(yellow("Config issues found:"))
        for issue in issues:
            print(f"  {yellow('!')} {issue}")
        print()
        input("Press Enter to continue...")
    
    while True:
        # Clear screen for cleaner console
        os.system('cls' if os.name == 'nt' else 'clear')
        
        # Compact main menu
        print(f"╔{'═' * 60}╗")
        print(f"║{'.oPipeline TOOLKIT'.center(60)}║")
        print(f"║{('Version ' + VERSION).center(60)}║")
        print(f"╚{'═' * 60}╝")
        print()
        print(f"  Last Refresh: {last_refresh_label()}")
        print(f"  Database:     {'OK' if Path(cfg.get('database_path', '')).exists() else 'Not built'}")
        print()
        print("  ─────────────────────────────────────────────")
        print("  MAIN MENU")
        print("  ─────────────────────────────────────────────")
        print("  [1] Pipeline       - Download, Clean, Move, Reconcile")
        print("  [2] Sheet Tools    - Refresh, Health Check, Duplicates")
        print("  [3] Search & Logs  - View Logs, Search Library")
        print("  [4] Database       - SQLite Search, Statistics")
        print("  [5] Settings       - Configure Paths & Options")
        print("  [6] Check Updates  - New Version + Python Packages")
        print()
        print("  [Q] Quit")
        print("  ─────────────────────────────────────────────")
        
        choice = input("\nChoice: ").strip().lower()

        try:
            if choice == '1':
                run_submenu(
                    "PIPELINE",
                    "Changes files on disk - download, rename, move, undo.",
                    PIPELINE_ITEMS, cfg
                )
            elif choice == '2':
                run_submenu(
                    "SHEET TOOLS",
                    "Read-only or sheet-only - never touches audio files.",
                    SHEET_ITEMS, cfg
                )
            elif choice == '3':
                run_submenu(
                    "SEARCH & LOGS",
                    "Read-only lookups against the last built sheet.",
                    SEARCH_ITEMS, cfg
                )
            elif choice == '4':
                os.system('cls' if os.name == 'nt' else 'clear')
                database_menu(cfg)
                input("\nPress Enter to continue...")
            elif choice == '5':
                os.system('cls' if os.name == 'nt' else 'clear')
                cfg = edit_settings(cfg)
                input("\nPress Enter to continue...")
            elif choice == '6':
                os.system('cls' if os.name == 'nt' else 'clear')
                check_for_updates(cfg)
                input("\nPress Enter to continue...")
            elif choice == 'q':
                print("\nBye.")
                break
            else:
                print("\nNot a valid choice.")
                time.sleep(1)
                
        except KeyboardInterrupt:
            print("\n\nInterrupted. Exiting gracefully...")
            break
        except Exception as e:
            logger.error(f"Main loop error: {e}")
            print(red(f"\nUnexpected error: {e}"))
            if cfg.get('debug', False):
                traceback.print_exc()
            print("\nCheck logs for details.")
            input("\nPress Enter to continue...")

if __name__ == '__main__':
    main()