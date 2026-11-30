"""Extract lossless mono audio for local ASR. Preserve source videos."""
import subprocess
import wave
from pathlib import Path
import imageio_ffmpeg

ROOT=Path(__file__).resolve().parents[1]


def main():
    out=ROOT/'data'/'audio';out.mkdir(parents=True,exist_ok=True)
    for source in sorted((ROOT/'data'/'test-input').iterdir()):
        if source.suffix.lower() not in ('.mov','.mp4','.m4v','.mkv'):continue
        target=out/(source.stem+'.wav')
        if target.exists():
            with wave.open(str(target),'rb') as stream:
                if stream.getnchannels()!=1 or stream.getframerate()!=16000 or stream.getsampwidth()!=2:
                    raise ValueError(f'缓存格式不符：{target}')
            print('cached',target.name);continue
        temp=target.with_suffix('.partial.wav')
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-nostdin','-v','error','-y','-i',str(source),'-map','0:a:0','-vn','-ac','1','-ar','16000','-c:a','pcm_s16le',str(temp)],check=True)
        temp.replace(target)
        print('ready',target.name,flush=True)


if __name__=='__main__':main()
