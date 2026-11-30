"""Local-only Whisper smoke test; downloads weights, never uploads source audio."""
import json
import os
import time
import traceback
import wave
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('HF_HOME', str(ROOT / 'models' / 'huggingface'))
os.environ.setdefault('HF_HUB_DISABLE_XET', '1')
os.environ.setdefault('NUMBA_CACHE_DIR', str(ROOT / 'data' / 'numba-cache'))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--model',default='mlx-community/whisper-small-mlx')
    parser.add_argument('--output',default='transcripts')
    args=parser.parse_args()
    import numpy as np
    import mlx_whisper
    folder = ROOT / 'data' / args.output
    folder.mkdir(parents=True, exist_ok=True)
    for audio in sorted((ROOT / 'data' / 'audio').glob('*.wav')):
        dest = folder / (audio.stem + '.json')
        if dest.exists():
            print('cached', audio.name, flush=True)
            continue
        began = time.monotonic()
        try:
            with wave.open(str(audio), 'rb') as stream:
                assert stream.getframerate() == 16000 and stream.getnchannels() == 1
                samples = np.frombuffer(stream.readframes(stream.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
            result = mlx_whisper.transcribe(
                samples, path_or_hf_repo=args.model,
                language='zh', word_timestamps=True, verbose=False,
                condition_on_previous_text=False,
            )
            result['source_file'] = audio.stem + '.MOV'
            result['model'] = args.model
            result['elapsed_seconds'] = round(time.monotonic() - began, 2)
            result['quality_status'] = 'raw_asr_not_human_verified'
            temp = dest.with_suffix('.tmp')
            temp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(dest)
            print('transcribed', audio.name, result['elapsed_seconds'], result['text'], flush=True)
        except Exception:
            (folder / (audio.stem + '.error.txt')).write_text(traceback.format_exc(), encoding='utf-8')
            raise


if __name__ == '__main__':
    main()
