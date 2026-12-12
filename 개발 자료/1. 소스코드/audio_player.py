"""Result-screen transport. Tk schedules observations, never the playback clock."""
import threading
import tkinter as tk
from tkinter import ttk
import wave

from home_art import FOCUS, LINE, MUTED, SURFACE, WARNING
from playback_media import inspect_media
from wave_output import Output


def clock_text(frame):
    ms = frame // 16
    minutes, seconds = divmod(ms // 1000, 60)
    hours, minutes = divmod(minutes, 60)
    return (f"{hours}:" if hours else "") + f"{minutes:02}:{seconds:02}.{ms % 1000:03}"


class AudioPlayer(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=SURFACE)
        self.app = app
        ui = app.home
        self.media = self.device = self.timer = self.request = None
        self.frame = 0
        self.mode = "empty"
        self.error_message = ""
        self.bars = []
        self.painted = 0
        self.columnconfigure(1, weight=1)
        self.button = ttk.Button(self, text="재생", command=self.toggle, style="Home.Action.TButton")
        self.button.grid(row=0, column=0, padx=(0, ui.px(12)))
        self.canvas = tk.Canvas(self, bg=SURFACE, bd=0, height=ui.px(44), width=1, takefocus=True,
                                highlightthickness=1, highlightbackground=SURFACE, highlightcolor=FOCUS)
        self.canvas.grid(row=0, column=1, sticky="ew")
        self.canvas.bind("<Configure>", lambda _: self.draw())
        self.canvas.bind("<Button-1>", self.click)
        self.hovered = self.wave_focused = False
        for event in ("<Enter>", "<Leave>", "<FocusIn>", "<FocusOut>"):
            self.canvas.bind(event,self.waveform_hint)
        for key, step in (("Left", -80000), ("Right", 80000)):
            self.canvas.bind("<" + key + ">", lambda _, n=step: self.seek(self.frame + n))
        self.canvas.bind("<Home>", lambda _: self.seek(0))
        self.canvas.bind("<End>", lambda _: self.seek(self.media.frames) if self.media else None)
        self.state_label = ui.label(self, size=13, color=MUTED, anchor="w")
        self.state_label.grid(row=1, column=0, columnspan=2, sticky="w")
        self.times = ui.label(self, size=13, color=MUTED, anchor="e")
        self.times.configure(font=ui.mono())
        self.times.grid(row=1, column=1, sticky="e")
        self.button.state(["disabled"])

    def stop(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        if self.device is not None:
            try:
                self.device.close()
            except OSError as exc:
                # Keep ownership of outstanding buffers until Windows releases them.
                self.mode = "error"
                self.error_message = str(exc)
                self.state_label.configure(text="출력 장치 연결을 확인하세요.")
                self.app.message.set(self.error_message)
                self.times.configure(text="—")
                self.canvas.delete("cursor")
                self.tint(0)
                self.button.configure(text="다시 시도")
                return False
            self.device = None
        self.button.configure(text="재생")
        self.app.set_stop_enabled(False)
        if self.media and self.mode in ("playing", "paused"):
            self.mode = "ready"
            self.update_position()
        return True

    def clear(self):
        if self.request:
            self.request.set()
            self.request = None
        self.stop()
        self.media = None
        self.frame = 0
        self.mode = "empty"
        self.button.state(["disabled"])
        self.times.configure(text="")
        self.draw()

    def load(self, state, result):
        self.clear()
        if not state.get("decoded"):
            self.mode = "legacy"
            self.state_label.configure(text="전체 재생용 기록 없음 · 품질 검토에서 최대 30초 듣기")
            return
        self.mode = "loading"
        self.state_label.configure(text="원음 확인 및 파형 준비 중")
        token = self.request = threading.Event()

        def prepared(value):
            if self.request is not token or token.is_set():
                return
            if isinstance(value, Exception):
                self.failed(value)
                return
            self.media = value
            self.mode = "ready"
            self.button.state(["!disabled"])
            self.draw()
            self.update_position()

        def work():
            try:
                value = inspect_media(state, result, token)
            except Exception as exc:
                value = exc
            if not token.is_set():
                self.app.queue.put((prepared, value))

        threading.Thread(target=work, name="waveform", daemon=True).start()

    def failed(self, error):
        if not self.stop():
            return
        if self.media:
            try:
                self.media.verify_identity()
            except (OSError, ValueError):
                self.media = None
                self.draw()
        self.mode = "error"
        self.state_label.configure(text="재생 불가 · 자세한 내용은 아래에 표시됩니다.")
        self.error_message = str(error)
        self.app.message.set(self.error_message)
        self.times.configure(text="— / " + clock_text(self.media.frames) if self.media else "")
        self.canvas.delete("cursor")
        self.tint(0)
        # Keep the waveform and allow retry after reconnecting the output device.
        self.button.state(["!disabled" if self.media else "disabled"])

    def draw(self):
        c = self.canvas
        c.delete("all")
        self.bars.clear()
        self.painted = 0
        if not self.media:
            return
        width, height = max(1, c.winfo_width()-4), max(4, c.winfo_height()-4)
        peaks = self.media.peaks
        count = min(len(peaks), max(1, width // self.app.home.px(3)))
        # A single gain for the entire track preserves relative loudness and silence.
        peak = max(max(abs(low), abs(high)) for low, high in peaks)
        mid, amplitude = height/2+2, (height/2-1)/max(1, peak)
        c.create_line(2, mid, width+2, mid, fill=LINE)
        for i in range(count):
            section = peaks[i*len(peaks)//count:(i+1)*len(peaks)//count]
            lo, hi = min(p[0] for p in section), max(p[1] for p in section)
            x = 2 + (i+.5)*width/count
            self.bars.append(c.create_line(x, mid-hi*amplitude, x, mid-lo*amplitude,
                                           fill=MUTED, width=self.app.home.px(2)))
        self.draw_markers()
        if self.mode != "error":
            self.update_position()

    def draw_markers(self):
        c=self.canvas
        c.delete("review_marker")
        if not self.media: return
        width=max(1,c.winfo_width()-4)
        end_ms=self.media.frames/16
        ranges=[]
        for index in self.app.reader.shown:
            region=self.app.issues[index]
            left=max(0, min(width, int(region["start_ms"]*width/end_ms)))
            right=min(width,max(left+1,round(region["end_ms"]*width/end_ms)))
            if ranges and left<=ranges[-1][1]:
                ranges[-1][1]=max(ranges[-1][1],right)
            else:
                ranges.append([left,right])
        y=c.winfo_height()-2
        for left,right in ranges:
            c.create_line(2+left,y,2+right,y,fill=WARNING,width=self.app.home.px(2),tags="review_marker")


    def tint(self, count):
        for i in range(min(self.painted, count), max(self.painted, count)):
            self.canvas.itemconfigure(self.bars[i], fill="#649aff" if i < count else MUTED)
        self.painted = count

    def waveform_hint(self,event):
        if event.type in (tk.EventType.Enter,tk.EventType.Leave):
            self.hovered = event.type==tk.EventType.Enter
        elif event.type in (tk.EventType.FocusIn,tk.EventType.FocusOut):
            self.wave_focused = event.type==tk.EventType.FocusIn
        if self.mode=="ready":
            self.update_position()

    def update_position(self):
        if not self.media:
            return
        total = self.media.frames
        self.times.configure(text=f"{clock_text(self.frame)} / {clock_text(total)}")
        hint = ""
        if self.mode=="ready" and (self.hovered or self.wave_focused):
            hint = "파형 클릭 · ← → 5초 이동"
        status = {"ready":hint, "playing":"재생 중", "paused":"일시정지",
                  "selected":"선택 위치", "ended":"재생 완료"}
        self.state_label.configure(text=status.get(self.mode, ""))
        self.tint(self.frame * len(self.bars) // total if self.mode in ("playing","paused","ended") else 0)
        c = self.canvas
        x = 2 + self.frame / total * max(1, c.winfo_width()-4)
        c.delete("cursor")
        c.create_line(x, 2, x, c.winfo_height()-2, fill=FOCUS, tags="cursor")

    def start(self, start, end):
        if not self.media:
            self.app.message.set(self.state_label.cget("text"))
            return
        if not self.stop():
            return
        try:
            self.check_interval = 0
            self.device = Output(self.media, start, end)
            if self.error_message and self.app.message.get() == self.error_message:
                self.app.describe()
            self.error_message = ""
            self.mode = "playing"
            self.app.set_stop_enabled(True)
            self.button.configure(text="일시정지")
            self.tick()
        except (OSError, ValueError, EOFError, wave.Error) as exc:
            self.failed(exc)

    def tick(self):
        self.timer = None
        try:
            if self.check_interval == 0:
                self.media.verify_identity()
            self.check_interval = (self.check_interval + 1) % 20
            self.frame, done = self.device.pump()
            if done:
                if not self.stop():
                    return
                self.mode = "ended"
            self.update_position()
            if not done:
                self.timer = self.after(35, self.tick)
        except (OSError, ValueError) as exc:
            self.failed(exc)

    def toggle(self):
        if not self.media:
            return
        try:
            if self.mode == "playing":
                self.device.pause()
                self.frame = self.device.position()
                self.after_cancel(self.timer)
                self.timer = None
                self.mode = "paused"
                self.app.set_stop_enabled(False)
                self.button.configure(text="계속 재생")
                self.update_position()
            elif self.mode == "paused":
                self.media.verify_identity()
                self.device.resume()
                self.mode = "playing"
                self.app.set_stop_enabled(True)
                self.button.configure(text="일시정지")
                self.tick()
            else:
                self.start(0 if self.frame >= self.media.frames else self.frame, self.media.frames)
        except (OSError, ValueError) as exc:
            self.failed(exc)

    def click(self, event):
        self.canvas.focus_set()
        if self.media:
            self.seek(round((event.x-2)*self.media.frames/max(1, self.canvas.winfo_width()-4)))

    def seek(self, frame):
        if not self.media:
            return
        playing = self.mode == "playing"
        if not self.stop():
            return
        self.frame = max(0, min(self.media.frames, frame))
        self.mode = "selected"
        self.update_position()
        if playing and self.frame < self.media.frames:
            self.start(self.frame, self.media.frames)

    def listen(self, item):
        if self.media and 0 <= item["start_ms"] < item["end_ms"] <= round(self.media.frames / 16):
            self.start(item["start_ms"]*16, min(self.media.frames, item["end_ms"]*16))
        else:
            if self.mode == "error":
                self.app.message.set(self.error_message)
            else:
                self.app.message.set(self.state_label.cget("text") if not self.media else "음원 범위를 확인하세요.")
