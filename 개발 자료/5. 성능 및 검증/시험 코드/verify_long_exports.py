"""Independently read all four exported representations, including intermediate long revisions."""
import html
import json
from pathlib import Path
import re
from runtime import APP
from outputs import checksum
from verify_stage1 import invoke


def ms(text):
    h,m,s,frac=map(int,re.split("[:,]",text))
    return (3600*h+60*m+s)*1000+frac


def check(job, checkpoint):
    exported=invoke("export",dict(job_id=job,revision_id=checkpoint["revision_id"]))
    files=exported["files"]
    assert set(files)=={"json","md","txt","srt"} and checksum(files["json"])==checkpoint["sha256"]
    result=json.loads(Path(files["json"]).read_bytes())
    plain = []
    srt=Path(files["srt"]).read_text("utf-8").strip().split("\n\n")
    md=Path(files["md"]).read_text("utf-8").strip().split("\n\n")
    txt=Path(files["txt"]).read_text("utf-8").strip().splitlines()
    detailed=bool(result.get("alignment_language") or "speaker_turns" in result)
    for index,(subtitle,markdown,line) in enumerate(zip(srt,md,txt,strict=True),1):
        number,clock,content=subtitle.split("\n",2)
        start,end=map(ms,clock.split(" --> "))
        assert int(number)==index and 0<=start<end<=result["duration_ms"]
        interval=clock.replace(",",".").replace(" --> "," – ")
        header,escaped=markdown.split("\n",1)
        assert header.rstrip()==f"**{interval}**" and html.unescape(re.sub(r"\\(.)",r"\1",escaped))==content
        assert line==(f"[{interval}] " if detailed else "")+content
        plain.append(re.sub(r"^\[(?:SPEAKER_\d+|화자 미상|여러 화자)\] ","",content))
    compact=lambda parts:"".join("".join(parts).split())
    assert compact(plain)==compact(s["text"] for s in result["segments"])
    return dict(cues=len(srt),last_ms=end,sha256={f:checksum(p) for f,p in files.items()})


def main():
    root=APP/"checks/endurance"
    evidence={}
    for file in sorted(root.glob("[36]*-*.json")):
        row=json.loads(file.read_bytes())
        state=invoke("status",{"job_id":row["job"]})
        assert state["status"]=="completed"
        evidence[file.stem]={stage:check(row["job"],item) for stage,item in state["checkpoints"].items()}
        assert invoke("status",{"job_id":row["job"]})["revision_id"]==state["revision_id"]
    (root/"long-exports.json").write_text(json.dumps(evidence,indent=2),"utf-8")
    print({k:list(v) for k,v in evidence.items()})


if __name__=="__main__":
    main()
