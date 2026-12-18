"""업무 흐름도 — 기능 정의서의 흐름을 정해진 격자에 놓고 SVG 로 그린다 (스펙 0130 · ADR h0113).

에이전트는 흐름 데이터(`## 흐름 요약` 표)만 쓰고, 좌표·색·모양은 여기서만 정한다. 흐름도마다 디자인을 따로 만들지 않는다.
정상 흐름은 한 세로축에 놓고, 예외는 그 단계의 오른쪽 열에, 조건 마름모의 `아니오` 는 왼쪽 통로로 돌아 다음 단계에
들어간다. 연결선은 모두 직각이고, 노드는 같은 역할이면 같은 폭이다. 화면 표시·다른 업무의 상태 변화 같은 `정책` 행은
노드로 그리지 않고 붙는 단계의 노드에 건수만 보인 뒤 그림 밖 목록에 싣는다.

글자 폭은 브라우저 없이 어림한다. 한글·기호는 글자 크기 그대로, 영문·숫자는 0.62 배로 넉넉히 잡아 줄을 나눈다.
실제 글꼴로 넘치는지는 브라우저 검증(`test_plan_docs_flow_render.py`)이 잰다.
"""

from html import escape

# 노드 유형별 (배경, 테두리, 글자) — 흐름도 색의 유일한 원본이다. 바꾸면 기준 샘플이 함께 바뀐다
TOKENS = {
    "start": ("#1E293B", "#1E293B", "#FFFFFF"),
    "proc": ("#EFF6FF", "#93C5FD", "#1E40AF"),
    "dec": ("#FFFBEB", "#FCD34D", "#92400E"),
    "end": ("#ECFDF5", "#86EFAC", "#166534"),
    "exc": ("#FEF2F2", "#FCA5A5", "#991B1B"),
    "ext": ("#F5F3FF", "#C4B5FD", "#5B21B6"),
    "note": ("#F8FAFC", "#CBD5E1", "#475569"),
}
LINE, MUTED, STAGE_BG, STAGE_LINE = "#64748B", "#64748B", "#F8FAFC", "#E2E8F0"
FONT = 'Pretendard, "Noto Sans KR", "Malgun Gothic", sans-serif'
# 크기 토큰(px)
NODE_W = 208          # 처리·조건·예외 노드 폭 (180~240)
NODE_MIN_H = 48
PAD = 16              # 노드 안 여백
TITLE, SUB, LABEL, STAGE = 14, 12, 12, 16
LINE_H = 20           # 제목 한 줄 높이
SUB_H = 16
GAP_Y = 40            # 세로 노드 간격 (40~56)
GAP_X = 96            # 정상 축과 예외 열 사이 — 연결선 글자가 들어간다 (48~64 에 글자 칸을 더했다)
EXC_GAP = 12          # 한 단계의 예외 상자 사이
LANE = 44             # 왼쪽 건너뛰기 통로와 노드 사이 — '아니오' 글자가 마름모 밖에 들어간다
GROUP_PAD = 24
GROUP_HEAD = 36
RADIUS = 8
EDGE = 1.5
MARGIN = 16
DEC_MIN_H = 72
DIA_TEXT = 0.6        # 마름모 폭 가운데 글자에 쓰는 비율
TERM_W, TERM_H = 128, 40
# 결과 종류 → (노드 유형, 모양, 점선인가). 거부·변경 없음은 처리가 멈추는 예외 종료다 (스펙 0112 의 종류를 그대로 쓴다)
KIND_STYLE = {"거부": ("exc", "cap", False), "변경 없음": ("exc", "cap", False), "다른 경로": ("proc", "box", False),
              "대상 제외": ("note", "box", True), "유지": ("note", "box", True), None: ("exc", "box", True)}


def text_w(s, size):
    """글자 폭 어림(px). 넘치지 않게 넉넉히 잡는다."""
    w = 0.0
    for c in s:
        o = ord(c)
        if c == " ":
            w += size * 0.33
        elif o >= 0x2000:
            w += size
        elif c.isalnum():
            w += size * 0.62
        else:
            w += size * 0.4
    return w


