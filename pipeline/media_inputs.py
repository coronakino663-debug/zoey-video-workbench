"""Source inspection and versioned editing media; never retime speech or crop footage."""
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import tempfile
import threading

from pipeline import color_conversion as color

REVISION = 'editing-input-v1'
CHOICES = ('landscape', 'portrait-fit')
LOCK = threading.Lock()


class FramingRequired(ValueError):
    def __init__(self, sources):
        self.sources = sources
        super().__init__('检测到横屏素材，请选择保持横屏或完整画面转竖屏')


def source_key(source):
    identity={k:source[k] for k in ('path','name','size','mtime_ns','edge_sha256')}
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def rate(value):
    try:
        result = float(Fraction(str(value)))
    except (ValueError, ZeroDivisionError):
        return None
    return result if math.isfinite(result) and 0 < result <= 1000 else None


def dimensions(video):
    sar = rate(video.get('sample_aspect_ratio', '1:1').replace(':', '/')) or 1
    width, height = float(video['width'])*sar, float(video['height'])
    rotation = next((s['rotation'] for s in video.get('side_data_list', []) if 'rotation' in s), 0)
    return (height, width) if round(float(rotation)) % 180 == 90 else (width, height)


def describe(data, meta):
    video = data['video']
    width, height = dimensions(video)
    fps = rate(video.get('avg_frame_rate')) or rate(video.get('r_frame_rate'))
    if not fps:
        raise ValueError('无法读取视频帧率，请检查原片是否完整')
    variable = str(getattr(meta, 'frame_rate_mode', '')).upper() == 'VFR'
    nominal = rate(video.get('r_frame_rate'))
    variable = variable or bool(nominal and abs(nominal-fps) > .02)
    target = min(60, max(1, round(fps)))
    if variable:
        cadence = nominal if nominal and nominal <= 60.1 and nominal <= fps*1.5 else fps
        target = min((24,25,30,50,60), key=lambda x: abs(x-cadence))
    fps_change = variable or not math.isclose(fps, target, abs_tol=.001)
    needs_color = color.needs_conversion(meta)
    # Check unsupported color profiles before spending time on transcription/review.
    if needs_color:
        color.profile(video)
    return dict(width=round(width), height=round(height), fps=fps, variableFps=variable,
                targetFps=target if fps_change else None, colorConversion=needs_color,
                orientation='landscape' if width>height+1 else 'portrait' if height>width+1 else 'square',
                codec=video.get('codec_name'), pixelFormat=video.get('pix_fmt'),
                transfer=video.get('color_transfer'), duration=float(video.get('duration') or data['format']['duration']))


def inspect_source(source):
    from pymediainfo import MediaInfo
    info = MediaInfo.parse(source['path'])
    if not info.video_tracks or not info.audio_tracks:
        raise ValueError('口播素材需要可读取的画面和原声：' + source['name'])
    report = describe(color.probe(source['path']), info.video_tracks[0])
    if not color.source_matches(source):
        raise ValueError('检查期间原片发生变化，请重新选择')
    return dict(report, key=source_key(source), name=source['name'])


def inspect_paths(paths):
    from pipeline.workflow import fingerprint
    if not isinstance(paths, list) or not 1 <= len(paths) <= 20 or not all(isinstance(p,str) for p in paths):
        raise ValueError('一次请选择 1～20 个本地视频')
    sources = [fingerprint(p) for p in paths]
    if len({s['path'] for s in sources}) != len(sources):
        raise ValueError('同批素材不可重复导入')
    return [inspect_source(s) for s in sources]


def select(report, choices):
    choice = choices.get(report['key']) if isinstance(choices,dict) else None
    if report['orientation'] == 'landscape':
        if choice not in CHOICES:
            raise FramingRequired([report])
    elif choice is not None:
        raise ValueError('此素材不是横屏，请重新检查成片方式')
    return dict(report, framing=choice or ('portrait-fit' if report['orientation']=='square' else 'source'))


def working_source(plan):
    return plan.get('mediaPreparation',{}).get('source',plan.get('colorConversion',{}).get('source',plan['source']))['path']


def validate(original, output, spec):
    video = output['video']
    width,height = color._dimensions(video)
    if (width,height) != tuple(spec['canvas']):
        raise ValueError('适配副本的画幅与所选成片方式不一致')
    if spec['fps'] and (not math.isclose(rate(video.get('avg_frame_rate')) or 0, spec['fps'], abs_tol=.001)):
        raise ValueError('适配副本的固定帧率校验失败')
    origin = float(original['format'].get('start_time',0))
    offset = float(output['format'].get('start_time',0))
    tolerance = 1/(spec['fps'] or rate(original['video'].get('avg_frame_rate')) or 25)+.002
    for kind in ('video','audio'):
        a,b=original[kind],output[kind]
        if abs((float(a.get('start_time',origin))-origin)-(float(b.get('start_time',offset))-offset)) > (tolerance if kind=='video' else .025):
            raise ValueError('适配副本音画起点发生偏移')
        if a.get('duration') and b.get('duration') and abs(float(a['duration'])-float(b['duration'])) > tolerance:
            raise ValueError('适配副本音画时长发生变化')


