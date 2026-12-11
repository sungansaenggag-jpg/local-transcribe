"""The stage 8.1 start screen uses the same settings and actions as Desktop."""
from pathlib import Path
from math import cos, radians, sin
import tkinter as tk
from tkinter import ttk

from home_art import PANEL, LINE, WHITE, MUTED, FOCUS, SURFACE, INPUT, load_art
from windows_chrome import finish_dialog
import auxiliary_ui as aux


def rounded(canvas, x, y, right, bottom, radius, **options):
    radius = min(radius, (right-x)/2, (bottom-y)/2)
    points = []
    for cx,cy,start in ((right-radius,y+radius,-90),(right-radius,bottom-radius,0),
                        (x+radius,bottom-radius,90),(x+radius,y+radius,180)):
        for angle in range(start,start+91,15):
            points.extend((cx+radius*cos(radians(angle)),cy+radius*sin(radians(angle))))
    return canvas.create_polygon(points, **options)


class Home(tk.Frame):
    def __init__(self, app, models, languages, speakers):
        super().__init__(app.root, bg=PANEL)
        self.app = app
        self.models, self.languages, self.speakers = models, languages, speakers
        self.scale = self.winfo_fpixels("1i") / 96
        self.images, self.art_scale = load_art(self, self.scale)
        self.setup_styles()
        self.canvas = tk.Canvas(self, bg=PANEL, highlightthickness=0, yscrollincrement=self.px(12))
        self.scroll = ttk.Scrollbar(self,orient="vertical",style="Desk.Vertical.TScrollbar",command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.canvas.pack(side="left", expand=True, fill="both")
        self.body = tk.Frame(self.canvas, bg=PANEL)
        self.window = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.columnconfigure(0, weight=1)
        self.build()
        self.canvas.bind("<Configure>", self.layout)
        self.body.bind("<Configure>", self.layout)
        app.root.bind("<MouseWheel>", self.wheel, add="+")
        app.root.bind("<FocusIn>", self.reveal_focus, add="+")
        app.file.trace_add("write", self.file_changed)
        self.last_state = None
        # Tk virtual selection and preset loads update their labels in the same event cycle.
        for var in (app.device,app.align_device,app.speakers_device,app.model):
            var.trace_add("write",lambda *_: self.after_idle(self.sync))

    def px(self, value):
        return max(1, round(value*self.scale))

    def font(self, size, bold=False):
        return ("맑은 고딕", -self.px(size), "bold" if bold else "normal")

    def setup_styles(self):
        style = ttk.Style(self)
        img = self.images
        style.element_create("Desk.trough","from","clam","Vertical.Scrollbar.trough")
        style.element_create("Desk.thumb","image",img["scroll"],("active",img["scroll_hot"]),
                             border=round(5*self.art_scale),sticky="ns")
        style.layout("Desk.Vertical.TScrollbar",[("Desk.trough",{"sticky":"ns","children":[
            ("Desk.thumb",{"unit":1,"sticky":"ns"})]})])
        style.configure("Desk.Vertical.TScrollbar",troughcolor=PANEL,bordercolor=PANEL,width=self.px(12))
        # Nine-slice images supply the border without replacing native ttk input behavior.
        style.element_create("Home.field", "image", img["field"], ("focus", img["field_focus"]),
                             border=round(6*self.art_scale),padding=(self.px(18),self.px(2),self.px(16),self.px(2)),
                             sticky="nsew")
        style.element_create("Home.downarrow", "image", img["chevron"])
        style.layout("Home.TCombobox", [("Home.field", {"sticky":"nsew","children":[
            ("Home.downarrow", {"side":"right","sticky":"e"}),
            ("Combobox.textarea", {"sticky":"nsew"})]})])
        style.configure("Home.TCombobox", background=PANEL, fieldbackground=INPUT,
                        foreground=WHITE, padding=(self.px(18),0,self.px(16),0))
        style.map("Home.TCombobox", fieldbackground=[("readonly",INPUT),("disabled",INPUT)],
                  foreground=[("disabled",MUTED),("readonly",WHITE)],
                  selectbackground=[("readonly",INPUT)],selectforeground=[("readonly",WHITE)])
        style.element_create("Home.primary", "image", img["primary"],
                             ("disabled",img["primary_dim"]), ("focus",img["primary_focus"]),
                             ("active",img["primary_hot"]), border=round(8*self.art_scale), sticky="nsew")
        style.element_create("Home.play", "image", img["play"])
        style.layout("Home.TButton",[("Home.primary",{"sticky":"nsew","children":[
            ("Button.padding",{"sticky":"","children":[("Home.play",{"side":"left","sticky":""}),
                                                      ("Button.label",{"side":"left"})]})]})])
        style.configure("Home.TButton",background=PANEL,foreground=WHITE,anchor="center",font=self.font(15,True))
        style.element_create("Home.action","image",img["action"],("focus",img["action_focus"]),
                             ("active",img["action_hot"]),border=round(8*self.art_scale),
                             padding=(self.px(10),self.px(6)),sticky="nsew")
        style.layout("Home.Action.TButton",[("Home.action",{"sticky":"nsew","children":[
            ("Button.label",{"sticky":""})]})])
        style.configure("Home.Action.TButton",background=PANEL,foreground=WHITE,width=-1,font=self.font(14))
        style.map("Home.Action.TButton",foreground=[("disabled",MUTED)])
        style.map("Home.TButton",foreground=[("disabled","#d1dcf4")])
        style.layout("Home.Flat.TButton",[("Button.label",{"sticky":"nsew"})])
        style.configure("Home.Flat.TButton",background=PANEL,foreground=WHITE,
                        font=self.font(15,True),anchor="center")
        style.map("Home.Flat.TButton", background=[("active",PANEL)],
                  foreground=[("focus",FOCUS),("disabled",MUTED)])
        style.element_create("Home.check", "image", img["empty"], ("disabled","selected",img["locked"]),
                             ("selected",img["check"]))
        style.layout("Home.TCheckbutton",[("Home.check",{"side":"left"}),("Checkbutton.padding",{
            "side":"left","children":[("Checkbutton.label",{"sticky":"w"})]})])
        style.configure("Home.TCheckbutton",background=PANEL,foreground=WHITE,
                        font=self.font(14),padding=(self.px(8),0))
        style.map("Home.TCheckbutton", background=[("active",PANEL)],foreground=[
            ("disabled",MUTED),("focus",FOCUS),("active",WHITE)])

        style.layout("Surface.TCheckbutton",style.layout("Home.TCheckbutton"))
        style.configure("Surface.TCheckbutton",background=SURFACE,foreground=WHITE,font=self.font(14),padding=(self.px(6),0))
        style.map("Surface.TCheckbutton",foreground=[("disabled",MUTED),("focus",FOCUS)])
        style.element_create("Home.switch","image",img["switch_off"],("selected",img["switch_on"]))
        style.layout("View.TCheckbutton",[("Home.switch",{"side":"right"}),("Checkbutton.label",{"side":"left"})])
        style.configure("View.TCheckbutton",background=PANEL,foreground=WHITE,font=self.font(13))
        style.map("View.TCheckbutton",foreground=[("focus",FOCUS)])
        style.element_create("Busy.trough","from","clam","Horizontal.Progressbar.trough")
        style.element_create("Busy.pbar","from","clam","Horizontal.Progressbar.pbar")
        style.layout("Busy.Horizontal.TProgressbar",[("Busy.trough",{"sticky":"ew","children":[
            ("Busy.pbar",{"side":"left","sticky":"ns"})]})])
        style.configure("Busy.Horizontal.TProgressbar",thickness=self.px(3),background=FOCUS,
                        troughcolor=SURFACE,bordercolor=SURFACE,lightcolor=FOCUS,darkcolor=FOCUS,borderwidth=0)

    def mono(self, size=14):
        return ("Consolas", -self.px(size))

    def label(self, parent, text="", size=14, bold=False, color=WHITE, **opts):
        return tk.Label(parent, text=text, font=self.font(size,bold), fg=color, bg=opts.pop("bg", parent.cget("bg") if isinstance(parent,(tk.Frame,tk.Canvas,tk.Toplevel)) else PANEL),
                        bd=0, padx=0, pady=0, **opts)

    def row(self, index, height):
        row = tk.Frame(self.body, bg=PANEL, height=self.px(height))
        row.grid(row=index, column=0, sticky="ew")
        row.pack_propagate(False)
        return row

    def rule(self, index):
        tk.Frame(self.body,bg=LINE,height=self.px(1)).grid(row=index,column=0,sticky="ew")

    def combo(self, parent, var, values):
        box = ttk.Combobox(parent,textvariable=var,values=list(values),state="readonly",
                           style="Home.TCombobox",font=self.font(13))
        # The popdown has its own native Tk listbox and does not inherit ttk colors.
        popdown = box.tk.call("ttk::combobox::PopdownWindow",str(box))
        box.tk.call(f"{popdown}.f.l","configure","-background",INPUT,"-foreground",WHITE,
                    "-selectbackground","#2563eb","-selectforeground",WHITE,"-font",self.font(13))
        return box

    def labeled_combo(self, index, title, var, values):
        row = self.row(index,52)
        self.label(row,title,13,True).place(x=0,rely=.5,anchor="w")
        box = self.combo(row,var,values)
        left = self.px(82)
        box.place(x=left,rely=.5,anchor="w",relwidth=1,width=-left,height=self.px(40))
        return box

    def build(self):
        a = self.app
        px = self.px
        head = self.row(0,54)
        self.label(head,"기본 전사",23,True).pack(side="left")
        self.menu = tk.Menu(self,tearoff=False,bg=INPUT,fg=WHITE,activebackground=FOCUS)
        self.menu.add_command(label="세부 설정·프리셋",command=a.settings_dialog)
        self.menu.add_command(label="실행 환경",command=self.show_environment)
        self.menu.add_command(label="작업·결과 화면 열기",command=a.show_result)
        self.gear = aux.button(head,"설정",self.open_menu)
        self.gear.pack(side="right")
        aux.button(head,"이전 작업",a.open_jobs).pack(side="right",padx=px(8))
        def heading(n,title):
            self.label(self.body,title,15,True).grid(row=n,column=0,sticky="w",pady=(px(20),px(9)))
        heading(1,"입력 파일")
        self.drop = tk.Canvas(self.body,bg=SURFACE,height=px(88),highlightthickness=0,bd=0,cursor="hand2")
        self.drop.grid(row=2,column=0,sticky="ew")
        folder=self.label(self.drop,image=self.images["folder"])
        folder.place(x=px(17),rely=.5,anchor="w")
        self.file_hint=self.label(self.drop,size=16,bold=True,anchor="w")
        self.file_hint.place(x=px(66),rely=.38,relwidth=1,width=-px(204),anchor="w")
        self.source_detail=self.label(self.drop,size=13,color=MUTED,anchor="w")
        self.source_detail.place(x=px(66),rely=.7,relwidth=1,width=-px(204),anchor="w")
        self.pick=aux.button(self.drop,"파일 선택",a.pick)
        self.pick.place(relx=1,x=-px(17),rely=.5,anchor="e")
        for widget in (folder,self.drop,self.file_hint,self.source_detail):
            widget.bind("<Button-1>",lambda _:a.pick())
        self.drop.bind("<Configure>",self.draw_drop)
        heading(3,"전사 설정")
        form=self.form=tk.Frame(self.body,bg=SURFACE,padx=px(14),pady=px(8))
        form.grid(row=4,column=0,sticky="ew")
        self.pairs=[]
        for label,var,values in (("전사 모델",a.model,self.models),("언어",a.language,self.languages),
                                ("시간 정렬",a.align,None),("화자 분리",a.speakers,self.speakers)):
            pair=tk.Frame(form,bg=SURFACE)
            self.label(pair,label,width=9,anchor="w").pack(side="left")
            if values is None:
                control=ttk.Checkbutton(pair,text="사용",variable=var,style="Surface.TCheckbutton")
            else:
                control=self.combo(pair,var,values)
                control.configure(width=11)
            control.pack(side="left",expand=True,fill="x")
            self.pairs.append((pair,control))
        self.model,self.language,self.align,self.speaker=[v for _,v in self.pairs]
        self.device_row=tk.Frame(form,bg=SURFACE)
        self.device_box=a.devices.home(self,self.device_row)
        self.narrow=None
        form.bind("<Configure>",self.arrange_form)
        self.track=self.labeled_combo(5,"원본 트랙",a.track,[])
        self.track.master.grid_remove()
        heading(6,"출력 형식")
        row=tk.Frame(self.body,bg=SURFACE,padx=px(14),pady=px(12))
        row.grid(row=7,column=0,sticky="ew")
        self.json=tk.BooleanVar(self,value=True)
        self.checks=[]
        for fmt in ("md","txt","srt"):
            check=ttk.Checkbutton(row,text=fmt.upper(),variable=a.formats[fmt],style="Surface.TCheckbutton")
            check.pack(side="left",padx=(0,px(14)))
            self.checks.append(check)
        self.label(row,"JSON  항상 저장",13,color=MUTED).pack(side="left",padx=px(6))
        bar=self.bar=tk.Frame(self.body,bg=SURFACE)
        bar.grid(row=8,column=0,sticky="ew",pady=(px(22),px(12)))
        bar.columnconfigure(0,weight=1)
        self.start=ttk.Button(bar,text="  전사 시작",style="Home.TButton",command=a.start)
        self.start.grid(row=0,column=0,columnspan=3,sticky="nsew",ipady=px(5))
        self.status=self.label(bar,textvariable=a.message,anchor="w",justify="left",wraplength=px(260))
        self.elapsed=self.label(bar,color=MUTED)
        self.elapsed.configure(font=self.mono())
        self.cancel=aux.button(bar,"작업 취소",a.cancel)
        self.activity=ttk.Progressbar(bar,mode="indeterminate",style="Busy.Horizontal.TProgressbar")
        foot=tk.Frame(self,bg=SURFACE,height=px(43),padx=px(28))
        foot.pack_propagate(False)
        foot.pack(side="bottom",fill="x",before=self.canvas)
        self.environment=self.label(foot,size=13,color=MUTED,compound="left")
        self.environment.pack(side="left")
        self.foot_note=self.label(foot,textvariable=a.message,size=13,color=MUTED,anchor="e",justify="right")
        self.foot_note.pack(side="right",fill="x",expand=True,padx=(px(12),0))
        foot.bind("<Configure>",lambda e:self.foot_note.configure(wraplength=max(px(110),e.width-px(175))))
        self.language.bind("<<ComboboxSelected>>",self.language_changed)
        self.file_changed()

    def arrange_form(self,event):
        narrow=event.width<self.px(615)
        if narrow==self.narrow: return
        self.narrow=narrow
        cols=1 if narrow else 2
        for i,(pair,_) in enumerate(self.pairs):
            pair.grid(row=i//cols,column=i%cols,sticky="ew",padx=self.px(5),pady=self.px(5))
        self.device_row.grid(row=(len(self.pairs)+cols-1)//cols,column=0,columnspan=cols,sticky="ew",padx=self.px(5),pady=self.px(5))
        for i in range(2):
            self.form.columnconfigure(i,weight=int(i<cols),uniform="options" if i<cols else "")

    def layout(self,event=None):
        w,h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if w<=1 or h<=1:
            return
        inset = self.px(28)
        self.canvas.itemconfigure(self.window,width=max(1,w-2*inset))
        self.canvas.coords(self.window,inset,self.px(10))
        total = self.body.winfo_reqheight()+self.px(20)
        self.canvas.configure(scrollregion=(0,0,w,total))
        if total>h:
            if not self.scroll.winfo_manager():
                self.scroll.pack(side="right",fill="y",before=self.canvas)
        else:
            self.scroll.pack_forget()
            self.canvas.yview_moveto(0)

    def draw_drop(self,event):
        self.drop.delete("edge")
        rounded(self.drop,1,1,event.width-1,event.height-1,self.px(9),
                fill="",outline="#515762",dash=(3,2),tags="edge")

    def wheel(self,event):
        if self.winfo_ismapped() and self.scroll.winfo_ismapped() and event.widget.winfo_toplevel()==self.app.root:
            self.canvas.yview_scroll(-int(event.delta/120)*3,"units")

    def reveal_focus(self,event):
        widget = event.widget
        if not self.scroll.winfo_ismapped() or not str(widget).startswith(str(self.body)+"."):
            return
        top = widget.winfo_rooty()-self.canvas.winfo_rooty()
        height = self.canvas.winfo_height()
        delta = min(0,top-self.px(5)) if top<0 else max(0,top+widget.winfo_height()-height+self.px(5))
        if delta:
            self.canvas.yview_scroll(round(delta/self.px(12)),"units")

    def open_menu(self):
        x = self.gear.winfo_rootx()
        y = self.gear.winfo_rooty()+self.gear.winfo_height()
        try:
            self.menu.tk_popup(x,y)
        finally:
            self.menu.grab_release()

    def show_environment(self):
        a = self.app
        win,body=aux.dialog(self,"로컬 실행 환경")
        inventory=aux.frame(body)
        inventory.pack(fill="x")
        details=aux.document(body,self,5)
        details.configure(width=54)
        status=self.label(body,"",13,color=MUTED,anchor="w",wraplength=self.px(440),justify="left")
        status.pack(fill="x",pady=4)
        def render(cap):
            for child in inventory.winfo_children():
                child.destroy()
            env=cap["environment"]
            self.label(inventory,f"{cap['device'].upper()} · Python {env['python']} · FFmpeg {env['versions']['ffmpeg']}",
                       13,color=MUTED).grid(row=0,columnspan=2,sticky="w",pady=(0,8))
            models=[(name,cap["models"][key]) for name,key in self.models.items()]
            align=[(name+" 시간 정렬",cap["optional_features"]["align"][key]) for name,key in self.languages.items()]
            for idx,(label,info) in enumerate(models+align+[("화자 분리",cap["optional_features"]["speakers"])]):
                reason=info.get("reason") or {}
                active=info["ready"]
                detail=reason.get("message","") if isinstance(reason,dict) else str(reason)
                row=1+2*idx
                self.label(inventory,label,14,anchor="w",width=17).grid(row=row,column=0,sticky="w",pady=2)
                self.label(inventory,"사용 가능" if active else "사용 불가",14,color="#69C89B" if active else "#F0B666").grid(row=row,column=1,sticky="w")
                if detail:self.label(inventory,detail,13,color=MUTED,wraplength=self.px(420),justify="left").grid(row=row+1,columnspan=2,sticky="w")
            details.configure(state="normal")
            details.delete("1.0","end")
            details.insert("end","설치 버전\n","label")
            details.tag_configure("version",font=self.mono(),tabs=(self.px(195),))
            details.insert("end","\n".join(f"{k}\t{v}" for k,v in env["versions"].items()),"version")
            problems=env["missing"]+env["version_mismatch"]+[p for items in env["model_missing"].values() for p in items]
            if problems:
                details.insert("end","\n확인할 파일 또는 버전\n","label")
                details.insert("end","\n".join(problems))
            details.configure(state="disabled")
        if a.cap:
            render(a.cap)
        else:
            status.configure(text="환경 정보를 불러오지 못했습니다. 진단을 실행하세요.")
        actions=aux.frame(body)
        actions.pack(fill="x")
        def diagnose():
            check.state(["disabled"])
            status.configure(text="설치 버전과 모델 파일 확인 중")
            def received(reply):
                if not win.winfo_exists(): return
                error=reply.get("error") or {}
                data=error.get("checks") or reply
                if "models" in data:
                    render(data)
                    a.update_inventory(data)
                elif error:
                    a.update_inventory(None)
                    for child in inventory.winfo_children(): child.destroy()
                    details.configure(state="normal")
                    details.delete("1.0","end")
                    details.insert("end",error.get("detail") or error.get("file") or error.get("message",""))
                    details.configure(state="disabled")
                status.configure(text=error.get("message") or "진단 완료 · 기본 전사 환경 사용 가능")
                check.state(["!disabled"])
            a.async_call("doctor",{},received)
        check=aux.button(actions,"환경 진단",diagnose)
        check.pack(side="left")
        aux.button(actions,"닫기",win.destroy).pack(side="right")
        finish_dialog(win,a.root)

    def file_changed(self,*args):
        path = self.app.file.get()
        selected = path and path!=self.app.empty_file_label
        self.file_hint.configure(text=Path(path).name if selected else "음성·영상 파일을 여기에 끌어 놓으세요")
        self.pick.configure(text="파일 변경" if selected else "파일 선택")
        media=self.app.media or {}
        detail="WAV · MP3 · M4A · MP4" if not selected else ""
        if selected and media.get("path")==path:
            track_id=self.app.tracks.get(self.app.track.get())
            source=next((t for t in media["tracks"] if t["track"]==track_id),None)
            if source:
                parts=[f"원본 트랙 {track_id}",source["codec"]]
                if source.get("sample_rate"): parts.append(f"{source['sample_rate']/1000:g} kHz")
                if source.get("channels"): parts.append(f"{source['channels']}채널")
                detail="  ·  ".join(parts)
        self.source_detail.configure(text=detail)

    def language_changed(self,event):
        cap = self.app.cap or {}
        if not cap.get("optional_features",{}).get("align",{}).get(
                self.languages.get(self.app.language.get()),{}).get("ready"):
            self.app.align.set(False)
        self.sync()

    def sync(self):
        a = self.app
        cap = a.cap or {}
        model = self.models.get(a.model.get())
        ready = cap.get("models",{}).get(model,{}).get("ready",False)
        opt = cap.get("optional_features",{})
        can_align = opt.get("align",{}).get(self.languages.get(a.language.get()),{}).get("ready",False)
        speakers = opt.get("speakers",{}).get("ready",False)
        idle = not a.busy and not a.processing
        models = tuple(label for label,key in self.models.items() if cap.get("models",{}).get(key,{}).get("ready"))
        if a.device.get()=="amd-rocm":
            models=tuple(name for name in models if self.models[name]=="turbo")
        reason = a.devices.validate(dict(model=model,align="word" if a.align.get() else "off",
                                         speakers=self.speakers.get(a.speakers.get(),"off"),**a.devices.settings()))
        multiple = bool(a.media and len(a.media["tracks"])>1)
        tracks = tuple(a.tracks) if multiple else ()
        enabled = bool(idle and ready and not reason and a.media and a.track.get())
        cancellable = bool(a.processing and a.state.get("attempt_id") and a.state.get("status")=="running")
        state = (idle, models, tracks, multiple, enabled, ready, can_align, speakers, bool(cap), a.busy,cancellable)
        if cancellable and a.started_at is not None:
            from time import monotonic
            seconds=int(monotonic()-a.started_at)
            value=f"{seconds//60:02}:{seconds%60:02}"
            if self.elapsed.cget("text")!=value:self.elapsed.configure(text=value)
        state += (a.track.get(), a.file.get(),bool(a.media),a.state.get("cancel_requested"),a.processing)
        from device_ui import ASR, NAMES
        backend=a.device.get()
        proof=a.devices.profile(ASR.get(backend,"")).get("models",{}).get(model,{})
        card=proof.get("card") if proof.get("state")=="passed_cached_inference" else None
        state += (reason,backend,card,a.align_device.get(),a.speakers_device.get())
        if state==self.last_state:
            return
        self.last_state = state
        self.file_changed()
        if cancellable:
            self.start.grid_remove()
            self.status.grid(row=0,column=0,sticky="ew",padx=self.px(12),pady=self.px(7))
            self.elapsed.grid(row=0,column=1)
            if a.started_at is None: self.elapsed.configure(text="")
            self.cancel.grid(row=0,column=2,padx=self.px(10),pady=self.px(5))
            self.cancel.state(["disabled" if a.state.get("cancel_requested") else "!disabled"])
            if not self.activity.winfo_manager():
                self.activity.grid(row=1,column=0,columnspan=3,sticky="ew")
                self.activity.start(140)
            self.foot_note.pack_forget()
        else:
            self.activity.stop()
            for widget in (self.status,self.elapsed,self.cancel,self.activity): widget.grid_remove()
            self.start.grid()
            self.foot_note.pack(side="right",fill="x",expand=True)
        self.model.configure(values=models)
        self.track.configure(values=tracks)
        if multiple:
            self.track.master.grid()
        else:
            self.track.master.grid_remove()
        self.speaker.configure(values=list(self.speakers) if speakers else ["끄기"])
        for widget,active in ((self.device_box,idle),(self.model,idle and models),(self.language,idle),
                              (self.track,idle),(self.speaker,idle and speakers)):
            widget.configure(state="readonly" if active else "disabled")
        for widget,active in [(self.pick,idle),(self.align,idle and can_align),(self.start,enabled),
                              *((check,idle) for check in self.checks)]:
            widget.state(["!disabled" if active else "disabled"])
        selected=card or NAMES.get(backend,backend)
        message = (" "+NAMES.get(backend,backend)+" · 확인 필요" if reason else
                   " 전사 · "+selected if ready else
                   " 로컬 환경 확인 중" if a.busy and not cap else " 실행 환경 확인 필요")
        self.foot_note.configure(textvariable="" if reason and idle else a.message)
        if reason and idle:
            self.foot_note.configure(text=reason)
        self.environment.configure(text=message,image=self.images["ready" if ready and not reason else "pending"])
