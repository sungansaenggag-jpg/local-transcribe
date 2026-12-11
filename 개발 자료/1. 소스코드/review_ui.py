"""Quality review layout and editable timecodes. Stored requests use integer milliseconds."""
import re
import tkinter as tk
from tkinter import ttk

import auxiliary_ui as aux
from home_art import PANEL, SURFACE, WHITE, MUTED, WARNING

def clock(ms):
    seconds, fraction = divmod(ms,1000)
    minutes, seconds = divmod(seconds,60)
    hours, minutes = divmod(minutes,60)
    return (f"{hours}:" if hours else "") + f"{minutes:02}:{seconds:02}.{fraction:03}"

def milliseconds(value):
    match = re.fullmatch(r"(?:(\d+):)?([0-5]\d):([0-5]\d)\.(\d{3})",value)
    if not match: return None
    h,m,s,ms=match.groups()
    return ((int(h or 0)*60+int(m))*60+int(s))*1000+int(ms)

def time_field(parent,app,raw):
    shown=tk.StringVar(parent,value=clock(int(raw.get())))
    entry=ttk.Entry(parent,textvariable=shown,width=12,style="Aux.TEntry",font=app.home.mono())
    updating=False
    def present(*_):
        nonlocal updating
        if updating: return
        updating=True
        try:
            value=raw.get()
            shown.set(clock(int(value)) if value.isdigit() else "")
        finally: updating=False
    def edit(*_):
        nonlocal updating
        if updating: return
        updating=True
        try:
            value=milliseconds(shown.get())
            raw.set("" if value is None else str(value))
            app.clear_mismatched_selection()
        finally: updating=False
    shown.trace_add("write",edit)
    raw.trace_add("write",present)
    entry.variable=shown
    return entry