def wrap(s, width, size):
    """낱말 단위로 줄을 나눈다. 한 낱말이 줄보다 길면 글자 단위로 자른다."""
    lines, cur = [], ""
    for word in s.split():
        cand = (cur + " " + word) if cur else word
        if text_w(cand, size) <= width:
            cur = cand
            continue
        if cur:
            lines.append(cur)
        cur = ""
        for c in word:
            if text_w(cur + c, size) > width and cur:
                lines.append(cur)
                cur = ""
            cur += c
    if cur:
        lines.append(cur)
    # 마지막 줄이 한두 글자로 처지면 앞 줄의 끝 낱말을 내려 줄 길이를 고르게 한다
    while len(lines) > 1 and text_w(lines[-1], size) < width * 0.35 and " " in lines[-2]:
        head, word = lines[-2].rsplit(" ", 1)
        moved = word + " " + lines[-1]
        if text_w(moved, size) > width:
            break
        lines[-2], lines[-1] = head, moved
    return lines or [""]


class Node:
    __slots__ = ("id", "kind", "shape", "lines", "sub", "w", "h", "x", "y", "href", "dashed", "title")

    def __init__(self, nid, kind, shape, text, sub="", w=NODE_W, href="", dashed=False, size=TITLE):
        self.id, self.kind, self.shape, self.sub, self.href, self.dashed = nid, kind, shape, sub, href, dashed
        self.title = text
        # 마름모 안 글자 상자는 폭 w_t, 높이 h_t 일 때 w_t/w + h_t/h <= 1 이어야 꼭짓점 밖으로 나가지 않는다
        inner = (w - 2 * PAD) if shape != "dia" else (w * DIA_TEXT)
        self.lines = []
        for part in text.split("\n"):
            self.lines += wrap(part, inner, size)
        self.sub = wrap(sub, inner, SUB) if sub else []
        self.w = w
        body = len(self.lines) * LINE_H + len(self.sub) * SUB_H
        if shape == "dia":
            self.h = max(DEC_MIN_H, body / (1 - DIA_TEXT) + 8)
        elif shape == "term":
            self.h = TERM_H
        else:
            self.h = max(NODE_MIN_H, body + 2 * 12)
        self.x = self.y = 0.0

    @property
    def cx(self):
        return self.x + self.w / 2

    @property
    def cy(self):
        return self.y + self.h / 2


