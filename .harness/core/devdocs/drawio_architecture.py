"""소프트웨어 구성도의 셀 모델과 배치 (스펙 0081·0115).

draw.io 자동 배치나 Mermaid 를 쓰지 않고, 열·행 좌표와 선의 경유점을 여기서 직접 계산한다. 같은 셀 모델에서
편집용 원본 `.drawio`(이 모듈의 `drawio_xml`)와 페이지에 넣는 SVG(`svg_architecture`)가 함께 나온다.
  - 쪽: 0 개요, 1 시스템 컨텍스트(좌→우), 2 컨테이너(서비스 간 Feign 포함), 3~ 앱별 컴포넌트
  - 계층마다 상자 색과 영역 상자, 통신마다 선 색을 다르게 그리고, 쪽마다 쓰인 계층·통신만 색 정의 범례로 붙인다
  - 선 위에는 무엇 때문에 부르는지를 짧은 문구로 가로로 쓴다. 문구는 가이드 labels 에서만 받고, 없으면 라벨 없이 그린다
  - 같은 입력이면 바이트 단위로 같은 결과다: 정렬 키를 고정하고, 줄바꿈은 브라우저 없이 글자 폭 어림으로 정하고, 좌표는 정수다"""

import itertools
import math
import re
from html import escape
from html.parser import HTMLParser

# ── draw.io C4 라이브러리 스타일 (Arrange > Shapes > C4 와 같은 값. 프로젝트마다 바꾸지 않는다) ─────────────
PERSON = ("html=1;fontSize=11;dashed=0;whiteSpace=wrap;fillColor=#083F75;strokeColor=#06315C;fontColor=#ffffff;"
          "shape=mxgraph.c4.person2;align=center;metaEdit=1;resizable=0;")
SYSTEM = ("rounded=1;whiteSpace=wrap;html=1;labelBackgroundColor=none;fillColor=#1061B0;fontColor=#ffffff;align=center;"
          "arcSize=10;strokeColor=#0D5091;metaEdit=1;resizable=0;")
CONTAINER = ("rounded=1;whiteSpace=wrap;html=1;fontSize=11;labelBackgroundColor=none;fillColor=#23A2D9;fontColor=#ffffff;"
             "align=center;arcSize=10;strokeColor=#0E7DAD;metaEdit=1;resizable=0;")
DB = ("shape=cylinder3;size=15;whiteSpace=wrap;html=1;boundedLbl=1;rounded=0;labelBackgroundColor=none;fillColor=#23A2D9;"
      "fontSize=12;fontColor=#ffffff;align=center;strokeColor=#0E7DAD;metaEdit=1;resizable=0;")
EXTERNAL = ("rounded=1;whiteSpace=wrap;html=1;labelBackgroundColor=none;fillColor=#8C8496;fontColor=#ffffff;align=center;"
            "arcSize=10;strokeColor=#736782;metaEdit=1;resizable=0;")
COMPONENT = ("rounded=1;whiteSpace=wrap;html=1;labelBackgroundColor=none;fillColor=#63BEF2;fontColor=#ffffff;align=center;"
             "arcSize=6;strokeColor=#2086C9;metaEdit=1;resizable=0;")
BOUNDARY = ("rounded=1;fontSize=11;whiteSpace=wrap;html=1;dashed=1;arcSize=20;fillColor=#FFFFFF;strokeColor=#666666;"
            "fontColor=#333333;labelBackgroundColor=none;align=left;verticalAlign=bottom;spacing=10;dashPattern=8 4;"
            "metaEdit=1;rotatable=0;connectable=0;pointerEvents=0;absoluteArcSize=1;")
REL = ("endArrow=blockThin;html=1;fontSize=10;fontColor=#404040;strokeWidth=1;endFill=1;strokeColor=#828282;"
       "metaEdit=1;endSize=14;startSize=14;jumpStyle=arc;jumpSize=12;rounded=0;edgeStyle=orthogonalEdgeStyle;"
       "labelBackgroundColor=#ffffff;")
PANEL = ("rounded=1;arcSize=1;absoluteArcSize=1;whiteSpace=wrap;html=1;fillColor=#EEF1F5;strokeColor=#C9D1DB;"
         "connectable=0;pointerEvents=0;locked=1;")
TEXT = "text;html=1;align=left;verticalAlign=top;whiteSpace=wrap;fontSize=12;fontColor=#333333;"
LEGEND = "text;html=1;align=left;verticalAlign=top;whiteSpace=wrap;fontSize=11;fontColor=#333333;overflow=fill;"

# ── 계층·통신 색 (스펙 0115). 키·이름·점선 여부는 스펙이 정하고, 색 값은 여기 상수가 정한다 ─────────────
# 계층: 키 → (상자 채움, 상자 테두리, 영역 채움, 영역 테두리, 이름, 뜻). 순서가 색 정의 표의 행 순서다
LAYER = {
    "person":    ("#083F75", "#06315C", "#EEF3F9", "#8FA9C7", "사용자", "시스템을 쓰는 사람"),
    "system":    ("#1061B0", "#0D5091", "#E8F2FC", "#90CAF9", "시스템", "만들고 운영하는 소프트웨어 시스템"),
    "web":       ("#5C6BC0", "#3949AB", "#EEF0FA", "#9FA8DA", "프레젠테이션", "사람이 쓰는 웹 화면"),
    "gateway":   ("#00897B", "#00695C", "#E6F4F2", "#80CBC4", "진입", "외부 요청을 받아 경로에 맞는 서비스로 보낸다"),
    "service":   ("#1E88E5", "#1565C0", "#E8F2FC", "#90CAF9", "애플리케이션", "업무를 처리하는 서비스 앱"),
    "batch":     ("#8E24AA", "#6A1B9A", "#E8F2FC", "#90CAF9", "애플리케이션(배치)", "외부 스케줄러가 실행하는 배치 앱"),
    "component": ("#63BEF2", "#2086C9", "#FFFFFF", "#666666", "컴포넌트", "앱 안의 도메인 패키지(배치는 Job)"),
    "data":      ("#EF6C00", "#E65100", "#FFF3E6", "#FFCC80", "데이터", "DB·캐시·파일 저장소"),
    "external":  ("#8C8496", "#736782", "#F3F2F5", "#B8B2C0", "외부 시스템", "운영 주체가 다른 시스템"),
}
# 통신: 키 → (선 색, 점선, 굵기, 이름, 뜻). 선 라벨 글자색은 선 색과 같다
COMM = {
    "uses":    ("#616161", False, 1.2, "사용", "사람이 웹 화면을 쓴다"),
    "api":     ("#3949AB", False, 1.5, "API 호출", "웹이 게이트웨이(없으면 서비스)로 요청을 보낸다"),
    "route":   ("#00897B", False, 1.5, "라우팅", "게이트웨이가 경로에 맞는 서비스로 보낸다"),
    "feign":   ("#1565C0", False, 1.5, "서비스 간 호출(Feign)", "서비스가 다른 서비스의 내부 API 를 부른다"),
    "db":      ("#E65100", False, 1.5, "DB 읽기·쓰기", "JDBC 로 자기 DB 를 읽고 쓴다"),
    "cache":   ("#AD1457", False, 1.5, "캐시", "캐시 저장소를 읽고 쓴다"),
    "volume":  ("#6D4C41", False, 1.5, "파일", "공유 볼륨의 파일을 읽고 쓴다"),
    "vendor":  ("#7B1FA2", True, 1.5, "외부 연동", "외부 시스템의 API 를 부른다"),
    "webhook": ("#2E7D32", True, 1.5, "웹훅", "외부 시스템이 결과를 알려 온다"),
}
ZONE = ("rounded=1;arcSize=2;absoluteArcSize=1;whiteSpace=wrap;html=1;fillColor=%s;strokeColor=%s;strokeWidth=1.5;"
        "fontColor=%s;fontSize=12;fontStyle=1;align=left;verticalAlign=top;spacing=8;connectable=0;pointerEvents=0;")
ZONE_TOP, ZONE_PAD = 34, 20


def node_style(layer, base):
    """C4 상자 스타일에서 채움·테두리 색만 계층 색으로 바꾼다."""
    s = re.sub(r"fillColor=#[0-9A-Fa-f]{6};", "fillColor=%s;" % LAYER[layer][0], base, count=1)
    return re.sub(r"strokeColor=#[0-9A-Fa-f]{6};", "strokeColor=%s;" % LAYER[layer][1], s, count=1)


def rel_style(comm):
    """통신 종류의 선 스타일. 선 색·글자색·굵기를 바꾸고, 점선 통신이면 점선을 붙인다."""
    color, dashed, width = COMM[comm][0], COMM[comm][1], COMM[comm][2]
    s = REL.replace("strokeColor=#828282;", "strokeColor=%s;" % color).replace("fontColor=#404040;", "fontColor=%s;" % color)
    return s.replace("strokeWidth=1;", "strokeWidth=%s;" % width) + ("dashed=1;dashPattern=6 4;" if dashed else "")


