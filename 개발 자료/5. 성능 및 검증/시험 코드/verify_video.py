"""Create small known MP4 fixtures and verify track content and presentation timing."""
import subprocess
import wave
from uuid import uuid4
from pathlib import Path

import numpy as np
from audio_input import decode, inspect_audio
from outputs import render
from runtime import APP, fftool
from verify_stage1 import DATA, invoke


def main():
    folder = APP/"checks"/str(uuid4())
    folder.mkdir(parents=True)
    single,multi,silent = [folder/name for name in ("단일.mp4","다중.mp4","영상만.mp4")]
    def ff(*args):
        subprocess.run([fftool("ffmpeg"),"-v","error",*args],check=True)
    ff("-f","lavfi","-i","color=size=64x64:rate=5:duration=13","-c:v","mpeg4",silent)
    ff("-i",silent,"-itsoffset","1.25","-i",DATA/"05-en_us.wav","-map","0:v","-map","1:a","-c:v","copy",
       "-c:a","aac","-metadata:s:a:0","language=eng",single)
    ff("-i",single,"-i",DATA/"05-ja_jp.wav","-map","0","-map","1:a","-c","copy","-c:a:1","aac",
       "-metadata:s:a:1","language=jpn",multi)
    assert invoke("probe",dict(input=str(silent)),2)["error"]["reason"]=="track_count"
    tracks=invoke("probe",dict(input=str(multi)))["tracks"]
    assert [t["language"] for t in tracks]==["eng","jpn"]
    assert invoke("transcribe",dict(input=str(multi),validate_only=True),2)["error"]["code"]=="TRACK_REQUIRED"
    for path,track,language in [(single,"auto","en"),(multi,1,"en"),(multi,2,"ja")]:
        state=invoke("transcribe",dict(input=str(path),settings=dict(language=language,audio_track=track)))
        from jobs import read_json
        result=read_json(Path(state["files"]["json"]))
        text=" ".join(s["text"] for s in result["segments"])
        assert ("communication" in text if language=="en" else "インターネット" in text),text
        source=state["source"]
        offset=source["media_offset_ms"]
        assert offset is not None
        assert Path(state["files"]["srt"]).read_bytes()==render(result["segments"],"srt",offset)
        print(path.name,track,language,offset,text,flush=True)
    source=inspect_audio(str(single))
    clip=folder/"decoded.wav"
    decode(source,clip)
    timeline=folder/"timeline.wav"
    ff("-copyts","-i",single,"-map","0:1","-af","aresample=16000:async=1:first_pts=0",
       "-ac","1","-c:a","pcm_s16le",timeline)
    def samples(p):
        with wave.open(str(p)) as w:
            return np.frombuffer(w.readframes(w.getnframes()),"<i2").astype(float)
    a,b=samples(clip),samples(timeline)
    for ms in (700,5000,9300):
        x=ms*16
        y=(ms+source["media_offset_ms"])*16
        needle=a[x:x+2400]
        radius=8000
        search=b[y-radius:y+radius+len(needle)]
        energy=np.r_[0,np.cumsum(search**2)]
        window_energy=np.maximum(1,energy[len(needle):]-energy[:-len(needle)])
        similarity=np.correlate(search,needle,"valid")/np.sqrt(np.dot(needle,needle)*window_energy)
        got=int(np.argmax(similarity))-radius
        matched=b[y+got:y+got+len(needle)]
        correlation=float(np.corrcoef(needle,matched)[0,1])
        assert correlation>.98 and abs(got)<=1600,(got,correlation)
        print("sync",ms,got/16,"ms",flush=True)
    broken=folder/"시각 불연속.mp4"
    ff("-i",silent,"-i",DATA/"05-en_us.wav","-map","0:v","-map","1:a","-c:v","copy",
       "-af","asetpts=PTS+if(gte(T\\,4)\\,1/TB\\,0)","-c:a","aac",broken)
    assert inspect_audio(str(broken))["media_offset_ms"] is None
    state=invoke("transcribe",dict(input=str(broken),settings={"language":"en"}),3)
    assert state["status"]=="partial" and set(state["files"])=={"json","md","txt"}
    assert invoke("export",dict(job_id=state["job_id"],revision_id=state["revision_id"],formats=["srt"]),2)["error"]
    print("discontinuous clock: transcript preserved, video subtitles blocked",state["job_id"],flush=True)
    print("PASS",folder,flush=True)

if __name__=="__main__":
    main()
