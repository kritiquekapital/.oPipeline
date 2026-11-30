#!/usr/bin/env python3
"""
lib/crates.py

Parses Serato .crate files (binary format) into a clean nested tree.
Now supports parallel processing for faster crate parsing.
"""

from __future__ import annotations

import json
import re
import struct
import sys
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

logger = logging.getLogger('pipeline')

_ESCAPE_RE = re.compile('\u241b\u241b([0-9a-fA-F]{2})')


def fix_escape(s: str) -> str:
    return _ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), s)


def parse_crate(path: Path):
    """Return (version_string, [track_path, ...]) for one .crate file."""
    data = path.read_bytes()

    if data[0:4] != b'vrsn':
        raise ValueError(f"{path.name}: doesn't start with 'vrsn' tag")

    otrk_idx = data.find(b'otrk', 4)
    if otrk_idx == -1:
        vrsn_text = data[4:].decode('utf-16-be', errors='replace')
        return vrsn_text, []

    vrsn_text = data[4:otrk_idx].decode('utf-16-be', errors='replace')

    pos = otrk_idx
    tracks = []
    while pos < len(data):
        tag = data[pos:pos + 4]
        if len(data) - pos < 8:
            break
        length = struct.unpack('>I', data[pos + 4:pos + 8])[0]
        payload = data[pos + 8:pos + 8 + length]
        pos += 8 + length

        if tag == b'otrk':
            p = 0
            while p < len(payload) - 8:
                subtag = payload[p:p + 4]
                sublen = struct.unpack('>I', payload[p + 4:p + 8])[0]
                subpayload = payload[p + 8:p + 8 + sublen]
                if subtag == b'ptrk':
                    tracks.append(subpayload.decode('utf-16-be', errors='replace'))
                p += 8 + sublen

    return vrsn_text, tracks


def decode_crate_name(filename: str):
    """Decode crate filename into hierarchy levels."""
    stem = filename[:-len('.crate')] if filename.lower().endswith('.crate') else filename
    levels = stem.split('%%')
    
    def unescape(level: str) -> str:
        decoded = fix_escape(level)
        return unquote(decoded)
    
    return [unescape(level) for level in levels]


def build_tree(crate_dir: Path, prefix: str | None = None, progress_cb=None, max_workers: int = 4):
    """
    Returns (tree, flat_rows, errors, diagnostics).
    Now supports parallel processing with ThreadPoolExecutor.
    """
    tree = {}
    flat_rows = []
    errors = []
    skipped_by_prefix = []
    included_files = []

    all_crate_files = sorted(crate_dir.glob('*.crate'))
    total = len(all_crate_files)
    
    # Filter files by prefix
    files_to_process = []
    for crate_file in all_crate_files:
        if prefix and not crate_file.name.startswith(prefix):
            skipped_by_prefix.append(crate_file.name)
        else:
            files_to_process.append(crate_file)
    
    # Process files in parallel
    results = {}
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_file = {executor.submit(parse_crate, f): f for f in files_to_process}
        
        for i, future in enumerate(as_completed(future_to_file), start=1):
            crate_file = future_to_file[future]
            try:
                _vrsn, tracks = future.result()
                results[crate_file.name] = tracks
                included_files.append(crate_file.name)
            except Exception as e:
                errors.append({"file": crate_file.name, "error": str(e)})
            
            if progress_cb:
                progress_cb(i, len(files_to_process))
    
    # Build tree from results
    for crate_file in files_to_process:
        if crate_file.name not in results:
            continue
        
        tracks = results[crate_file.name]
        levels = decode_crate_name(crate_file.name)
        
        if prefix and levels and levels[0] == prefix:
            levels = levels[1:]
        if not levels:
            levels = [prefix or crate_file.stem]
        
        node = tree
        for i2, level_name in enumerate(levels):
            if level_name not in node:
                node[level_name] = {"tracks": [], "subcrates": {}}
            if i2 == len(levels) - 1:
                node[level_name]["tracks"] = tracks
            node = node[level_name]["subcrates"]
        
        crate_path_str = " > ".join(levels)
        for t in tracks:
            flat_rows.append({"crate_path": crate_path_str, "track_path": t})

    diagnostics = {
        "crate_dir": str(crate_dir),
        "prefix_filter": prefix,
        "total_crate_files_found": len(all_crate_files),
        "files_included": len(included_files),
        "files_skipped_by_prefix": len(skipped_by_prefix),
        "files_failed_to_parse": len(errors),
        "included_file_names": included_files,
        "skipped_file_names": skipped_by_prefix,
        "run_at": datetime.now(timezone.utc).isoformat(),
    }

    return tree, flat_rows, errors, diagnostics


def run(crate_dir: str, prefix: str | None, out_dir: Path, progress_cb=None, max_workers: int = 4) -> dict:
    """Orchestrator entry point with parallel support."""
    crate_dir_p = Path(crate_dir)
    if not crate_dir_p.is_dir():
        raise FileNotFoundError(f"Not a directory: {crate_dir_p}")

    tree, flat_rows, errors, diagnostics = build_tree(
        crate_dir_p, prefix=prefix, progress_cb=progress_cb, max_workers=max_workers
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    tree_path = out_dir / 'crates.json'
    flat_path = out_dir / 'crates_flat.json'
    diag_path = out_dir / 'crates_diagnostics.json'

    tree_path.write_text(json.dumps(tree, indent=2, ensure_ascii=False), encoding='utf-8')
    flat_path.write_text(json.dumps(flat_rows, indent=2, ensure_ascii=False), encoding='utf-8')
    diag_path.write_text(json.dumps(diagnostics, indent=2, ensure_ascii=False), encoding='utf-8')

    if errors:
        (out_dir / 'crates_errors.json').write_text(
            json.dumps(errors, indent=2, ensure_ascii=False), encoding='utf-8')

    diagnostics['flat_path'] = str(flat_path)
    diagnostics['tree_path'] = str(tree_path)
    diagnostics['track_count'] = len(flat_rows)
    return diagnostics