LAYER_STYLE = {"person": node_style("person", PERSON), "system": node_style("system", SYSTEM), "web": node_style("web", CONTAINER),
               "gateway": node_style("gateway", CONTAINER), "service": node_style("service", CONTAINER),
               "batch": node_style("batch", CONTAINER), "component": node_style("component", COMPONENT),
               "data": node_style("data", DB), "external": node_style("external", EXTERNAL)}
LAYER_OF_KIND = {"web": "web", "gateway": "gateway", "service": "service", "batch": "batch", "database": "data", "cache": "data",
                 "volume": "data", "external": "external"}


# 개요(0)만 C4 가 아니라 구역별 파스텔 색이다
def _ov(fill, stroke, font):
    return "rounded=1;arcSize=12;whiteSpace=wrap;html=1;fontSize=11;fillColor=%s;strokeColor=%s;fontColor=%s;" % (fill, stroke, font)


OV_USER = _ov("#FFCCFF", "#D670D6", "#660066")
OV_ENTRY = _ov("#FFF2CC", "#D6B656", "#7A5C00")
OV_GW = _ov("#DAE8FC", "#6C8EBF", "#1F3A68")
OV_SVC = _ov("#D5E8D4", "#82B366", "#2D5A1B")
OV_BATCH = _ov("#E1D5E7", "#9673A6", "#4C0099")
OV_EXT = _ov("#F5F5F5", "#666666", "#333333")
OV_DS = ("shape=cylinder3;size=10;boundedLbl=1;whiteSpace=wrap;html=1;fontSize=11;fillColor=#FFE6CC;strokeColor=#D79B00;"
         "fontColor=#663300;")
OV_SECTION = ("rounded=0;whiteSpace=wrap;html=1;dashed=1;dashPattern=6 4;fillColor=#FFFFFF;strokeColor=#888888;"
              "fontColor=#555555;fontSize=11;align=left;verticalAlign=top;spacing=8;")
OV_EDGE = ("endArrow=block;endFill=1;html=1;strokeColor=#555555;rounded=0;edgeStyle=orthogonalEdgeStyle;endSize=6;"
           "fontSize=10;fontColor=#333333;labelBackgroundColor=#FFFFFF;")

PERMUTATION_LIMIT = 8        # 이 수 이하의 서비스는 모든 순열로 행 순서를 찾는다 (요청자 확정 2026-11-19)
LABEL_TRIES = (0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9, 0.45, 0.55, 0.28, 0.72)
KIND_TEXT = {"web": "Container", "gateway": "Container", "service": "Container", "batch": "Container",
             "database": "Container", "cache": "Container", "volume": "Container"}
NO_PROTOCOL = "방식 미기재"
# 컨테이너 Feign 문구 배치 (스펙 0115): 통로 간격, 문구 줄의 첫 높이·줄 간격(행 끝에서), 캐시·외부 선 높이 간격
FLANE, LABEL_TOP, LABEL_STEP, FAR_STEP = 46, 13, 22, 16
FAR_LABEL_AT = (0.62, 0.78, 0.46, 0.70, 0.54)
COMP_GAP = 240               # 컴포넌트 쪽 바깥 상자와 통로 묶음 사이에 문구를 둘 빈 가로 구간
GROUP_GAP = 110              # 컴포넌트 쪽 바깥 열에서 서비스 묶음과 외부 시스템 묶음 사이


# ── 글자 폭과 라벨 ──────────────────────────────────────────────────────
def char_w(c, size, bold=False):
    """브라우저 없이 같은 결과를 내려고 글자 종류별 평균 폭(em)으로 어림한다."""
    o = ord(c)
    if 0xAC00 <= o <= 0xD7A3 or 0x3130 <= o <= 0x318F or 0x4E00 <= o <= 0x9FFF:
        w = 0.95
    elif c == " ":
        w = 0.3
    elif c in "il.,:;'|!()[]·":
        w = 0.32
    elif c.isupper() or c in "mwMW&%@":
        w = 0.68
    else:
        w = 0.56
    return size * w * (1.06 if bold else 1)


def text_w(s, size, bold=False):
    return sum(char_w(c, size, bold) for c in s)


class _Label(HTMLParser):
    """draw.io HTML 라벨을 줄 목록으로 푼다. 줄 = [(글, 크기, 굵게, 색)]"""

    def __init__(self, size, color, bold=False):
        super().__init__(convert_charrefs=True)
        self.stack = [(size, bold, color)]
        self.lines, self.cur = [], []

    def brk(self):
        if self.cur:
            self.lines.append(self.cur)
        self.cur = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        size, bold, color = self.stack[-1]
        st = a.get("style") or ""
        m = re.search(r"font-size:\s*(\d+)px", st)
        if m:
            size = int(m.group(1))
        m = re.search(r"(?<![-\w])color:\s*(#[0-9A-Fa-f]{3,6})", st)
        if m:
            color = m.group(1)
        if a.get("color"):
            color = a["color"]
        if tag == "b":
            bold = True
        if tag in ("div", "p", "br"):
            self.brk()
        if tag == "br":
            return
        self.stack.append((size, bold, color))

    def handle_endtag(self, tag):
        if tag in ("div", "p"):
            self.brk()
        if len(self.stack) > 1 and tag != "br":
            self.stack.pop()

    def handle_data(self, d):
        d = re.sub(r"\s+", " ", d)
        if d.strip() or (d and self.cur):
            size, bold, color = self.stack[-1]
            self.cur.append((d, size, bold, color))

    def result(self):
        self.brk()
        return self.lines


def label_lines(html, size, color, width, bold=False):
    """HTML 라벨 → 줄 목록. width 가 있으면 한 덩어리로 된 줄을 낱말 단위로 접고, 넘치는 낱말은 글자 단위로 자른다.
    bold 는 스타일의 fontStyle=1(영역 제목)처럼 라벨 전체가 굵은 경우다."""
    p = _Label(size, color, bold)
    p.feed(html or "")
    out = []
    for line in p.result():
        line[0] = (line[0][0].lstrip(),) + line[0][1:]
        line[-1] = (line[-1][0].rstrip(),) + line[-1][1:]
        if len(line) == 1 and width and text_w(line[0][0], line[0][1], line[0][2]) > width:
            t, s, b, c = line[0]
            cur = ""
            for word in t.split(" "):
                cand = word if not cur else cur + " " + word
                if text_w(cand, s, b) <= width:
                    cur = cand
                    continue
                if cur:
                    out.append([(cur, s, b, c)])
                cur = ""
                for ch in word:
                    if cur and text_w(cur + ch, s, b) > width:
                        out.append([(cur, s, b, c)])
                        cur = ""
                    cur += ch
            if cur:
                out.append([(cur, s, b, c)])
        else:
            out.append(line)
    return out


def label_size(html, size, color="#404040"):
    lines = label_lines(html, size, color, 0)
    if not lines:
        return 0, 0
    return (max(sum(text_w(t, s, b) for t, s, b, _ in ln) for ln in lines) + 6,
            sum(max(r[1] for r in ln) * 1.25 for ln in lines) + 2)


def parse_style(s):
    out = {}
    for part in (s or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k] = v
        elif part:
            out[part] = "1"
    return out


# ── 선 경로 (draw.io orthogonalEdgeStyle 을 경유점 기준으로 따른다) ─────────────────────
def _anchor(g, fx, fy, toward):
    x, y, w, h = g
    if fx is not None:
        return (x + w * fx, y + h * fy), ("h" if fx in (0.0, 1.0) and 0 < fy < 1 else "v" if fy in (0.0, 1.0) else None)
    cx, cy = x + w / 2, y + h / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    if abs(dx) * h > abs(dy) * w:
        return (x + w if dx > 0 else x, cy), "h"
    return (cx, y + h if dy > 0 else y), "v"


def _connect(a, b, first, last):
    if abs(a[0] - b[0]) < 0.5 or abs(a[1] - b[1]) < 0.5:
        return [b]
    if first == "h" and last == "h":
        mx = (a[0] + b[0]) / 2
        return [(mx, a[1]), (mx, b[1]), b]
    if first == "v" and last == "v":
        my = (a[1] + b[1]) / 2
        return [(a[0], my), (b[0], my), b]
    if first == "h" or (first is None and last == "v"):
        return [(b[0], a[1]), b]
    return [(a[0], b[1]), b]


def route(sg, tg, st, pts):
    """시작 상자·끝 상자·스타일(exit/entry)·경유점 → 직교 꺾은선."""
    f = lambda k: float(st[k]) if k in st else None
    nxt = pts[0] if pts else (tg[0] + tg[2] / 2, tg[1] + tg[3] / 2)
    s, sd = _anchor(sg, f("exitX"), f("exitY"), nxt)
    prv = pts[-1] if pts else s
    t, td = _anchor(tg, f("entryX"), f("entryY"), prv)
    seq = [s] + list(pts) + [t]
    out = [s]
    for i in range(1, len(seq)):
        out += _connect(out[-1], seq[i], sd if i == 1 else None, td if i == len(seq) - 1 else None)
    return out