def prepare(folder, plan, progress=None):
    from pymediainfo import MediaInfo
    from pipeline.workflow import fingerprint
    from pipeline.stage03_media import run
    picture = color.prepare(folder,plan,progress)
    # Existing frozen cuts retain the exact rendering policy with which they were created.
    if plan.get('mediaPolicy') != REVISION:
        return picture
    data=color.probe(picture)
    original_meta=MediaInfo.parse(plan['source']['path']).video_tracks[0]
    report=describe(color.probe(plan['source']['path']),original_meta)
    framing=plan.get('framing')
    if report['orientation']=='landscape' and framing not in CHOICES:
        raise FramingRequired([dict(report,key=source_key(plan['source']),name=plan['source']['name'])])
    width,height=dimensions(data['video'])
    canvas=[max(2,round(width/2)*2),max(2,round(height/2)*2)]
    fit=framing=='portrait-fit' or report['orientation']=='square'
    if fit:canvas=[720,1280]
    from pipeline.canvas_layout import configure
    configure(plan,*canvas)
    spec=dict(canvas=canvas,fps=report['targetFps'],fit=fit)
    video=data['video']
    compatible=(video.get('codec_name')=='h264' and video.get('pix_fmt')=='yuv420p' and
                str(video.get('sample_aspect_ratio','1:1')) in ('1:1','0:1') and
                not any(s.get('rotation') for s in video.get('side_data_list',[])))
    if not fit and not spec['fps'] and compatible and color._dimensions(video)==tuple(canvas):
        plan.pop('mediaPreparation',None)
        return picture
    identity=[REVISION,plan['source']['size'],plan['source']['edge_sha256'],
              plan.get('colorConversion',{}).get('revision'),spec]
    key=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    previous=plan.get('mediaPreparation')
    if previous and previous.get('revision')!=REVISION:
        raise ValueError('此剪辑版本使用不同的素材适配方案，请保留旧版并重新生成剪辑')
    root=Path(folder).resolve().parent/'source-media'/key
    root.mkdir(parents=True,exist_ok=True)
    target,manifest=root/'editing.mov',root/'preparation.json'
    with LOCK:
        try:
            saved=json.loads(manifest.read_text());actual=fingerprint(target)
            if saved['identity']!=identity or any(actual[k]!=saved['source'][k] for k in ('size','edge_sha256')):
                raise ValueError('cache changed')
            validate(data,color.probe(target),spec)
            record=dict(saved,source=actual)
        except (OSError,ValueError,KeyError,TypeError):
            if progress:progress('正在适配画幅与帧率，保留完整画面和原声')
            with tempfile.TemporaryDirectory(dir=root,prefix='.preparing-') as temp:
                output=Path(temp)/target.name
                filters=[]
                if fit:
                    # Full-frame fit, never a center crop. Square pixels are established first.
                    filters.append(f'scale={max(2,round(width/2)*2)}:{max(2,round(height/2)*2)},setsar=1')
                    filters.append('scale=720:1280:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=720:1280:(ow-iw)/2:(oh-ih)/2:black')
                else:filters.append(f'scale={canvas[0]}:{canvas[1]},setsar=1')
                if spec['fps']:filters.append(f"fps=fps={spec['fps']}:round=near:eof_action=pass")
                tags=[]
                for flag,field in (('-color_primaries','color_primaries'),('-color_trc','color_transfer'),('-colorspace','color_space'),('-color_range','color_range')):
                    if video.get(field) not in (None,'unknown','unspecified'):tags.extend([flag,video[field]])
                run(['-copyts','-start_at_zero','-i',picture,'-map','0:v:0','-map','0:a:0',
                     '-vf',','.join(filters),'-c:v','libx264','-preset','fast','-crf','16',
                     # Use the actual fps filter clock, or the original precise clock
                     # when only resizing/re-encoding; never infer it from nominal FPS.
                     '-pix_fmt','yuv420p','-fps_mode','passthrough','-enc_time_base:v','filter',*color.audio_args(data),
                     '-map_metadata','-1','-map_chapters','-1',*tags,'-avoid_negative_ts','disabled',
                     '-movflags','+faststart',output],Path(temp))
                validate(data,color.probe(output),spec)
                if not color.source_matches(plan['source']):
                    raise ValueError('适配期间原片发生变化')
                output.replace(target)
                record=dict(revision=REVISION,identity=identity,settings=spec,source=fingerprint(target))
                pending=Path(temp)/manifest.name;pending.write_text(json.dumps(record,ensure_ascii=False,indent=2));pending.replace(manifest)
        if not color.source_matches(plan['source']):raise ValueError('适配期间原片发生变化')
        plan['mediaPreparation']=record
    return str(target)
