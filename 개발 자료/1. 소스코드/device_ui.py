"""Tk device selectors. Hardware and runtime checks are handled by a separate CLI process."""
import os
from pathlib import Path
import tkinter as tk

import auxiliary_ui as aux
from home_art import MUTED
from windows_chrome import finish_dialog

NAMES = {"cpu": "CPU", "amd-rocm": "AMD GPU", "nvidia-cuda": "NVIDIA GPU"}
ASR = {"cpu": "cpu", "amd-rocm": "amd-asr", "nvidia-cuda": "nvidia-cuda"}
OPTIONAL = {**ASR, "amd-rocm": "amd-stages"}
PROFILE_NAMES = {"cpu":"CPU 기본", "amd-asr":"AMD 전사", "amd-stages":"AMD 정렬·화자", "nvidia-cuda":"NVIDIA CUDA"}


class DeviceUI:
    def __init__(self, app):
        self.app = app
        self.inventory = {}
        self.generation = 0
        self.info = tk.StringVar(app.root, "")
        self.note = tk.StringVar(app.root, "")
        self.diagnosing = False
        for key in ("device", "align_device", "speakers_device"):
            setattr(app, key, tk.StringVar(app.root, "cpu"))

    def refresh(self, deep=False):
        self.generation += 1
        request = self.generation
        def received(reply):
            if request != self.generation:
                return
            if reply.get("error"):
                self.inventory = {}
                self.info.set(reply["error"]["message"])
            else:
                self.inventory = reply
                self.info.set(self.describe())
            self.app.home.sync()
        self.app.async_call("compute-status", {"deep":deep}, received)

    def cards(self, backend):
        vendor = {"amd-rocm":"AMD", "nvidia-cuda":"NVIDIA"}.get(backend)
        return [c for c in self.inventory.get("hardware", {}).get("adapters", []) if c["vendor"] == vendor]

    def profile(self, key):
        return self.inventory.get("profiles", {}).get(key, {})

    def settings(self):
        a = self.app
        return dict(device=a.device.get(),
                    align_device=a.align_device.get() if a.align.get() else "cpu",
                    speakers_device=a.speakers_device.get() if a.speakers.get() != "끄기" else "cpu")

    def validate(self, settings):
        # The product CLI performs the authoritative check again for each actual job.
        model = settings.get("model", "turbo")
        for key, field in (("transcribe","device"), ("align","align_device"), ("speakers","speakers_device")):
            dev = settings.get(field,"cpu")
            if dev == "cpu" or (key != "transcribe" and settings.get(key,"off") == "off"):
                continue
            if dev not in NAMES:
                return "등록된 연산 장치를 선택하세요."
            if key == "transcribe" and dev == "amd-rocm" and model != "turbo":
                return "AMD 전사는 Turbo만 지원합니다. Large-v3는 품질 검증에서 보류됐습니다."
            if not self.inventory:
                return "장치 정보를 확인 중입니다. ‘장치 확인’에서 다시 조회할 수 있습니다."
            if not self.cards(dev):
                return NAMES[dev]+" 장치를 확인할 수 없습니다. ‘장치 확인’을 열어 주세요."
            profile = (ASR if key == "transcribe" else OPTIONAL)[dev]
            p = self.profile(profile)
            if not (p.get("metadata_matches") or p.get("configured")):
                return PROFILE_NAMES[profile]+" 환경을 확인하세요. ‘장치 확인’에서 구성 안내를 열 수 있습니다."
            if key == "transcribe" or dev == "nvidia-cuda":
                if p.get("models",{}).get(model,{}).get("state") != "passed_cached_inference":
                    return NAMES[dev]+" · "+model+"의 실제 추론을 ‘장치 확인’에서 시험하세요."
        return None

    def selector(self, parent, variable, ui):
        display = tk.StringVar(parent)
        def reflect(*_):
            display.set(NAMES.get(variable.get(),variable.get()))
        reflect()
        box = ui.combo(parent,display,NAMES.values())
        token = variable.trace_add("write",reflect)
        box.bind("<Destroy>",lambda _: variable.trace_remove("write",token))
        box.bind("<<ComboboxSelected>>",lambda _: variable.set(next(k for k,v in NAMES.items() if v==display.get())))
        return box

    def home(self, ui, parent):
        ui.label(parent,"전사 장치",width=9,anchor="w").pack(side="left")
        box = self.selector(parent,self.app.device,ui)
        box.configure(width=12)
        box.pack(side="left",expand=True,fill="x")
        aux.button(parent,"장치 확인",self.dialog).pack(side="left",padx=(ui.px(8),0))
        return box

    def advanced(self,parent):
        a = self.app
        for title,var in (("전체 전사",a.device),("시간 정렬",a.align_device),("화자 분리",a.speakers_device)):
            row = aux.frame(parent)
            row.pack(fill="x",pady=2)
            a.home.label(row,title,width=12,anchor="w").pack(side="left")
            self.selector(row,var,a.home).pack(side="left",expand=True,fill="x")
        aux.button(parent,"장치 확인 및 구성 안내",self.dialog).pack(anchor="w",pady=4)

    def describe(self):
        h = self.inventory.get("hardware",{})
        lines = [h.get("cpu",{}).get("name") or "CPU 이름 확인 불가"]
        for card in h.get("adapters",[]):
            lines.append(f"{card['name']} · 전용 {card['dedicated_vram_bytes']/2**30:.1f} GiB · 드라이버 {card.get('driver_version') or '확인 불가'}")
        if not h.get("adapters"):
            lines.append("그래픽카드 감지 정보 없음")
        for key,title in PROFILE_NAMES.items():
            p = self.profile(key)
            condition = ("설치 검사 통과" if p.get("configured") else "설치 버전 일치" if p.get("metadata_matches")
                         else "설치 확인 필요" if p.get("installed") else "미설치")
            vendor = {"amd-asr":"amd-rocm","amd-stages":"amd-rocm","nvidia-cuda":"nvidia-cuda"}.get(key)
            if vendor and h.get("enumeration")=="completed" and not self.cards(vendor):
                condition += " · 장치 미감지"
            lines += ["", f"{title}  ·  {condition}"]
            if p.get("issues") and p.get("installed"):
                issue = p["issues"][0]
                lines.append("확인할 항목 · "+str(issue.get("package") or issue.get("problem")))
            passed = [f"{model} ({value.get('card','')})" for model,value in p.get("models",{}).items()
                      if value.get("state")=="passed_cached_inference"]
            if passed:
                lines.append("이 PC의 전사 추론 확인 · "+", ".join(passed))
            elif key in ("amd-asr","nvidia-cuda"):
                lines.append("이 PC의 모델별 전사 추론 미확인")
            else:
                lines.append("실제 연산 장치는 완료한 작업에서 확인")
            lines.append("프로젝트 품질 근거 · "+(p.get("quality_reference") or "NVIDIA 실물 미검증"))
        return "\n".join(lines)

    def dialog(self):
        ui = self.app.home
        win,body = aux.dialog(ui,"연산 장치 확인")
        ui.label(body,"하드웨어와 설치 상태",16,True).pack(anchor="w")
        ui.label(body,textvariable=self.info,anchor="w",justify="left",wraplength=ui.px(480)).pack(fill="x",pady=6)
        actions = aux.frame(body)
        actions.pack(fill="x",pady=(2,6))
        def inspect():
            self.info.set("설치 파일과 의존성을 검사하고 있습니다.")
            self.refresh(deep=True)
        aux.button(actions,"설치 검사",inspect).pack(side="left")
        def guide():
            path = Path(self.inventory.get("setup_guide",""))
            if path.is_file():
                try:
                    os.startfile(path)
                except OSError:
                    import subprocess
                    editor = Path(os.environ["SystemRoot"])/"System32/notepad.exe"
                    try:
                        subprocess.Popen([str(editor),str(path)])
                    except OSError:
                        self.note.set(str(path))
            else:
                self.note.set("저장소의 완성품 / 환경 구성 / 선택 환경 구성 안내.md를 여세요.")
        aux.button(actions,"구성 안내 열기",guide).pack(side="left",padx=4)
        ui.label(body,"실제 전사 시험",15,True).pack(anchor="w",pady=(8,3))
        ui.label(body,"공개 시험 음원과 현재 선택한 전사 모델을 사용합니다.",13,color=MUTED).pack(anchor="w")
        default_backend=self.app.device.get() if self.app.device.get()!="cpu" else "amd-rocm"
        row=aux.frame(body)
        row.pack(fill="x",pady=4)
        names={"AMD GPU":"amd-rocm","NVIDIA GPU":"nvidia-cuda"}
        choice=tk.StringVar(win,NAMES[default_backend])
        ui.combo(row,choice,names).pack(side="left",fill="x",expand=True)
        def diagnose():
            if self.diagnosing or self.app.busy or self.app.processing:
                self.note.set("현재 작업이 끝난 뒤 시험하세요.")
                return
            backend=names[choice.get()]
            model=ui.models.get(self.app.model.get())
            if model is None or (backend=="amd-rocm" and model!="turbo"):
                self.note.set("AMD는 Turbo만 시험할 수 있습니다. 기본 화면의 전사 모델을 확인하세요.")
                return
            if not self.cards(backend) or not self.profile(ASR[backend]).get("installed"):
                self.note.set(NAMES[backend]+" 장치와 실행 환경을 먼저 확인하세요.")
                return
            self.diagnosing=True
            self.note.set(f"{NAMES[backend]} · {model} 실제 추론 중")
            def finished(reply):
                self.diagnosing=False
                result=reply.get("devices",{}).get(backend,{})
                error=reply.get("error") or {}
                self.note.set("실제 추론 성공" if result.get("ready") else
                              "시험 실패 · "+str(error.get("message") or result.get("reason") or result.get("code") or "진단 결과 확인 필요"))
                self.refresh()
            self.app.async_call("devices",dict(backend=backend,model=model,test=True),finished)
        aux.button(row,"추론 시험",diagnose).pack(side="left",padx=(4,0))
        ui.label(body,textvariable=self.note,wraplength=ui.px(470),justify="left",color=MUTED).pack(anchor="w")
        aux.button(body,"닫기",win.destroy).pack(anchor="e",pady=4)
        if not self.inventory:
            self.info.set("장치 정보 조회 중")
            self.refresh()
        finish_dialog(win,self.app.root)