def point_at(poly, frac):
    segs = [(poly[i], poly[i + 1], math.dist(poly[i], poly[i + 1])) for i in range(len(poly) - 1)]
    total = sum(s[2] for s in segs) or 1
    d = total * frac
    for a, b, length in segs:
        if d <= length and length:
            return a[0] + (b[0] - a[0]) * d / length, a[1] + (b[1] - a[1]) * d / length
        d -= length
    return poly[-1]


def frac_at(poly, pt):
    """꺾은선 위(또는 가장 가까운) 점 pt 가 선 전체 길이에서 몇 번째 비율인지. 라벨을 정한 좌표에 두려고 쓴다."""
    lens = [math.dist(poly[i], poly[i + 1]) for i in range(len(poly) - 1)]
    total = sum(lens) or 1
    best, acc = None, 0.0
    for i, length in enumerate(lens):
        a, b = poly[i], poly[i + 1]
        t = 0.0 if not length else max(0.0, min(1.0, ((pt[0] - a[0]) * (b[0] - a[0]) + (pt[1] - a[1]) * (b[1] - a[1])) / (length * length)))
        q = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        d = math.dist(q, pt)
        if best is None or d < best[0] - 0.5:
            best = (d, acc + length * t)
        acc += length
    return round(best[1] / total, 4) if best else 0.5


# ── 셀 모델 ───────────────────────────────────────────────────────────
class Page:
    """쪽 하나. cells 는 그리는 순서다. 판은 직렬화할 때 맨 앞에 깐다. legends 는 범례 표(제목·머리·폭·행)다.
    도형은 계층 키(layer), 선은 통신 키(comm)를 갖는다. 색 정의 범례는 이 두 키로 그 쪽에 쓰인 항목만 모은다."""

    def __init__(self, pid, name):
        self.pid, self.name = pid, name
        self.cells, self.geo, self.n = [], {}, 0
        self.legends = []

    def _id(self):
        self.n += 1
        return "%s-%d" % (self.pid, self.n)

    def vertex(self, key, value, style, x, y, w, h, cid=None, front=False, layer=None):
        if layer and style is None:
            style = LAYER_STYLE[layer]
        c = {"id": cid or self._id(), "kind": "vertex", "value": value, "style": style,
             "x": int(round(x)), "y": int(round(y)), "w": int(round(w)), "h": int(round(h)), "layer": layer}
        self.geo[key] = c
        if front:
            self.cells.insert(0, c)
        else:
            self.cells.append(c)
        return c

    def text(self, value, x, y, w, h):
        self.vertex("__t%d" % (self.n + 1), value, TEXT, x, y, w, h)

    def edge(self, a, b, value, points=(), ex=None, ey=None, nx=None, ny=None, want=0.5, dashed=False, style=REL, comm=None):
        st = rel_style(comm) if comm else style + ("dashed=1;dashPattern=6 4;" if dashed else "")
        if ex is not None:
            st += "exitX=%.3f;exitY=%.3f;exitDx=0;exitDy=0;" % (ex, ey)
        if nx is not None:
            st += "entryX=%.3f;entryY=%.3f;entryDx=0;entryDy=0;" % (nx, ny)
        c = {"id": self._id(), "kind": "edge", "value": value, "style": st, "src": a, "tgt": b,
             "points": [(int(round(px)), int(round(py))) for px, py in points], "want": want, "pos": want, "placed": True, "comm": comm}
        self.cells.append(c)
        return c

    def label_at(self, e, pt):
        """선 라벨을 좌표 pt 에 두도록 원래 위치(want)를 정한다. 겹치면 place_labels 가 다른 위치를 찾는다."""
        e["want"] = e["pos"] = frac_at(self.path(e), pt)
        return e

    def zones(self, specs, at):
        """계층 영역 상자. specs = [(key, layer, [도형 key], 제목, x0, x1)]. 크기는 안에 든 도형의 바깥 상자에서 위 34px·둘레 20px
        넓힌 크기다. 셀 목록의 at 위치(판·경계 뒤, 도형 앞)에 끼워 도형 뒤에 깔린다."""
        made = []
        for key, layer, keys, title, x0, x1 in specs:
            gs = [self.geo[k] for k in keys if k in self.geo]
            if not gs:
                continue
            lo_x = min(g["x"] for g in gs) - ZONE_PAD if x0 is None else x0
            hi_x = max(g["x"] + g["w"] for g in gs) + ZONE_PAD if x1 is None else x1
            lo_y = min(g["y"] for g in gs) - ZONE_TOP
            hi_y = max(g["y"] + g["h"] for g in gs) + ZONE_PAD
            _, stroke, zfill, zstroke, name, _ = LAYER[layer]
            n = len(self.cells)
            self.vertex("__zone-" + key, escape(title or "%s 계층" % name), ZONE % (zfill, zstroke, stroke), lo_x, lo_y, hi_x - lo_x, hi_y - lo_y)
            c = self.cells.pop(n)
            c["zone"] = layer
            made.append(c)
        self.cells[at:at] = made

    def color_legend(self):
        """색 정의 범례 두 개. 이 쪽 도형·선에 실제로 쓰인 계층·통신만, 키 표 순서로 둔다 (스펙 0115)."""
        layers = {c.get("layer") for c in self.cells if c["kind"] == "vertex"}
        comms = {c.get("comm") for c in self.cells if c["kind"] == "edge"}
        rows = [(k, LAYER[k][4], LAYER[k][5]) for k in LAYER if k in layers]
        if rows:
            self.legends.append({"title": "상자 색 (계층)", "headers": ["색", "계층", "뜻"], "widths": [60, 160, 320], "rows": rows,
                                 "kind": "color", "swatch": "layer"})
        rows = [(k, COMM[k][3], COMM[k][4]) for k in COMM if k in comms]
        if rows:
            self.legends.append({"title": "선 색 (통신)", "headers": ["선", "통신", "뜻"], "widths": [70, 170, 340], "rows": rows,
                                 "kind": "color", "swatch": "comm"})

    def box(self, key):
        g = self.geo[key]
        return g["x"], g["y"], g["w"], g["h"]

    def path(self, e):
        return route(self.box(e["src"]), self.box(e["tgt"]), parse_style(e["style"]), e["points"])

    def place_labels(self):
        """선 라벨이 다른 라벨과 겹치면 선을 따라 빈 위치를 찾는다. 원래 위치 → 0.5 → 0.35 → 0.65 … 모두 겹치면 원래 위치에 두고 placed=False."""
        boxes = []
        for e in self.cells:
            if e["kind"] != "edge" or not e["value"]:
                continue
            st = parse_style(e["style"])
            lw, lh = label_size(e["value"], float(st.get("fontSize", 10)))
            poly = self.path(e)
            for fr in (e["want"],) + LABEL_TRIES:
                px, py = point_at(poly, fr)
                b = (px - lw / 2 - 2, py - lh / 2 - 2, px + lw / 2 + 2, py + lh / 2 + 2)
                if not any(b[0] < o[2] and o[0] < b[2] and b[1] < o[3] and o[1] < b[3] for o in boxes):
                    e["pos"], e["placed"] = fr, True
                    break
            else:
                fr = e["want"]
                px, py = point_at(poly, fr)
                b = (px - lw / 2, py - lh / 2, px + lw / 2, py + lh / 2)
                e["pos"], e["placed"] = fr, False
            e["labelBox"] = b
            boxes.append(b)


def _xml_attr(s):
    return escape(s or "", quote=True)


def swatch_html(kind, key):
    """색 정의 표의 견본. 상자 견본은 채움·테두리 색, 선 견본은 선 색과 점선 여부를 그린다."""
    if kind == "layer":
        return ('<span class="ovswatch" style="display:inline-block;width:34px;height:14px;background:%s;border:1px solid %s"></span>'
                % (LAYER[key][0], LAYER[key][1]))
    return ('<span class="ovswatch" style="display:inline-block;width:46px;height:0;border-top:3px %s %s;vertical-align:middle"></span>'
            % ("dashed" if COMM[key][1] else "solid", COMM[key][0]))


def _legend_html(lg):
    """draw.io 에서 열었을 때 색 뜻을 알 수 있게 범례를 글상자 안 HTML 표로 넣는다."""
    th = "".join('<th style="width:%dpx;text-align:left;padding:4px 8px;background:#E8EDF3;border:1px solid #C9D1DB">%s</th>'
                 % (w, escape(h)) for h, w in zip(lg["headers"], lg["widths"]))
    body = ""
    for r in lg["rows"]:
        cells = [swatch_html(lg["swatch"], r[0]) if lg.get("swatch") else "<b>%s</b>" % escape(_cell_text(r[0]))]
        cells += [("<b>%s</b>" % escape(_cell_text(c))) if i == 0 and lg.get("swatch") else escape(_cell_text(c)) for i, c in enumerate(r[1:])]
        body += "<tr>" + "".join('<td style="padding:4px 8px;border:1px solid #C9D1DB;vertical-align:middle;background:#FFFFFF">%s</td>' % c
                                 for c in cells) + "</tr>"
    return ('<div style="font-size:13px;margin-bottom:6px"><b>%s</b></div>'
            '<table style="border-collapse:collapse;font-size:11px"><tr>%s</tr>%s</table>' % (escape(lg["title"]), th, body))


def _cell_text(c):
    return "미기재" if c is None else str(c)


