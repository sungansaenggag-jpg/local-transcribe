"""Read a confirmed revision and its quality signals in one chronological document."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from home_art import LINE, MUTED, PANEL, WHITE, FOCUS, SURFACE, WARNING
from home_screen import rounded
from windows_chrome import finish_dialog
from audio_player import AudioPlayer
import auxiliary_ui as aux
from runtime import RUNS

ORANGE = WARNING
PAGE_SIZE = 40
WARNINGS = {
    "speech_gap": ("발언 누락 의심", "음성 감지 구간에 대응하는 전사 시각이 없습니다."),
    "weak_audio_support": ("음성 근거 부족", "이 발언과 겹치는 음성 감지 구간이 짧습니다."),
    "text_repetition": ("반복 발언 확인", "비슷한 표현이 반복됩니다. 원음에서 실제 반복인지 확인하세요."),
    "unusual_timing": ("정렬 시각 확인", "단어 또는 문자의 길이나 경계를 확인하세요."),
}


def timestamp(ms):
    seconds, fraction = divmod(ms,1000)
    minutes, seconds = divmod(seconds,60)
    hours, minutes = divmod(minutes,60)
    prefix = f"{hours}:" if hours else ""
    return f"{prefix}{minutes:02}:{seconds:02}" + (f".{fraction:03}" if fraction else "")


def timeline(segments,regions):
    """Keep the original utterances in order even when a timestamp is suspect."""
    entries = []
    next_region = 0
    for index,segment in enumerate(segments):
        while next_region<len(regions) and regions[next_region]["start_ms"]<segment["start_ms"]:
            entries.append(("region",next_region))
            next_region += 1
        entries.append(("segment",index))
    entries.extend(("region",i) for i in range(next_region,len(regions)))
    return entries


def speaker_name(segment):
    if "speaker" not in segment:
        return "화자 정보 없음"
    tags = dict.fromkeys(u.get("speaker") for u in segment.get("units",[]) if "speaker" in u)
    if not tags:
        tags = {segment["speaker"]:None}
    return " / ".join("화자 "+tag[8:] if tag and tag.startswith("SPEAKER_") else tag or "화자 미상"
                      for tag in tags)


class ResultScreen(tk.Frame):
    def __init__(self,app):
        super().__init__(app.root,bg=PANEL)
        self.app = app
        self.ui = app.home
        self.px = self.ui.px
        self.cards = []
        self.entries = []
        self.page = 0
        self.columnconfigure(0,weight=1)
        self.rowconfigure(2,weight=1)
        inset = self.px(26)
        header = tk.Frame(self,bg=PANEL)
        header.grid(row=0,column=0,sticky="ew",padx=inset,pady=(inset,self.px(12)))
        self.btn(header,"‹ 기본 전사",app.show_home).pack(side="left",padx=(0,self.px(12)))
        self.ui.label(header,"전사 결과",23,True).pack(side="left")
        self.filename = self.ui.label(header,size=13,bold=True,color=MUTED,anchor="e")
        self.filename.pack(side="right",expand=True,fill="x",padx=(inset,0))
        info = tk.Frame(self,bg=PANEL)
        info.grid(row=1,column=0,sticky="ew",padx=inset)
        tk.Frame(info,bg=LINE,height=1).pack(fill="x")
        self.player = AudioPlayer(info,app)
        self.player.configure(padx=self.px(14),pady=self.px(10))
        self.player.pack(fill="x",pady=self.px(7))
        tk.Frame(info,bg=LINE,height=1).pack(fill="x")
        stats = tk.Frame(info,bg=PANEL)
        stats.pack(fill="x",pady=self.px(10))
        stats.columnconfigure(1,weight=1)
        self.ui.label(stats,"전사문",16,True).grid(row=0,column=0,sticky="w",padx=(0,self.px(12)))
        self.meta = self.ui.label(stats,size=13,color=MUTED,anchor="w")
        self.meta.grid(row=0,column=1,sticky="w")
        self.warnings = tk.BooleanVar(self,value=True)
        self.warning_switch = ttk.Checkbutton(stats,text="검토 경고 표시",variable=self.warnings,
                                              style="View.TCheckbutton",command=self.filter_warnings)
        self.warning_switch.grid(row=0,column=2,sticky="e")
        def stats_width(e):
            if e.width<self.px(530):
                self.meta.grid(row=1,column=0,columnspan=3,sticky="w")
            else:self.meta.grid(row=0,column=1,columnspan=1,sticky="w")
        stats.bind("<Configure>",stats_width)
        tk.Frame(info,bg=LINE,height=1).pack(fill="x")
        area = tk.Frame(self,bg=PANEL)
        area.grid(row=2,column=0,sticky="nsew",padx=inset,pady=(self.px(8),0))
        self.text = tk.Text(area,bg=SURFACE,fg=WHITE,bd=0,highlightthickness=0,wrap="word",
                            padx=self.px(15),pady=self.px(9),font=self.ui.font(16),selectbackground="#265cae",
                            selectforeground="white",undo=False,cursor="xterm",takefocus=True)
        self.scroll = ttk.Scrollbar(area,orient="vertical",style="Desk.Vertical.TScrollbar",command=self.text.yview)
        self.text.configure(yscrollcommand=self.scroll_position)
        self.text.pack(side="left",fill="both",expand=True)
        self.text.tag_configure("time",font=self.ui.mono(),foreground=MUTED,spacing1=self.px(9))
        self.text.tag_configure("speaker",font=self.ui.font(13),foreground=MUTED)
        self.text.tag_configure("speech",font=self.ui.font(16),spacing2=self.px(4),spacing1=self.px(5),spacing3=self.px(8))
        self.text.bind("<Configure>",self.resize_cards)
        self.text.tag_bind("speech","<Button-1>",self.select_at_cursor)
        self.text.tag_bind("speech","<Double-Button-1>",lambda e:self.select_at_cursor(e,listen=True))
        self.pager = tk.Frame(self,bg=PANEL)
        self.btn(self.pager,"이전",lambda:self.render_page(self.page-1)).pack(side="left")
        self.page_label = self.ui.label(self.pager,size=13,color=MUTED)
        self.page_label.pack(side="left",padx=self.px(10))
        self.btn(self.pager,"다음",lambda:self.render_page(self.page+1)).pack(side="left")
        footer = tk.Frame(self,bg=PANEL)
        footer.grid(row=4,column=0,sticky="ew",padx=inset,pady=(self.px(7),self.px(13)))
        tk.Frame(footer,height=1,bg=LINE).pack(fill="x")
        self.note = self.ui.label(footer,textvariable=app.message,size=13,color=MUTED,anchor="w",
                                  justify="left",wraplength=self.px(670))
        self.note.pack(fill="x",pady=self.px(5))
        actions = tk.Frame(footer,bg=PANEL)
        actions.pack(fill="x")
        left=tk.Frame(actions,bg=PANEL)
        right=tk.Frame(actions,bg=PANEL)
        def actions_width(e):
            narrow=e.width<self.px(570)
            left.grid(row=0,column=0,sticky="w")
            right.grid(row=int(narrow),column=0 if narrow else 1,sticky="e",pady=(self.px(4) if narrow else 0,0))
        actions.columnconfigure(0,weight=1)
        actions.bind("<Configure>",actions_width)
        self.btn(header,"실행 장치",self.execution_dialog).pack(side="right",before=self.filename,padx=(0,self.px(4)))
        self.btn(left,"품질 검토",lambda:self.advanced(1)).pack(side="left",padx=self.px(5))
        self.cpu_button=self.btn(left,"CPU로 재시도…",app.cpu_recovery)
        self.log_button=self.btn(left,"오류 로그 열기",app.open_error_log)
        self.resume_button = self.btn(left,"이어서 실행",app.resume)
        ttk.Button(right,text="결과 저장",command=self.save_dialog,style="Aux.Primary.TButton").pack(side="right")
        self.btn(right,"변경 이력",self.history_dialog).pack(side="right",padx=self.px(6))

    def btn(self,parent,label,command):
        return ttk.Button(parent,text=label,command=command,style="Home.Action.TButton")

    def scroll_position(self,first,last):
        if float(first)>0 or float(last)<1:
            if not self.scroll.winfo_manager():
                self.scroll.pack(side="right",fill="y",before=self.text)
        else:
            self.scroll.pack_forget()
        self.scroll.set(first,last)

    def present(self):
        a = self.app
        self.player.load(a.state,a.result)
        self.filename.configure(text=Path(a.state["source"]["path"]).name)
        version = "현재 판" if a.current_view==a.state["revision_id"] else "이전 판"
        lang = a.result.get("applied_language")
        language = {"ko":"한국어","en":"영어","ja":"일본어"}.get(lang,lang or "언어 미상")
        segments = a.result["segments"]
        self.meta.configure(text=f"{language}   ·   발언 {len(segments)}개   ·   검토 후보 {len(a.issues)}곳   ·   {version}")
        if a.state["status"] in ("partial","cancelled","interrupted","failed"):
            self.resume_button.pack(side="left")
        else:
            self.resume_button.pack_forget()
        if a.cpu_recovery_stages():self.cpu_button.pack(side="left")
        else:self.cpu_button.pack_forget()
        if a.state.get("error") and a.log_path():self.log_button.pack(side="left")
        else:self.log_button.pack_forget()
        self.entries = timeline(segments,a.issues if self.warnings.get() else [])
        self.render_page(0)

    def execution_dialog(self):
        # Read evidence from the open, verified revision including historical views.
        records=self.app.result.get("stage_execution",{})
        labels={"transcribe":"전사","align":"시간 정렬","speakers":"화자 분리"}
        devices={"cpu":"CPU","amd-rocm":"AMD","nvidia-cuda":"NVIDIA"}
        win,body=aux.dialog(self.ui,"이 판의 실제 실행 장치")
        for stage,title in labels.items():
            record=records.get(stage)
            if not record: continue
            self.ui.label(body,title,15,True).pack(anchor="w",pady=(6,2))
            card=record.get("physical_device") or {}
            actual=record.get("actual_device")
            text=card.get("name") or devices.get(actual,actual) or "기록 없음"
            if card.get("index") is not None:
                text+=f"  ·  장치 {card['index']}"
            self.ui.label(body,text,14).pack(anchor="w")
            backend=record.get("backend")
            backend={"amd-rocm":"AMD ROCm","torch-rocm":"AMD ROCm",
                     "nvidia-cuda":"NVIDIA CUDA","torch-cuda":"NVIDIA CUDA",
                     "cpu":"CPU","torch-cpu":"CPU"}.get(backend,backend)
            precision=record.get("actual_precision")
            precision={"float16":"FP16","torch.float16":"FP16","float32":"FP32",
                       "torch.float32":"FP32","int8_float32":"INT8/FP32"}.get(precision,precision)
            detail="  ·  ".join(x for x in (backend,precision) if x)
            requested=record.get("requested_device")
            if requested:
                detail+="  ·  요청 "+devices.get(requested,requested)
            if record.get("cpu_fallback"):
                why=(record.get("fallback_from") or {}).get("reason")
                detail+="  ·  CPU 재시도"+(f" ({why})" if why else "")
            self.ui.label(body,detail,13,color=MUTED,wraplength=self.px(420),justify="left").pack(anchor="w")
        if not any(records.get(stage) for stage in labels):
            self.ui.label(body,"이 결과판에는 실제 실행 장치 기록이 없습니다.",14).pack(anchor="w")
        aux.button(body,"닫기",win.destroy).pack(anchor="e",pady=(10,0))
        finish_dialog(win,self.app.root)

    def filter_warnings(self):
        self.player.draw_markers()
        first = self.page*PAGE_SIZE
        pos = first
        top = self.text.index("@0,0")
        for slot in range(min(PAGE_SIZE,len(self.entries)-first)):
            if self.text.compare(f"row{slot}",">",top):
                break
            pos = first+slot
        anchor = next((item for item in self.entries[pos:] if item[0]=="segment"),None)
        if anchor is None:
            anchor = next((item for item in reversed(self.entries[:pos]) if item[0]=="segment"),None)
        self.entries = timeline(self.app.result["segments"],self.app.issues if self.warnings.get() else [])
        index = self.entries.index(anchor) if anchor is not None else 0
        self.render_page(index//PAGE_SIZE)
        if anchor is not None:
            self.text.yview(f"row{index%PAGE_SIZE}")

    def render_page(self,page):
        total = max(1,(len(self.entries)+PAGE_SIZE-1)//PAGE_SIZE)
        if not 0<=page<total:
            return
        self.page = page
        self.text.configure(state="normal")
        # Destroy through Tkinter so page-specific bindings release their Python callbacks.
        for widget in self.text.winfo_children():
            widget.destroy()
        for tag in self.text.tag_names():
            if tag.startswith("seg") and tag[3:].isdigit():
                self.text.tag_delete(tag)
        self.text.delete("1.0","end")
        self.cards.clear()
        # The disabled Text remains selectable and can copy multi-line utterances.
        for slot,(kind,index) in enumerate(self.entries[page*PAGE_SIZE:(page+1)*PAGE_SIZE]):
            mark = f"row{slot}"
            self.text.mark_set(mark,"end-1c")
            self.text.mark_gravity(mark,"left")
            if kind=="segment":
                seg = self.app.result["segments"][index]
                times = timestamp(seg["start_ms"])+" – "+timestamp(seg["end_ms"])
                self.text.insert("end",times,"time")
                self.text.insert("end","  ·  "+speaker_name(seg)+"\n","speaker")
                self.text.insert("end",seg["text"]+"\n",("speech",f"seg{index}"))
            else:
                self.add_warning(index)
        if not self.app.result["segments"]:
            self.text.insert("end","전사된 발언이 없습니다.\n","time")
        self.text.configure(state="disabled")
        self.text.yview_moveto(0)
        if total>1:
            self.pager.grid(row=3,column=0,pady=self.px(3))
            self.page_label.configure(text=f"{page+1} / {total}")
            prev,_,nxt=self.pager.winfo_children()
            prev.state(["disabled" if page==0 else "!disabled"])
            nxt.state(["disabled" if page+1==total else "!disabled"])
        else:
            self.pager.grid_remove()

    def add_warning(self,index):
        region = self.app.issues[index]
        reasons = list(dict.fromkeys(signal["reason"] for signal in region["signals"]))
        labels = [WARNINGS.get(key,(key,key)) for key in reasons]
        card = tk.Canvas(self.text,bg="#2B2826",bd=0,highlightthickness=0)
        inner = tk.Frame(card,bg="#2B2826")
        title = self.ui.label(inner,"⚠  "+" · ".join(t for t,_ in labels),14,True,color=WARNING,anchor="w")
        title.pack(fill="x")
        span = timestamp(region["start_ms"])+" – "+timestamp(region["end_ms"])
        description = self.ui.label(inner,span+"   ·   "+" ".join(d for _,d in labels),13,color=MUTED,
                                    anchor="w",justify="left")
        description.pack(fill="x",pady=self.px(4))
        row = tk.Frame(inner,bg="#2B2826")
        row.pack(anchor="e")
        listen = self.btn(row,"원음 듣기",lambda:self.interval_action(region,True))
        retry = self.btn(row,"부분 재전사…",lambda:self.interval_action(region,False))
        listen.pack(side="left")
        retry.pack(side="left",padx=self.px(6))
        for widget in (card,inner,title,description,row,listen,retry):
            widget.bind("<MouseWheel>",self.scroll_warning)
        for control in (listen,retry):
            control.bind("<FocusIn>",lambda e:self.text.see(str(card)))
        pad = self.px(11)
        window = card.create_window(pad,pad,anchor="nw",window=inner)
        def fit(width):
            width = max(self.px(100),width-self.px(34))
            content = max(1,width-2*pad)
            description.configure(wraplength=content)
            title.configure(wraplength=content)
            height = inner.winfo_reqheight()+2*pad
            card.configure(width=width,height=height)
            card.itemconfigure(window,width=content)
            card.delete("outline")
            card.create_rectangle(0,0,self.px(3),height,fill=ORANGE,outline="",tags="outline")
            card.tag_lower("outline")
        inner.bind("<Configure>",lambda event:fit(self.text.winfo_width()))
        self.cards.append(fit)
        fit(self.text.winfo_width())
        self.text.window_create("end",window=card,pady=self.px(5))
        self.text.insert("end","\n")

    def scroll_warning(self,event):
        if event.delta:
            steps = max(1,abs(event.delta)//120)
            self.text.yview_scroll((-3 if event.delta>0 else 3)*steps,"units")
        return "break"

    def resize_cards(self,event):
        for fit in self.cards:
            fit(event.width)
        self.note.configure(wraplength=max(self.px(200),event.width))

    def select_at_cursor(self,event,listen=False):
        tags = self.text.tag_names(f"@{event.x},{event.y}")
        for tag in tags:
            if tag.startswith("seg") and tag[3:].isdigit():
                segment = self.app.result["segments"][int(tag[3:])]
                if listen:
                    self.interval_action(segment,True)
                else:
                    self.app.a.set(segment["start_ms"])
                    self.app.b.set(segment["end_ms"])
                break

    def advanced(self,tab):
        self.app.show_workspace()
        self.app.book.select(self.app.pages[tab])

    def interval_action(self,item,listen):
        a = self.app
        if a.blocked():
            return
        a.a.set(item["start_ms"])
        a.b.set(item["end_ms"])
        if listen and self.player.mode!="legacy":
            self.player.listen(item)
        elif listen and item["end_ms"]-item["start_ms"]<=30000:
            a.play()
        else:
            self.advanced(1)
            a.message.set("구간과 실행 조건을 확인하세요. 한 번에 최대 30초를 선택할 수 있습니다.")

    def dialog(self,title):
        win = tk.Toplevel(self,bg=PANEL)
        win.title(title)
        win.transient(self.app.root)
        win.grab_set()
        win.bind("<Escape>",lambda e:win.destroy())
        return win

    def history_dialog(self):
        a = self.app
        if a.blocked():
            return
        win = self.dialog("변경 이력")
        area=tk.Frame(win,bg=PANEL)
        area.pack(fill="both",expand=True,padx=16,pady=(16,0))
        from desktop_app import table
        listing=table(area,[("kind","작업 종류",110),("state","상태",90),("rev","판 번호",98),("mtime","판 파일 수정 (현지)",160)],7)
        for rev in a.history.get_children():
            kind,_,state = a.history.item(rev,"values")
            listing.insert("","end",iid=rev,values=(kind,state,rev[:8],aux.file_time(RUNS/a.job/(rev+".json"))))
            if rev==a.current_view:listing.selection_set(rev)
        def select(restore=False):
            if not listing.selection():return
            rev=listing.selection()[0]
            a.history.selection_set(rev)
            win.destroy()
            if restore:a.restore()
            else:a.view(rev)
        row = tk.Frame(win,bg=PANEL)
        row.pack(anchor="e",padx=16,pady=10)
        self.btn(row,"이 판으로 복원…",lambda:select(True)).pack(side="left",padx=5)
        self.btn(row,"선택한 판 보기",select).pack(side="left")
        listing.bind("<Return>",lambda e:select())
        listing.bind("<Double-1>",lambda e:select())
        finish_dialog(win,a.root)

    def save_dialog(self):
        a = self.app
        if a.blocked():
            return
        revision = a.current_view
        win = self.dialog("결과 저장")
        box = tk.Frame(win,bg=PANEL)
        box.pack(padx=17,pady=15,fill="both",expand=True)
        self.ui.label(box,"결과판  "+revision,13,color=MUTED).pack(anchor="w",pady=6)
        row = tk.Frame(box,bg=PANEL)
        row.pack(fill="x",pady=4)
        flags = {}
        has_text = bool(a.result["segments"])
        srt_ok = a.result.get("media_offset_ms",0) is not None
        for fmt in ("md","json","txt","srt"):
            enabled = fmt!="json" and has_text and (fmt!="srt" or srt_ok)
            selected = fmt=="json" or (enabled and fmt in a.state["effective_settings"]["export"])
            flag = flags[fmt] = tk.BooleanVar(win,value=selected)
            ttk.Checkbutton(row,text=fmt.upper(),style="Home.TCheckbutton",variable=flag,
                            state="normal" if enabled else "disabled").pack(side="left",padx=(0,6))
        hint = "JSON은 항상 보존합니다."
        if not has_text:
            hint = "전사된 발언이 없어 JSON만 저장합니다."
        elif not srt_ok:
            hint = "영상 시각 대응을 확인할 수 없어 SRT 저장을 보류합니다."
        self.ui.label(box,hint,13,color=MUTED).pack(anchor="w",pady=4)
        actions = tk.Frame(box,bg=PANEL)
        actions.pack(anchor="e",pady=(8,0))
        self.btn(actions,"결과 폴더 열기",a.open_folder).pack(side="left",padx=5)
        def export():
            formats = [k for k,v in flags.items() if k!="json" and v.get()]
            win.destroy()
            def saved(reply):
                files = {k:Path(v) for k,v in reply["files"].items() if k in ["json",*formats]}
                a.message.set("저장 완료  ·  "+" · ".join(k.upper() for k in files)+"  ·  "+str(files["json"].parent))
            a.call("export",dict(job_id=a.job,revision_id=revision,formats=formats),saved,"결과 저장 중")
        self.btn(actions,"저장",export).pack(side="left")
        finish_dialog(win,a.root)