def build(steps, exc_groups, rules, moved, terminals=True):
    """흐름도 하나의 노드·연결선·묶음을 놓는다.

    steps: [{n, label, cond, gate, skip, kind('proc'|'ext'), stage}] — gate 는 이 단계 앞에 조건 마름모가 서는지,
           skip 은 아니오가 들어갈 단계 번호(없으면 정상 종료)
    exc_groups: {단계: [{first, conds, result, kind}]}
    rules: {단계: 건수} — 노드 밖 규칙 목록으로 보낸 행
    moved: {단계: 예외 건수} — 아래 단계별 그림으로 보낸 예외
    terminals: 시작·정상 종료를 그리는가. 단계별 예외 그림은 그 단계 하나와 예외만 그린다
    """
    nodes, edges, groups = [], [], []
    start = Node("start", "start", "term", "시작", w=TERM_W)
    end = Node("end", "end", "term", "정상 종료", w=TERM_W)
    main = [start] if terminals else []      # 정상 축의 노드 차례
    nodes += main
    entry = {}                     # 단계 → 들어가는 노드(마름모가 있으면 마름모)
    step_node, dia = {}, {}
    for s in steps:
        if s["gate"]:
            d = Node("d%d" % s["n"], "dec", "dia", s["cond"], href="#flow-b-%d" % s["n"])
            nodes.append(d)
            main.append(d)
            dia[s["n"]] = d
        # 단계의 주체는 원문 문장에만 있다. 첫 낱말로 사람·시스템을 추측해 노드에 쓰지 않는다
        # 그림 밖으로 보낸 것은 노드 안 보조 글자로 건수만 알린다. 개수만 있는 상자는 그리지 않는다 (스펙 0112)
        sub = " · ".join(x for x in ("규칙 %d건" % rules.get(s["n"], 0), "예외 %d건은 아래 그림" % moved.get(s["n"], 0))
                         if not x.startswith(("규칙 0건", "예외 0건")))
        nd = Node("s%d" % s["n"], s["kind"], "box", s["label"], sub=sub, href="#flow-b-%d" % s["n"])
        nodes.append(nd)
        main.append(nd)
        step_node[s["n"]] = nd
        entry[s["n"]] = dia.get(s["n"], nd)
    if terminals:
        nodes.append(end)
        main.append(end)
    # 같은 역할의 노드는 같은 크기다 — 정상 축의 처리 노드는 그림 안에서 가장 높은 것에 맞춘다
    tall = max([nd.h for nd in step_node.values()] or [NODE_MIN_H])
    for nd in step_node.values():
        nd.h = tall

    # 세로 배치 — 업무 단계가 바뀌는 자리에 묶음 머리 높이를 둔다. 한 행의 높이는 단계 노드와 그 예외 열 중 큰 쪽이다
    stage_of = {}
    for s in steps:
        stage_of[step_node[s["n"]].id] = s["stage"]
        if s["n"] in dia:
            stage_of[dia[s["n"]].id] = s["stage"]
    has_groups = any(s["stage"] for s in steps)
    left = MARGIN + (LANE + 8 if dia else 0) + (GROUP_PAD if has_groups else 0)
    cx = left + NODE_W / 2
    exc_x = cx + NODE_W / 2 + GAP_X
    y = MARGIN
    prev_stage = object()
    exc_nodes = []
    for nd in main:
        st = stage_of.get(nd.id)
        if has_groups and st != prev_stage:
            if groups and groups[-1]["open"]:
                groups[-1]["bottom"] = y - GAP_Y + GROUP_PAD
                groups[-1]["open"] = False
                y += GROUP_PAD
            if st:
                groups.append({"name": st, "top": y, "open": True})
                y += GROUP_HEAD + GROUP_PAD / 2
            prev_stage = st
        nd.x, nd.y = cx - nd.w / 2, y
        row_bottom = y + nd.h
        n = int(nd.id[1:]) if nd.id[0] == "s" and nd.id[1:].isdigit() else None
        boxes = []
        for g in (exc_groups.get(n, []) if n else []):
            k, shape, dashed = KIND_STYLE.get(g["kind"], KIND_STYLE[None])
            # 조건이 여럿이면 줄이 나뉘어도 몇 개인지 읽히게 조건마다 앞에 점을 찍는다
            conds = g["conds"] if len(g["conds"]) == 1 else ["· " + c for c in g["conds"]]
            text = "\n".join(conds) + ("\n→ " + g["result"] if g["result"] else "")
            boxes.append((Node("e%d" % g["first"], k, shape, text, href="#flow-e-%d" % g["first"], dashed=dashed, size=13),
                          g["kind"] or "예외"))
        by = y
        for i, (b, label) in enumerate(boxes):
            b.x = exc_x
            b.y = (nd.cy - b.h / 2) if i == 0 and b.h <= nd.h else by
            by = b.y + b.h + EXC_GAP
            row_bottom = max(row_bottom, b.y + b.h)
            nodes.append(b)
            exc_nodes.append(b)
            edges.append({"kind": "exc", "src": nd.id, "dst": b.id, "pts": [(nd.x + nd.w, nd.cy), (nd.x + nd.w + 16, nd.cy), (nd.x + nd.w + 16, b.cy), (b.x, b.cy)],
                          "label": label, "dashed": b.dashed, "label_at": (nd.x + nd.w + 16 + 6, b.cy - 6)})
        y = row_bottom + GAP_Y
    if groups and groups[-1]["open"]:
        groups[-1]["bottom"] = y - GAP_Y + GROUP_PAD
        groups[-1]["open"] = False

    # 정상 축 연결 — 마름모의 예는 아래로, 아니오는 왼쪽 통로로 돌아 건너뛸 단계의 위로 들어간다
    for a, b in zip(main, main[1:]):
        lab = "예" if a.shape == "dia" else ""
        edges.append({"kind": "main", "src": a.id, "dst": b.id, "pts": [(a.cx, a.y + a.h), (b.cx, b.y)], "label": lab,
                      "label_at": (a.cx + 8, a.y + a.h + 14)})
    lane_x = cx - NODE_W / 2 - LANE
    for s in steps:
        if s["n"] in dia:
            d = dia[s["n"]]
            target = entry.get(s["skip"], end) if s["skip"] else end
            # 묶음의 첫 노드로 들어가면 묶음 머리 글자 아래로 지난다
            first = any(abs(g["top"] + GROUP_HEAD + GROUP_PAD / 2 - target.y) < 1 for g in groups)
            ty = target.y - (10 if first else GAP_Y / 2)
            edges.append({"kind": "skip", "src": d.id, "dst": target.id, "pts": [(d.x, d.cy), (lane_x, d.cy), (lane_x, ty), (cx, ty), (cx, target.y)],
                          "label": "아니오", "label_at": (lane_x + 4, d.cy - 6)})
    right = max([nd.x + nd.w for nd in nodes] + [cx + NODE_W / 2]) + MARGIN
    right += GROUP_PAD if has_groups else 0
    for g in groups:
        g["left"] = lane_x - 8 if dia else cx - NODE_W / 2 - GROUP_PAD
        g["right"] = right - MARGIN
        g["text_x"] = cx - NODE_W / 2       # 묶음 제목은 노드 왼쪽 끝에 맞춘다. 왼쪽 통로와 떨어진다
    height = max([nd.y + nd.h for nd in nodes] + [g["bottom"] for g in groups]) + MARGIN
    return {"nodes": nodes, "edges": edges, "groups": groups, "w": right, "h": height, "main": main}