def _legend_height(lg):
    h = 34 + 26
    for r in lg["rows"]:
        lines = max(max(1, int(text_w(_cell_text(c), 11) // (w - 16)) + 1) for c, w in zip(r[1:], lg["widths"][1:]))
        h += lines * 16 + 9
    return h


def page_xml(pg):
    """쪽 하나를 mxGraph <diagram> 으로. 범례 글상자는 그림 아래에 이어 붙이고, 판은 전체 바깥 상자에서 40px 넓힌다."""
    cells = list(pg.cells)
    verts = [c for c in cells if c["kind"] == "vertex"]
    pts = [p for c in cells if c["kind"] == "edge" for p in c["points"]]
    if verts:
        x0 = min(c["x"] for c in verts)
        y = max([c["y"] + c["h"] for c in verts] + [p[1] for p in pts]) + 100
    else:
        x0, y = 0, 0
    n = pg.n
    for lg in pg.legends:
        n += 1
        h = _legend_height(lg)
        cells.append({"id": "%s-%d" % (pg.pid, n), "kind": "vertex", "value": _legend_html(lg), "style": LEGEND,
                      "x": x0, "y": y, "w": sum(lg["widths"]) + 4, "h": h})
        y += h + 60
    verts = [c for c in cells if c["kind"] == "vertex"]
    m = 40
    xs = [c["x"] for c in verts] + [c["x"] + c["w"] for c in verts] + [p[0] for p in pts]
    ys = [c["y"] for c in verts] + [c["y"] + c["h"] for c in verts] + [p[1] for p in pts]
    out = ['<mxCell id="%s-panel" value="" style="%s" vertex="1" parent="1"><mxGeometry x="%d" y="%d" width="%d" height="%d" as="geometry"/></mxCell>'
           % (pg.pid, PANEL, min(xs) - m, min(ys) - m, max(xs) - min(xs) + 2 * m, max(ys) - min(ys) + 2 * m)]
    for c in cells:
        if c["kind"] == "vertex":
            out.append('<mxCell id="%s" value="%s" style="%s" vertex="1" parent="1"><mxGeometry x="%d" y="%d" width="%d" height="%d" as="geometry"/></mxCell>'
                       % (c["id"], _xml_attr(c["value"]), c["style"], c["x"], c["y"], c["w"], c["h"]))
        else:
            arr = "".join('<mxPoint x="%d" y="%d"/>' % p for p in c["points"])
            out.append('<mxCell id="%s" value="%s" style="%s" edge="1" parent="1" source="%s" target="%s"><mxGeometry x="%.2f" relative="1" as="geometry">%s</mxGeometry></mxCell>'
                       % (c["id"], _xml_attr(c["value"]), c["style"], pg.geo[c["src"]]["id"], pg.geo[c["tgt"]]["id"], 2 * c["pos"] - 1,
                          '<Array as="points">%s</Array>' % arr if arr else ""))
    return ('<diagram id="%s" name="%s"><mxGraphModel grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" '
            'fold="1" page="0" pageScale="1" math="0" shadow="0" background="#FFFFFF"><root><mxCell id="0"/><mxCell id="1" parent="0"/>%s</root></mxGraphModel></diagram>'
            % (pg.pid, _xml_attr(pg.name), "".join(out)))


def drawio_xml(pages):
    return '<mxfile host="dev-docs" type="device">%s</mxfile>' % "".join(page_xml(p) for p in pages)


def drawio_name(project):
    """`<프로젝트>-architecture.drawio`. 파일 이름에 못 쓰는 글자는 '-' 로 바꾼다."""
    slug = re.sub(r"[^\w.-]+", "-", (project or "").strip()).strip("-.").lower() or "system"
    return "%s-architecture.drawio" % slug


# ── 라벨 ──────────────────────────────────────────────────────────────
def box_label(name, kind, desc="", size=16):
    s = '<font style="font-size: %dpx"><b>%s</b></font><div>[%s]</div>' % (size, escape(name), escape(kind))
    if desc:
        s += '<br><div><font style="font-size: 11px"><font color="#E6E6E6">%s</font></font></div>' % escape(desc)
    return s


def rel_label(title, tech=""):
    s = '<div style="text-align: center"><b>%s</b></div>' % escape(title)
    if tech:
        s += '<div style="text-align: center">[%s]</div>' % escape(tech)
    return s


def short_label(head, tech=""):
    """선 위 짧은 문구(첫 줄)와 방식(둘째 줄 [..]). 문구가 비면 그 줄을 빼고, 둘 다 비면 라벨이 없다 (스펙 0115)."""
    s = '<div style="text-align: center">%s</div>' % escape(head) if head else ""
    if tech:
        s += '<div style="text-align: center">[%s]</div>' % escape(tech)
    return s


def join_short(texts):
    """서로 다른 문구를 둘까지 ', ' 로 잇고 나머지는 ' 외 N' 으로 줄인다."""
    seen = []
    for t in texts:
        if t and t not in seen:
            seen.append(t)
    return ", ".join(seen[:2]) + (" 외 %d" % (len(seen) - 2) if len(seen) > 2 else "")


def short_w(text, size=10):
    """가로 문구 폭 어림: 한글 1em, 그 밖 0.6em, 좌우 여백 12px (스펙 0115 의 maxw)."""
    return int(sum(size if ord(ch) >= 0x1100 else size * 0.6 for ch in text or "")) + 12


def ov_label(name, desc=""):
    return "<b>%s</b>%s" % (escape(name), ("<br>" + escape(desc)) if desc else "")


def mode_text(t):
    return (t or "").replace("전 환경 ", "")


# ── 입력 정리 ──────────────────────────────────────────────────────────
class _Ctx:
    """쪽 배치가 함께 쓰는 입력. 관계는 (종류, 출발, 도착) 순으로 정렬해 입력 순서와 상관없게 한다."""

    def __init__(self, arch, project):
        self.a = arch
        self.els = {e["key"]: e for e in arch.get("elements") or []}
        self.people = list(arch.get("people") or [])
        self.rels = sorted(arch.get("relations") or [], key=lambda r: (r["kind"], r["from"], r["to"], r.get("text") or ""))
        self.comps = list(arch.get("components") or [])
        self.lb = arch.get("labels") or {}
        self.sysname = (arch.get("system") or {}).get("name") or project or "System"
        self.sysdesc = (arch.get("system") or {}).get("description") or ""

    def kind(self, k):
        return [e for e in self.a.get("elements") or [] if e["kind"] == k]

    def rel(self, kind):
        return [r for r in self.rels if r["kind"] == kind]

    def name(self, key):
        e = self.els.get(key)
        if e:
            return e["name"]
        return next((p["name"] for p in self.people if p["key"] == key), key)

    def label(self, group, key):
        """가이드 labels 의 짧은 문구. 확정·추정을 가리지 않고 글만 낸다. 없으면 빈 문자열이다."""
        return ((self.lb.get(group) or {}).get(key) or {}).get("text") or ""

    def vendor_label(self, app, comp, vendor):
        """컴포넌트 쪽 외부 연동 문구. componentVendors 가 없으면 앱 단위 vendors 를 물려받는다."""
        return self.label("componentVendors", "%s>%s" % (comp, vendor)) or self.label("vendors", "%s>%s" % (app, vendor))

    def clients_label(self, clients, fallback):
        """Feign 선에 든 클라이언트들의 문구. 하나도 없으면 앱 단위 feign 문구다."""
        return join_short([self.label("feignClients", c) for c in sorted(set(clients))]) or self.label("feign", fallback)

    def protocol(self, vendor):
        return (self.els.get(vendor) or {}).get("protocol") or NO_PROTOCOL

    def tech(self, e):
        k = KIND_TEXT.get(e["kind"], "Container")
        return "%s: %s" % (k, e["tech"]) if e.get("tech") else k



# ── 0. 개요 (C4 아님. 구역별로 한눈에 본다) ───────────────────────────────
def overview_cols(n_services):
    return min(4, max(3, math.ceil(math.sqrt(max(n_services, 1)))))


def external_cols(n_externals):
    return 3 if n_externals >= 7 else 2


def overview_page(cx):
    pg = Page("overview", "0. 개요")
    BW, BH, G, PAD, HEAD, X0 = 190, 64, 24, 24, 30, 40
    svcs, batches, exts = cx.kind("service"), cx.kind("batch"), cx.kind("external")
    order = {u: i for i, p in enumerate(cx.people) for u in p.get("uses") or []}
    webs = sorted(cx.kind("web"), key=lambda e: (order.get(e["key"], len(order)), e["key"]))
    gw = next(iter(cx.kind("gateway")), None)
    dbs, others = cx.kind("database"), [e for e in cx.a.get("elements") or [] if e["kind"] in ("cache", "volume")]
    cols = overview_cols(len(svcs))
    svc_w = PAD * 2 + cols * BW + (cols - 1) * G

    def grid(items, x, y, ncols, style):
        for i, (key, label) in enumerate(items):
            pg.vertex(key, label, style, x + PAD + (i % ncols) * (BW + G), y + HEAD + (i // ncols) * (BH + G), BW, BH)
        rows = (len(items) + ncols - 1) // ncols
        return PAD * 2 + ncols * BW + (ncols - 1) * G, HEAD + max(rows, 0) * (BH + G) - G + PAD

    def section(key, title, x, y, w, h):
        # 구역 상자는 내용보다 먼저 그려야 뒤에 깔린다
        pg.vertex(key, escape("<%s>" % title), OV_SECTION, x, y, w, h, cid="%s-sec-%s" % (pg.pid, key), front=True)

    pg.text("<b>%s 개요</b>%s" % (escape(cx.sysname), ("<br>" + escape(cx.sysdesc)) if cx.sysdesc else ""), X0, 0, 800, 50)
    y = 80 + (BH + 56 if cx.people else 0)
    entry = None
    if webs:
        ew, eh = grid([(w["key"], ov_label(w["name"], w["description"])) for w in webs], X0, y, len(webs), OV_ENTRY)
        entry = (X0, y, max(ew, svc_w), eh)
        section("entry", "서비스 진입", *entry)
        y += eh + 60
    # 사람 — 쓰는 웹이 있으면 그 웹 바로 위, 없으면 오른쪽에 이어 붙인다
    free_x = X0 + (entry[2] if entry else svc_w) + 40
    for p in cx.people:
        tgt = next((pg.geo[u] for u in p.get("uses") or [] if u in pg.geo and u in cx.els), None)
        if tgt:
            x = tgt["x"]
        else:
            x, free_x = free_x, free_x + BW + 40
        pg.vertex(p["key"], ov_label(p["name"], p.get("description")), OV_USER, x, 80, BW, BH)
    if gw:
        pg.vertex(gw["key"], ov_label(gw["name"], gw["description"]), OV_GW, X0, y, svc_w, BH)
        y += BH + 60
    sy = y
    _, sh = grid([(e["key"], ov_label(e["name"], e["description"])) for e in svcs], X0, sy, cols, OV_SVC)
    by = sy + (sh - PAD + G if svcs else HEAD)
    for b in batches:
        pg.vertex(b["key"], ov_label(b["name"], b["description"]), OV_BATCH, X0 + PAD, by, svc_w - 2 * PAD, BH)
        by += BH + G
    svc_h = by - G + PAD - sy
    section("services", "핵심 서비스", X0, sy, svc_w, svc_h)
    if exts:
        ex = X0 + svc_w + 80
        xw, xh = grid([(e["key"], ov_label(e["name"], e["description"] or "")) for e in exts], ex, sy, external_cols(len(exts)), OV_EXT)
        section("externals", "외부 시스템", ex, sy, xw, max(xh, svc_h))
    items = []
    if dbs:
        tables = sum(d.get("tables") or 0 for d in dbs)
        items.append(("__rdb", ov_label("서비스 DB", "%s · 서비스별 %d개 · 테이블 %d" % (dbs[0]["tech"], len(dbs), tables))))
    items += [(e["key"], ov_label(e["name"], e.get("description") or e["tech"])) for e in others]
    if items:
        dy = sy + svc_h + 60
        dw, dh = grid(items, X0, dy, len(items), OV_DS)
        section("datastore", "데이터 저장소", X0, dy, max(dw, svc_w), dh)

    # 흐름 화살표 — 구역 단위로만
    def cxs(k):
        g = pg.geo[k]
        return g["x"] + g["w"] / 2
    for p in cx.people:
        for u in p.get("uses") or []:
            if u in pg.geo:
                a, b = pg.geo[p["key"]], pg.geo[u]
                mid = (a["y"] + a["h"] + b["y"]) / 2
                pts = [] if cxs(p["key"]) == cxs(u) else [(cxs(p["key"]), mid), (cxs(u), mid)]
                pg.edge(p["key"], u, "", pts, ex=0.5, ey=1, nx=0.5, ny=0, style=OV_EDGE)
        if not webs and p.get("uses"):
            # 웹이 없으면 사람 선을 게이트웨이(없으면 핵심 서비스 구역)로 바로 잇는다
            pg.edge(p["key"], gw["key"] if gw else "services", "", (), ex=0.5, ey=1, nx=0.5, ny=0, style=OV_EDGE)
    down = gw["key"] if gw else "services"
    if webs:
        # 웹 → 게이트웨이: 진입 구역 아래에서 한 줄로 모아 화살표 하나로 들어간다 (끝점이 같아 화살촉이 하나로 겹친다)
        bus = (entry[1] + entry[3] + pg.geo[down]["y"]) / 2
        for w in webs:
            pg.edge(w["key"], down, "", [(cxs(w["key"]), bus), (cxs(down), bus)], ex=0.5, ey=1, nx=0.5, ny=0, style=OV_EDGE)
    if gw:
        pg.edge(gw["key"], "services", "", (), ex=0.5, ey=1, nx=0.5, ny=0, style=OV_EDGE)
    if exts:
        if cx.rel("vendor") or cx.rel("manual"):
            pg.edge("services", "externals", "", (), ex=1, ey=0.45, nx=0, ny=0.45, style=OV_EDGE)
        if cx.rel("webhook"):
            pg.edge("externals", "services", "웹훅", (), ex=0, ey=0.55, nx=1, ny=0.55, style=OV_EDGE)
    if items:
        pg.edge("services", "datastore", "", (), ex=0.5, ey=1, nx=0.5, ny=0, style=OV_EDGE)
    return pg


# ── 1. 시스템 컨텍스트 (좌→우) ─────────────────────────────────────────
def context_page(cx):
    """사람(왼쪽) → 시스템(가운데) → 외부 시스템(오른쪽). 시스템 상자를 양쪽 줄 높이만큼 늘려 선이 모두 곧게 가로지른다."""
    pg = Page("context", "1. 시스템 컨텍스트")
    exts = cx.kind("external")
    PW, PH, PSTEP = 200, 180, 240
    W, H, STEP = 240, 130, 200
    XP, SW = 40, 360
    XS = 520 if cx.people else XP     # 사람이 없으면 왼쪽 열을 비워 두지 않는다
    XE, TOP = XS + SW + 380, 120
    hp = len(cx.people) * PSTEP - (PSTEP - PH) if cx.people else 0
    he = len(exts) * STEP - (STEP - H) if exts else 0
    sh = max(hp, he, 220)
    pg.text("<b>%s 시스템 컨텍스트</b><br>사람과 외부 시스템이 시스템과 주고받는 관계다. 상자 색은 계층, 선 색은 통신 종류이고, 색 정의는 그림 아래 표에 있다"
            % escape(cx.sysname), XP, 0, 1200, 50)
    at = len(pg.cells)
    pg.vertex("__sys", box_label(cx.sysname, "Software System", cx.sysdesc, 18), None, XS, TOP, SW, sh, layer="system")
    py0 = TOP + (sh - hp) // 2
    for i, p in enumerate(cx.people):
        y = py0 + i * PSTEP
        pg.vertex(p["key"], box_label(p["name"], "Person", p.get("description") or ""), None, XP, y, PW, PH, layer="person")
        pg.edge(p["key"], "__sys", rel_label("사용", "웹 앱"), ex=1, ey=0.55, nx=0, ny=(y + PH * 0.55 - TOP) / sh, comm="uses")
    inside = {e["key"] for e in cx.a.get("elements") or [] if e["kind"] != "external"}
    modes, callers, hooks = {}, {}, {}
    for r in cx.rel("vendor") + cx.rel("manual"):
        if r["from"] in inside and r["to"] in cx.els and cx.els[r["to"]]["kind"] == "external":
            modes.setdefault(r["to"], set()).add(mode_text(r["text"]) if r["kind"] == "vendor" else "")
            callers.setdefault(r["to"], set()).add(r["from"])
    for r in cx.rel("webhook"):
        hooks.setdefault(r["from"], r)
    ey0 = TOP + (sh - he) // 2
    for i, e in enumerate(exts):
        k, y = e["key"], ey0 + i * STEP
        pg.vertex(k, box_label(e["name"], "Software System", e["description"]), None, XE, y, W, H, layer="external")
        both = k in modes and k in hooks
        if k in modes:
            tf = 0.3 if both else 0.5
            mode = "/".join(sorted(m for m in modes[k] if m))
            tch = cx.protocol(k) + (" · " + mode if mode else "")
            head = join_short([cx.label("vendors", "%s>%s" % (a, k)) for a in sorted(callers[k])])
            pg.edge("__sys", k, short_label(head, tch), ex=1, ey=(y + H * tf - TOP) / sh, nx=0, ny=tf, comm="vendor")
        if k in hooks:
            r = hooks[k]
            tf = 0.75 if both else 0.5
            why = cx.label("webhooks", k)
            pg.edge(k, "__sys", short_label("웹훅" + (" · " + why if why else ""), r["text"].strip()), ex=0, ey=tf, nx=1,
                    ny=(y + H * tf - TOP) / sh, comm="webhook")
    pg.zones([("person", "person", [p["key"] for p in cx.people], None, None, None),
              ("system", "system", ["__sys"], None, None, None),
              ("external", "external", [e["key"] for e in exts], None, None, None)], at)
    return pg


# ── 2. 컨테이너 (진입·서비스 간 Feign·저장소·외부) ──────────────────────────
def service_order(svcs, batches, feign):
    """Feign 선 세로 길이 합이 최소인 행 순서. 배치는 맨 아래, 비용이 같으면 key 사전순."""
    pairs = sorted((r["from"], r["to"]) for r in feign)

    def cost(o):
        idx = {k: i for i, k in enumerate(o)}
        return sum(abs(idx[a] - idx[b]) for a, b in pairs if a in idx and b in idx)
    svcs = sorted(svcs)
    if len(svcs) <= PERMUTATION_LIMIT:
        best = min(itertools.permutations(svcs), key=lambda o: (cost(list(o) + batches), o)) if svcs else ()
        return list(best) + list(batches)
    # 근사: 호출이 많은 서비스부터 놓고, 이미 놓은 서비스와의 호출 수가 가장 큰 것을 위·아래 중 비용이 작은 쪽에 붙인다
    deg = {k: sum(1 for a, b in pairs if k in (a, b) and a != b) for k in svcs}
    order = [min(svcs, key=lambda k: (-deg[k], k))]
    left = [k for k in svcs if k != order[0]]
    while left:
        placed = set(order)
        nxt = min(left, key=lambda k: (-sum(1 for a, b in pairs if (a == k and b in placed) or (b == k and a in placed)), k))
        up, dn = [nxt] + order, order + [nxt]
        order = up if (cost(up), up) < (cost(dn), dn) else dn
        left.remove(nxt)
    return order + list(batches)


def container_page(cx):
    pg = Page("container", "2. 컨테이너")
    W, H, DBH = 220, 150, 110
    svcs = [e["key"] for e in cx.kind("service")]
    batches = [e["key"] for e in cx.kind("batch")]
    order = service_order(svcs, batches, cx.rel("feign"))
    oset = set(order)
    feign = sorted((r for r in cx.rel("feign") if r["from"] in oset and r["to"] in oset),
                   key=lambda r: (order.index(r["from"]), order.index(r["to"])))
    fkey = lambda r: (r["from"], r["to"])
    ftext = {fkey(r): cx.label("feign", "%s>%s" % fkey(r)) for r in feign}
    # Feign 문구는 통로 선 가운데에 가로로 놓는다. 통로 간격(46px)은 고정하고, 같은 높이에 오는 문구가 R 칸 떨어진 통로끼리뿐이도록
    # 줄 수 R 을 가장 긴 문구 폭에서 정한다. 행 간격은 문구 줄과 그 아래 캐시·외부 선이 지날 높이만큼 늘어난다 (스펙 0115)
    texts = [t for t in ftext.values() if t]
    maxw = max(short_w(t) for t in texts) if texts else 0
    R = max(1, -(-(maxw + 12) // FLANE)) if texts else 1
    FAR_TOP = LABEL_TOP + R * LABEL_STEP + 8
    ROW = H + max(130, FAR_TOP + 2 * FAR_STEP + 20)
    top = 140
    rowy = {k: top + i * ROW for i, k in enumerate(order)}
    bottom = top + len(order) * ROW - (ROW - H) if order else top + H
    mid = (top + bottom - H) // 2

    # 통로: 세로 구간이 겹치는 선끼리 다른 통로. 짧은 선이 서비스에 가까운 통로를 쓴다
    lane, used = {}, []
    for r in sorted(feign, key=lambda r: (abs(rowy[r["from"]] - rowy[r["to"]]), fkey(r))):
        lo, hi = sorted((rowy[r["from"]], rowy[r["to"]]))
        k = 0
        while any(k == ln and not (hi < a or lo > b) for a, b, ln in used):
            k += 1
        used.append((lo, hi, k))
        lane[fkey(r)] = k
    n_lane = max(lane.values()) + 1 if lane else 0
    # 포트: 서비스 오른쪽 위 구역(0.06~0.62)에 Feign 끝을 모은다. 위로 가는 선은 위쪽, 아래로 가는 선은 아래쪽 포트
    ends = {}
    for r in feign:
        ends.setdefault(r["from"], []).append((fkey(r), "s", rowy[r["to"]]))
        ends.setdefault(r["to"], []).append((fkey(r), "t", rowy[r["from"]]))
    port = {}
    for k, lst in ends.items():
        up = sorted([t for t in lst if t[2] < rowy[k]], key=lambda t: (lane[t[0]], t[0], t[1]))
        dn = sorted([t for t in lst if t[2] > rowy[k]], key=lambda t: (-lane[t[0]], t[0], t[1]))
        seq = up + dn
        for j, (rk, end, _) in enumerate(seq):
            port[(rk, end)] = 0.06 + 0.56 * (j + 0.5) / len(seq)

    gw = next(iter(cx.kind("gateway")), None)
    webs = cx.kind("web")
    routes = sorted((r for r in cx.rel("route") if r["to"] in rowy), key=lambda r: (rowy[r["to"]], r["to"]))
    route_label = [rel_label("라우팅", r["text"]) for r in routes]
    route_w = max([label_size(v, 10)[0] for v in route_label] or [0])
    far = [r for r in cx.rel("cache") + cx.rel("volume") + cx.rel("vendor") if r["from"] in rowy and r["to"] in cx.els]
    n_store = sum(1 for r in far if r["kind"] != "vendor")
    n_vendor = sum(1 for r in far if r["kind"] == "vendor")
    X = {}
    x = 40
    if cx.people:
        X["person"], x = x, x + 360
    if webs:
        X["web"], x = x, x + 400
    if gw:
        # 라우팅 문구는 마지막 가로 구간 가운데에 둔다. 가장 긴 문구가 서비스 상자에 걸치지 않게 서비스 열을 민다
        X["gateway"] = x
        lane_end = x + W + 60 + max(len(routes) - 1, 0) * 20
        x = max(x + 420, lane_end + 60, lane_end + route_w + 40)
    X["service"] = x
    lane_x = [X["service"] + W + 40 + k * FLANE for k in range(n_lane)]
    X["far"] = (lane_x[-1] + maxw // 2 + 30) if lane_x else X["service"] + W + 60
    X["db"] = X["far"] + max(len(far), 8) * 20 + 120
    X["shared"] = X["db"] + W + max(200, 40 + n_store * 20 + 60)
    X["ext"] = X["shared"] + W + max(320, 50 + n_vendor * 25 + 60)
    left = X.get("web", X.get("gateway", X["service"])) - 40

    def label_y(y1, y2, row):
        """Feign 문구 높이: 세로 구간이 지나는 행 사이 빈 구간 가운데 구간 중앙에 가장 가까운 곳의 row 번째 줄."""
        lo, hi = sorted((y1, y2))
        off = LABEL_TOP + row * LABEL_STEP
        cands = [rowy[a] + H + off for a in order[:-1] if lo < rowy[a] + H + off < hi]
        return min(cands, key=lambda g: (abs(g - (lo + hi) / 2), g)) if cands else (y1 + y2) / 2

    pg.text("<b>%s 컨테이너</b><br>상자 색은 계층, 선 색은 통신 종류이고, 선 위 문구는 무엇 때문에 부르는지다. 색 정의는 그림 아래 표에 있다"
            % escape(cx.sysname), 40, 0, 1200, 50)
    has_shared = any(e["kind"] in ("cache", "volume") for e in cx.a.get("elements") or [])
    right = (X["shared"] if has_shared else X["db"]) + W + 40
    pg.vertex("__boundary", '<font style="font-size: 16px"><b>%s</b></font><div>[Software System]</div>' % escape(cx.sysname),
              BOUNDARY, left, top - 60, right - left, bottom - top + 120)
    at = len(pg.cells)
    users_of = {}
    for p in cx.people:
        for u in p.get("uses") or []:
            users_of.setdefault(u, p)
    for i, w in enumerate(webs):
        y = mid - (len(webs) - 1) * 150 + i * 300
        pg.vertex(w["key"], box_label(w["name"], cx.tech(w), w["description"]), None, X["web"], y, W, H, layer="web")
        p = users_of.get(w["key"])
        if p and p["key"] not in pg.geo:
            pg.vertex(p["key"], box_label(p["name"], "Person"), None, X["person"] + 20, y - 15, 180, 180, layer="person")
    py = top
    for p in cx.people:
        if p["key"] not in pg.geo:
            pg.vertex(p["key"], box_label(p["name"], "Person"), None, X["person"] + 20, py, 180, 180, layer="person")
            py += 220
    if gw:
        pg.vertex(gw["key"], box_label(gw["name"], cx.tech(gw), gw["description"]), None, X["gateway"], mid, W, H, layer="gateway")
    for k in order:
        e = cx.els[k]
        pg.vertex(k, box_label(e["name"], cx.tech(e), e["description"]), None, X["service"], rowy[k], W, H, layer=e["kind"])
    DB_EY = 0.72
    for e in cx.kind("database"):
        if e.get("owner") in rowy:
            pg.vertex(e["key"], box_label(e["name"], "Container: %s" % e["tech"], "테이블 %d개" % (e.get("tables") or 0), 14), None,
                      X["db"], rowy[e["owner"]] + int(H * DB_EY) - DBH // 2, W, DBH, layer="data")
    for e in cx.a.get("elements") or []:
        if e["kind"] in ("cache", "volume"):
            us = [rowy[r["from"]] for r in cx.rels if r["to"] == e["key"] and r["from"] in rowy]
            y = sum(us) // len(us) if us else top
            pg.vertex(e["key"], box_label(e["name"], "Container: %s" % e["tech"], e.get("description") or ", ".join(e.get("mounts") or [])[:40], 14),
                      None, X["shared"], y, W, DBH, layer="data")
    want, last = [], -10 ** 9
    for e in cx.kind("external"):
        us = [rowy[r["from"]] for r in cx.rels if r["to"] == e["key"] and r["from"] in rowy]
        want.append((sum(us) // len(us) if us else top, e["key"], e))
    for y, _, e in sorted(want, key=lambda t: (t[0], t[1])):
        y = max(y, last + 200)
        last = y
        pg.vertex(e["key"], box_label(e["name"], "Software System", e["description"]), None, X["ext"], y, W, 110, layer="external")

    # 관계 — 진입
    for p in cx.people:
        for u in p.get("uses") or []:
            if u in pg.geo and p["key"] in pg.geo:
                pg.edge(p["key"], u, rel_label("사용"), ex=1, ey=0.6, nx=0, ny=0.5, comm="uses")
    for r in cx.rel("api"):
        if r["from"] in pg.geo and r["to"] in pg.geo:
            pg.edge(r["from"], r["to"], rel_label("API 호출", "HTTPS · " + r["text"]), ex=1, ey=0.5, nx=0, ny=0.5, comm="api")
    for i, r in enumerate(routes):
        lx = X["gateway"] + W + 60 + i * 20
        ey = 0.15 + 0.7 * i / max(1, len(routes) - 1)
        ty = rowy[r["to"]] + H // 2
        e = pg.edge(r["from"], r["to"], route_label[i], ex=1, ey=ey, nx=0, ny=0.5, comm="route",
                    points=[(lx, mid + int(H * ey)), (lx, ty)])
        pg.label_at(e, ((lx + X["service"]) / 2, ty))
    # 관계 — 서비스 간 Feign (오른쪽 통로로 오르내리고, 문구는 행 사이 빈 구간에 R 줄로 엇갈린다)
    for r in feign:
        k = lane[fkey(r)]
        lx = lane_x[k]
        fs, ft = port[(fkey(r), "s")], port[(fkey(r), "t")]
        sy0, ty0 = rowy[r["from"]] + int(H * fs), rowy[r["to"]] + int(H * ft)
        e = pg.edge(r["from"], r["to"], short_label(ftext[fkey(r)]), ex=1, ey=fs, nx=1, ny=ft, comm="feign", points=[(lx, sy0), (lx, ty0)])
        pg.label_at(e, (lx, label_y(sy0, ty0, k % R)))
    # 관계 — 저장소·캐시·볼륨·외부
    for r in cx.rel("db"):
        if r["from"] in pg.geo and r["to"] in pg.geo:
            pg.edge(r["from"], r["to"], rel_label("읽기·쓰기", "JDBC"), ex=1, ey=DB_EY, nx=0, ny=0.5, want=0.875, comm="db")
    per_src, n_into, into_seen = {}, {}, {}
    for r in far:
        if r["to"] in pg.geo:
            per_src.setdefault(r["from"], []).append(r)
            n_into[r["to"]] = n_into.get(r["to"], 0) + 1
    ln = ks = kv = 0
    for src in order:
        rs = sorted(per_src.get(src, []), key=lambda r: (pg.geo[r["to"]]["y"], r["to"]))
        for j, r in enumerate(rs):
            ey = 0.8 + 0.15 * j / max(1, len(rs) - 1) if len(rs) > 1 else 0.88
            sy = rowy[src] + int(H * ey)
            gap_y = rowy[src] + H + FAR_TOP + (ln % 2) * FAR_STEP
            ax = X["far"] + ln * 20
            tgt = pg.geo[r["to"]]
            kk = into_seen[r["to"]] = into_seen.get(r["to"], -1) + 1
            ny = (kk + 1) / (n_into[r["to"]] + 1)     # 같은 대상으로 들어가는 선끼리 입구 높이를 나눈다
            ty = tgt["y"] + int(tgt["h"] * ny)
            if r["kind"] == "vendor":
                bx = X["shared"] + W + 50 + kv * 25
                kv += 1
                mode = mode_text(r["text"])
                label = short_label(cx.label("vendors", "%s>%s" % (src, r["to"])), cx.protocol(r["to"]) + (" · " + mode if mode else ""))
            else:
                bx = X["db"] + W + 40 + ks * 20
                ks += 1
                label = rel_label(*(("캐시", "Redis") if r["kind"] == "cache" else ("파일", "NFS 마운트")))
            e = pg.edge(src, r["to"], label, ex=1, ey=ey, nx=0, ny=ny, comm=r["kind"], points=[(ax, sy), (ax, gap_y), (bx, gap_y), (bx, ty)])
            pg.label_at(e, (ax + (bx - ax) * FAR_LABEL_AT[ln % len(FAR_LABEL_AT)], gap_y))
            ln += 1
    hooks = [r for r in cx.rel("webhook") if r["from"] in pg.geo and gw]
    for i, r in enumerate(hooks):
        g = pg.geo[r["from"]]
        rx = X["ext"] + W + 30 + i * 20
        ly = top - 100 - i * 22
        gx = X["gateway"] + int(W * (0.3 + 0.4 * i / max(1, len(hooks) - 1)))
        why = cx.label("webhooks", r["from"])
        pg.edge(r["from"], gw["key"], short_label("웹훅" + (" · " + why if why else ""), r["text"].strip()), ex=1, ey=0.3,
                nx=(gx - X["gateway"]) / W, ny=0, comm="webhook", points=[(rx, g["y"] + int(110 * 0.3)), (rx, ly), (gx, ly)], want=0.6)
    data = [e["key"] for e in cx.a.get("elements") or [] if e["kind"] in ("database", "cache", "volume")]
    pg.zones([("person", "person", [p["key"] for p in cx.people], None, None, None),
              ("web", "web", [w["key"] for w in webs], None, None, None),
              ("gateway", "gateway", [gw["key"]] if gw else [], None, None, None),
              ("service", "service", order, None, None, X["far"] - 10),
              ("data", "data", data, None, None, None),
              ("external", "external", [e["key"] for e in cx.kind("external")], None, None, None)], at)
    return pg


# ── 3~. 컴포넌트 (앱마다 한 쪽) ─────────────────────────────────────
def component_page(cx, app, num):
    """앱 하나의 컴포넌트. 거의 모든 컴포넌트가 쓰는 게이트웨이·DB·Redis 는 앱 경계에 선 하나로 잇고,
    컴포넌트별 선은 서비스 간 호출과 외부 연동만 남긴다. 선은 세로 구간이 겹치지 않으면 같은 통로를 함께 쓴다.
    바깥 열은 서비스 묶음을 먼저, 외부 시스템 묶음을 그 아래에 두고, 선 위 문구는 통로 바깥의 빈 가로 구간에 둔다 (스펙 0115)."""
    me = cx.els[app]
    comps = [c for c in cx.comps if c["app"] == app]
    pg = Page("comp-%s" % app, "%d. 컴포넌트 - %s" % (num, me["name"]))
    W, H, CW, CH, ROW, LANE = 220, 100, 300, 110, 160, 28
    gw = next((e["key"] for e in cx.kind("gateway")), None)
    db = "%s-db" % app
    ins, outs = [], []   # (바깥 노드, 컴포넌트, 라벨, 통신)

    for c in comps:
        for s in c["callers"]:
            if s in cx.els:
                ins.append((s, c["key"], short_label(cx.clients_label((c.get("callerClients") or {}).get(s, []), "%s>%s" % (s, app))), "feign"))
    for c in comps:
        for t, calls in sorted(c["feign"].items()):
            if t in cx.els:
                outs.append((t, c["key"], short_label(cx.clients_label([m.split(".", 1)[0] for m in calls], "%s>%s" % (app, t))), "feign"))
        for v in c["vendors"]:
            if v not in cx.els:
                continue
            # 한 외부 시스템 상자로 여러 선이 몰리므로 한 줄로 쓴다: 문구 · 통신 방식
            head = cx.vendor_label(app, c["key"], v)
            outs.append((v, c["key"], short_label(" · ".join(x for x in (head, cx.protocol(v)) if x)), "vendor"))
    # 웹훅 — 게이트웨이를 거쳐 받는 API 의 컴포넌트로 들어온다. 왼쪽(부르는 쪽)에 외부 시스템을 두고 점선으로 잇는다
    keys = {c["key"]: c for c in comps}
    for r in cx.rel("webhook"):
        if r.get("component") in keys and r["from"] in cx.els:
            why = cx.label("webhooks", r["from"])
            ins.append((r["from"], r["component"], short_label("웹훅" + (" · " + why if why else ""), r["text"].strip()), "webhook"))

    def lanes(n, comp_y, other_y):
        """세로 구간이 겹치지 않는 선끼리 같은 통로. 끝이 가까우면 한 줄로 이어 보이므로 70px 이상 띄운다."""
        spans = sorted(range(n), key=lambda i: (abs(comp_y(i) - other_y(i)), i))
        used, out = [], {}
        for i in spans:
            lo, hi = sorted((comp_y(i), other_y(i)))
            k = 0
            while any(k == ln and not (hi + 70 < a or lo - 70 > b) for a, b, ln in used):
                k += 1
            used.append((lo, hi, k))
            out[i] = k
        return out, (max(out.values()) + 1 if out else 0)

    top = 360 if (gw and any(c["public"] for c in comps)) else 180
    cy = {c["key"]: top + i * ROW for i, c in enumerate(comps)}

    def place(links):
        """바깥 상자는 잇는 컴포넌트들의 가운데 높이에 둔다. 서비스 묶음을 먼저, 외부 시스템 묶음을 그 아래에 두고 두 묶음 사이를 띄운다."""
        want = {}
        for k, comp, _, _ in links:
            want.setdefault(k, []).append(cy[comp] + CH // 2)
        pos, last, prev = {}, -10 ** 9, None
        for k, ys in sorted(want.items(), key=lambda t: (cx.els[t[0]]["kind"] == "external", sum(t[1]) / len(t[1]), t[0])):
            grp = cx.els[k]["kind"] == "external"
            gap = 40 if prev is None or prev == grp else GROUP_GAP
            y = max(int(sum(ys) / len(ys)) - H // 2, last + H + gap)
            pos[k] = last = y
            prev = grp
        return pos
    pin, pout = place(ins), place(outs)

    def frac(links, side_key, other_y):
        groups = {}
        for i, link in enumerate(links):
            groups.setdefault(side_key(link), []).append(i)
        out = {}
        for idx in groups.values():
            idx.sort(key=lambda i: (other_y(links[i]), i))
            for j, i in enumerate(idx):
                out[i] = 0.15 + 0.7 * (j + 0.5) / len(idx)
        return out
    fi_s = frac(ins, lambda l: l[0], lambda l: cy[l[1]])
    fi_d = frac(ins, lambda l: l[1], lambda l: pin[l[0]])
    fo_s = frac(outs, lambda l: l[1], lambda l: pout[l[0]])
    fo_d = frac(outs, lambda l: l[0], lambda l: cy[l[1]])
    in_y = lambda i: (pin[ins[i][0]] + int(H * fi_s[i]), cy[ins[i][1]] + int(CH * fi_d[i]))
    out_y = lambda i: (cy[outs[i][1]] + int(CH * fo_s[i]), pout[outs[i][0]] + int(H * fo_d[i]))
    li, nli = lanes(len(ins), lambda i: in_y(i)[1], lambda i: in_y(i)[0])
    lo, nlo = lanes(len(outs), lambda i: out_y(i)[0], lambda i: out_y(i)[1])

    XL = 40
    XB = XL + W + 80 + nli * LANE + 40 + COMP_GAP
    XC = XB + 60
    XBR = XC + CW + 60
    XR = XBR + 80 + nlo * LANE + 40 + COMP_GAP
    bottom = top + len(comps) * ROW - (ROW - CH)
    pg.text("<b>%s 컴포넌트</b><br>컴포넌트는 도메인 패키지(배치 앱은 Job)다. 게이트웨이·DB·Redis 는 앱 경계에 한 번만 이었다. "
            "상자 색은 계층, 선 색은 통신 종류이고, 선 위 문구는 무엇 때문에 부르는지다. 색 정의는 그림 아래 표에 있다" % escape(me["name"]), XL, 0, 1400, 50)
    pg.vertex("__b", '<font style="font-size: 16px"><b>%s</b></font><div>[Container: %s]</div>' % (escape(me["name"]), escape(me.get("tech") or "")),
              BOUNDARY.replace("connectable=0;", ""), XB, top - 60, XBR - XB, bottom - top + 120)
    at = len(pg.cells)
    for c in comps:
        if c["kind"] == "job":
            kind, desc = "Component: Spring Batch Job", c["domain"]
        else:
            kind = "Component: 도메인 패키지"
            bits = ["외부 API %d" % len(c["public"]), "내부 API %d" % len(c["internal"]), "테이블 %d" % len(c["tables"])]
            if c["redis"]:
                bits.append("Redis")
            desc = " · ".join(bits)
        pg.vertex(c["key"], box_label(c["name"], kind, desc, 15), None, XC, cy[c["key"]], CW, CH, layer="component")

    def node(prefix, k, x, y):
        e = cx.els[k]
        pg.vertex(prefix + k, box_label(e["name"], "Software System" if e["kind"] == "external" else cx.tech(e), "", 14), None, x, y, W, H,
                  layer=LAYER_OF_KIND.get(e["kind"], "service"))
    for k, y in pin.items():
        node("in:", k, XL, y)
    for k, y in pout.items():
        node("out:", k, XR, y)
    n_pub = sum(1 for c in comps if c["public"])
    if gw and n_pub:
        node("in:", gw, XB + (XBR - XB - W) // 2, top - 60 - H - 80)
        pg.edge("in:" + gw, "__b", rel_label("라우팅", "외부 API 가 있는 컴포넌트 %d개" % n_pub), ex=0.5, ey=1, nx=0.5, ny=0, comm="route")
    stores = []
    if any(c["tables"] for c in comps) and db in cx.els:
        stores.append((db, rel_label("읽기·쓰기", "JDBC · 테이블 %d개" % len({t for c in comps for t in c["tables"]})), "db"))
    if any(c["redis"] for c in comps) and "redis" in cx.els:
        stores.append(("redis", rel_label("캐시", "Redis · 컴포넌트 %d개" % sum(1 for c in comps if c["redis"])), "cache"))
    sy = bottom + 60 + 80
    span = XBR - XB
    for i, (k, lab, comm) in enumerate(stores):
        x = XB + span // 2 - (len(stores) * (W + 60) - 60) // 2 + i * (W + 60)
        node("st:", k, x, sy)
        pg.edge("__b", "st:" + k, lab, ex=(x + W / 2 - XB) / span, ey=1, nx=0.5, ny=0, comm=comm)
    free_end = XB - 40 - nli * LANE
    for i, (k, comp, label, comm) in enumerate(ins):
        a, b = in_y(i)
        lx = XB - 40 - li[i] * LANE
        e = pg.edge("in:" + k, comp, label, ex=1, ey=fi_s[i], nx=0, ny=fi_d[i], comm=comm, points=[(lx, a), (lx, b)])
        # 들어오는 선의 문구는 바깥 상자와 통로 묶음 사이의 빈 가로 구간 가운데에 둔다
        pg.label_at(e, ((XL + W + free_end) / 2, a))
    free_start = XBR + 40 + nlo * LANE + 20
    seen = {}
    for i, (k, comp, label, comm) in enumerate(outs):
        a, b = out_y(i)
        lx = XBR + 40 + lo[i] * LANE
        e = pg.edge(comp, "out:" + k, label, ex=1, ey=fo_s[i], nx=0, ny=fo_d[i], comm=comm, points=[(lx, a), (lx, b)])
        # 나가는 선의 문구는 통로 묶음이 끝난 뒤의 빈 가로 구간에 두고, 같은 대상으로 들어가는 선끼리 가로 위치를 엇갈린다
        j = seen[k] = seen.get(k, -1) + 1
        pg.label_at(e, (free_start + (XR - free_start) * (0.5, 0.3, 0.7)[j % 3], b))

    def side(prefix, pos, title):
        svc = ["%s%s" % (prefix, k) for k in pos if cx.els[k]["kind"] != "external"]
        ext = ["%s%s" % (prefix, k) for k in pos if cx.els[k]["kind"] == "external"]
        return [(prefix + "service", "service", svc, title, None, None), (prefix + "external", "external", ext, "외부 시스템", None, None)]
    pg.zones(side("in:", pin, "부르는 서비스") + side("out:", pout, "부르는 대상 서비스") +
             [("gateway", "gateway", ["in:" + gw] if gw and n_pub else [], None, None, None),
              ("data", "data", ["st:" + k for k, _, _ in stores], None, None, None)], at)
    return pg


# ── 조립 ──────────────────────────────────────────────────────────────
def build_pages(arch, project=None):
    """구성도 메타데이터 → 쪽 목록. 메타데이터가 없으면 빈 목록이다. 컴포넌트가 없는 앱은 쪽을 만들지 않고 번호를 이어 붙인다.
    개요를 뺀 쪽마다 쓰인 계층·통신의 색 정의 범례를 붙인다."""
    if not (arch or {}).get("present"):
        return []
    cx = _Ctx(arch, project)
    apps = [e["key"] for e in arch["elements"] if e["kind"] in ("service", "batch", "gateway") and any(c["app"] == e["key"] for c in cx.comps)]
    pages = [overview_page(cx), context_page(cx), container_page(cx)] + [component_page(cx, a, 3 + i) for i, a in enumerate(apps)]
    for p in pages:
        if p.pid != "overview":
            p.color_legend()
        p.place_labels()
    return pages
