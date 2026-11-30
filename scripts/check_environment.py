"""Read-only environment check. Run with python3 scripts/check_environment.py."""
import json
import platform
import plistlib
import shutil
import sys
from pathlib import Path


def inspect():
    apps = []
    for root in (Path('/Applications'), Path.home() / 'Applications'):
        for app in root.glob('*.app'):
            try:
                with (app / 'Contents/Info.plist').open('rb') as stream:
                    info = plistlib.load(stream)
                if info.get('CFBundleIdentifier') == 'com.lemon.lvpro':
                    apps.append({'path': str(app), 'version': info.get('CFBundleShortVersionString')})
            except (OSError, ValueError, plistlib.InvalidFileException):
                continue
    project = Path(__file__).resolve().parents[1]
    return {
        'architecture': platform.machine(),
        'macos': platform.mac_ver()[0],
        'python_version': platform.python_version(),
        'python_executable': sys.executable,
        'tools': {name: shutil.which(name) for name in ('git', 'ffmpeg', 'ffprobe', 'brew', 'uv', 'node')},
        'jianying': apps,
        'project_free_gib': round(shutil.disk_usage(project).free / 1024**3, 1),
        'test_videos': [p.name for p in (project / 'data' / 'test-input').glob('*')
                        if p.is_file() and p.suffix.lower() in ('.mp4', '.mov', '.m4v', '.mkv')],
    }


if __name__ == '__main__':
    print(json.dumps(inspect(), ensure_ascii=False, indent=2))
