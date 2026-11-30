#!/usr/bin/env python3
"""
lib/database.py

SQLite-based library database for fast searching and statistics.
Provides persistent storage of track metadata that's much faster
than re-reading Excel files every time.

The database is only a cache of the last built metadata sheet -- it can
always be thrown away and rebuilt from the sheet (Database > Rebuild).
"""

from __future__ import annotations

import sqlite3
import json
from pathlib import Path
from datetime import datetime
from typing import Optional, List, Dict, Any


# The metadata sheet (sheet.py) writes human-readable headers. Map them to
# the internal keys upsert_tracks() reads, so filename/bucket/key/path
# actually get stored instead of silently landing as ''.
SHEET_HEADER_MAP = {
    'File Name': 'FileName',
    'Artist': 'Artist',
    'Title': 'Title',
    'Parent Crate': 'ParentCrate',
    'Sub Crate': 'SubCrate',
    'Genre': 'Genre',
    'Color': 'Color',
    'BPM': 'BPM',
    'Initial Key': 'Key',
    'Full Path': 'FullPath',
}


def _read_sheet_tracks(sheet_path: str | Path) -> List[Dict[str, Any]]:
    """Read every data row of the metadata sheet as a dict keyed by internal names."""
    import openpyxl

    sheet_path = Path(sheet_path)
    if not sheet_path.exists():
        raise FileNotFoundError(f"Sheet not found: {sheet_path}")

    wb = openpyxl.load_workbook(sheet_path, data_only=True)
    ws = wb['V1 Track Metadata']
    headers = [SHEET_HEADER_MAP.get(cell.value, cell.value) for cell in ws[1]]

    tracks = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row[0]:  # Skip empty rows
            continue
        tracks.append({k: ('' if v is None else v) for k, v in zip(headers, row)})
    return tracks


