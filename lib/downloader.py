#!/usr/bin/env python3
"""
lib/downloader.py

Downloads audio from a URL using multiple downloaders with automatic
detection and fallback:

  1. yt-dlp  - Handles YouTube, SoundCloud, Bandcamp, and most other sites (primary)
  2. scdl    - SoundCloud-specific downloader (fallback for SoundCloud links)

The strategy:
  - Detect link type first
  - For SoundCloud: try yt-dlp, then scdl
  - For other sites: just try yt-dlp (it handles most everything)
  - Auto-install missing tools on first use, remember status in config
"""

from __future__ import annotations

import importlib
import logging
import os
import shutil
import subprocess
import sys
import re
from pathlib import Path

logger = logging.getLogger('pipeline')


def is_available() -> bool:
    """Check if yt-dlp is available."""
    try:
        import yt_dlp  # noqa: F401
        return True
    except ImportError:
        return False


def has_ffmpeg() -> bool:
    """Check if ffmpeg is available on PATH."""
    return shutil.which('ffmpeg') is not None


def scdl_available() -> bool:
    """Check if scdl is available on PATH or as a Python module."""
    if shutil.which('scdl'):
        return True
    try:
        import scdl  # noqa: F401
        return True
    except ImportError:
        import site
        for site_path in site.getsitepackages() + [site.getusersitepackages()]:
            scdl_path = Path(site_path) / 'scdl'
            if scdl_path.exists():
                return True
    return False


def detect_link_type(url: str) -> str:
    """Detect the type of link."""
    url_lower = url.lower()
    
    if 'soundcloud.com' in url_lower or 'on.soundcloud.com' in url_lower or 'snd.sc' in url_lower:
        return 'soundcloud'
    elif 'youtube.com' in url_lower or 'youtu.be' in url_lower:
        return 'youtube'
    elif 'bandcamp.com' in url_lower:
        return 'bandcamp'
    else:
        return 'other'


def refresh_path():
    """Refresh PATH to include newly installed packages."""
    import site
    user_site = site.getusersitepackages()
    if user_site not in sys.path:
        sys.path.insert(0, user_site)
    
    if os.name == 'nt':
        scripts_dir = Path(sys.executable).parent / 'Scripts'
        if scripts_dir.exists() and str(scripts_dir) not in os.environ.get('PATH', ''):
            os.environ['PATH'] = str(scripts_dir) + os.pathsep + os.environ.get('PATH', '')
    
    importlib.invalidate_caches()


def install_ytdlp() -> dict:
    """Install yt-dlp. Returns status dict."""
    try:
        logger.info("Installing yt-dlp...")
        result = subprocess.run([sys.executable, '-m', 'pip', 'install', 'yt-dlp'],
                               capture_output=True, text=True, timeout=120)
        if result.returncode == 0:
            refresh_path()
            if is_available():
                logger.info("yt-dlp installed successfully")
                return {'success': True, 'message': 'yt-dlp installed successfully'}
            else:
                return {'success': True, 'message': 'yt-dlp installed but needs terminal restart'}
        else:
            logger.error(f"yt-dlp install failed: {result.stderr}")
            return {'success': False, 'message': f'yt-dlp install failed: {result.stderr}'}
    except Exception as e:
        logger.error(f"yt-dlp install error: {e}")
        return {'success': False, 'message': f'yt-dlp install error: {str(e)}'}


def install_scdl() -> dict:
    """Install scdl. Returns status dict."""
    try:
        logger.info("Installing scdl...")
        result = subprocess.run([sys.executable, '-m', 'pip', 'install', 'scdl'],
                               capture_output=True, text=True, timeout=120)
        if result.returncode == 0:
            refresh_path()
            if scdl_available():
                logger.info("scdl installed successfully")
                return {'success': True, 'message': 'scdl installed successfully'}
            else:
                return {'success': True, 'message': 'scdl installed but needs terminal restart'}
        else:
            logger.error(f"scdl install failed: {result.stderr}")
            return {'success': False, 'message': f'scdl install failed: {result.stderr}'}
    except Exception as e:
        logger.error(f"scdl install error: {e}")
        return {'success': False, 'message': f'scdl install error: {str(e)}'}


def ensure_downloaders(cfg: dict, link_type: str = None) -> dict:
    """Ensure required downloaders are installed."""
    status = {}
    
    if 'downloaders' not in cfg:
        cfg['downloaders'] = {
            'ytdlp_installed': False,
            'scdl_installed': False
        }
    
    refresh_path()
    
    # Check yt-dlp
    if not is_available():
        if not cfg['downloaders'].get('ytdlp_installed', False):
            print("\n  yt-dlp is required for downloading...")
            result = install_ytdlp()
            status['yt-dlp'] = result
            if result['success']:
                cfg['downloaders']['ytdlp_installed'] = True
                print(f"    {result['message']}")
            else:
                print(f"    {result['message']}")
        else:
            status['yt-dlp'] = {'success': False, 'message': 'yt-dlp was marked installed but not found'}
            print(f"    {status['yt-dlp']['message']}")
    else:
        status['yt-dlp'] = {'success': True, 'message': 'already available'}
        cfg['downloaders']['ytdlp_installed'] = True
    
    # For SoundCloud, ensure scdl
    if link_type == 'soundcloud':
        if not scdl_available():
            if not cfg['downloaders'].get('scdl_installed', False):
                print("\n  scdl is needed for SoundCloud (trying to install...)")
                result = install_scdl()
                status['scdl'] = result
                if result['success']:
                    cfg['downloaders']['scdl_installed'] = True
                    print(f"    {result['message']}")
                else:
                    print(f"    {result['message']}")
                    cfg['downloaders']['scdl_installed'] = 'attempted'
            else:
                status['scdl'] = {'success': False, 'message': 'scdl was marked installed but not found'}
                print(f"    {status['scdl']['message']}")
        else:
            status['scdl'] = {'success': True, 'message': 'already available'}
            cfg['downloaders']['scdl_installed'] = True
    
    return status


