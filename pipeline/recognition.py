"""ASR adapters with separate fingerprinted caches and read-only source access."""
import json
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def write_json(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def run_with_progress(command, path, progress, env=None, timeout=3600):
    from .workflow import TaskDeleted
    path.unlink(missing_ok=True)
    start=time.monotonic();last=None
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env) as process:
        try:
            while True:
                try:
                    out,err=process.communicate(timeout=min(1, max(.01, timeout-(time.monotonic()-start))))
                    done=True
                except subprocess.TimeoutExpired:
                    done=False
                if path.is_file():
                    try:
                        value=json.loads(path.read_text())
                        completed,total=value['completed'],value['total']
                        if isinstance(completed,(int,float)) and isinstance(total,(int,float)) and 0<=completed<=total and total>0 and value!=last:
                            progress(f'本地语音转写 · 已处理 {round(completed/total*100)}% 音频',
                                     processing=dict(phase='transcribe', completed=completed, total=total, workload=total/100))
                            last=value
                    except TaskDeleted:raise
                    except (ValueError,KeyError,OSError):pass
                if done:return subprocess.CompletedProcess(command,process.returncode,out,err)
                if time.monotonic()-start>=timeout:raise subprocess.TimeoutExpired(command,timeout)
        finally:
            if process.poll() is None:
                process.kill();process.communicate()


DEFAULT_ASR_PROMPT = (
    '简体中文。交易复盘与盘面教学：多单、空单、止损、止盈、前高、前低、'
    '持仓、尾仓、挂单、仓位、回撤、孕线、吞没、Pinbar、非农、以损定量、'
    '盈亏比、突破、震荡。'
)
WHISPER_CANDIDATES = (
    ('whisper-large-v3-turbo', 'models--mlx-community--whisper-large-v3-turbo'),
    ('whisper-small-mlx', 'models--mlx-community--whisper-small-mlx'),
)


def whisper_model(root):
    hub = Path(root) / 'models' / 'huggingface' / 'hub'
    preferred = os.environ.get('WORKBENCH_WHISPER_MODEL', '').strip()
    candidates = ([c for c in WHISPER_CANDIDATES if c[0] == preferred] if preferred else list(WHISPER_CANDIDATES))
    if preferred and not candidates:
        raise ValueError(f'未知本地Whisper模型：{preferred}')
    for name, folder in candidates:
        model_root = hub / folder
        ref = model_root / 'refs' / 'main'
        if not ref.exists():
            continue
        model = model_root / 'snapshots' / ref.read_text().strip()
        if (model / 'config.json').exists():
            return name, model
    raise ValueError('本地Whisper模型不存在；未自动下载或上传素材，请先配置本地模型')


