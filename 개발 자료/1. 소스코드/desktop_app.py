"""Lightweight Windows frontend. Inference and state changes use the same JSON CLI as agents."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from uuid import uuid4
import wave
from playback_media import Media, signature
from wave_output import Output
from review_ui import ReviewPane, clock

from runtime import APP, RUNS
from windows_drop import enable_drop
from home_screen import Home
from device_ui import DeviceUI
from result_screen import ResultScreen, WARNINGS
from windows_chrome import finish_dialog, set_window_chrome
from home_art import PANEL, MUTED, LINE, WARNING
import auxiliary_ui as aux

STAGE = {"validate":"입력 확인","media_clock":"영상 시각 확인","decode":"음원 변환","transcribe":"음성 인식","align":"시간 정렬","speakers":"화자 분리",
         "export":"결과 저장","completed":"완료"}
STATUS = {"completed":"완료","running":"실행 중","partial":"부분 완료","failed":"오류","cancelled":"취소됨","interrupted":"중단됨"}
LANG = {"한국어":"ko","영어":"en","일본어":"ja"}
MODELS = {"Turbo":"turbo","Large-v3":"large-v3"}
RETRY_DEVICES = {"CPU":"cpu","AMD":"amd-rocm","NVIDIA":"nvidia-cuda"}
SPEAKERS = {"끄기":"off","자동":"auto","2명":2}
REASONS = {key:labels[0] for key,labels in WARNINGS.items()}


def table(parent,columns,height=7):
    box=aux.frame(parent)
    tree=ttk.Treeview(box,style="Aux.Treeview",columns=[c[0] for c in columns],show="headings",selectmode="browse",height=height)
    for key,label,width in columns:
        tree.heading(key,text=label)
        tree.column(key,width=round(width*tree.winfo_fpixels("1i")/96),anchor="w",stretch=True,minwidth=45)
    bar=ttk.Scrollbar(box,style="Desk.Vertical.TScrollbar",command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    tree.pack(side="left",fill="both",expand=True)
    bar.pack(side="right",fill="y")
    box.pack(fill="both",expand=True,pady=3)
    return tree


def timecode(ms):
    h,m=divmod(ms//60000,60)
    return f"{h:02}:{m:02}:{ms//1000%60:02}.{ms%1000:03}"


def put_text(widget,value):
    widget.configure(state="normal")
    widget.delete("1.0","end")
    widget.insert("1.0",value)
    widget.configure(state="disabled")


class Desktop:
    def __init__(self,root):
        self.root=root
        self.queue=queue.Queue()
        self.busy=False
        self.processing=False
        self.polling=False
        self.started_at=None
        self.job=None
        self.state={}
        self.result={}
        self.proposal=None
        self.retry_attempt=None
        self.preview_output=None
        self.preview_timer=None
        self.retry_error_log=None
        self.media=None
        self.cap=None
        self.preset=None
        self.tracks={}
        self.drop_close=None
        self.message=tk.StringVar(value="실행 환경 확인 중")
        self.empty_file_label="파일을 선택하거나 여기에 끌어 놓으세요"
        self.file=tk.StringVar(value=self.empty_file_label)
        self.model=tk.StringVar(value="Turbo")
        self.language=tk.StringVar(value="한국어")
        self.track=tk.StringVar()
        self.align=tk.BooleanVar()
        self.speakers=tk.StringVar(value="끄기")
        self.formats={f:tk.BooleanVar(value=True) for f in ("txt","md","srt")}
        self.a=tk.StringVar(value="0")
        self.b=tk.StringVar(value="0")
        self.retry_model=tk.StringVar(value="Turbo")
        self.retry_device=tk.StringVar(value="CPU")
        self.vad=tk.BooleanVar(value=True)
        self.current_view=None
        root.title("로컬 전사")
        scale=root.winfo_fpixels("1i")/96
        width=min(round(820*scale),root.winfo_screenwidth()-24)
        height=min(round(636*scale),root.winfo_screenheight()-82)
        root.geometry(f"{width}x{height}")
        root.minsize(min(round(440*scale),width),min(round(400*scale),height))
        root.option_add("*Font",("맑은 고딕",10))
        self.devices=DeviceUI(self)
        self.home=Home(self,MODELS,LANG,SPEAKERS)
        aux.configure(self.home)
        self.make_ui()
        self.reader=None
        self.show_home()
        root.update_idletasks()
        set_window_chrome(root)
        self.drop_close=enable_drop(root,lambda paths: self.queue.put((self.dropped,paths)))
        root.protocol("WM_DELETE_WINDOW",self.close)
        self.drain_timer=root.after(60,self.drain)
        self.poll_timer=root.after(600,self.poll)
        self.call("capabilities",{},self.ready,"실행 환경 확인 중")

    def make_ui(self):
        self.workspace=frame=aux.frame(self.root,padding=(self.home.px(26),self.home.px(14)))
        frame.pack(fill="both",expand=True)
        row=aux.frame(frame)
        row.pack(fill="x")
        self.workspace_title=self.home.label(row,"작업",22,True)
        self.workspace_title.pack(side="left")
        self.view_menu=tk.Menu(row,tearoff=False,bg=PANEL,fg="#F4F4F5")
        self.view_picker=aux.button(row,"다른 보기",self.open_view_menu)
        self.view_picker.pack(side="right",padx=(self.home.px(10),0))
        self.workspace_file=self.home.label(row,size=13,color=MUTED,anchor="e")
        self.workspace_file.pack(side="right",fill="x",expand=True)
        self.back_home=aux.button(row,text="‹ 기본 전사",command=self.show_home)
        self.back_home.pack(side="left",before=self.workspace_title,padx=(0,8))
        self.read_button=aux.button(row,text="‹ 전사 결과",command=self.show_result)
        source=self.source_row=aux.frame(frame,padding=(0,10))
        source.pack(fill="x")
        self.home.label(source,textvariable=self.file,size=13,color=MUTED,anchor="w").pack(side="left",fill="x",expand=True)
        aux.button(source,text="파일 선택…",command=self.pick).pack(side="left",padx=(6,0))
        self.options=aux.frame(frame)
        self.basic_boxes={}
        self.options.pack(fill="x")
        for name,var,items in [("모델",self.model,MODELS),("언어",self.language,LANG)]:
            self.home.label(self.options,name,13).pack(side="left",padx=(0,4))
            box=self.home.combo(self.options,var,items)
            box.configure(width=10)
            box.pack(side="left",padx=(0,10))
            self.basic_boxes[name]=box
        aux.button(self.options,text="세부 설정·프리셋",command=self.settings_dialog).pack(side="left")
        self.start_button=aux.button(self.options,text="전사 시작",command=self.start)
        self.start_button.pack(side="right")
        self.trackrow=aux.frame(frame)
        self.home.label(self.trackrow,"오디오 트랙",13).pack(side="left",padx=(0,5))
        self.trackbox=self.home.combo(self.trackrow,self.track,[])
        self.trackbox.pack(side="left")
        self.book=ttk.Notebook(frame,style="Aux.TNotebook")
        self.book.pack(fill="both",expand=True,pady=(12,6))
        self.operation_panel=aux.frame(frame,padding=(4,12))
        self.operation_name=self.home.label(self.operation_panel,size=16,bold=True,anchor="w",wraplength=580)
        self.operation_name.pack(fill="x",pady=(0,8))
        self.operation_detail=self.home.label(self.operation_panel,size=14,color=MUTED,anchor="w",justify="left",wraplength=590)
        self.operation_detail.pack(fill="x")
        self.operation_panel.bind("<Configure>",lambda e:self.operation_detail.configure(wraplength=max(120,e.width-20)))
        self.pages=[]
        for name in ("발언 목록","품질 검토","변경 이력"):
            page=aux.frame(self.book,padding=(4,6))
            self.book.add(page,text=name)
            self.pages.append(page)
        self.book.bind("<<NotebookTabChanged>>",self.page_changed)
        page=self.pages[0]
        self.summary=self.home.label(page,"전사 결과가 여기에 표시됩니다.",13,color=MUTED)
        self.summary.pack(anchor="w")
        self.segments=table(page,[("time","시작",105),("speaker","화자",94),("text","발언",460)])
        self.segments.bind("<<TreeviewSelect>>",self.select_segment)
        self.segments.bind("<Double-1>",lambda e:self.play())
        self.detail=aux.document(page,self.home,2)
        actions=aux.frame(page)
        actions.pack(fill="x",pady=(5,0))
        for title,action in [("선택 발언 듣기",self.play),("재생 정지",self.stop_sound),("결과 폴더 열기",self.open_folder)]:
            widget=aux.button(actions,text=title,command=action)
            widget.pack(side="left",padx=(0,5))
            if action==self.stop_sound:self.segment_stop=widget
        self.make_review()
        self.history=table(self.pages[2],[("kind","단계",160),("rev","결과판 번호",330),("current","상태",100)])
        hist=aux.frame(self.pages[2])
        hist.pack(fill="x")
        aux.button(hist,text="선택한 판 보기",command=self.show_old).pack(side="left")
        aux.button(hist,text="이 판으로 복원…",command=self.restore).pack(side="left",padx=5)
        self.footer=aux.frame(frame)
        self.footer.pack(fill="x")
        self.status_label=self.home.label(self.footer,textvariable=self.message,size=13,color=MUTED,anchor="w",justify="left",wraplength=490)
        self.status_label.pack(side="left",fill="x",expand=True)
        self.resume_button=aux.button(self.footer,text="이어서 실행",command=self.resume)

        self.log_button=aux.button(self.footer,"오류 로그 열기",self.open_error_log)
        self.cpu_button=aux.button(self.footer,"CPU로 재시도…",self.cpu_recovery)
        self.cancel_button=aux.button(self.footer,text="작업 취소",command=self.cancel)

        self.control_state=None
        self.sync_controls()

    def open_view_menu(self):
        self.view_menu.delete(0,"end")
        for page in self.pages:
            if str(page)!=self.book.select():
                self.view_menu.add_command(label=self.book.tab(page,"text"),command=lambda p=page:self.book.select(p))
        try:
            self.view_menu.tk_popup(self.view_picker.winfo_rootx(),self.view_picker.winfo_rooty()+self.view_picker.winfo_height())
        finally:self.view_menu.grab_release()

    def page_changed(self,event=None):
        if self.book.select():
            self.workspace_title.configure(text=self.book.tab(self.book.select(),"text"))
        if getattr(self,"reader",None) and self.workspace.winfo_ismapped():
            self.stop_sound()

    def show_home(self):
        if self.reader:
            self.stop_sound()
            self.reader.pack_forget()
        self.workspace.pack_forget()
        self.home.pack(fill="both",expand=True)
        self.home.sync()

    def show_workspace(self):
        if self.reader:
            self.stop_sound()
            self.reader.pack_forget()
        self.home.pack_forget()
        self.workspace.pack(fill="both",expand=True)
        self.operation_panel.pack_forget()
        if not self.book.winfo_manager(): self.book.pack(fill="both",expand=True,before=self.footer,pady=(12,6))
        self.workspace_file.configure(text=Path(self.state.get("source",{}).get("path","")).name)
        if self.result:self.view_picker.pack(side="right",padx=(self.home.px(10),0))
        else:self.view_picker.pack_forget()
        if self.job:
            self.options.pack_forget()
            self.source_row.pack_forget()
            self.trackrow.pack_forget()
            if not self.result and self.state.get("source"):
                self.book.pack_forget()
                self.workspace_title.configure(text="작업 상태")
                self.operation_panel.pack(fill="x",before=self.footer)
                self.operation_name.configure(text=Path(self.state["source"]["path"]).name)
                settings=self.state["effective_settings"]
                last=self.state.get("last_completed_stage")
                done=STAGE.get(last,last) or "기록 없음"
                self.operation_detail.configure(text=f"{STATUS.get(self.state['status'],self.state['status'])}   ·   {settings['model']}   ·   트랙 {self.state['source']['track']}"+
                    "\n최근 완료 단계   "+done)
        else:
            self.source_row.pack(fill="x",before=self.book)
            self.options.pack(fill="x",before=self.book)

    def show_result(self):
        self.stop_sound()
        if not self.result:
            self.show_workspace()
            return
        self.home.pack_forget()
        self.workspace.pack_forget()
        if self.reader is None:
            self.reader=ResultScreen(self)
        self.reader.pack(fill="both",expand=True)

    def sync_controls(self):
        if hasattr(self,"home"):
            self.home.sync()
        idle=not self.busy and not self.processing
        model_ready=(self.cap or {}).get("models",{}).get(MODELS.get(self.model.get()),{}).get("ready",False)
        candidate_ready=self.can_apply() if self.proposal else False
        states=(bool(idle and self.media and self.track.get() and model_ready),
                bool(self.retry_attempt or (self.processing and self.state.get("status")=="running" and self.state.get("attempt_id"))),
                bool(idle and self.state.get("status") in ("cancelled","partial","failed","interrupted")),idle,idle and candidate_ready)
        self.review_state()
        log=bool(self.workspace.winfo_ismapped() and (self.retry_error_log or self.state.get("error")) and self.log_path())
        if log and not self.log_button.winfo_manager():self.log_button.pack(side="right",padx=3)
        elif not log:self.log_button.pack_forget()
        if idle and self.cpu_recovery_stages() and not self.cpu_button.winfo_manager():
            self.cpu_button.pack(side="right",padx=3)
        elif not idle or not self.cpu_recovery_stages():
            self.cpu_button.pack_forget()
        if states==self.control_state: return
        self.control_state=states
        for button,enabled in zip((self.start_button,self.cancel_button,self.resume_button),states):
            button.configure(state="normal" if enabled else "disabled")
        for action,active in ((self.cancel_button,states[1]),(self.resume_button,states[2])):
            if active: action.pack(side="right",padx=3)
            else: action.pack_forget()
        for box in (*self.basic_boxes.values(),self.trackbox):
            box.configure(state="readonly" if idle else "disabled")
        self.candidate_box.configure(state="readonly" if idle else "disabled")

    def can_apply(self):
        c=self.proposal
        if not c: return False
        req=c["request"]
        return (not c["comparison"]["apply_blocks"] and
                req["expected_revision_id"]==self.current_view==self.state.get("revision_id")
                and str(req["start_ms"])==self.a.get() and str(req["end_ms"])==self.b.get()
                and self.candidate_names.get(self.candidate_key.get())==c["candidate_id"])

    def make_review(self):
        self.review_ui=ReviewPane(self,self.pages[1],table,MODELS)
        self.block_detail=""
        self.a.trace_add("write",self.range_changed)
        self.b.trace_add("write",self.range_changed)

    def range_changed(self,*args):
        if hasattr(self,"review_ui"):
            self.clear_mismatched_selection()
            self.review_state()

    def clear_mismatched_selection(self):
        ids=self.regions.selection()
        if ids and not getattr(self,"choosing_region",False):
            r=self.issues[int(ids[0])]
            if (self.a.get(),self.b.get())!=(str(r["start_ms"]),str(r["end_ms"])):
                self.regions.selection_remove(*ids)

    def review_state(self):
        c=self.proposal
        playing=bool(self.preview_output or (getattr(self,"reader",None) and self.reader.player.mode=="playing"))
        retry_device=RETRY_DEVICES[self.retry_device.get()]
        inventory=(self.cap or {}).get("models",{})
        options=tuple(label for label,model in MODELS.items() if inventory.get(model,{}).get("ready")
                      and (retry_device!="amd-rocm" or model=="turbo"))
        retry_problem=self.devices.validate(dict(device=retry_device,model=MODELS.get(self.retry_model.get()),
                                                 align="off",speakers="off")) if self.result else None
        key=(self.a.get(),self.b.get(),self.result.get("duration_ms"),self.current_view,self.state.get("revision_id"),
             options,self.retry_model.get(),retry_device,retry_problem,
             c["candidate_id"] if c else None,self.candidate_key.get(),self.block_detail,self.busy,self.processing,playing)
        if key==getattr(self,"review_control_state",None):return
        self.review_control_state=key
        self.retry_box.configure(values=options)
        hint=self.review_ui.device_hint
        if retry_problem:
            hint.configure(text=retry_problem)
            if not hint.winfo_manager():hint.pack(fill="x",before=self.review_ui.candidate_row,pady=(0,4))
        else:hint.pack_forget()
        why=""
        if c:
            req=c["request"]
            if self.block_detail: why=self.block_detail
            elif req["expected_revision_id"]!=self.current_view or self.current_view!=self.state.get("revision_id"):
                why="기준 판이 달라 이 후보를 반영할 수 없습니다."
            elif (str(req["start_ms"]),str(req["end_ms"]))!=(self.a.get(),self.b.get()):
                why="선택 구간이 후보 생성 구간과 다릅니다."
            elif self.candidate_names.get(self.candidate_key.get())!=c["candidate_id"]:
                why="선택한 후보를 먼저 불러오세요."
        else: why="저장된 후보를 선택하거나 부분 재전사를 실행하세요."
        span=self.valid_range()
        malformed=bool(self.result and not span)
        hint=self.review_ui.range_hint
        if malformed and not hint.winfo_manager():
            hint.configure(text="시작·끝을 00:18.000 형식으로 입력하세요. 구간은 음원 안에서 최대 30초입니다.")
            hint.pack(fill="x",before=self.review_ui.model_row)
        elif not malformed and hint.winfo_manager():hint.pack_forget()
        enabled=span and not (self.busy or self.processing)
        self.review_ui.listen_button.state(["!disabled" if enabled else "disabled"])
        self.review_ui.retry_button.state(["!disabled" if enabled and not retry_problem and self.retry_model.get() in options
                                          and self.current_view==self.state.get("revision_id") else "disabled"])
        if malformed:
            why="음원 안에서 30초 이하의 구간을 분:초.밀리초로 입력하세요." + ("  "+why if c and why else "")
        if not why and (self.busy or self.processing): why="현재 작업이 끝난 뒤 반영할 수 있습니다."
        valid=bool(c and not why and self.can_apply())
        self.apply_button.state(["!disabled" if valid else "disabled"])
        text=why or "원음과 비교한 뒤 반영할 후보를 선택하세요."
        self.review_ui.reason.configure(text=text,fg=WARNING if malformed or (c and not valid) else MUTED)
        self.set_stop_enabled(playing)

    def set_stop_enabled(self,playing):
        for button in (self.stop_button,self.segment_stop):
            button.state(["!disabled" if playing else "disabled"])

    def async_call(self,command,args,callback):
        def worker():
            try:
                cmd=[str(Path(sys.executable).with_name("python.exe")),str(APP/"cli.py"),command,"-"]
                options=dict(input=json.dumps(args).encode(),creationflags=subprocess.CREATE_NO_WINDOW)
                if command in ("transcribe","resume","retry-cpu","retry-segment"):
                    # The CLI can finish writing even if the desktop closes while a worker runs.
                    with tempfile.TemporaryFile() as out,tempfile.TemporaryFile() as err:
                        proc=subprocess.run(cmd,stdout=out,stderr=err,**options)
                        out.seek(0); err.seek(0)
                        stdout,stderr=out.read(),err.read()
                else:
                    proc=subprocess.run(cmd,capture_output=True,**options)
                    stdout,stderr=proc.stdout,proc.stderr
                try:
                    reply=json.loads(stdout)
                except ValueError:
                    detail=stderr.decode("utf-8","replace").strip().splitlines()
                    reply={"transport_failure":True,"error":{"message":f"작업 프로세스 종료 ({proc.returncode}) · "+
                                    (detail[-1] if detail else "이전 작업에서 저장 상태를 확인하세요.")}}
            except Exception as exc:
                reply={"transport_failure":True,"error":{"message":str(exc)},"status":"failed"}
            self.queue.put((callback,reply))
        threading.Thread(target=worker,daemon=True).start()

    def drain(self):
        while not self.queue.empty():
            fn,reply=self.queue.get()
            try:
                fn(reply)
            except Exception as exc:
                self.message.set(str(exc))
        self.sync_controls()
        self.drain_timer=self.root.after(120,self.drain)

    def call(self,cmd,request,done,label):
        if self.busy:
            return
        self.busy=True
        self.sync_controls()
        self.message.set(label)
        def finish(reply):
            self.busy=False
            if reply.get("error") and not reply.get("effective_settings"):
                error=reply["error"]
                if cmd in ("apply-candidate","restore-revision") and error.get("code")=="REVISION_CONFLICT" and self.job==request["job_id"]:
                    self.load_after_conflict(request,error["message"])
                else:
                    self.message.set(error["message"])
                return
            self.message.set("준비")
            done(reply)
        self.async_call(cmd,request,finish)

    def update_inventory(self,reply):
        self.cap=reply
        models=(reply or {}).get("models",{})
        available=[name for name,key in MODELS.items() if models.get(key,{}).get("ready")]
        self.basic_boxes["모델"].configure(values=available)
        self.retry_box.configure(values=available)
        if not self.job and self.model.get() not in available:
            self.model.set(available[0] if available else "")
        return available

    def ready(self,reply):
        available=self.update_inventory(reply)
        self.devices.refresh()
        self.message.set("파일을 선택하세요." if available else "실행 가능한 모델이 없습니다. 작업책상의 검증 환경을 확인하세요.")

    def blocked(self):
        if self.busy or self.processing:
            self.message.set("현재 작업이 끝난 후 선택하세요.")
            return True
        return False

    def pick(self):
        if self.blocked(): return
        path=filedialog.askopenfilename(filetypes=[("지원 음성·영상","*.wav *.mp3 *.m4a *.mp4")])
        if path: self.load_file(path)

    def dropped(self,paths):
        if len(paths)!=1:
            self.message.set("파일 한 개를 선택하세요.")
        elif not self.blocked():
            self.load_file(paths[0])

    def load_file(self,path):
        if self.blocked(): return
        self.show_home()
        self.clear_result()
        self.job=None
        self.state={}
        self.media=None
        self.file.set(str(path))
        self.trackrow.pack_forget()
        def found(reply):
            self.show_tracks(reply)
            self.message.set("전사 준비" if self.track.get() else "지원되는 오디오 트랙을 선택하세요.")
        self.call("probe",{"input":str(path)},found,"파일 확인 중")

    def show_tracks(self,media,selected=None):
        self.media=media
        self.tracks={f"{t['track']} · {t['language'] or '언어 미상'} · {t['codec']} · {t['channels']}채널":t["track"]
                     for t in media["tracks"] if t["supported"]}
        self.trackbox.configure(values=list(self.tracks))
        if selected is None and len(media["tracks"])==1: selected=media["tracks"][0]["track"]
        self.track.set(next((k for k,v in self.tracks.items() if v==selected),""))
        self.trackrow.pack_forget()
        if len(media["tracks"])>1 and not self.job:
            self.trackrow.pack(fill="x",pady=(6,0),before=self.book)

    def settings(self):
        return dict(model=MODELS[self.model.get()],language=LANG[self.language.get()],align="word" if self.align.get() else "off",
                    speakers=SPEAKERS[self.speakers.get()],export=[k for k,v in self.formats.items() if v.get()],
                    **{k:v for k,v in self.devices.settings().items() if v!="cpu"})

    def settings_dialog(self):
        if self.blocked(): return
        if not self.cap:
            self.message.set("실행 환경에서 먼저 진단을 실행하세요.")
            return
        self.call("presets",{},self.show_settings,"프리셋 불러오는 중")

    def show_settings(self,reply):
        win,body=aux.dialog(self.home,"세부 설정·프리셋")
        f=aux.frame(body)
        f.pack(fill="both",expand=True)
        f.columnconfigure(1,weight=1)
        self.home.label(f,"전사 모델",14).grid(row=0,column=0,sticky="w")
        available=[name for name,key in MODELS.items() if self.cap["models"][key]["ready"]]
        self.home.combo(f,self.model,available).grid(row=0,column=1,sticky="ew",pady=3)
        self.home.label(f,"언어",14).grid(row=1,column=0,sticky="w")
        language=self.home.combo(f,self.language,LANG)
        language.grid(row=1,column=1,sticky="ew",pady=3)
        features=self.cap["optional_features"] if self.cap else {}
        align_ok=features.get("align",{}).get(LANG[self.language.get()],{}).get("ready",False)
        if not align_ok: self.align.set(False)
        alignment=ttk.Checkbutton(f,text="시간 정렬",style="Home.TCheckbutton",variable=self.align,state="normal" if align_ok else "disabled")
        alignment.grid(row=2,columnspan=2,sticky="w",pady=4)
        def update_alignment(event):
            self.home.language_changed(event)
            ok=features["align"].get(LANG[self.language.get()],{}).get("ready",False)
            alignment.state(["!disabled" if ok else "disabled"])
        language.bind("<<ComboboxSelected>>",update_alignment)
        self.home.label(f,"화자 분리",14).grid(row=3,column=0,sticky="w")
        speaker_ok=features.get("speakers",{}).get("ready",False)
        if not speaker_ok: self.speakers.set("끄기")
        self.home.combo(f,self.speakers,SPEAKERS if speaker_ok else ["끄기"]).grid(row=3,column=1,sticky="ew",pady=3)
        self.home.label(f,"출력 · JSON은 항상 저장",13,True).grid(row=4,columnspan=2,sticky="w",pady=(8,0))
        fmt=tk.Frame(f,bg=PANEL); fmt.grid(row=5,columnspan=2,sticky="w")
        for k,v in self.formats.items():
            ttk.Checkbutton(fmt,text=k.upper(),style="Home.TCheckbutton",variable=v).pack(side="left")
        device_options=aux.frame(f)
        device_options.grid(row=6,columnspan=2,sticky="ew",pady=(6,12))
        self.devices.advanced(device_options)
        tk.Frame(f,bg=LINE,height=1).grid(row=7,columnspan=2,sticky="ew")
        self.home.label(f,"저장한 프리셋",14,True).grid(row=8,columnspan=2,sticky="w",pady=(10,0))
        presets={f"{p['name']} · {p['version']}판":p for p in reply["presets"]}
        key=tk.StringVar()
        listing=self.home.combo(f,key,presets)
        listing.configure(width=25)
        listing.grid(row=9,column=0,pady=6,padx=(0,8))
        if presets: listing.current(len(presets)-1)
        def load():
            p=presets.get(key.get())
            if not p: return
            s=p["settings"]
            if not self.cap["models"].get(s.get("model"),{}).get("ready"):
                messagebox.showerror("프리셋","이 조합의 음성 인식 모델을 현재 사용할 수 없습니다.",parent=win)
                return
            if s.get("align") not in ("word","off") or (s.get("align")=="word" and
                    not features["align"].get(s.get("language"),{}).get("ready")):
                messagebox.showerror("프리셋","저장한 언어·정렬 조합을 현재 사용할 수 없습니다.",parent=win)
                return
            if (s.get("speakers")!="off" and not speaker_ok) or not set(s.get("export",[])).issubset(self.formats):
                messagebox.showerror("프리셋","저장한 화자 분리 또는 출력 설정을 확인하세요.",parent=win)
                return
            if any(s.get(key,"cpu") not in RETRY_DEVICES.values() for key in ("device","align_device","speakers_device")):
                messagebox.showerror("프리셋","저장한 연산 장치 값을 확인하세요.",parent=win)
                return
            # The server validates saved values again on use.
            for var,options,field in [(self.model,MODELS,"model"),(self.language,LANG,"language"),(self.speakers,SPEAKERS,"speakers")]:
                if s[field] not in options.values():
                    messagebox.showerror("프리셋",f"현재 지원하지 않는 값: {field} = {s[field]}",parent=win)
                    return
                var.set(next(label for label,value in options.items() if value==s[field]))
            self.load_devices(s)
            self.align.set(s["align"]=="word")
            for k,v in self.formats.items(): v.set(k in s["export"])
            self.preset={k:p[k] for k in ("name","version")}
            win.destroy()
        aux.button(f,text="불러오기",command=load,state="normal" if presets else "disabled").grid(row=9,column=1,sticky="w")
        self.home.label(f,"조합 이름 · 같은 이름은 새 판으로 저장",13,color=MUTED).grid(row=10,columnspan=2,sticky="w")
        preset_name=tk.StringVar(win)
        ttk.Entry(f,style="Aux.TEntry",textvariable=preset_name,font=self.home.font(13)).grid(row=11,column=0,sticky="ew",padx=(0,8))
        def save():
            name=preset_name.get().strip()
            if not 1<=len(name)<=80:
                messagebox.showinfo("프리셋 저장","1~80자 이름을 입력하세요.",parent=win)
                return
            if name:
                win.destroy()
                self.call("save-preset",dict(name=name,settings=self.settings()),self.saved,"프리셋 저장 중")
        aux.button(f,text="현재 조합 저장",command=save,state="normal" if available else "disabled").grid(row=11,column=1,sticky="w")
        aux.button(f,text="닫기",command=win.destroy).grid(row=12,column=1,sticky="e",pady=(8,0))
        finish_dialog(win,self.root)

    def saved(self,reply):
        self.preset={k:reply["preset"][k] for k in ("name","version")}
        self.message.set(f"프리셋 저장 완료 · {self.preset['name']}")

    def start(self):
        if self.blocked(): return
        if not self.media or not self.track.get() or not self.model.get():
            self.message.set("파일과 사용할 오디오 트랙을 먼저 선택하세요.")
            return
        settings=self.settings()
        if self.preset:
            # Explicit CPU choices must also override saved GPU settings.
            settings.update(self.devices.settings())
        problem=self.devices.validate(settings)
        if problem:
            self.message.set(problem)
            return
        if len(self.media["tracks"])>1: settings["audio_track"]=self.tracks[self.track.get()]
        req=dict(input=self.media["path"],settings=settings,job_id=str(uuid4()))
        if self.preset: req["preset"]=self.preset
        self.clear_result()
        self.state={}
        self.job=req["job_id"]
        self.process("transcribe",req)

    def process(self,cmd,req):
        self.processing=True
        from time import monotonic
        self.started_at=monotonic()
        self.monitor_only=False
        self.monitored_job=self.job
        if cmd=="retry-cpu" and req["stage"]=="transcribe":
            from jobs import cpu_retry_job_id
            self.monitored_job=cpu_retry_job_id(self.state["attempt_id"])
        self.message.set("실행 준비 중")
        self.async_call(cmd,req,self.finished)

    def finished(self,reply):
        self.started_at=None
        self.processing=False
        if not reply.get("effective_settings"):
            detail=(reply.get("error") or {}).get("message","작업을 열지 못했습니다.")
            self.message.set(detail)
            if not reply.get("transport_failure"):
                return
            previous_job=self.job
            def recover(state):
                if self.job!=previous_job: return
                if state.get("effective_settings"):
                    self.attach(state)
                else:
                    self.message.set(detail)
            self.async_call("status",dict(job_id=self.job),recover)
            return
        self.attach(reply)

    def poll(self):
        if self.processing and not self.polling and self.job:
            self.polling=True
            job=self.monitored_job
            def update(reply):
                self.polling=False
                if self.processing and self.monitored_job==job and reply.get("effective_settings"):
                    self.job=job
                    self.state=reply
                    if reply["status"]=="running":
                        self.message.set("취소 요청 처리 중" if reply.get("cancel_requested") else STAGE.get(reply["stage"],reply["stage"])+" 중")
                    elif getattr(self,"monitor_only",False):
                        self.monitor_only=False
                        self.finished(reply)
            self.async_call("status",dict(job_id=job),update)
        self.poll_timer=self.root.after(850,self.poll)

    def cancel(self):
        if self.retry_attempt:
            attempt=self.retry_attempt
            def retry_ack(reply):
                if self.retry_attempt==attempt:
                    self.message.set(reply["error"]["message"] if reply.get("error") else "부분 재전사 취소 요청 전달")
            self.async_call("cancel",dict(job_id=self.job,attempt_id=attempt),retry_ack)
            return
        if not self.processing or not self.state.get("attempt_id") or self.state.get("status")!="running":
            self.message.set("취소할 실행 시도를 확인 중입니다." if self.processing else "실행 중인 전사 작업이 없습니다.")
            return
        attempt=self.state["attempt_id"]
        def ack(reply):
            if self.processing and self.state.get("attempt_id")==attempt:
                self.message.set(reply["error"]["message"] if reply.get("error") else "취소 요청 전달")
        self.async_call("cancel",dict(job_id=self.job,attempt_id=attempt),ack)

    def load_devices(self,settings):
        for key in ("device","align_device","speakers_device"):
            getattr(self,key).set(settings.get(key,"cpu"))

    def cpu_recovery_stages(self):
        state=self.state
        status=state.get("status")
        if status not in ("partial","failed","interrupted","cancelled"):
            return []
        settings=state.get("effective_settings",{})
        if (status in ("failed","interrupted") and state.get("stage")=="transcribe"
                and settings.get("device") in ("amd-rocm","nvidia-cuda")):
            return ["transcribe"]
        if not state.get("revision_id") or state.get("edit_requests"):
            return []
        return [stage for stage in ("align","speakers")
                if settings.get(stage+"_device") in ("amd-rocm","nvidia-cuda")
                and stage not in state.get("checkpoints",{})
                and (state.get("optional_stages",{}).get(stage,{}).get("status")=="failed"
                     or (status in ("interrupted","cancelled") and state.get("stage")==stage))]

    def cpu_recovery(self):
        if self.blocked(): return
        stages=self.cpu_recovery_stages()
        if not stages: return
        job=self.job
        win,body=aux.dialog(self.home,"CPU로 재시도")
        def choose(stage):
            if self.job!=job or self.blocked() or stage not in self.cpu_recovery_stages(): return
            req=dict(job_id=job,stage=stage)
            if not Path(self.state["source"]["path"]).is_file():
                path=filedialog.askopenfilename(parent=win,title="이동한 원음 선택")
                if not path: return
                req["input"]=path
            win.destroy()
            self.show_home()
            self.process("retry-cpu",req)
        for stage in stages:
            err=(self.state.get("optional_stages",{}).get(stage,{}).get("error") or self.state.get("error") or {})
            text=("원래 작업과 오류를 보존하고 같은 모델로 새 CPU 전사 작업을 만듭니다." if stage=="transcribe"
                  else "완료한 전사판을 보존하고 선택한 단계만 CPU에서 실행합니다.")
            self.home.label(body,STAGE[stage],15,True).pack(anchor="w")
            self.home.label(body,err.get("message") or STATUS[self.state["status"]],13,color=WARNING,wraplength=self.home.px(420),justify="left").pack(anchor="w")
            self.home.label(body,text,13,wraplength=self.home.px(420),justify="left").pack(anchor="w",pady=(4,8))
            aux.button(body,STAGE[stage]+" CPU 재시도",lambda s=stage:choose(s)).pack(anchor="e",pady=(0,8))
        aux.button(body,"닫기",win.destroy).pack(anchor="e")
        finish_dialog(win,self.root)

    def resume(self):
        if self.blocked(): return
        if self.state.get("status") not in ("partial","failed","cancelled","interrupted"):
            self.message.set("중단되었거나 부분 완료된 작업을 여세요.")
            return
        req=dict(job_id=self.job)
        if not Path(self.state["source"]["path"]).is_file():
            path=filedialog.askopenfilename(title="이동한 원음 다시 연결")
            if not path: return
            req["input"]=path
        self.show_home()
        self.process("resume",req)

    def clear_result(self):
        self.stop_sound()
        if self.reader:
            self.reader.player.clear()
        self.read_button.pack_forget()
        self.back_home.pack(side="left",before=self.workspace_title,padx=(0,8))
        self.result={}
        self.proposal=None
        self.retry_error_log=None
        self.current_view=None
        for tree in (self.segments,self.regions,self.history):
            tree.delete(*tree.get_children())
        put_text(self.detail,"")
        put_text(self.compare,"")
        self.block_detail=""
        for _,_,text in self.review_ui.boxes: put_text(text,"")
        put_text(self.review_ui.context,"")
        self.review_ui.conditions.configure(text="")
        self.candidate_box.configure(values=[])
        self.candidate_key.set("")
        self.apply_button.configure(state="disabled")
        self.summary.configure(text="전사 결과가 여기에 표시됩니다.")

    def attach(self,state):
        if state.get("revision_id") or state.get("status")=="running":
            self.show_home()
        else:
            self.show_workspace()
        self.clear_result()
        self.state=state
        self.job=state["job_id"]
        if not state.get("revision_id") and state["status"]!="running": self.show_workspace()
        settings={"language":"ko","align":"off","speakers":"off"} | state["effective_settings"]
        for var,options,field in [(self.model,MODELS,"model"),(self.language,LANG,"language"),(self.speakers,SPEAKERS,"speakers")]:
            var.set(next(k for k,v in options.items() if v==settings[field]))
        self.load_devices(settings)
        self.retry_device.set(next((k for k,v in RETRY_DEVICES.items() if v==settings.get("device","cpu")),"CPU"))
        self.retry_model.set(self.model.get())
        self.align.set(settings["align"]=="word")
        for name,var in self.formats.items(): var.set(name in settings["export"])
        self.preset=state.get("preset")
        source=state["source"]
        self.file.set(source["path"])
        if self.media and self.media["path"]==source["path"]:
            self.show_tracks(self.media,source["track"])
        else:
            self.media=None
            self.trackrow.pack_forget()
            def found(reply):
                if self.job==state["job_id"] and not reply.get("error"):
                    self.show_tracks(reply,source["track"])
            self.async_call("probe",{"input":source["path"]},found)
        self.describe()
        if state["status"]=="running":
            self.monitor_only=True
            self.monitored_job=self.job
            self.processing=True
        elif state.get("revision_id"):
            self.view(state["revision_id"])

    def describe(self):
        msg=STATUS.get(self.state.get("status"),"준비")
        if self.state.get("error"):
            err=self.state["error"]
            msg+=" · "+STAGE.get(err.get("stage"),err.get("stage") or "")+" · "+err["message"]
        if self.state.get("error") and not self.log_path(): msg+=" · 저장된 오류 로그 없음"
        if self.state.get("status")=="partial" and self.state.get("revision_id"):
            msg+=" · 완료된 전사는 열거나 저장할 수 있습니다."
        if self.state.get("notice")=="NO_SPEECH": msg+=" · 감지된 발언 없음"
        self.message.set(msg)

    def view(self,rev):
        self.call("view",dict(job_id=self.job,revision_id=rev),self.display,"전사 결과 불러오는 중")

    def display(self,reply):
        self.clear_result()
        result=self.result=reply["result"]
        self.current_view=result["revision_id"]
        for i,s in enumerate(result["segments"]):
            self.segments.insert("","end",iid=str(i),values=(timecode(s["start_ms"]),s.get("speaker") or "—",s["text"]))
        self.issues=reply["quality"]["regions"]
        for i,r in enumerate(self.issues):
            labels=list(dict.fromkeys(REASONS.get(v["reason"],v["reason"]) for v in r["signals"]))
            self.regions.insert("","end",iid=str(i),values=(clock(r["start_ms"])+" – "+clock(r["end_ms"]),", ".join(labels)))
        state=self.state
        labels={v:("후보 반영" if k.startswith("apply-") else "이전 판 복원") for k,v in state.get("edit_requests",{}).items()}
        history={v["revision_id"]:labels.get(v["revision_id"],STAGE.get(k,k)) for k,v in state.get("checkpoints",{}).items()}
        history.setdefault(state["revision_id"],"전사")
        for rev,kind in history.items():
            self.history.insert("","end",iid=rev,values=(kind,rev,"현재 판" if rev==state["revision_id"] else "이전 판"))
        self.candidate_names={self.candidate_label(cid,item):cid for cid,item in state.get("candidates",{}).items()}
        self.candidate_box.configure(values=list(self.candidate_names))
        self.summary.configure(text=f"{Path(state['source']['path']).name}   ·   {len(result['segments'])}개 발언   ·   "+
                               ("현재 판" if self.current_view==state["revision_id"] else "이전 판"))
        self.describe()
        self.show_result()
        self.reader.present()
        self.back_home.pack_forget()
        self.read_button.pack(side="left",before=self.workspace_title,padx=(0,8))

    def open_jobs(self):
        if not self.blocked(): self.call("list-jobs",{},self.job_dialog,"작업 목록 불러오는 중")

    def job_dialog(self,reply):
        win,body=aux.dialog(self.home,"이전 작업 열기")
        choice=tk.StringVar(win,value="전체 상태")
        row=aux.frame(body)
        row.pack(fill="x")
        self.home.label(row,"작업 상태",13,color=MUTED).pack(side="left",padx=(0,8))
        choices={"전체 상태":None,**{label:key for key,label in STATUS.items()}}
        filt=self.home.combo(row,choice,choices)
        filt.configure(width=12)
        filt.pack(side="left")
        tree=table(body,[("name","파일",175),("state","상태",83),("model","모델",82),("stage","작업 단계",100),("id","작업 번호",88),("mtime","기록 파일 수정 (현지)",160)],9)
        def populate(event=None):
            tree.delete(*tree.get_children())
            for s in reply["jobs"]:
                if choices[choice.get()] in (None,s["status"]):
                    stage=s.get("error_stage") or s["stage"]
                    tree.insert("","end",iid=s["job_id"],values=(s["name"],STATUS.get(s["status"],s["status"]),s["model"],STAGE.get(stage,stage),s["job_id"][:8],aux.file_time(RUNS/s["job_id"]/"job.json")))
            if self.job and tree.exists(self.job):
                tree.selection_set(self.job)
                tree.see(self.job)
        populate()
        filt.bind("<<ComboboxSelected>>",populate)
        def select(event=None):
            if not tree.selection(): return
            job=tree.selection()[0]
            win.destroy()
            self.call("status",dict(job_id=job),self.attach,"작업 여는 중")
        tree.bind("<Double-1>",select); tree.bind("<Return>",select)
        actions=aux.frame(body)
        actions.pack(fill="x",pady=(6,0))
        def reconnect():
            selection=tree.selection()
            if not selection: return
            win.destroy()
            self.call("status",dict(job_id=selection[0]),self.reconnect,"원음 경로 확인 중")
        link=aux.button(actions,"원음 다시 연결…",reconnect)
        link.pack(side="left")
        open_button=aux.button(actions,"선택한 작업 열기",select,primary=True)
        open_button.pack(side="right")
        def selection_changed(event=None):
            ids=tree.selection()
            open_button.state(["!disabled" if ids else "disabled"])
            link.state(["!disabled" if ids and tree.item(ids[0],"values")[1]!=STATUS["running"] else "disabled"])
        tree.bind("<<TreeviewSelect>>",selection_changed)
        selection_changed()
        finish_dialog(win,self.root)

    def reconnect(self,state):
        if state["status"]=="running":
            self.message.set("실행이 끝난 뒤 원음을 다시 연결하세요.")
            return
        win,body=aux.dialog(self.home,"원음 다시 연결")
        source=state["source"]
        self.home.label(body,"현재 기록된 경로",13,color=MUTED).pack(anchor="w")
        path=ttk.Entry(body,style="Aux.TEntry",font=self.home.mono(),width=48)
        path.insert(0,source["path"])
        path.state(["readonly"])
        path.pack(fill="x",pady=(4,12))
        self.home.label(body,f"트랙 {source['track']} · 같은 내용의 파일을 선택하면 경로를 갱신합니다.",13,color=MUTED).pack(anchor="w")
        actions=aux.frame(body)
        actions.pack(anchor="e",pady=(12,0))
        aux.button(actions,"닫기",win.destroy).pack(side="left",padx=(0,6))
        def choose():
            path=filedialog.askopenfilename(parent=win,title="같은 원음 선택",
                                            filetypes=[("지원 음성·영상","*.wav *.mp3 *.m4a *.mp4")])
            if path:
                win.destroy()
                self.call("reconnect-source",dict(job_id=state["job_id"],expected_path=source["path"],input=path),
                          self.attach,"원음 내용과 트랙 확인 중")
        aux.button(actions,"파일 선택…",choose,primary=True).pack(side="left")
        finish_dialog(win,self.root)

    def select_segment(self,event=None):
        selected=self.segments.selection()
        if selected:
            s=self.result["segments"][int(selected[0])]
            self.a.set(s["start_ms"]); self.b.set(s["end_ms"])
            put_text(self.detail,s["text"])

    def select_region(self,event=None):
        if self.regions.selection():
            r=self.issues[int(self.regions.selection()[0])]
            self.choosing_region=True
            try:
                self.a.set(r["start_ms"]); self.b.set(r["end_ms"])
            finally:self.choosing_region=False

    def valid_range(self):
        try:
            a,b=int(self.a.get()),int(self.b.get())
            if 0<=a<b<=self.result["duration_ms"] and b-a<=30000: return dict(start_ms=a,end_ms=b)
        except (KeyError,ValueError): pass
        return None

    def interval(self):
        span=self.valid_range()
        if not span:self.message.set("원음 범위 안에서 30초 이하의 시작·끝을 선택하세요.")
        return span

    def stop_sound(self):
        self.sound_request = None
        if self.reader:
            self.reader.player.stop()
        if self.preview_timer is not None:
            self.root.after_cancel(self.preview_timer)
            self.preview_timer=None
        if self.preview_output is not None:
            self.preview_output.close()
            self.preview_output=None
        self.stop_button.state(["disabled"])
        self.segment_stop.state(["disabled"])

    def play(self):
        if self.blocked() or not self.result: return
        span=self.interval()
        if span:
            self.stop_sound()
            if self.reader and self.reader.player.media:
                self.reader.player.listen(span)
                if self.reader.player.mode=="playing":self.message.set("원음 재생 · "+clock(span["start_ms"])+" – "+clock(span["end_ms"]))
                self.review_state()
                return
            token=self.sound_request=object()
            def ready(reply):
                if self.sound_request is token:
                    self.play_file(reply)
            self.call("preview",dict(job_id=self.job,revision_id=self.current_view,**span),ready,"재생 구간 준비 중")

    def play_file(self,r):
        pcm=Path(r["path"])
        with wave.open(str(pcm),"rb") as audio:
            frames=audio.getnframes()
            if (audio.getframerate(),audio.getnchannels(),audio.getsampwidth())!=(16000,1,2):
                raise ValueError("구간 음원 형식을 확인하세요.")
        identity=signature(pcm)
        self.preview_output=Output(Media(pcm,pcm,(identity,identity),frames,()),0,frames)
        def pump():
            self.preview_timer=None
            try:
                _,done=self.preview_output.pump()
                if done:self.stop_sound()
                else:self.preview_timer=self.root.after(35,pump)
            except (OSError,ValueError) as exc:
                self.stop_sound()
                self.message.set(str(exc))
        pump()
        self.review_state()
        self.message.set("원음 재생 · "+clock(r["start_ms"])+" – "+clock(r["end_ms"]))

    def retry(self):
        if self.blocked() or not self.result: return
        if self.current_view!=self.state["revision_id"]:
            self.message.set("현재 판을 연 뒤 재전사하세요.")
            return
        span=self.interval()
        if span:
            if not (self.cap or {}).get("models",{}).get(MODELS.get(self.retry_model.get()),{}).get("ready"):
                self.message.set("선택한 재전사 모델을 사용할 수 없습니다.")
                return
            device=RETRY_DEVICES[self.retry_device.get()]
            problem=self.devices.validate(dict(device=device,model=MODELS[self.retry_model.get()],align="off",speakers="off"))
            if problem:
                self.message.set(problem)
                return
            self.retry_error_log=None
            self.retry_attempt=str(uuid4())
            req=dict(job_id=self.job,expected_revision_id=self.current_view,candidate_id=str(uuid4()),attempt_id=self.retry_attempt,
                     model=MODELS[self.retry_model.get()],device=device,vad="on" if self.vad.get() else "off",**span)
            self.busy=True
            self.message.set("선택 구간 재전사 중")
            def finish(reply):
                self.retry_attempt=None
                self.busy=False
                if reply.get("error"):
                    self.retry_error_log=f"retry-{req['candidate_id']}.log"
                    note="" if self.log_path() else " · 저장된 오류 로그 없음"
                    self.message.set(reply["error"]["message"]+note)
                elif reply.get("status")=="cancelled":
                    self.message.set("부분 재전사를 취소했습니다. 기존 결과판을 열 수 있습니다.")
                else:
                    self.show_candidate(reply)
            self.async_call("retry-segment",req,finish)

    @staticmethod
    def candidate_label(cid,item):
        if "model" not in item: return cid
        return f"{item['model']} · {cid[:8]}"

    def load_candidate(self):
        if self.blocked() or not self.candidate_key.get(): return
        self.call("review",dict(job_id=self.job,candidate_id=self.candidate_names[self.candidate_key.get()]),self.show_candidate,"후보 불러오는 중")

    def show_candidate(self,r):
        c=self.proposal=r["candidate"]
        cmp=c["comparison"]
        req=c["request"]
        self.a.set(req["start_ms"]); self.b.set(req["end_ms"])
        label=self.candidate_label(c["candidate_id"],req)
        self.candidate_names[label]=c["candidate_id"]
        self.candidate_box.configure(values=list(self.candidate_names))
        self.candidate_key.set(label)
        around=cmp.get("neighbors",{})
        warning=list(dict.fromkeys(REASONS.get(x["reason"],x["reason"]) for reg in r["candidate_quality"]["regions"] for x in reg["signals"]))
        before=" ".join(x["text"] for x in around.get("left",[]))
        after=" ".join(x["text"] for x in around.get("right",[]))
        info=f"{timecode(req['start_ms'])} – {timecode(req['end_ms'])}   ·   {req['model']} · 비배치 · 음성 감지 "+("켬" if req["vad"]=="on" else "끔")
        reasons={"original_boundary_uncertain":"기존 발언이 선택 경계에 걸침",
                 "original_unit_outside_segment":"기존 단어 시각이 발언 범위를 벗어남",
                 "candidate_crosses_boundary":"후보 단어가 선택 경계에 걸침",
                 "invalid_candidate_time":"후보 단어 시각 이상","unlocated_candidate_text":"후보 일부의 시각 없음",
                 "candidate_times_overlap":"후보 단어 시각 겹침","no_timed_candidate_in_center":"범위 안에 확정할 후보 단어 없음"}
        rows=[("기존 전사문"+(" · 주변 문맥 포함" if cmp.get("before_includes_context") else ""),cmp["before"] or "(빈 구간)"),
              ("재전사 후보",cmp["after"] or "(빈 구간)"),("재전사 조건",info),
              ("앞 문장",before or "없음"),("뒤 문장",after or "없음")]
        if self.current_view==req["expected_revision_id"]:
            original=dict.fromkeys(REASONS.get(s["reason"],s["reason"]) for reg in self.issues
                if reg["start_ms"]<req["end_ms"] and req["start_ms"]<reg["end_ms"] for s in reg["signals"]
                if s["start_ms"]<req["end_ms"] and req["start_ms"]<s["end_ms"])
            rows.append(("기존 검토 신호",", ".join(original) or "없음"))
        rows.extend([("후보 검토 신호",", ".join(warning) or "없음"),
                     ("문맥 포함 인식"," ".join(x["text"] for x in c["raw_segments"]) or "(빈 구간)")])
        if cmp["apply_blocks"]:
            rows.append(("반영 제한"," · ".join(reasons.get(k,k) for k in cmp["apply_blocks"])))
        self.block_detail=" · ".join(reasons.get(k,k) for k in cmp["apply_blocks"])
        for (_,label,text),(heading,content) in zip(self.review_ui.boxes,rows[:2]):
            label.configure(text=heading)
            put_text(text,content)
        put_text(self.review_ui.context,"앞  "+(before or "없음")+"\n뒤  "+(after or "없음"))
        execution=c.get("execution",{})
        device=(execution.get("physical_device") or {}).get("name") or execution.get("actual_device") or "장치 기록 없음"
        self.review_ui.conditions.configure(text=f"{req['model']}  ·  {device}  ·  음성 감지 "+("켬" if req["vad"]=="on" else "끔"))
        self.compare.configure(state="normal")
        self.compare.delete("1.0","end")
        for heading,body in [rows[2],*rows[5:]]:
            self.compare.insert("end",heading+"\n","label")
            self.compare.insert("end",body+"\n","body")
        self.compare.configure(state="disabled")
        self.compare.yview_moveto(0)
        self.review_state()
        valid=self.can_apply()
        self.apply_button.configure(state="normal" if valid else "disabled")
        self.message.set("")

    def apply(self):
        if self.blocked() or not self.can_apply(): return
        c=self.proposal
        req=c["request"]
        target=dict(job_id=self.job,candidate_id=c["candidate_id"],expected_revision_id=req["expected_revision_id"])
        def approved():
            if self.job==target["job_id"] and self.proposal is c and not self.blocked() and self.can_apply():
                self.call("apply-candidate",target,self.refresh,"선택 후보 반영 중")
        span=timecode(req["start_ms"])+" – "+timecode(req["end_ms"])
        aux.confirm(self.home,"후보 반영",f"{span} 구간을 {req['model']} 후보로 교체합니다. 기존 판과 후보를 보존하고 새 결과판을 만듭니다.","반영",approved)

    def show_old(self):
        if self.blocked() or not self.history.selection(): return
        self.view(self.history.selection()[0])
        self.book.select(self.pages[0])

    def restore(self):
        if self.blocked() or not self.history.selection(): return
        rev=self.history.selection()[0]
        if rev==self.state["revision_id"]:
            self.message.set("이미 현재 판입니다.")
        else:
            target=dict(job_id=self.job,expected_revision_id=self.state["revision_id"],revision_id=rev)
            def approved():
                if self.job==target["job_id"] and not self.blocked():
                    self.call("restore-revision",target,self.refresh,"이전 결과판 복원 중")
            aux.confirm(self.home,"이전 판 복원",f"선택한 판 {rev[:8]}의 내용으로 새 판을 만듭니다. 기존 결과와 변경 이력은 보존됩니다.","복원",approved)

    def refresh(self,reply):
        self.call("status",dict(job_id=self.job),self.attach,"작업 상태 확인 중")

    def load_after_conflict(self,request,message):
        job=request["job_id"]
        def checked(state):
            if self.job!=job: return
            revision=state.get("revision_id")
            if not revision or revision==request["expected_revision_id"]:
                self.message.set(message)
                return
            self.state=state
            def opened(reply):
                if self.job==job:
                    self.display(reply)
                    self.message.set("다른 요청에서 변경한 현재 판을 열었습니다. 내용을 다시 확인하세요.")
            self.call("view",dict(job_id=job,revision_id=revision),opened,"변경된 현재 판 불러오는 중")
        self.call("status",dict(job_id=job),checked,"현재 판 확인 중")

    def log_path(self):
        if not self.job:return None
        path=RUNS/self.job/(self.retry_error_log or "engine.log")
        return path if path.is_file() and path.resolve().parent==(RUNS/self.job).resolve() else None

    def open_error_log(self):
        path=self.log_path()
        if path:
            subprocess.Popen([str(Path(os.environ["SystemRoot"])/"System32"/"notepad.exe"),str(path)])
        else:self.message.set("이 작업에 저장된 오류 로그가 없습니다.")

    def open_folder(self):
        if self.state.get("files",{}).get("json"):
            os.startfile(str(Path(self.state["files"]["json"]).parent))

    def close(self):
        self.home.activity.stop()
        self.root.after_cancel(self.drain_timer)
        self.root.after_cancel(self.poll_timer)
        self.stop_sound()
        if self.reader:
            self.reader.player.clear()
        if self.drop_close: self.drop_close()
        self.root.destroy()
