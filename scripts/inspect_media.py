"""Inspect local test inputs without modifying sources or rendering a final video."""
import json
import re
import subprocess
from pathlib import Path

import imageio_ffmpeg

ROOT = Path(__file__).resolve().parents[1]


def main():
    output = ROOT / 'data' / 'inspection'
    output.mkdir(parents=True, exist_ok=True)
    reports = []
    for source in sorted((ROOT / 'data' / 'test-input').iterdir()):
        if source.suffix.lower() not in ('.mov', '.mp4', '.m4v', '.mkv'):
            continue
        result = subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner', '-i', str(source)],
            capture_output=True, text=True, timeout=60,
        )
        # FFmpeg's input-only inspection exits nonzero because no output was requested.
        log = result.stderr
        (output / (source.stem + '.txt')).write_text(log, encoding='utf-8')
        duration = re.search(r'Duration: (\d+):(\d+):(\d+\.\d+)', log)
        streams = [line.strip() for line in log.splitlines() if 'Stream #' in line]
        report = {
            'file': source.name, 'bytes': source.stat().st_size,
            'duration_seconds': (int(duration[1])*3600 + int(duration[2])*60 + float(duration[3])) if duration else None,
            'streams': streams,
            'readable_header': duration is not None and any('Video:' in s for s in streams),
            'validation': 'header only; full decode and transcription not yet tested',
        }
        reports.append(report)
    (output / 'media-report.json').write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(reports, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