class ReviewPane:
    def __init__(self,app,page,table,models):
        ui=app.home
        px=ui.px
        self.app=app
        self.details_open=False
        self.narrow=None
        page.rowconfigure(0,weight=1)
        page.columnconfigure(0,weight=1)
        view=self.view=tk.Canvas(page,bg=PANEL,highlightthickness=0,yscrollincrement=px(18))
        view.grid(row=0,column=0,sticky="nsew")
        scroll=ttk.Scrollbar(page,style="Desk.Vertical.TScrollbar",command=view.yview)
        scroll.grid(row=0,column=1,sticky="ns")
        view.configure(yscrollcommand=scroll.set)
        body=self.body=aux.frame(view,padding=(0,0,px(6),px(8)))
        window=view.create_window(0,0,anchor="nw",window=body)
        def fit(e):
            view.itemconfigure(window,width=e.width)
            self.arrange(e.width<px(790))
            if e.width<px(520):
                self.listen_row.pack_forget()
                self.times.pack(side="top",anchor="w")
                self.listen_row.pack(side="top",anchor="e")
            else:
                self.times.pack(side="left")
                self.listen_row.pack(side="right")
        def scrolled(first,last):
            scroll.set(first,last)
            if float(first)<=0 and float(last)>=1:scroll.grid_remove()
            else:scroll.grid()
        view.configure(yscrollcommand=scrolled)
        view.bind("<Configure>",fit)
        body.bind("<Configure>",lambda e:view.configure(scrollregion=(0,0,e.width,e.height)))
        def wheel(e):
            if not view.winfo_ismapped() or not str(e.widget).startswith(str(body)): return
            if isinstance(e.widget,(tk.Text,ttk.Treeview,ttk.Combobox)): return
            view.yview_scroll(-int(e.delta/120)*3,"units")
        app.root.bind("<MouseWheel>",wheel,add="+")
        def focus(e):
            if view.winfo_ismapped() and str(e.widget).startswith(str(body)):
                y=e.widget.winfo_rooty()-view.winfo_rooty()
                distance=min(y,0) if y<0 else max(0,y+e.widget.winfo_height()-view.winfo_height())
                if distance:view.yview_scroll((distance//px(18))+(1 if distance>0 else 0),"units")
        app.root.bind("<FocusIn>",focus,add="+")
        ui.label(body,"검토 구간",15,True).pack(anchor="w")
        app.regions=table(body,[("time","음원 구간",230),("reason","검토 이유",260)],3)
        app.regions.bind("<<TreeviewSelect>>",app.select_region)
        ui.label(body,"선택 구간   ·   최대 30초",14,True).pack(anchor="w",pady=(px(12),px(2)))
        row=aux.frame(body);row.pack(fill="x")
        times=self.times=aux.frame(row);times.pack(side="left")
        self.start_entry=time_field(times,app,app.a)
        self.end_entry=time_field(times,app,app.b)
        for title,entry in (("시작",self.start_entry),("끝",self.end_entry)):
            ui.label(times,title,13).pack(side="left",padx=(0,px(4)))
            entry.pack(side="left",padx=(0,px(8)),ipady=px(4))
        self.listen_row=aux.frame(row)
        self.listen_row.pack(side="right")
        self.listen_button=aux.button(self.listen_row,"원음 듣기",app.play)
        self.listen_button.pack(side="left")
        app.stop_button=aux.button(self.listen_row,"정지",app.stop_sound,state="disabled")
        app.stop_button.pack(side="left",padx=(px(5),0))
        self.range_hint=ui.label(body,size=13,color=WARNING,anchor="w")
        row=aux.frame(body);row.pack(fill="x",pady=(px(6),px(12)))
        self.model_row=row
        ui.label(row,"재전사 모델",13).pack(side="left",padx=(0,px(6)))
        app.retry_box=ui.combo(row,app.retry_model,models)
        app.retry_box.configure(width=9);app.retry_box.pack(side="left")
        self.retry_button=aux.button(row,"부분 재전사",app.retry)
        self.retry_button.pack(side="right")
        controls=aux.frame(body);controls.pack(fill="x",pady=(0,px(5)))
        ui.label(controls,"재전사 장치",13).pack(side="left",padx=(0,px(6)))
        device=ui.combo(controls,app.retry_device,("CPU","AMD","NVIDIA"))
        device.configure(width=9)
        device.pack(side="left")
        ttk.Checkbutton(controls,text="음성 감지",variable=app.vad,style="Home.TCheckbutton").pack(side="left",padx=px(6))
        self.device_hint=ui.label(body,size=13,color=WARNING,anchor="w",justify="left",wraplength=px(320))
        bar=self.candidate_row=aux.frame(body);bar.pack(fill="x",pady=(px(5),px(7)))
        ui.label(bar,"후보 비교",17,True).pack(side="left")
        app.candidate_key=tk.StringVar(page)
        app.candidate_box=ui.combo(bar,app.candidate_key,[])
        app.candidate_box.configure(width=22)
        app.candidate_box.pack(side="right")
        ui.label(bar,"저장된 후보",13,color=MUTED).pack(side="right",padx=px(6))
        app.candidate_box.bind("<<ComboboxSelected>>",lambda _:app.load_candidate())
        self.columns=aux.frame(body);self.columns.pack(fill="x")
        self.boxes=[]
        for title in ("기존 전사문","재전사 후보"):
            pane=tk.Frame(self.columns,bg=SURFACE,padx=px(12),pady=px(8))
            label=ui.label(pane,title,14,True);label.pack(anchor="w")
            text=self.reading(pane,3)
            self.boxes.append((pane,label,text))
        self.conditions=ui.label(body,size=13,color=MUTED,anchor="e")
        self.conditions.pack(fill="x",pady=(px(3),0))
        ui.label(body,"앞뒤 발언",14,True).pack(anchor="w",pady=(px(9),px(4)))
        self.context=self.reading(body,2)
        self.detail_button=aux.button(body,"검토 근거 및 실행 조건  ▾",self.toggle)
        self.detail_button.pack(anchor="w",pady=px(4))
        app.compare=aux.document(body,ui,5)
        app.compare.master.pack_forget()
        actions=aux.frame(page);actions.grid(row=1,column=0,columnspan=2,sticky="ew",pady=(px(5),0))
        app.apply_button=aux.button(actions,"선택 후보 반영…",app.apply,primary=True,state="disabled")
        app.apply_button.pack(side="right")
        self.reason=ui.label(actions,size=13,color=WARNING,anchor="w",justify="left")
        self.reason.pack(side="left",expand=True,fill="x")
        actions.bind("<Configure>",lambda e:self.reason.configure(wraplength=max(px(130),e.width-app.apply_button.winfo_reqwidth()-px(10))))
        self.arrange(False)

    def reading(self,parent,height):
        ui=self.app.home
        text=tk.Text(parent,bg=SURFACE,fg=WHITE,selectforeground=WHITE,selectbackground="#31537d",
                     wrap="word",borderwidth=0,highlightthickness=0,font=ui.font(15),width=1,height=height,
                     padx=ui.px(3),pady=ui.px(5),state="disabled")
        text.pack(fill="both",expand=True)
        return text

    def arrange(self,narrow):
        if self.narrow==narrow:return
        self.narrow=narrow
        for i,(pane,_,_) in enumerate(self.boxes):
            pane.grid(row=i if narrow else 0,column=0 if narrow else i,sticky="nsew",
                      padx=(self.app.home.px(8) if i and not narrow else 0,0),pady=(4 if narrow and i else 0,0))
        for col in range(2):
            self.columns.columnconfigure(col,weight=int(not narrow or col==0),uniform="" if narrow else "body")

    def toggle(self):
        self.details_open=not self.details_open
        self.detail_button.configure(text="검토 근거 및 실행 조건  "+("▴" if self.details_open else "▾"))
        if self.details_open:self.app.compare.master.pack(fill="both",expand=True)
        else:self.app.compare.master.pack_forget()
