import json
from pathlib import Path
import subprocess
import wave
from execution import check_cancel, run_child

from runtime import Problem, fftool

# Limit both the demuxers and the protocols available while probing an input.
LOCAL_INPUT = ["-protocol_whitelist", "file", "-format_whitelist", "wav,mp3,mov"]
CODECS = {".wav": ("wav", "pcm_"), ".mp3": ("mp3", "mp3"), ".m4a": ("mov", "aac"), ".mp4": ("mov", "aac")}


def probe_media(path):
    if not isinstance(path, str) or not path:
        raise Problem("INVALID_INPUT", "로컬 음성 파일 경로를 입력하세요.")
    source = Path(path).resolve()
    suffix = source.suffix.lower()
    if not source.is_file() or suffix not in CODECS:
        raise Problem("INVALID_INPUT", "존재하는 WAV(PCM), MP3, M4A(AAC), MP4(AAC)를 선택하세요.")
    result = subprocess.run([fftool("ffprobe"), "-v", "error", *LOCAL_INPUT,
                             "-show_format", "-show_streams", "-of", "json", source],
                            capture_output=True)
    if result.returncode:
        raise Problem("INVALID_INPUT", "파일 헤더가 손상되었거나 읽을 수 없는 형식입니다.", reason="unreadable")
    data = json.loads(result.stdout)
    streams = data.get("streams", [])
    audio = [s for s in streams if s["codec_type"] == "audio"]
    if not audio or (suffix != ".mp4" and len(audio) != 1):
        raise Problem("INVALID_INPUT", "오디오 트랙 개수를 확인하세요.",
                      reason="track_count", count=len(audio))
    if suffix != ".mp4" and any(s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")
           for s in streams):
        raise Problem("INVALID_INPUT", "영상은 MP4(AAC) 파일로 선택하세요.", reason="video")
    container, codec = CODECS[suffix]
    if container not in data["format"]["format_name"].split(","):
        raise Problem("INVALID_INPUT", "확장자와 컨테이너 형식이 다릅니다.", reason="codec")
    tracks = []
    for stream in audio:
        actual = stream.get("codec_name","")
        tracks.append(dict(track=stream["index"], codec=actual, channels=stream.get("channels"),
                           sample_rate=int(stream.get("sample_rate",0)), language=stream.get("tags",{}).get("language"),
                           supported=actual.startswith("pcm_") if codec=="pcm_" else actual==codec,
                           stream_start_seconds=stream.get("start_time")))
    return dict(path=str(source), container=container, video_timeline=suffix==".mp4",
                format_start=data["format"].get("start_time"), tracks=tracks)


def inspect_audio(path, track="auto", *, map_clock=True):
    media = probe_media(path)
    tracks = media["tracks"]
    if track=="auto" and len(tracks)!=1:
        raise Problem("TRACK_REQUIRED", "사용할 오디오 트랙을 선택하세요.", tracks=tracks)
    selected = tracks[0] if track=="auto" else next((t for t in tracks if t["track"]==track),None)
    if not selected or not selected["supported"]:
        raise Problem("INVALID_INPUT", "선택한 오디오 트랙 또는 코덱을 지원하지 않습니다.", reason="codec", tracks=tracks)
    source = dict(path=media["path"],container=media["container"]) | selected
    if media["video_timeline"]:
        source["media_origin"] = media["format_start"]
        if map_clock:
            source["media_offset_ms"] = media_offset(source,source["media_origin"])
    return source


def media_offset(source, origin):
    """Validate a constant offset from decoded samples to the MP4 presentation clock."""
    cmd = [fftool("ffprobe"), "-v","error", *LOCAL_INPUT, "-select_streams",str(source["track"]),
           "-show_frames","-show_entries","frame=best_effort_timestamp_time,nb_samples",
           "-of","compact=p=0:nk=0",source["path"]]
    first = None
    samples = 0
    with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True) as proc:
        try:
            for line in proc.stdout:
                check_cancel()
                frame = dict(part.split("=",1) for part in line.strip().split("|") if "=" in part)
                pts = float(frame["best_effort_timestamp_time"])
                if first is None:
                    first = pts
                if abs(pts-first-samples/source["sample_rate"]) > 0.005:
                    return None
                samples += int(frame["nb_samples"])
            if proc.wait()==0 and first is not None and origin is not None:
                offset = round(1000*(first-float(origin)))
                return offset if offset>=0 else None
        except (KeyError,ValueError):
            return None
        finally:
            if proc.poll() is None:
                proc.kill()


def decode(source, destination, window_ms=None):
    filters = []
    if window_ms is not None:
        start, end = window_ms
        filters = ["-af", "aformat=sample_fmts=s16:sample_rates=16000:channel_layouts=mono,"
                   f"atrim=start_sample={start*16}:end_sample={end*16}"]
    result = run_child([fftool("ffmpeg"), "-nostdin", "-v", "error", "-xerror",
                             *LOCAL_INPUT, "-i", source["path"], "-map", f"0:{source['track']}",
                             "-vn", *filters, "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                             "-n", destination], stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    if result.returncode:
        raise Problem("INVALID_INPUT", "음성 전체를 읽지 못했습니다. 손상 또는 저장 공간을 확인하세요.",
                      reason="decode")
    with wave.open(str(destination), "rb") as reader:
        frames = reader.getnframes()
        if frames <= 0:
            raise Problem("INVALID_INPUT", "읽을 음성 샘플이 없습니다.")
        return round(frames * 1000 / reader.getframerate())
