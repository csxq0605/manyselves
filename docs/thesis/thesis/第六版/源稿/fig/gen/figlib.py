# 论文插图的 SVG 生成小库（第六版，黑白学术风格）
import os, sys, unicodedata
from xml.sax.saxutils import escape

INK = "#1a1a1a"
GRAY = "#e2e2e2"      # 模型回合 / 浅灰底
LIGHT = "#f3f3f3"     # 分层底纹
MID = "#7a7a7a"
FAINT = "#b4b4b4"
FONT = "'WenQuanYi Zen Hei','Noto Sans CJK SC','Microsoft YaHei',sans-serif"
WARN = []

def tw(s, fs):
    w = 0.0
    for ch in s:
        if ch in "（）：，、。；？！“”‘’《》｜":
            w += fs
        elif unicodedata.east_asian_width(ch) in "WF":
            w += fs
        elif ch == " ":
            w += fs * 0.3
        else:
            w += fs * 0.56
    return w

class Fig:
    def __init__(self, W, H, name):
        self.W, self.H, self.name = W, H, name
        self.els = []

    def add(self, s):
        self.els.append(s)

    # ---------------- 基本图元
    def rect(self, x, y, w, h, fill="#fff", stroke=INK, sw=1.2, dash=None, rx=0, opacity=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        o = f' fill-opacity="{opacity}"' if opacity else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}"{o} stroke="{stroke}" stroke-width="{sw}"{d}/>')

    def text(self, x, y, s, fs=14, anchor="middle", weight="normal", fill=INK, halo=False, italic=False, check_w=None):
        h = ""
        if halo:
            w = tw(s, fs) + 6
            x0 = x - w / 2 if anchor == "middle" else (x - 3 if anchor == "start" else x - w + 3)
            self.add(f'<rect x="{x0:.1f}" y="{y - fs*0.78:.1f}" width="{w:.1f}" height="{fs*1.56:.1f}" fill="#fff"/>')
        st = ' font-style="italic"' if italic else ""
        self.add(f'<text x="{x}" y="{y}" font-size="{fs}" text-anchor="{anchor}" dominant-baseline="central" font-weight="{weight}" fill="{fill}"{h}{st}>{escape(s)}</text>')
        if check_w is not None and tw(s, fs) > check_w:
            WARN.append(f"{self.name}: 文字可能溢出 [{s}] {tw(s,fs):.0f}>{check_w:.0f}")

    def lines_text(self, cx, cy, lines, fs=14, lh=None, weight="normal", fill=INK, maxw=None, anchor="middle", halo=False):
        """lines: list of str or (str, fs, weight, fill)"""
        items = []
        for l in lines:
            if isinstance(l, tuple):
                s = l[0]; f = l[1] if len(l) > 1 else fs; wgt = l[2] if len(l) > 2 else weight; fl = l[3] if len(l) > 3 else fill
            else:
                s, f, wgt, fl = l, fs, weight, fill
            items.append((s, f, wgt, fl))
        hs = [f * 1.32 for (_, f, _, _) in items]
        if lh: hs = [lh] * len(items)
        tot = sum(hs)
        y = cy - tot / 2
        for (s, f, wgt, fl), h in zip(items, hs):
            self.text(cx, y + h / 2, s, f, anchor, wgt, fl, halo=halo, check_w=maxw)
            y += h

    def box(self, x, y, w, h, lines, fs=14, fill="#fff", stroke=INK, sw=1.2, dash=None, rx=2, weight="normal", pad=6):
        self.rect(x, y, w, h, fill, stroke, sw, dash, rx)
        self.lines_text(x + w / 2, y + h / 2, lines, fs, weight=weight, maxw=w - pad)
        return (x, y, w, h)

    def path(self, d, stroke=INK, sw=1.2, dash=None, fill="none", end=True, start=False, color=None):
        c = color or stroke
        mk = self.marker(c, sw)
        d_ = f' stroke-dasharray="{dash}"' if dash else ""
        me = f' marker-end="url(#{mk})"' if end else ""
        ms = f' marker-start="url(#{mk}s)"' if start else ""
        self.add(f'<path d="{d}" fill="{fill}" stroke="{c}" stroke-width="{sw}"{d_}{me}{ms} stroke-linejoin="round"/>')

    def poly(self, pts, **kw):
        d = "M " + " L ".join(f"{x},{y}" for x, y in pts)
        self.path(d, **kw)

    _markers = None
    def marker(self, color, sw):
        if self._markers is None: self._markers = {}
        size = 9 if sw < 1.6 else 11
        key = f"m{color.strip('#')}{size}"
        if key not in self._markers:
            self._markers[key] = (
                f'<marker id="{key}" viewBox="0 0 10 10" refX="9.2" refY="5" markerWidth="{size}" markerHeight="{size}" markerUnits="userSpaceOnUse" orient="auto">'
                f'<path d="M0,0.8 L10,5 L0,9.2 z" fill="{color}"/></marker>'
                f'<marker id="{key}s" viewBox="0 0 10 10" refX="0.8" refY="5" markerWidth="{size}" markerHeight="{size}" markerUnits="userSpaceOnUse" orient="auto">'
                f'<path d="M10,0.8 L0,5 L10,9.2 z" fill="{color}"/></marker>')
        return key

    def cylinder(self, x, y, w, h, ry=9, fill="#fff", stroke=INK, sw=1.3):
        self.add(f'<path d="M{x},{y+ry} L{x},{y+h-ry} A{w/2},{ry} 0 0 0 {x+w},{y+h-ry} L{x+w},{y+ry}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
        self.add(f'<ellipse cx="{x+w/2}" cy="{y+ry}" rx="{w/2}" ry="{ry}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def diamond(self, cx, cy, w, h, lines, fs=13, fill="#fff"):
        self.add(f'<path d="M{cx},{cy-h/2} L{cx+w/2},{cy} L{cx},{cy+h/2} L{cx-w/2},{cy} z" fill="{fill}" stroke="{INK}" stroke-width="1.2"/>')
        self.lines_text(cx, cy, lines, fs, maxw=w * 0.62)

    def doc(self, x, y, w, h, lines, fs=13, fill="#fff"):
        a = 6
        self.add(f'<path d="M{x},{y} L{x+w},{y} L{x+w},{y+h-a} C{x+w*0.75},{y+h-3*a} {x+w*0.5},{y+h+a} {x+w*0.25},{y+h} S{x+w*0.05},{y+h-a} {x},{y+h-a*0.4} z" fill="{fill}" stroke="{INK}" stroke-width="1.2"/>')
        self.lines_text(x + w / 2, y + (h - a) / 2, lines, fs, maxw=w - 6)

    def table_shape(self, x, y, w, h, lines, fs=13):
        self.rect(x, y, w, h, "#fff", INK, 1.2)
        self.add(f'<line x1="{x}" y1="{y+9}" x2="{x+w}" y2="{y+9}" stroke="{INK}" stroke-width="1"/>')
        self.add(f'<line x1="{x+12}" y1="{y}" x2="{x+12}" y2="{y+h}" stroke="{INK}" stroke-width="1"/>')
        self.lines_text(x + 6 + w / 2, y + 4 + h / 2, lines, fs, maxw=w - 16)

    def dot(self, x, y, r=2.6, fill=INK):
        self.add(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}"/>')

    def brace(self, x1, x2, y, label, up=False, fs=13, sw=1.1):
        """水平花括号。up=False：尖端朝下、标签在下；up=True：尖端朝上、标签在上。"""
        m = (x1 + x2) / 2
        k = -1 if up else 1
        d = (f"M{x1},{y} Q{x1},{y+7*k} {x1+10},{y+7*k} L{m-8},{y+7*k} Q{m},{y+7*k} {m},{y+14*k} "
             f"Q{m},{y+7*k} {m+8},{y+7*k} L{x2-10},{y+7*k} Q{x2},{y+7*k} {x2},{y}")
        self.add(f'<path d="{d}" fill="none" stroke="{INK}" stroke-width="{sw}"/>')
        self.text(m, y + (26 if not up else -26) * 1 , label, fs, weight="bold")

    def svg(self):
        defs = "".join(self._markers.values()) if self._markers else ""
        style = f"<style>text{{font-family:{FONT}}}</style>"
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.W}" height="{self.H}" viewBox="0 0 {self.W} {self.H}">'
                f'{style}<defs>{defs}</defs><rect width="100%" height="100%" fill="#fff"/>' + "\n".join(self.els) + "</svg>")

    def save(self, outdir):
        p = os.path.join(outdir, self.name + ".svg")
        with open(p, "w", encoding="utf-8") as f:
            f.write(self.svg())
        for w in WARN:
            print("WARN", w)
        return p
