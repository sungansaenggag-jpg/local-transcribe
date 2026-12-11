"""Artwork for the native home screen. Run this file to rebuild the PNG atlas."""
from pathlib import Path
import tkinter as tk

BACKGROUND = PANEL = "#18191C"
SURFACE = "#212226"
INPUT = "#2A2C32"
HOVER = "#33363E"
LINE = "#353840"
BORDER = "#515762"
WHITE = "#F4F4F5"
MUTED = "#A8ADB9"
BLUE = "#2460C8"
FOCUS = "#78A9FF"
WARNING = "#F0B666"
SCALES = (1, 1.25, 1.5, 2)
SIZES = {"field":40, "field_focus":40, "primary":40, "primary_hot":40,
         "primary_dim":40, "primary_focus":40, "empty":20, "check":20,
         "locked":20, "chevron":14, "folder":32, "wave":20, "gear":18,
         "play":16, "ready":16, "pending":16, "action":40, "action_hot":40, "action_focus":40,
         "scroll":12, "scroll_hot":12, "switch_off":36, "switch_on":36}
ATLAS = Path(__file__).with_name("home_art.png")


def load_art(root, scale):
    factor = min(SCALES, key=lambda item: abs(item-scale))
    tile = round(40*factor)
    y = sum(round(40*s) for s in SCALES if s < factor)
    source = tk.PhotoImage(master=root, file=str(ATLAS))
    images = {}
    for index, (name, size) in enumerate(SIZES.items()):
        width = round(size*factor)
        x = tile*index
        image = tk.PhotoImage(master=root, width=width, height=width)
        root.tk.call(str(image), "copy", str(source), "-from", x, y, x+width, y+width)
        images[name] = image
    return images, factor


def build(icon_too=True):
    from math import cos, sin, pi
    from PIL import Image, ImageDraw

    # Draw each independent control at high resolution for clean small Windows icons.
    zoom = 8
    def pts(values):
        return tuple(round(value*zoom) for value in values)

    def render(name, size):
        image = Image.new("RGBA", (size*zoom, size*zoom))
        draw = ImageDraw.Draw(image)
        def line(coords, color, width):
            draw.line(pts(coords), fill=color, width=round(width*zoom), joint="curve")
        def oval(coords, fill=None, outline=None, width=1):
            draw.ellipse(pts(coords), fill=fill, outline=outline, width=round(width*zoom))
        if name.startswith("switch"):
            active = name == "switch_on"
            draw.rounded_rectangle(pts((1,9,35,28)),radius=10*zoom,fill=BLUE if active else HOVER,outline=BORDER)
            x = 18 if active else 4
            oval((x,12,x+13,25),WHITE)
        elif name.startswith("scroll"):
            draw.rounded_rectangle(pts((2,0,10,11.9)),radius=4*zoom,
                                   fill="#80858e" if name=="scroll_hot" else "#646871")
        elif name.startswith("action"):
            draw.rounded_rectangle(pts((0,0,39.875,39.875)),radius=5*zoom,
                                   fill=HOVER if name=="action_hot" else INPUT,
                                   outline=FOCUS if name=="action_focus" else BORDER,width=zoom)
        elif name.startswith("field") or name.startswith("primary"):
            field = name.startswith("field")
            fill = INPUT if field else {"primary":BLUE, "primary_hot":"#306ef4",
                                       "primary_dim":HOVER, "primary_focus":BLUE}[name]
            outline = FOCUS if name.endswith("focus") else BORDER if field else fill
            draw.rounded_rectangle(pts((0,0,39.875,39.875)), radius=5*zoom,
                                   fill=fill, outline=outline, width=(2 if name.endswith("focus") else 1)*zoom)
        elif name in ("empty","check","locked"):
            fill = {"empty":INPUT,"check":BLUE,"locked":HOVER}[name]
            draw.rounded_rectangle(pts((1,1,18,18)),radius=3*zoom,fill=fill,outline=MUTED if name=="empty" else fill,width=zoom)
            if name!="empty":
                line((4.5,10,8,13.5,15.8,6),WHITE,2)
        elif name=="chevron":
            line((2.5,5,7,9.5,11.5,5),MUTED,1.4)
        elif name=="folder":
            line((3,22,3,7,5,5,12,5,15,8,24,8,26,10,26,13),MUTED,2.4)
            line((3,24,7.5,14,10,13,28,13,30,15,25,25,23,26,5,26,3,24),MUTED,2.4)
        elif name=="wave":
            for x, height in ((1.5,4),(5,10),(8.5,17),(12,12),(15.5,7),(19,3)):
                line((x,10-height/2,x,10+height/2),WHITE,1.6)
        elif name=="gear":
            vertices = []
            for step in range(32):
                angle = 2*pi*step/32
                radius = 7.2 if step%4 in (1,2) else 5.9
                vertices.extend((9+radius*cos(angle),9+radius*sin(angle)))
            line(vertices+vertices[:2],MUTED,1.35)
            oval((6.8,6.8,11.2,11.2),outline=MUTED,width=1.2)
        elif name=="play":
            oval((2,2,14,14),outline=WHITE,width=1.4)
            draw.polygon(pts((6.7,4.9,6.7,11.2,11,8)),fill=WHITE)
        else:
            color = "#04b84c" if name=="ready" else MUTED
            line((8,2,13,4,12.5,9.7,11,12,8,14,5,12,3.5,9.7,3,4,8,2),color,1.5)
            if name=="ready":
                line((5.5,7.5,7.4,9.2,10.5,5.9),color,1.3)
        return image

    atlas = Image.new("RGBA",(max(round(40*s) for s in SCALES)*len(SIZES),
                              sum(round(40*s) for s in SCALES)))
    y = 0
    for scale in SCALES:
        tile = round(40*scale)
        for index,(name,size) in enumerate(SIZES.items()):
            width = round(size*scale)
            glyph = render(name,size).resize((width,width),Image.Resampling.LANCZOS)
            atlas.paste(glyph,(index*tile,y))
        y += tile
    atlas.save(ATLAS, optimize=True)
    if not icon_too:
        return
    icon = Image.new("RGBA",(256,256))
    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle((4,4,251,251),radius=50,fill=BLUE)
    for x,height in ((44,40),(78,92),(112,172),(146,120),(180,74),(214,36)):
        draw.rounded_rectangle((x-8,128-height//2,x+8,128+height//2),radius=8,fill=WHITE)
    icon.save(ATLAS.with_name("local-transcribe.ico"),
              sizes=[(size,size) for size in (16,20,24,32,40,48,64,128,256)])


if __name__ == "__main__":
    build()
