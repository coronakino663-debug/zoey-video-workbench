"""Read-only originals; versioned, validated SDR working copies for 03 and 04.

The source fingerprint and reviewed ranges always refer to the original. Audio
is stream-copied and video timestamps are retained, including variable FPS.
"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

REVISION = 'sdr-mobius-v1'
LOCK = threading.Lock()
HDR_TRANSFERS = {'smpte2084', 'arib-std-b67'}


def needs_conversion(video):
    """Cheap MediaInfo gate; detailed classification uses ffprobe below."""
    transfer = str(getattr(video, 'transfer_characteristics', '') or '').lower()
    return bool(getattr(video, 'hdr_format', None) or
                transfer in ('pq', 'hlg', 'smpte st 2084', 'smpte2084', 'arib-std-b67') or
                int(getattr(video, 'bit_depth', 8) or 8) > 8 or
                '2020' in str(getattr(video, 'color_primaries', '') or ''))


def probe(path):
    binary = shutil.which('ffprobe')
    if not binary:
        binary = next((str(p) for p in (Path('/opt/homebrew/bin/ffprobe'),
                       Path('/usr/local/bin/ffprobe'), Path.home()/'.local/bin/ffprobe') if p.is_file()), None)
    if not binary:
        raise ValueError('HDR 自动适配需要 FFprobe，请运行 doctor.command 检查 FFmpeg 安装')
    result = subprocess.run([binary, '-v', 'error', '-show_streams', '-show_format',
                             '-of', 'json', str(path)], capture_output=True, text=True, timeout=60)
    try:
        data = json.loads(result.stdout)
        video = next(s for s in data['streams'] if s['codec_type'] == 'video')
        audio = next(s for s in data['streams'] if s['codec_type'] == 'audio')
    except (ValueError, KeyError, StopIteration):
        raise ValueError('无法读取原片的色彩与音画信息，请检查文件是否完整') from None
    if result.returncode:
        raise ValueError('读取原片色彩失败：' + result.stderr[-300:])
    return dict(video=video, audio=audio, format=data['format'])


def profile(video):
    transfer = video.get('color_transfer')
    primaries = video.get('color_primaries')
    matrix = video.get('color_space')
    colour_range = video.get('color_range')
    hdr = transfer in HDR_TRANSFERS
    for side in video.get('side_data_list', []):
        if 'DOVI' in side.get('side_data_type', '').upper():
            compatible = side.get('dv_bl_signal_compatibility_id')
            if (compatible, transfer) not in ((1, 'smpte2084'), (4, 'arib-std-b67')):
                raise ValueError('此 Dolby Vision 素材没有可确认的 HDR10/HLG 兼容底层，请先导出 Rec.709 SDR 副本；原稿仍保留')
    if primaries not in ('bt709', 'bt2020', 'smpte170m', 'bt470bg') or matrix not in ('bt709', 'bt2020nc', 'smpte170m', 'bt470bg') or transfer not in HDR_TRANSFERS | {'bt709', 'smpte170m', 'bt2020-10', 'bt2020-12'} or colour_range not in ('tv', 'pc'):
        raise ValueError('原片色彩标记不完整或暂不支持，无法可靠自动适配；请先导出明确标记的 Rec.709 SDR 副本')
    return dict(transfer=transfer, primaries=primaries, matrix=matrix, range=colour_range,
                hdr=hdr, label='HDR → SDR' if hdr else '高位深/广色域 → SDR')


def video_filter(spec):
    source = f"pin={spec['primaries']}:tin={spec['transfer']}:min={spec['matrix']}:rin={spec['range']}"
    if spec['hdr']:
        filters = [f'zscale={source}:t=linear:npl=100', 'format=gbrpf32le',
                   'zscale=p=bt709', 'tonemap=tonemap=mobius:param=0.3:desat=2',
                   'zscale=t=bt709:m=bt709:r=tv:dither=error_diffusion']
    else:
        filters = [f'zscale={source}:p=bt709:t=bt709:m=bt709:r=tv:dither=error_diffusion']
    # Do not leave PQ/HLG mastering or Dolby Vision metadata on SDR pixels.
    return ','.join([*filters, 'format=yuv420p', 'sidedata=mode=delete'])


def working_source(plan):
    return plan.get('colorConversion', {}).get('source', plan['source'])['path']


def audio_args(data):
    # QuickTime accepts these tracks directly. Other decoded formats (e.g. Opus
    # in MKV) use lossless PCM at the original sample rate/channel count.
    codec=data['audio'].get('codec_name','')
    copy=codec in {'aac','alac','mp3','ac3','eac3'} or codec.startswith('pcm_')
    return ['-c:a','copy' if copy else 'pcm_f32le']


def source_matches(source):
    from pipeline.workflow import fingerprint
    return all(source.get(k)==v for k,v in fingerprint(source['path']).items())


def _dimensions(video):
    w, h = int(video['width']), int(video['height'])
    rotation = next((s['rotation'] for s in video.get('side_data_list', []) if 'rotation' in s), 0)
    return (h, w) if round(float(rotation)) % 180 == 90 else (w, h)


def validate(original, converted):
    before, after = original['video'], converted['video']
    if _dimensions(before) != _dimensions(after):
        raise ValueError('SDR 副本的画幅或旋转与原片不一致')
    if after.get('pix_fmt') != 'yuv420p' or any(after.get(k) != v for k, v in
            dict(color_primaries='bt709', color_transfer='bt709', color_space='bt709', color_range='tv').items()):
        raise ValueError('SDR 副本的色彩转换未通过校验')
    for key in ('video', 'audio'):
        a, b = original[key], converted[key]
        origin = float(original['format'].get('start_time', 0))
        offset = float(converted['format'].get('start_time', 0))
        if abs((float(a.get('start_time', origin))-origin) - (float(b.get('start_time', offset))-offset)) > .025:
            raise ValueError('SDR 副本的音画起点与原片不一致')
        if a.get('duration') and b.get('duration') and abs(float(a['duration'])-float(b['duration'])) > .05:
            raise ValueError('SDR 副本的音画时长与原片不一致')
    if before.get('nb_frames') and after.get('nb_frames') and before['nb_frames'] != after['nb_frames']:
        raise ValueError('SDR 副本帧数与原片不一致')


def prepare(folder, plan, progress=None):
    """Attach a working source to a mutable render/draft copy, never change source."""
    from pymediainfo import MediaInfo
    from pipeline.workflow import fingerprint
    from pipeline.stage03_media import run
    source = plan['source']
    if not source_matches(source):
        raise ValueError('原片指纹已变化')
    info = MediaInfo.parse(source['path'])
    if not info.video_tracks or not info.audio_tracks:
        raise ValueError('原片需要同时包含画面与原声')
    if not needs_conversion(info.video_tracks[0]):
        if plan.get('colorConversion'):
            raise ValueError('原片色彩信息与本版 SDR 副本不一致，请重新生成剪辑版本')
        return source['path']
    original = probe(source['path'])
    spec = profile(original['video'])
    previous = plan.get('colorConversion')
    if previous and (previous['revision'] != REVISION or previous['input'] != spec):
        raise ValueError('此剪辑版本使用不同的色彩适配方案，请保留旧版并重新生成剪辑')
    identity = [REVISION, source['size'], source['edge_sha256'], spec]
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    root = Path(folder).resolve().parent/'source-media'/key
    root.mkdir(parents=True, exist_ok=True)
    target, manifest = root/'source-sdr.mov', root/'conversion.json'
    with LOCK:
        try:
            cached = json.loads(manifest.read_text())
            actual = fingerprint(target)
            # Location and mtime can change when a task is transferred to another Mac.
            if cached['identity'] != identity or any(actual[k] != cached['source'][k] for k in ('size', 'edge_sha256')):
                raise ValueError('cache changed')
            validate(original, probe(target))
            record = dict(cached, source=actual)
        except (OSError, ValueError, KeyError, TypeError):
            if progress:
                progress('正在将 HDR 适配为 SDR，保留原声与时间码' if spec['hdr'] else '正在适配高位深/广色域素材，保留原声与时间码')
            with tempfile.TemporaryDirectory(dir=root, prefix='.converting-') as temp:
                output = Path(temp)/target.name
                run(['-copyts', '-start_at_zero', '-i', source['path'], '-map', '0:v:0', '-map', '0:a:0',
                     '-vf', video_filter(spec), '-c:v', 'libx264', '-preset', 'fast', '-crf', '16',
                     # Passthrough alone still rounds PTS to 1/framerate by default.
                     # Preserve filter time precision so close VFR frames stay distinct.
                     '-fps_mode', 'passthrough', '-enc_time_base:v', 'filter',
                     '-pix_fmt', 'yuv420p', *audio_args(original),
                     '-map_metadata', '-1', '-map_chapters', '-1', '-metadata:s:v:0', 'rotate=0',
                     '-color_primaries', 'bt709', '-color_trc', 'bt709', '-colorspace', 'bt709', '-color_range', 'tv',
                     '-bsf:v', 'h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1',
                     '-avoid_negative_ts', 'disabled', '-movflags', '+faststart', output], Path(temp))
                validate(original, probe(output))
                if not source_matches(source):
                    raise ValueError('适配期间原片发生变化，未使用此次转换结果')
                output.replace(target)
                record = dict(revision=REVISION, input=spec, label=spec['label'], cacheKey=key,
                              identity=identity, source=fingerprint(target))
                pending = Path(temp)/manifest.name
                pending.write_text(json.dumps(record, ensure_ascii=False, indent=2))
                pending.replace(manifest)
        if not source_matches(source):
            raise ValueError('适配期间原片发生变化')
        plan['colorConversion'] = record
    return str(target)