def _shape(nd):
    bg, line, fg = TOKENS[nd.kind]
    dash = ' stroke-dasharray="5 4"' if nd.dashed else ""
    common = 'fill="%s" stroke="%s" stroke-width="%s"%s' % (bg, line, EDGE, dash)
    if nd.shape == "dia":
        x, y, w, hh = nd.x, nd.y, nd.w, nd.h
        return '<polygon points="%.1f,%.1f %.1f,%.1f %.1f,%.1f %.1f,%.1f" %s/>' % (
            x + w / 2, y, x + w, y + hh / 2, x + w / 2, y + hh, x, y + hh / 2, common)
    r = nd.h / 2 if nd.shape in ("term", "cap") else RADIUS
    return '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%.1f" %s/>' % (nd.x, nd.y, nd.w, nd.h, r, common)


def _text(nd):
    bg, line, fg = TOKENS[nd.kind]
    body = len(nd.lines) * LINE_H + len(nd.sub) * SUB_H
    y = nd.cy - body / 2
    out = []
    for ln in nd.lines:
        out.append('<text class="fl-t" x="%.1f" y="%.1f" fill="%s">%s</text>' % (nd.cx, y + LINE_H - 5, fg, escape(ln)))
        y += LINE_H
    for ln in nd.sub:
        out.append('<text class="fl-sub" x="%.1f" y="%.1f" fill="%s">%s</text>' % (nd.cx, y + SUB - 1, fg, escape(ln)))
        y += SUB_H
    return "".join(out)