def download_with_ytdlp(url: str, dest_dir: str, audio_format: str = 'mp3') -> dict:
    """Download using yt-dlp."""
    Path(dest_dir).mkdir(parents=True, exist_ok=True)
    
    cmd = [
        sys.executable, '-m', 'yt_dlp',
        '-x', '--audio-format', audio_format, '--audio-quality', '0',
        '--embed-thumbnail', '--add-metadata',
        '-o', str(Path(dest_dir) / '%(title)s.%(ext)s'),
        url,
    ]
    
    try:
        logger.info(f"Running yt-dlp: {cmd}")
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode == 0:
            logger.info(f"yt-dlp succeeded: {url}")
        else:
            logger.error(f"yt-dlp failed (code {result.returncode}): {result.stderr[-500:] if result.stderr else 'No error'}")
        return {
            'success': result.returncode == 0,
            'returncode': result.returncode,
            'stdout': result.stdout,
            'stderr': result.stderr,
        }
    except subprocess.TimeoutExpired:
        logger.error(f"yt-dlp timed out: {url}")
        return {'success': False, 'returncode': -1, 'stdout': '', 'stderr': 'yt-dlp timed out after 300 seconds'}
    except Exception as e:
        logger.error(f"yt-dlp error: {e}")
        return {'success': False, 'returncode': -1, 'stdout': '', 'stderr': str(e)}


def download_with_scdl(url: str, dest_dir: str, audio_format: str = 'mp3') -> dict:
    """Download using scdl (SoundCloud Downloader)."""
    Path(dest_dir).mkdir(parents=True, exist_ok=True)
    
    cmd = ['scdl', '-l', url, '-p', str(dest_dir)]
    
    if audio_format == 'mp3':
        cmd.append('--onlymp3')
    
    try:
        logger.info(f"Running scdl: {cmd}")
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode == 0:
            logger.info(f"scdl succeeded: {url}")
        else:
            logger.error(f"scdl failed (code {result.returncode}): {result.stderr[-500:] if result.stderr else 'No error'}")
        return {
            'success': result.returncode == 0,
            'returncode': result.returncode,
            'stdout': result.stdout,
            'stderr': result.stderr,
        }
    except subprocess.TimeoutExpired:
        logger.error(f"scdl timed out: {url}")
        return {'success': False, 'returncode': -1, 'stdout': '', 'stderr': 'scdl timed out after 300 seconds'}
    except Exception as e:
        logger.error(f"scdl error: {e}")
        return {'success': False, 'returncode': -1, 'stdout': '', 'stderr': str(e)}


def download(url: str, dest_dir: str, audio_format: str = 'mp3', cfg: dict = None) -> dict:
    """
    Main download function with automatic detection and fallback.
    
    Strategy:
    1. Detect link type
    2. Use already-installed downloaders
    3. For SoundCloud: try yt-dlp, then scdl
    4. For other sites: just try yt-dlp
    """
    attempts = []
    link_type = detect_link_type(url)
    
    refresh_path()
    
    # Determine which downloaders to try
    downloaders = []
    
    # Always try yt-dlp first
    if is_available():
        downloaders.append(('yt-dlp', download_with_ytdlp))
    
    # For SoundCloud, add scdl as fallback
    if link_type == 'soundcloud':
        if scdl_available():
            downloaders.append(('scdl', download_with_scdl))
    
    if not downloaders:
        return {
            'success': False,
            'downloader': None,
            'attempts': [],
            'error': 'No downloaders available. Please install yt-dlp first.',
        }
    
    # Try each downloader in order
    for name, func in downloaders:
        print(f"\n  Trying {name}...")
        result = func(url, dest_dir, audio_format)
        
        if result['success']:
            return {
                'success': True,
                'downloader': name,
                'attempts': attempts + [{'downloader': name, 'success': True}],
                'error': None,
            }
        else:
            attempts.append({
                'downloader': name,
                'success': False,
                'returncode': result['returncode'],
                'stderr': result['stderr'][:500] if result['stderr'] else 'No error output',
            })
            print(f"  {name} failed (code {result['returncode']})")
            
            if result['stderr']:
                error_lines = result['stderr'].strip().split('\n')
                if error_lines:
                    print(f"    {error_lines[-1]}")
    
    error_msg = f"All downloaders failed for {url}"
    if attempts:
        error_msg += f" (tried: {', '.join(a['downloader'] for a in attempts)})"
    
    return {
        'success': False,
        'downloader': None,
        'attempts': attempts,
        'error': error_msg,
    }