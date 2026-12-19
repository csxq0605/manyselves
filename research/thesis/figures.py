"""Draw the manuscript's schematic diagrams at their final print resolution."""

import math
from functools import cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FIG = Path(__file__).with_name("figures")
FONTS = Path("/usr/share/fonts/opentype/noto")
INK = "#1c2c38"
ACCENT = "#165962"
GRAY = "#516572"
PAPER = "#ffffff"
FAINT = "#eef4f4"


@cache
def font(size, bold=False):
    weight = "Bold" if bold else "Regular"
    return ImageFont.truetype(str(FONTS / f"NotoSansCJK-{weight}.ttc"), size, index=2)


class Diagram:
    def __init__(self, h, w=1800):
        self.image = Image.new("RGB", (w, h), PAPER)
        self.pen = ImageDraw.Draw(self.image)

    def text(self, x, y, s, size=42, bold=False, color=INK, anchor="mm"):
        self.pen.text((x, y), s, fill=color, font=font(size, bold), anchor=anchor)

    def box(self, rect, heading, body="", fill=PAPER, accent=False):
        x1, y1, x2, y2 = rect
        x, y = (x1 + x2) // 2, (y1 + y2) // 2
        self.pen.rectangle(rect, fill, ACCENT if accent else GRAY, 4)
        self.text(x, y - (34 if body else 3), heading, 47, True, ACCENT if accent else INK)
        if body:
            self.text(x, y + 34, body, 40)

    def arrow(self, *points, color=INK, width=5, tip=21):
        self.pen.line(points, fill=color, width=width, joint="curve")
        (a, b), (x, y) = points[-2:]
        theta = math.atan2(y - b, x - a)
        ends = [(x - tip * math.cos(theta + u), y - tip * math.sin(theta + u)) for u in (0.5, -0.5)]
        self.pen.polygon([(x, y), *ends], fill=color)

    def save(self, name):
        FIG.mkdir(parents=True, exist_ok=True)
        self.image.save(FIG / (name + ".png"), dpi=(300, 300), optimize=True)


def workflow():
    g = Diagram(784)
    g.box((282, 10, 1518, 158), "领域任务定义", "角色职责　　交付约定　　核对规则　　会话安排")
    g.arrow((900, 158), (900, 249))
    g.box((560, 250, 1240, 416), "编排程序", "选择执行者与可见信息", FAINT, True)
    g.box((36, 250, 398, 416), "智能体", "提出方案和意见")
    g.box((1402, 250, 1764, 416), "专业程序", "计算与检查")
    g.arrow((560, 333), (398, 333))
    g.arrow((1240, 333), (1402, 333))
    g.text(478, 293, "请求", 37)
    g.text(1321, 293, "调用", 37)
    for x, label, reverse in [
        (125, "产物和意见", False),
        (600, "可见状态", True),
        (965, "提交与保留", False),
        (1485, "判定记录", False),
    ]:
        g.arrow((x, 560 if reverse else 416), (x, 416 if reverse else 560))
        g.text(x + 24, 483, label, 38, anchor="lm")
    g.pen.rectangle((36, 560, 1764, 774), FAINT, ACCENT, 4)
    g.text(900, 612, "工作流运行时", 47, True, ACCENT)
    g.pen.line((83, 666, 1717, 666), fill=GRAY, width=2)
    for x, label in zip(
        (256, 683, 1110, 1537),
        ("工作状态与版本", "检查与意见", "会话与步骤", "资源使用"),
        strict=True,
    ):
        g.text(x, 714, label, 40)
    g.save("workflow")


def request():
    g = Diagram(810)
    g.box((20, 18, 506, 188), "请求前的可见信息", "原稿及已有检查")
    g.box((650, 18, 1150, 188), "分配追加机会", "估计实际采纳后的增益", FAINT, True)
    g.box((1294, 18, 1780, 188), "取得第二份方案", "增加检查与比较信息")
    g.arrow((506, 103), (650, 103))
    g.arrow((1150, 103), (1294, 103))
    g.text(1220, 57, "请求", 38)
    g.box((852, 310, 1612, 478), "决定是否替换原稿", "执行资格核对与采纳规则", FAINT, True)
    g.arrow((1536, 188), (1536, 310))
    g.arrow((900, 188), (900, 251), (262, 251), (262, 620))
    g.text(291, 388, "未请求", 39, anchor="lm")
    for x, title, subtitle in [
        (263, "交付原稿", "未使用追加机会"),
        (900, "交付原稿", "已取得新稿并保留原稿"),
        (1537, "交付新稿", "已取得新稿并替换原稿"),
    ]:
        g.box((x - 243, 620, x + 243, 790), title, subtitle)
    g.arrow((900, 478), (900, 620))
    g.arrow((1537, 478), (1537, 620))
    g.text(929, 545, "保留", 39, anchor="lm")
    g.text(1566, 545, "替换", 39, anchor="lm")
    g.save("request")


def evidence():
    g = Diagram(764)
    g.text(900, 45, "支持数优先，其次比较个人等级，同级时甲先于乙、乙先于丙", 44, True)
    for x, author, second in (
        (270, "甲已提交", "签名相同　待复核"),
        (900, "乙已提交", "签名相同　待复核"),
        (1530, "丙尚未受询", "可加入原组或另成一组"),
    ):
        g.box((x - 250, 116, x + 250, 269), author, second)
        g.arrow((x, 269), (x, 352))
    g.box((147, 352, 1653, 492), "先复核甲", "甲乙所在组必然领先，组内成员仍有可能换位", FAINT, True)
    g.box((66, 598, 829, 751), "交付甲的实现和复核意见", "不再请求丙，也不需要复核乙", FAINT, True)
    g.box((971, 598, 1734, 751), "继续请求证据", "乙或丙仍可能以更高等级获选")
    for x, label in ((448, "最高等级"), (1352, "中等或更低")):
        g.arrow((x, 492), (x, 598))
        g.text(x + 28, 541, label, 39, anchor="lm")
    g.save("evidence")


if __name__ == "__main__":
    workflow()
    request()
    evidence()
