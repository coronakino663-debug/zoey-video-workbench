"""Isolated offline Whisper invocation for the persistent preparation worker."""
import json
import os
import sys
import wave
from pathlib import Path


def main():
    import numpy as np
    import mlx_whisper
    audio, model, target = map(Path, sys.argv[1:])
    with wave.open(str(audio), 'rb') as stream:
        if stream.getframerate() != 16000 or stream.getnchannels() != 1 or stream.getsampwidth() != 2:
            raise ValueError('ASR音频必须是16kHz单声道16位PCM')
        samples = np.frombuffer(stream.readframes(stream.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    # Observe Whisper's completed audio frames without changing its decoding/chunks.
    import importlib
    from types import SimpleNamespace
    module=importlib.import_module('mlx_whisper.transcribe')
    original=module.tqdm
    report=target.with_suffix('.progress.json')
    class FrameProgress(original.tqdm):
        def update(self, amount=1):
            result=super().update(amount)
            temporary=report.with_suffix('.tmp')
            temporary.write_text(json.dumps(dict(completed=self.n,total=self.total)))
            temporary.replace(report)
            return result
    module.tqdm=SimpleNamespace(tqdm=FrameProgress)
    prompt = os.environ.get('WORKBENCH_ASR_PROMPT', '').strip()
    kwargs = dict(path_or_hf_repo=str(model), language='zh',
                  word_timestamps=True, verbose=False, condition_on_previous_text=False)
    if prompt:
        kwargs['initial_prompt'] = prompt
    result = mlx_whisper.transcribe(samples, **kwargs)
    temporary = target.with_suffix('.tmp')
    temporary.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
    temporary.replace(target)


if __name__ == '__main__':
    main()
