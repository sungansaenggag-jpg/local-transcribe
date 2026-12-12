"""Read a confirmed revision and its quality signals in one chronological document."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from home_art import LINE, MUTED, PANEL, WHITE, FOCUS, SURFACE, WARNING, INPUT, HOVER
from windows_chrome import finish_dialog
from audio_player import AudioPlayer
import auxiliary_ui as aux
from runtime import RUNS

PAGE_SIZE = 40
WARNINGS = {
    "speech_gap": ("전사 시각 공백", "음성은 감지됐지만 전사 시각이 비어 있습니다. 짧은 응답이나 본문 누락, 시각 차이를 확인하세요."),
    "weak_audio_support": ("음성 근거 부족", "이 발언과 겹치는 음성 감지 구간이 짧습니다."),
    "text_repetition": ("반복 발언 확인", "비슷한 표현이 반복됩니다. 원음에서 실제 반복인지 확인하세요."),
    "unusual_timing": ("시간 정렬", "단어 시각과 발언 경계를 확인하세요. 본문은 정확할 수도 있습니다."),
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


def warning_rows(segments, regions):
    """Attach to the preceding utterance without changing the region index or bounds."""
    rows = [[] for _ in segments]
    current = 0
    for kind, index in timeline(segments, regions):
        if kind == "segment":
            current = index
        elif rows:
            rows[current].append(index)
    # Bound page size even when there is only speech evidence and no transcript.
    return rows or [[i] for i in range(len(regions))]


def reasons(region):
    return list(dict.fromkeys(signal["reason"] for signal in region["signals"]))


def evidence(region):
    details = []
    for signal in region["signals"]:
        kind = signal.get("detail")
        if kind == "long_unit":
            text = f"한 단어에 {(signal['end_ms']-signal['start_ms'])/1000:.3f}초가 배정됐습니다."
        elif kind == "low_overlap":
            text = f"감지된 음성과 겹치는 비율이 {signal['audio_fraction']:.1%}입니다."
        elif kind == "speech_without_text_time":
            text = {"pyannote_vad":"음성 감지 구간", "community1":"화자 발언 구간"}.get(signal.get("source"))
        else:
            text = {"uncertain_unit":"시각 근거가 불확실합니다.",
                    "invalid_or_overlapping_unit":"시각이 뒤집히거나 겹칩니다.",
                    "character_run":"같은 글자가 반복됩니다.",
                    "phrase_run":"같은 구절이 반복됩니다.",
                    "adjacent_similar":"앞 발언과 문장이 유사합니다."}.get(kind)
        if text and text not in details:
            details.append(text)
    details.extend(WARNINGS.get(key,(key,key))[1] for key in reasons(region))
    return "  ·  ".join(details)


def context_span(region, duration):
    return dict(start_ms=max(0,region["start_ms"]-2000),
                end_ms=min(duration,region["end_ms"]+2000))


def speaker_name(segment):
    if "speaker" not in segment:
        return "화자 정보 없음"
    tags = dict.fromkeys(u.get("speaker") for u in segment.get("units",[]) if "speaker" in u)
    if not tags:
        tags = {segment["speaker"]:None}
    return " / ".join("화자 "+tag[8:] if tag and tag.startswith("SPEAKER_") else tag or "화자 미상"
                      for tag in tags)


class ReviewStrip(tk.Frame):
    """One issue per row, with stable time and action columns across a page."""
    def __init__(self,reader,index):
        region = reader.app.issues[index]
        gap = reader.gap_label(index)
        super().__init__(reader.text,bg="#1B1C20" if gap else "#27241F")
        self.px = reader.px
        self.width = 0
        label = gap or " · ".join(WARNINGS.get(k,(k,k))[0] for k in reasons(region))
        self.kind = reader.ui.label(self,label,13,True,color="#C0C7D1" if gap else WARNING,
                                    anchor="w",justify="left")
        self.time = reader.ui.label(self,timestamp(region["start_ms"]),color="#D0D5DF")
        self.time.configure(font=reader.ui.mono(13))
        def action(label,command):
            border = tk.Frame(self,bg="#515762")
            btn = reader.flat(border,label,command,small=True)
            btn.configure(bg=INPUT,font=reader.ui.font(13),highlightthickness=0)
            btn.pack(fill="both",expand=True,padx=1,pady=1)
            btn.bind("<FocusIn>",lambda _:(border.configure(bg=FOCUS),reader.text.see(str(self))))
            btn.bind("<FocusOut>",lambda _:border.configure(bg="#515762"))
            btn.bind("<MouseWheel>",reader.scroll_warning)
            return btn
        self.listen = action("▶ 구간 듣기",lambda:reader.interval_action(region,True))
        self.detail = action("상세",lambda:reader.toggle_issue(index))
        if not gap:
            tk.Frame(self,bg=WARNING).place(x=0,y=0,width=self.px(3),relheight=1)
        for widget in (self,*self.winfo_children()):
            widget.bind("<MouseWheel>",reader.scroll_warning)
        self.fit(reader.text.winfo_width())

    def select(self,active):
        self.detail.configure(text="접기" if active else "상세",
                              bg="#283B59" if active else INPUT, fg="#C0D9FF" if active else WHITE)

    def fit(self,width):
        px = self.px
        width = max(px(250),width-2*px(15)-2)
        if width==self.width:
            return
        self.width = width
        tight = width<px(420)
        listen_width = px(57 if tight else 96)
        self.listen.configure(text="듣기" if tight else "▶ 구간 듣기")
        left = px(12)
        detail_x = width-px(60)
        play_x = detail_x-px(6)-listen_width
        time_x = min(px(166),play_x-px(98))
        self.kind.configure(wraplength=time_x-left-px(6))
        height = max(px(38), self.kind.winfo_reqheight()+px(10))
        self.configure(width=width,height=height)
        self.kind.place(x=left,rely=.5,anchor="w",width=time_x-left-px(6))
        self.time.place(x=time_x,rely=.5,anchor="w")
        self.listen.master.place(x=play_x,rely=.5,anchor="w",width=listen_width,height=px(26))
        self.detail.master.place(x=detail_x,rely=.5,anchor="w",width=px(52),height=px(26))


class ResultScreen(tk.Frame):
    def __init__(self,app):
        super().__init__(app.root,bg=PANEL)
        self.app = app
        self.ui = app.home
        self.px = self.ui.px
        self.version = ""
        self.review = False
        self.active = None
        self.shown = []
        self.controls = {}
        self.strips = {}
        self.rendered_selection = None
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
        self.filename.pack(side="right",expand=True,fill="x",padx=(self.px(8),self.px(10)))
        info = tk.Frame(self,bg=PANEL)
        info.grid(row=1,column=0,sticky="ew",padx=inset)
        tk.Frame(info,bg=LINE,height=1).pack(fill="x")
        self.player = AudioPlayer(info,app)
        self.player.configure(padx=self.px(14),pady=self.px(10))
        self.player.pack(fill="x",pady=self.px(7))
        tk.Frame(info,bg=LINE,height=1).pack(fill="x")
        stats = tk.Frame(info,bg=PANEL)
        stats.pack(fill="x",pady=self.px(7))
        stats.columnconfigure(1,weight=1)
        self.heading = self.ui.label(stats,"전사문",16,True)
        self.heading.grid(row=0,column=0,sticky="w",padx=(0,self.px(12)))
        self.meta = self.ui.label(stats,size=13,color=MUTED,anchor="w")
        self.warnings = tk.BooleanVar(self,value=True)
        self.warning_switch = ttk.Checkbutton(stats,text="경고 표시",variable=self.warnings,
                                              style="View.TCheckbutton",command=self.filter_warnings)
        self.tabs = []
        switch = tk.Frame(stats,bg="#111216",padx=self.px(3),pady=self.px(4),
                          highlightthickness=1,highlightbackground=LINE)
        switch.grid(row=0,column=3)
        for mode, label in enumerate(("읽기", "품질 검토")):
            tab = self.flat(switch,label,lambda m=mode:self.set_mode(bool(m)))
            tab.configure(pady=self.px(3))
            tab.pack(side="left")
            self.tabs.append(tab)
        self.stats = stats
        stats.bind("<Configure>",self.layout_stats)
        self.filters = tk.Frame(stats,bg=PANEL)
        self.filter_name = tk.StringVar(self)
        self.filter_box = self.ui.combo(self.filters,self.filter_name,[])
        self.filter_box.configure(width=14)
        self.filter_box.pack(side="left")
        self.filter_box.bind("<<ComboboxSelected>>",lambda _:self.filter_warnings())
        self.counter = self.ui.label(self.filters,size=13,color=MUTED)
        self.counter.pack(side="left",padx=self.px(8))
        self.next = self.flat(self.filters,"다음 ›",lambda:self.navigate(1))
        self.previous = self.flat(self.filters,"‹ 이전",lambda:self.navigate(-1))
        for btn in (self.next,self.previous):
            btn.pack(side="right")
        self.position = self.ui.label(self.filters,size=13,color=FOCUS)
        self.position.pack(side="right",padx=self.px(3))
        def fit_nav(event):
            tight = event.width < self.px(490)
            self.filter_box.configure(width=11 if tight else 14)
            self.previous.configure(text="‹" if tight else "‹ 이전")
            self.next.configure(text="›" if tight else "다음 ›")
        self.filters.bind("<Configure>",fit_nav)
        self.rule = tk.Frame(info,bg=LINE,height=1)
        self.rule.pack(fill="x")
        area = tk.Frame(self,bg=SURFACE,pady=self.px(7))
        area.grid(row=2,column=0,sticky="nsew",padx=inset,pady=(self.px(8),0))
        self.text = tk.Text(area,bg=SURFACE,fg=WHITE,bd=0,highlightthickness=0,wrap="word",
                            padx=self.px(15),pady=0,font=self.ui.font(16),selectbackground="#265cae",
                            selectforeground="white",undo=False,cursor="xterm",takefocus=True)
        self.scroll = ttk.Scrollbar(area,orient="vertical",style="Desk.Vertical.TScrollbar",command=self.text.yview)
        self.text.configure(yscrollcommand=self.scroll_position)
        self.text.pack(side="left",fill="both",expand=True)
        self.text.bind("<Configure>",self.resize_strips)
        self.edge_masks = [tk.Frame(area,bg=SURFACE) for _ in range(2)]
        for mask in self.edge_masks:
            mask.bind("<MouseWheel>",self.scroll_warning)
        self.text.tag_configure("time",font=self.ui.mono(),foreground="#B8C5D9",spacing1=self.px(16))
        self.text.tag_configure("speaker",font=self.ui.font(13,True),foreground="#E4E4E7")
        for tag,color in (("voice0","#60A5FA"),("voice1","#34D399"),("other","#9CA3AF")):
            self.text.tag_configure(tag,foreground=color,font=self.ui.font(12))
        self.text.tag_configure("speech",font=self.ui.font(16),spacing2=self.px(4),spacing1=self.px(4),spacing3=self.px(8))
        self.text.tag_configure("block_end",spacing3=self.px(16))
        self.text.tag_configure("divider",font=("Consolas",-1),background=INPUT)
        self.text.tag_configure("bridge",spacing1=self.px(12))
        self.text.tag_configure("detail",font=self.ui.font(13),foreground=WHITE,background=INPUT,
                                lmargin1=self.px(10),lmargin2=self.px(10),rmargin=self.px(8),
                                spacing1=self.px(6),spacing2=self.px(3),spacing3=self.px(6))
        self.text.tag_configure("hint",font=self.ui.mono(13),foreground=MUTED)
        self.text.tag_configure("reason",font=self.ui.font(13,True),foreground=WARNING)
        self.text.tag_bind("speech","<Button-1>",self.select_at_cursor)
        self.text.tag_bind("speech","<Double-Button-1>",lambda e:self.select_at_cursor(e,listen=True))
        footer = tk.Frame(self,bg=PANEL)
        footer.grid(row=3,column=0,sticky="ew",padx=inset,pady=(self.px(7),self.px(13)))
        tk.Frame(footer,height=1,bg=LINE).pack(fill="x")
        status = tk.Frame(footer,bg=PANEL)
        status.pack(fill="x")
        self.pager = tk.Frame(status,bg=PANEL)
        self.btn(self.pager,"이전 쪽",lambda:self.render_page(self.page-1)).pack(side="left")
        self.page_label = self.ui.label(self.pager,size=13,color=MUTED)
        self.page_label.pack(side="left",padx=self.px(10))
        self.btn(self.pager,"다음 쪽",lambda:self.render_page(self.page+1)).pack(side="left")
        self.note = self.ui.label(status,textvariable=app.message,size=13,color=MUTED,anchor="w",
                                  justify="left",wraplength=self.px(670))
        self.note.pack(side="left",fill="x",expand=True,pady=self.px(5))
        self.note.bind("<Configure>",lambda e:self.note.configure(wraplength=max(self.px(100),e.width)))
        actions = tk.Frame(footer,bg=PANEL)
        actions.pack(fill="x")
        left=tk.Frame(actions,bg=PANEL)
        right=tk.Frame(actions,bg=PANEL)
        def actions_width(event=None):
            narrow=actions.winfo_width()<left.winfo_reqwidth()+right.winfo_reqwidth()+self.px(5)
            left.grid(row=0,column=0,sticky="w")
            right.grid(row=int(narrow),column=0 if narrow else 1,sticky="e",pady=(self.px(4) if narrow else 0,0))
        actions.columnconfigure(0,weight=1)
        actions.bind("<Configure>",actions_width)
        self.arrange_actions = actions_width
        self.btn(header,"실행 장치",self.execution_dialog).pack(side="right",before=self.filename,padx=(0,self.px(4)))
        self.btn(left,"재전사 및 비교",lambda:self.advanced(1)).pack(side="left",padx=self.px(4))
        self.cpu_button=self.btn(left,"CPU로 재시도…",app.cpu_recovery)
        self.log_button=self.btn(left,"오류 로그 열기",app.open_error_log)
        self.resume_button = self.btn(left,"이어서 실행",app.resume)
        ttk.Button(right,text="결과 저장",command=self.save_dialog,style="Aux.Primary.TButton").pack(side="right")
        self.btn(right,"변경 이력",self.history_dialog).pack(side="right",padx=self.px(6))

        def fit_height(event):
            compact = event.height < self.px(560)
            header.grid_configure(pady=self.px(3) if compact else (inset,self.px(12)))
            footer.grid_configure(pady=self.px(2) if compact else (self.px(7),self.px(13)))
            self.player.configure(pady=self.px(2 if compact else 10))
            self.player.pack_configure(pady=self.px(2 if compact else 7))
            self.player.canvas.configure(height=self.px(22 if compact else 44))
            stats.pack_configure(pady=self.px(2 if compact else 7))
            self.note.pack_configure(pady=self.px(1 if compact else 5))
            prev,_,nxt = self.pager.winfo_children()
            for control in (prev,nxt):
                control.configure(style="Home.Flat.TButton" if compact else "Home.Action.TButton",width=-1)
        self.bind("<Configure>",fit_height)

    def btn(self,parent,label,command):
        return ttk.Button(parent,text=label,command=command,style="Home.Action.TButton")

    def flat(self,parent,label,command,*,color=WHITE,small=False):
        btn = tk.Button(parent,text=label,command=command,bg=parent.cget("bg"),
                        fg=color,activeforeground=WHITE,activebackground=HOVER,
                        font=self.ui.font(13,True),cursor="hand2",relief="flat",bd=0,
                        disabledforeground=MUTED,highlightthickness=1,highlightcolor=FOCUS,
                        highlightbackground=parent.cget("bg"),padx=self.px(5 if small else 9),
                        pady=0 if small else self.px(5))
        btn.bind("<Return>",lambda _:btn.invoke())
        return btn

    def scroll_position(self,first,last):
        if float(first)>0 or float(last)<1:
            if not self.scroll.winfo_manager():
                self.scroll.pack(side="right",fill="y",before=self.text)
        else:
            self.scroll.pack_forget()
        self.scroll.set(first,last)
        self.mask_partial_lines()

    def mask_partial_lines(self):
        # A fractional scrollbar position may intersect a glyph or an embedded action.
        t = self.text
        height = t.winfo_height()
        for top,mask in zip((True,False),self.edge_masks):
            start = t.index(f"@0,{0 if top else height-1} display linestart")
            line = t.dlineinfo(start)
            size = 0
            if line:
                y,h = line[1],line[3]
                if top and y<0:
                    size = y+h
                elif not top and y+h>=height:
                    # dlineinfo clips the last line to the viewport in Windows Tk.
                    full = t.count(start,f"{start} +1 display lines","ypixels")
                    if full and full[0]>h:
                        size = height-y
            if 0<size<height//2:
                mask.place(in_=t,x=0,y=0 if top else height-size,relwidth=1,height=size)
                mask.lift()
            else:
                mask.place_forget()

    def resize_strips(self,event):
        for strip in self.strips.values():
            strip.fit(event.width)
        self.mask_partial_lines()

    def present(self):
        a = self.app
        self.player.load(a.state,a.result)
        self.filename.configure(text=Path(a.state["source"]["path"]).name)
        version = "현재 판" if a.current_view==a.state["revision_id"] else "이전 판"
        lang = a.result.get("applied_language")
        language = {"ko":"한국어","en":"영어","ja":"일본어"}.get(lang,lang or "언어 미상")
        segments = a.result["segments"]
        self.version = version
        self.meta.configure(text=f"{language}   ·   발언 {len(segments)}개   ·   검토 후보 {len(a.issues)}곳   ·   {version}")
        if a.state["status"] in ("partial","cancelled","interrupted","failed"):
            self.resume_button.pack(side="left")
        else:
            self.resume_button.pack_forget()
        if a.cpu_recovery_stages():self.cpu_button.pack(side="left")
        else:self.cpu_button.pack_forget()
        if a.state.get("error") and a.log_path():self.log_button.pack(side="left")
        else:self.log_button.pack_forget()
        self.update_idletasks()
        self.arrange_actions()
        self.entries = warning_rows(segments,a.issues)
        self.owner = {i:row for row,indices in enumerate(self.entries) for i in indices}
        kinds = dict.fromkeys(key for region in a.issues for key in reasons(region))
        self.types = [None,*kinds]
        self.filter_box.configure(values=["전체 유형",*(WARNINGS.get(k,(k,k))[0] for k in kinds)])
        self.filter_box.current(0)
        self.page = 0
        self.set_mode(False,reset=True)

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

    def layout_stats(self,event=None):
        narrow = self.stats.winfo_width()<self.px(690)
        self.heading.configure(text=self.version if self.review else "전사문")
        if self.review:
            self.meta.grid_remove()
            self.warning_switch.grid_remove()
            self.filters.grid(row=int(narrow),column=0 if narrow else 1,
                              columnspan=4 if narrow else 2,sticky="ew",padx=(0,self.px(6)))
        else:
            self.filters.grid_remove()
            self.meta.grid(row=int(narrow),column=0 if narrow else 1,
                           columnspan=4 if narrow else 1,sticky="w")
            self.warning_switch.grid(row=0,column=2,padx=self.px(6))

    def set_mode(self,review,reset=False):
        if self.review == review and not reset:
            return
        self.review = review
        for mode,tab in enumerate(self.tabs):
            selected = mode == review
            tab.configure(bg="#283B59" if selected else "#111216",fg="#C0D9FF" if selected else MUTED,
                          highlightbackground="#41699F" if selected else "#111216")
        self.layout_stats()
        self.filter_warnings(reset=reset)

    def filter_warnings(self,reset=False):
        anchor = None if reset else self.anchor()
        kind = self.types[self.filter_box.current()] if self.review else None
        self.shown = [i for i,r in enumerate(self.app.issues)
                      if (self.review or self.warnings.get()) and (kind is None or kind in reasons(r))]
        self.visible_ids = set(self.shown)
        self.counter.configure(text=f"표시 {len(self.shown)} / {len(self.app.issues)}")
        for btn in (self.previous,self.next):
            btn.configure(state="normal" if self.shown else "disabled")
        self.player.draw_markers()
        self.render_page(self.page,anchor=anchor)

    def anchor(self):
        # Keep a character within a wrapped utterance, not a fraction of the scrollbar.
        if not self.entries:
            return None
        top = self.text.index("@0,0")
        row = self.page*PAGE_SIZE
        for i in self.page_rows():
            if self.text.compare(f"row{i}",">",top):
                break
            row = i
        if f"seg{row}" in self.text.tag_names(top):
            mark = f"speech{row}"
            return mark,int(self.text.tk.call(self.text,"count","-chars",mark,top))
        return f"row{row}",0

    def page_rows(self):
        first = self.page*PAGE_SIZE
        return range(first,min(first+PAGE_SIZE,len(self.entries)))

    def navigate(self,direction):
        if not self.shown:
            return
        if self.active in self.visible_ids and any(self.text.dlineinfo(mark) for mark in
                                                  (f"issue{self.active}","explanation","actions")):
            index = self.shown[(self.shown.index(self.active)+direction)%len(self.shown)]
        else:
            top = self.text.index("@0,0")
            def before(i):
                page = self.owner[i]//PAGE_SIZE
                return page<self.page or (page==self.page and self.text.compare(f"issue{i}","<",top))
            start = next((n for n,i in enumerate(self.shown) if not before(i)),len(self.shown))
            index = self.shown[(start if direction>0 else start-1)%len(self.shown)]
        self.render_page(self.owner[index]//PAGE_SIZE,index)

    def toggle_issue(self,index):
        self.render_page(self.page,None if self.active==index else index,self.anchor())

    def render_page(self,page,active=None,anchor=None):
        total = max(1,(len(self.entries)+PAGE_SIZE-1)//PAGE_SIZE)
        if not 0<=page<total:
            return
        # Reuse the current page's controls only while the same issue objects are shown.
        reuse = self.review and self.page==page and self.rendered_selection is self.visible_ids
        self.rendered_selection = self.visible_ids
        self.page = page
        self.active = active
        self.position.configure(text="" if active is None else f"{self.shown.index(active)+1}번째")
        t = self.text
        t.configure(state="normal")
        if reuse:
            for strip in self.strips.values():
                t.window_configure(str(strip),window="")
        else:
            self.strips.clear()
        retained = set(self.strips.values())
        for widget in t.winfo_children():
            if widget not in retained:
                widget.destroy()
        self.controls.clear()
        for tag in t.tag_names():
            if tag.startswith("seg") and tag[3:].isdigit():
                t.tag_delete(tag)
        for name in t.mark_names():
            if name not in ("insert","current"):
                t.mark_unset(name)
        t.delete("1.0","end")
        segments = self.app.result["segments"]
        if not segments:
            t.insert("end","전사된 발언이 없습니다.\n","time")
        for i in self.page_rows():
            if i != self.page*PAGE_SIZE:
                self.divider()
            self.mark(f"row{i}")
            indices = [j for j in self.entries[i] if j in self.visible_ids]
            if segments:
                seg = segments[i]
                times = timestamp(seg["start_ms"])+" – "+timestamp(seg["end_ms"])
                t.insert("end",times,"time")
                name = speaker_name(seg)
                dot = {"화자 00":"voice0", "화자 01":"voice1"}.get(name,"other")
                t.insert("end","   ● ",dot)
                t.insert("end",name+"  ","speaker")
                if not self.review and indices:
                    self.badge(indices)
                t.insert("end","\n","speaker")
                self.mark(f"speech{i}")
                t.insert("end",seg["text"]+"\n",("speech",f"seg{i}"))
            in_gap = False
            for j in indices:
                if self.review or not segments:
                    gap = bool(self.gap_label(j))
                    if segments and gap != in_gap:
                        self.divider()
                    self.marker(j,bridge=gap and not in_gap)
                    in_gap = gap
                if active==j:
                    self.details(j)
        t.configure(state="disabled")
        if total>1:
            self.pager.pack(side="right",before=self.note,pady=self.px(2))
            self.page_label.configure(text=f"{page+1} / {total}")
            prev,_,nxt=self.pager.winfo_children()
            prev.state(["disabled" if page==0 else "!disabled"])
            nxt.state(["disabled" if page+1==total else "!disabled"])
        else:
            self.pager.pack_forget()
        t.update_idletasks()
        if anchor:
            mark,offset = anchor
            t.yview(f"{mark}+{offset}c")
        else:
            t.yview_moveto(0)
        if active is not None:
            t.see("actions")
            t.update_idletasks()
            # On a long utterance the icon can be a viewport away from the explanation.
            # Do not scroll back to the icon and hide the expanded panel again.
            first = f"issue{active}" if self.review else "explanation"
            if not t.dlineinfo(first):
                t.yview(first)

    def divider(self):
        # Keep the rule after the whole group, including any expanded actions.
        self.text.tag_add("block_end","end-2c linestart","end-1c")
        self.text.insert("end","\n","divider")

    def mark(self,name):
        self.text.mark_set(name,"end-1c")
        self.text.mark_gravity(name,"left")

    def embed(self,btn):
        self.text.window_create("end",window=btn,align="center",padx=self.px(2))
        btn.bind("<MouseWheel>",self.scroll_warning)
        btn.bind("<FocusIn>",lambda e:self.text.see(str(btn)))

    def gap_label(self,index):
        region = self.app.issues[index]
        segments = self.app.result["segments"]
        if not segments or reasons(region)!=["speech_gap"]:
            return None
        row = self.owner[index]
        if row==0 and region["end_ms"]<=segments[0]["start_ms"]:
            return "첫 발언 전 공백"
        if region["start_ms"]<segments[row]["end_ms"]:
            return None
        if row+1==len(segments):
            return "마지막 발언 뒤 공백"
        if region["end_ms"]<=segments[row+1]["start_ms"]:
            return "발언 사이 공백"
        return None

    def badge(self,indices):
        def open_badge():
            if len(indices)==1:
                self.toggle_issue(indices[0])
            else:
                # A remembered filter must never hide part of the selected group.
                self.filter_box.current(0)
                self.set_mode(True)
                self.text.yview(f"row{self.owner[indices[0]]}")
                self.text.see(f"issue{indices[0]}")
        label = "⚠" if len(indices)==1 else f"⚠ {len(indices)}"
        btn = self.flat(self.text,label,open_badge,color=WARNING,small=True)
        btn.configure(bg="#382E20",highlightbackground="#594326")
        for index in indices:
            self.mark(f"issue{index}")
            self.controls[index] = btn
        self.embed(btn)

    def marker(self,index,bridge=False):
        self.mark(f"issue{index}")
        if index not in self.strips:
            self.strips[index] = ReviewStrip(self,index)
        strip = self.strips[index]
        strip.select(self.active==index)
        self.controls[index] = strip.detail
        self.text.window_create("end",window=strip,align="center",pady=self.px(2))
        self.text.insert("end","\n","hint")
        if bridge:
            self.text.tag_add("bridge",f"issue{index}","end-1c")

    def details(self,index):
        region = self.app.issues[index]
        span = timestamp(region["start_ms"])+" – "+timestamp(region["end_ms"])
        title = " · ".join(WARNINGS.get(k,(k,k))[0] for k in reasons(region))
        if gap := self.gap_label(index):
            title += " · "+gap
        t = self.text
        self.mark("explanation")
        heading = f"#{index+1}   {span}" if self.review else f"#{index+1}   {span}   ·   {title}"
        t.insert("end",heading+"\n",("detail","reason"))
        t.insert("end",evidence(region)+"\n","detail")
        self.mark("actions")
        if index not in self.strips:
            self.embed(self.btn(t,"원음 듣기",lambda:self.interval_action(region,True)))
        self.embed(self.btn(t,"앞뒤 2초 포함",lambda:self.play_context(region)))
        self.embed(self.btn(t,"부분 재전사…",lambda:self.retry_issue(index)))
        t.insert("end","\n","hint")

    def play_context(self,region):
        span = context_span(region,self.app.result["duration_ms"])
        if self.player.mode=="legacy":
            if span["end_ms"]-span["start_ms"]>30000:
                self.app.message.set("이전 작업은 앞뒤 시간을 포함해 최대 30초까지 들을 수 있습니다.")
                return
            self.interval_action(span,True)
        elif not self.app.blocked():
            self.player.listen(span)

    def retry_issue(self,index):
        if not self.app.blocked():
            self.interval_action(self.app.issues[index],False)
            self.app.regions.selection_set(str(index))
            self.app.regions.see(str(index))

    def scroll_warning(self,event):
        if event.delta:
            steps = max(1,abs(event.delta)//120)
            self.text.yview_scroll((-3 if event.delta>0 else 3)*steps,"units")
        return "break"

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