def recognize_source(root, source, progress):
    from pipeline.workflow import fingerprint
    import imageio_ffmpeg
    root = Path(root)
    path = Path(source['path'])
    engine = os.environ.get('WORKBENCH_KOUBO_ENGINE')
    profile = engine or os.environ.get('WORKBENCH_WHISPER_MODEL', '').strip()
    if not profile:
        try:
            profile = whisper_model(root)[0]
        except ValueError:
            profile = 'whisper-small-mlx'
    progress('素材校验', processing=dict(profile=profile))
    current = fingerprint(path)
    if any(current[k] != source[k] for k in current):
        raise ValueError('素材已变化，请重新导入')
    if engine is not None:
        if engine not in ('flash', 'v3-standard'):
            raise ValueError('WORKBENCH_KOUBO_ENGINE 必须为 flash 或 v3-standard')
        return recognize_koubo(root, source, path, current, progress, engine)
    model_name, model = whisper_model(root)
    prompt = os.environ.get('WORKBENCH_ASR_PROMPT', DEFAULT_ASR_PROMPT).strip()
    signature = dict(schema=1, model=model_name, revision=model.name,
                     config_sha256=hashlib.sha256((model/'config.json').read_bytes()).hexdigest(),
                     language='zh', word_timestamps=True, condition_on_previous_text=False,
                     initial_prompt=prompt, decoder='mlx-whisper-words-v1')
    cache = root / 'data' / 'recognition-cache' / source['id']
    cache.mkdir(parents=True, exist_ok=True)
    signature_key = hashlib.sha256(json.dumps(signature, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    run_folder = cache / 'whisper' / signature_key
    run_folder.mkdir(parents=True, exist_ok=True)
    result_path = run_folder / 'transcript.json'
    if result_path.exists():
        try:
            saved = json.loads(result_path.read_text())
        except (OSError, ValueError):
            saved = {}
        if saved.get('fingerprint') == current and saved.get('asr_signature') == signature:
            progress('读取已保存转写', cache_reused=True, processing=dict(profile=model_name))
            return saved['transcript']
    # Unversioned legacy transcripts remain available to old tasks. Their model /
    # prompt identity is unknown, so never use them for a new recognition request.
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    result = subprocess.run([ffmpeg, '-nostdin', '-hide_banner', '-i', str(path)],
                            capture_output=True, text=True, timeout=60)
    if not re.search(r'Duration: \d+:\d+:\d+', result.stderr) or 'Video:' not in result.stderr or 'Audio:' not in result.stderr:
        raise ValueError('素材没有可读取的视频与音轨：' + result.stderr[-600:])
    audio = cache / 'audio.wav'
    if not audio.exists():
        progress('提取音频')
        temporary = cache / 'audio.partial.wav'
        result = subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-y', '-i', str(path),
                                 '-map', '0:a:0', '-vn', '-ac', '1', '-ar', '16000',
                                 '-c:a', 'pcm_s16le', str(temporary)],
                                capture_output=True, text=True, timeout=1800)
        if result.returncode:
            raise ValueError('音频提取失败：' + result.stderr[-600:])
        temporary.replace(audio)
    progress('本地语音转写', processing=dict(phase='transcribe'))
    # Child process isolates MLX/GPU failures; all model files must already exist locally.
    target = run_folder / 'asr-result.json'
    env = dict(os.environ, HF_HUB_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1',
               HF_HOME=str(root / 'models' / 'huggingface'), NUMBA_CACHE_DIR=str(root / 'data' / 'numba-cache'),
               WORKBENCH_ASR_PROMPT=prompt)
    result = run_with_progress([sys.executable, str(root / 'scripts' / 'recognize_one.py'),
                               str(audio), str(model), str(target)], target.with_suffix('.progress.json'), progress, env=env)
    if result.returncode:
        raise ValueError('本地转写失败：' + result.stderr[-1000:])
    data = json.loads(target.read_text())
    current_after = fingerprint(path)
    if current_after != current:
        raise ValueError('转写期间素材发生变化，结果不予使用')
    data.update(source_file=path.name, model=model_name, quality_status='raw_asr_not_human_verified')
    write_json(result_path, {'fingerprint': current, 'transcript': data, 'origin': 'local_whisper', 'model': model_name, 'asr_signature': signature})
    progress('原话时间分段（语意主题模型未接入）', cache_reused=False)
    return data


def recognize_koubo(root, source, path, current, progress, engine):
    from pipeline.workflow import fingerprint

    skill = Path(os.environ.get('WORKBENCH_KOUBO_DIR', '~/.codex/skills/ai-jian-koubo')).expanduser().resolve()
    script = skill / 'scripts' / 'run_transcribe.sh'
    cache = root / 'data' / 'recognition-cache' / source['id'] / f'koubo-{engine}'
    target = cache / 'transcript.json'
    if target.exists():
        saved = json.loads(target.read_text())
        if saved.get('fingerprint') == current:
            progress('读取已保存的火山引擎转写', cache_reused=True)
            return saved['transcript']
    if not script.is_file():
        raise ValueError('未找到 AI剪口播转写脚本，请检查 WORKBENCH_KOUBO_DIR')
    cache.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PATH=str(skill / '.local-bin') + os.pathsep + os.environ.get('PATH', os.defpath))
    progress('AI剪口播：提取音频并由火山引擎转写（无可靠总体百分比）')
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        try:
            result = subprocess.run(
                ['/bin/bash', str(script), str(path.resolve()), temp, f'--{engine}'],
                cwd=temp, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=1800,
            )
        except subprocess.TimeoutExpired:
            raise ValueError('AI剪口播转写超时') from None
        if result.returncode:
            raise ValueError('AI剪口播转写失败，请检查依赖、火山引擎凭据、所选资源和网络')
        output = Path(temp) / '1_转录' / 'subtitles_words.json'
        try:
            rows = json.loads(output.read_text())
            words = [dict(word=row['text'], start=row['start'], end=row['end'])
                     for row in rows if not row.get('isGap') and row['text'].strip()]
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            raise ValueError('AI剪口播未返回有效的字级转写') from None
    if not words:
        raise ValueError('AI剪口播未识别到原话')
    if fingerprint(path) != current:
        raise ValueError('转写期间素材发生变化，结果不予使用')
    data = dict(source_file=path.name, quality_status='raw_asr_not_human_verified',
                segments=[dict(words=words)])
    write_json(target, dict(fingerprint=current, transcript=data, origin=f'koubo-{engine}'))
    progress('原话时间分段（语意主题模型未接入）', cache_reused=False)
    return data