def svg(lay, uid, label):
    """배치 결과 → SVG 한 장. 글꼴·색은 SVG 안의 style 에 있어 내보낸 파일도 같은 모양이다."""
    w, hh = lay["w"], lay["h"]
    arrow = "fl-a-%s" % uid
    out = ['<svg class="fl" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %.0f %.0f" width="%.0f" height="%.0f" role="img" '
           'aria-label="%s" data-flow="1">' % (w, hh, w, hh, escape(label, quote=True)),
           '<style>.fl text{font-family:%s;text-anchor:middle}.fl .fl-t{font-size:%dpx;font-weight:600}'
           '.fl .fl-sub{font-size:%dpx;opacity:.8}.fl .fl-l{font-size:%dpx;fill:%s;text-anchor:start}'
           '.fl .fl-g{font-size:%dpx;font-weight:700;fill:#334155;text-anchor:start}.fl a:focus-visible>*:first-child,'
           '.fl a:hover>*:first-child{stroke:#2563EB;stroke-width:2.5}</style>' % (FONT, TITLE, SUB, LABEL, MUTED, STAGE),
           '<defs><marker id="%s" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
           '<path d="M0,0L10,5L0,10z" fill="%s"/></marker></defs>' % (arrow, LINE),
           '<rect width="100%" height="100%" fill="#FFFFFF"/>']
    for i, g in enumerate(lay["groups"], 1):
        out.append('<g class="fl-stage"><rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%d" fill="%s" stroke="%s"/>'
                   '<text class="fl-g" x="%.1f" y="%.1f">%d. %s</text></g>' % (
                       g["left"], g["top"], g["right"] - g["left"], g["bottom"] - g["top"], RADIUS, STAGE_BG, STAGE_LINE,
                       g["text_x"], g["top"] + 24, i, escape(g["name"])))
    for i, e in enumerate(lay["edges"]):
        d = "M" + " L".join("%.1f,%.1f" % p for p in e["pts"])
        dash = ' stroke-dasharray="5 4"' if e.get("dashed") else ""
        out.append('<path class="fl-e fl-e--%s" data-e="%d" data-src="%s" data-dst="%s" d="%s" fill="none" stroke="%s" '
                   'stroke-width="%s"%s marker-end="url(#%s)"/>' % (e["kind"], i, e["src"], e["dst"], d, LINE, EDGE, dash, arrow))
    for i, e in enumerate(lay["edges"]):
        if e["label"]:
            x, y = e["label_at"]
            out.append('<text class="fl-l" data-e="%d" x="%.1f" y="%.1f">%s</text>' % (i, x, y, escape(e["label"])))
    for nd in lay["nodes"]:
        inner = _shape(nd) + _text(nd)
        tip = "<title>%s</title>" % escape(nd.title.replace("\n", " "))
        if nd.href:
            out.append('<a class="fl-n fl-n--%s" href="%s" data-n="%s">%s%s</a>' % (nd.kind, nd.href, nd.id, inner, tip))
        else:
            out.append('<g class="fl-n fl-n--%s" data-n="%s">%s%s</g>' % (nd.kind, nd.id, inner, tip))
    out.append("</svg>")
    return "".join(out)


def legend(kinds):
    """쓰인 노드 유형만 범례로 — 색과 모양을 함께 보인다. 색은 TOKENS 에서 온다."""
    names = (("start", "term", "시작"), ("proc", "box", "처리"), ("ext", "box", "외부 시스템"), ("dec", "dia", "조건 판단"),
             ("end", "term", "정상 종료"), ("exc", "cap", "예외 종료"), ("note", "box", "단서·참고"))
    out = []
    for k, shape, name in names:
        if k not in kinds:
            continue
        bg, line, _ = TOKENS[k]
        r = {"term": 6, "cap": 6, "box": 3, "dia": 0}[shape]
        rot = ";transform:rotate(45deg) scale(.8)" if shape == "dia" else ""
        dash = "dashed" if k == "note" else "solid"
        out.append('<li><span class="fl-key" style="background:%s;border:1.5px %s %s;border-radius:%dpx%s"></span>%s</li>'
                   % (bg, dash, line, r, rot, name))
    return '<ul class="fl-legend">%s</ul>' % "".join(out)