class LibraryDB:
    """SQLite-based library storage with fast filename/artist/title search."""

    def __init__(self, db_path: str | Path = None):
        self.db_path = Path(db_path) if db_path else Path('library.db')
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.create_tables()

    def create_tables(self):
        """Create database tables if they don't exist."""
        cursor = self.conn.cursor()

        # Tracks table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS tracks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                artist TEXT,
                title TEXT,
                parent_crate TEXT,
                sub_crate TEXT,
                genre TEXT,
                color TEXT,
                bpm TEXT,
                musical_key TEXT,
                full_path TEXT,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # UNIQUE on filename is what makes INSERT OR REPLACE replace a row
        # instead of appending a full copy of the library on every refresh.
        # Databases built by older versions may already hold duplicates (and
        # blank filenames); the table is only a cache of the sheet, so clear it
        # and let the next refresh/rebuild repopulate it.
        try:
            cursor.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_tracks_filename_u ON tracks(filename)')
        except sqlite3.IntegrityError:
            cursor.execute('DELETE FROM tracks')
            cursor.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_tracks_filename_u ON tracks(filename)')
        cursor.execute('DROP INDEX IF EXISTS idx_tracks_filename')

        # Indexes for faster searches
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_tracks_artist ON tracks(artist)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_tracks_title ON tracks(title)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_tracks_bucket ON tracks(parent_crate, sub_crate)')

        # Crates table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS crates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                crate_path TEXT NOT NULL,
                track_path TEXT NOT NULL,
                scanned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Settings table for metadata
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS metadata (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        ''')

        self.conn.commit()

    def upsert_tracks(self, tracks: List[Dict[str, Any]]):
        """Insert or update tracks in database (matched by filename)."""
        cursor = self.conn.cursor()

        for track in tracks:
            filename = str(track.get('FileName', '') or '')
            if not filename:
                continue
            cursor.execute('''
                INSERT OR REPLACE INTO tracks
                (filename, artist, title, parent_crate, sub_crate, genre, color, bpm, musical_key, full_path)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                filename,
                str(track.get('Artist', '') or ''),
                str(track.get('Title', '') or ''),
                str(track.get('ParentCrate', '') or ''),
                str(track.get('SubCrate', '') or ''),
                str(track.get('Genre', '') or ''),
                str(track.get('Color', '') or ''),
                str(track.get('BPM', '') or ''),
                str(track.get('Key', '') or ''),
                str(track.get('FullPath', '') or ''),
            ))

        self.conn.commit()

    def build_from_sheet(self, sheet_path: str | Path):
        """Build database from Excel sheet (replaces everything)."""
        tracks = _read_sheet_tracks(sheet_path)

        # Clear existing data
        self.clear_tracks()

        # Insert in batches for better performance
        batch_size = 1000
        for i in range(0, len(tracks), batch_size):
            self.upsert_tracks(tracks[i:i + batch_size])

        cursor = self.conn.cursor()
        cursor.execute('INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)',
                       ('last_built', datetime.now().isoformat()))
        cursor.execute('INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)',
                       ('track_count', str(self.get_track_count())))
        self.conn.commit()

    def update_from_sheet(self, sheet_path: str | Path):
        """Update database from sheet (add/update tracks)."""
        tracks = _read_sheet_tracks(sheet_path)
        self.upsert_tracks(tracks)

        cursor = self.conn.cursor()
        cursor.execute('INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)',
                       ('last_updated', datetime.now().isoformat()))
        cursor.execute('INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)',
                       ('track_count', str(self.get_track_count())))
        self.conn.commit()

    def clear_tracks(self):
        """Clear all tracks from database."""
        cursor = self.conn.cursor()
        cursor.execute('DELETE FROM tracks')
        self.conn.commit()

    def clear(self):
        """Clear all data from database."""
        cursor = self.conn.cursor()
        cursor.execute('DELETE FROM tracks')
        cursor.execute('DELETE FROM crates')
        cursor.execute('DELETE FROM metadata')
        self.conn.commit()

    def search(self, term: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Search tracks by filename, artist, or title."""
        cursor = self.conn.cursor()
        search_term = f'%{term.lower()}%'

        cursor.execute('''
            SELECT * FROM tracks
            WHERE LOWER(filename) LIKE ?
               OR LOWER(artist) LIKE ?
               OR LOWER(title) LIKE ?
            ORDER BY filename
            LIMIT ?
        ''', (search_term, search_term, search_term, limit))

        return [dict(row) for row in cursor.fetchall()]

    def get_track(self, filename: str) -> Optional[Dict[str, Any]]:
        """Get a single track by filename."""
        cursor = self.conn.cursor()
        cursor.execute('SELECT * FROM tracks WHERE filename = ? LIMIT 1', (filename,))
        row = cursor.fetchone()
        return dict(row) if row else None

    def get_track_count(self) -> int:
        """Get total number of tracks."""
        cursor = self.conn.cursor()
        cursor.execute('SELECT COUNT(*) FROM tracks')
        return cursor.fetchone()[0]

    def get_stats(self) -> Dict[str, Any]:
        """Get library statistics."""
        cursor = self.conn.cursor()

        stats = {
            'total_tracks': self.get_track_count(),
            'unique_artists': cursor.execute(
                "SELECT COUNT(DISTINCT artist) FROM tracks WHERE artist != ''").fetchone()[0],
            'unique_genres': cursor.execute(
                "SELECT COUNT(DISTINCT genre) FROM tracks WHERE genre != ''").fetchone()[0],
            'unique_buckets': cursor.execute(
                "SELECT COUNT(DISTINCT parent_crate) FROM tracks WHERE parent_crate != ''").fetchone()[0],
        }

        cursor.execute('''
            SELECT parent_crate, COUNT(*) as count
            FROM tracks
            WHERE parent_crate != ''
            GROUP BY parent_crate
            ORDER BY count DESC
            LIMIT 20
        ''')
        stats['top_buckets'] = [dict(row) for row in cursor.fetchall()]

        cursor.execute('''
            SELECT genre, COUNT(*) as count
            FROM tracks
            WHERE genre != ''
            GROUP BY genre
            ORDER BY count DESC
            LIMIT 10
        ''')
        stats['top_genres'] = [dict(row) for row in cursor.fetchall()]

        stats['missing_genre'] = cursor.execute(
            "SELECT COUNT(*) FROM tracks WHERE genre = ''").fetchone()[0]
        stats['missing_color'] = cursor.execute(
            "SELECT COUNT(*) FROM tracks WHERE color = '' OR color = '(not tagged)'").fetchone()[0]
        stats['unmatched'] = cursor.execute(
            "SELECT COUNT(*) FROM tracks WHERE parent_crate = ''").fetchone()[0]

        row = cursor.execute("SELECT value FROM metadata WHERE key = 'last_built'").fetchone()
        stats['last_built'] = row['value'] if row else None

        return stats

    def get_tracks_by_bucket(self, bucket: str) -> List[Dict[str, Any]]:
        """Get all tracks in a specific bucket."""
        cursor = self.conn.cursor()
        cursor.execute('SELECT * FROM tracks WHERE parent_crate = ? ORDER BY filename', (bucket,))
        return [dict(row) for row in cursor.fetchall()]

    def export_json(self, output_path: str | Path):
        """Export entire database to JSON."""
        cursor = self.conn.cursor()
        cursor.execute('SELECT * FROM tracks')
        tracks = [dict(row) for row in cursor.fetchall()]

        output_path = Path(output_path)
        output_path.write_text(json.dumps(tracks, indent=2), encoding='utf-8')
        return len(tracks)

    def close(self):
        """Close database connection."""
        self.conn.close()


def init_database(db_path: str | Path = None) -> LibraryDB:
    """Initialize and return a database instance."""
    return LibraryDB(db_path)
