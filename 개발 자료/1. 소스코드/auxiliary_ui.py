"""Shared auxiliary controls built from the approved desktop palette and artwork."""
import tkinter as tk
from tkinter import ttk
from home_art import PANEL, WHITE, MUTED, LINE, FOCUS, SURFACE, INPUT, HOVER
from windows_chrome import finish_dialog, work_area


def configure(ui):
    s = ttk.Style(ui)
    s.configure("Aux.TFrame",background=PANEL)
    s.layout("Aux.Primary.TButton",[("Home.primary",{"sticky":"nswe","children":[("Button.label",{"sticky":""})]})])
    s.configure("Aux.Primary.TButton",font=ui.font(13,True),foreground=WHITE,background=PANEL,padding=(12,5),width=-1)
    s.map("Aux.Primary.TButton",foreground=[("disabled",MUTED)])
    s.configure("Aux.TLabel",background=PANEL,foreground=WHITE,font=ui.font(14))
    s.configure("Aux.TNotebook",background=PANEL,borderwidth=0,tabmargins=0)
    s.layout("Aux.TNotebook",[("Notebook.padding",{"sticky":"nswe"})])
    # Navigation lives in the workspace header. Keep Notebook's keyboard/page API.
    s.layout("Aux.TNotebook.Tab",[("Notebook.padding",{"sticky":""})])
    s.configure("Aux.TNotebook.Tab",padding=0)
    s.element_create("Aux.field","from","clam","Treeview.field")
    s.layout("Aux.Treeview",[("Aux.field",{"sticky":"nswe","children":[("Treeview.treearea",{"sticky":"nswe"})]})])
    s.configure("Aux.Treeview",background=SURFACE,fieldbackground=SURFACE,foreground=WHITE,
                rowheight=ui.px(32),bordercolor=LINE,lightcolor=LINE,darkcolor=LINE,font=ui.font(13))
    s.map("Aux.Treeview",background=[("selected","#31537d")],foreground=[("selected",WHITE)])
    s.element_create("Aux.heading","from","clam","Treeheading.cell")
    s.layout("Aux.Treeview.Heading",[("Aux.heading",{"sticky":"nswe","children":[
        ("Treeheading.padding",{"sticky":"nswe","children":[("Treeheading.text",{"sticky":"w"})]})]})])
    s.configure("Aux.Treeview.Heading",background=INPUT,foreground=MUTED,bordercolor=LINE,
                lightcolor=LINE,darkcolor=LINE,padding=(6,4),font=ui.font(12,True))
    s.layout("Aux.TEntry",[("Home.field",{"sticky":"nswe","children":[("Entry.textarea",{"sticky":"nswe"})]})])
    s.configure("Aux.TEntry",background=PANEL,foreground=WHITE,insertcolor=WHITE,fieldbackground=INPUT)


def frame(parent, **opts):
    return ttk.Frame(parent,style="Aux.TFrame",**opts)


def button(parent,text,command,primary=False,**opts):
    style="Aux.Primary.TButton" if primary else "Home.Action.TButton"
    return ttk.Button(parent,text=text,command=command,style=style,**opts)


def document(parent, ui, height):
    box = frame(parent)
    box.pack(fill="both",expand=True,pady=4)
    text = tk.Text(box,height=height,wrap="word",bg=SURFACE,fg=WHITE,bd=0,
                   highlightthickness=1,highlightbackground=SURFACE,highlightcolor=FOCUS,
                   selectbackground="#31537d",selectforeground=WHITE,padx=10,pady=4,font=ui.font(14),state="disabled")
    scroll=ttk.Scrollbar(box,style="Desk.Vertical.TScrollbar",command=text.yview)
    scroll.pack(side="right",fill="y")
    text.configure(yscrollcommand=scroll.set)
    text.pack(fill="both",expand=True)
    text.tag_configure("label",foreground=FOCUS,font=ui.font(12,True),spacing1=5)
    text.tag_configure("body",spacing3=4)
    return text


def dialog(ui,title):
    win=tk.Toplevel(ui.app.root,bg=PANEL)
    win.title(title)
    win.transient(ui.app.root)
    win.grab_set()
    win.bind("<Escape>",lambda _:win.destroy())
    view=tk.Canvas(win,bg=PANEL,highlightthickness=0,borderwidth=0,width=1,height=1)
    view.grid(row=0,column=0,sticky="nsew")
    win.rowconfigure(0,weight=1);win.columnconfigure(0,weight=1)
    body=frame(view,padding=ui.px(20))
    window=view.create_window(0,0,anchor="nw",window=body)
    bar=ttk.Scrollbar(win,style="Desk.Vertical.TScrollbar",command=view.yview)
    def scroll(first,last):
        bar.set(first,last)
        if float(first)>0 or float(last)<1: bar.grid(row=0,column=1,sticky="ns")
        else:bar.grid_remove()
    view.configure(yscrollcommand=scroll)
    def fit(event=None):
        left,top,right,bottom=work_area(ui.app.root)
        width=min(body.winfo_reqwidth(),right-left-ui.px(32))
        height=min(body.winfo_reqheight(),bottom-top-ui.px(54))
        view.configure(width=max(1,width),height=max(1,height))
        vw=max(1,view.winfo_width())
        view.itemconfigure(window,width=vw if vw>1 else width)
        view.configure(scrollregion=(0,0,vw,body.winfo_reqheight()))
    body.bind("<Configure>",fit)
    view.bind("<Configure>",fit)
    def reveal(event):
        if not bar.winfo_ismapped():return
        y=event.widget.winfo_rooty()-view.winfo_rooty()
        if y<0 or y+event.widget.winfo_height()>view.winfo_height():
            view.yview_moveto(max(0,event.widget.winfo_rooty()-body.winfo_rooty()-5)/max(1,body.winfo_height()))
    win.bind("<FocusIn>",reveal,add="+")
    win.bind("<MouseWheel>",lambda e:view.yview_scroll(-int(e.delta/120)*2,"units")
             if bar.winfo_ismapped() and not isinstance(e.widget,(tk.Text,ttk.Treeview,ttk.Combobox)) else None,add="+")
    return win,body


def confirm(ui,title,description,label,accept):
    win,body=dialog(ui,title)
    ui.label(body,description,14,justify="left",wraplength=ui.px(410)).pack(anchor="w",pady=(0,12))
    actions=frame(body)
    actions.pack(anchor="e")
    cancel=button(actions,"취소",win.destroy)
    cancel.pack(side="left",padx=(0,6))
    def selected():
        win.destroy()
        accept()
    button(actions,label,selected,primary=True).pack(side="left")
    finish_dialog(win,ui.app.root)
    cancel.focus_set()


def file_time(path):
    from datetime import datetime
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    except (OSError,ValueError,OverflowError):
        return "기록 없음"
