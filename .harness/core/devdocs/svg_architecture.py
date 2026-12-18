"""소프트웨어 구성도 셀 모델 → 인라인 SVG (스펙 0081).

`drawio_architecture` 가 만든 쪽을 XML 로 다시 읽지 않고 바로 그린다. 다루는 도형은 생성기가 쓰는 묶음뿐이다:
C4 사람·둥근 사각형·원통·점선 경계·계층 영역 상자·글상자·직교 연결선. 화살촉은 선 색마다 따로 두어 선과 같은 색이다 (스펙 0115). 범례는 SVG 에 넣지 않는다. 그림과 함께 줄어들면 읽을 수
없어서, 렌더러가 그림 틀 아래에 HTML 표로 붙인다. 글자는 fill 을 직접 갖고 판이 그림 뒤에 깔리므로, 내려받은 SVG 를
어두운 배경에서 열어도 읽힌다."""

from html import escape

from core.devdocs.drawio_architecture import label_lines, parse_style, point_at, text_w

FONT = 'Pretendard, "Malgun Gothic", "Apple SD Gothic Neo", system-ui, sans-serif'


def _f(v):
    """좌표 표기 — 정수면 정수로, 아니면 소수 한 자리. 같은 입력이면 같은 문자열이다."""
    r = round(v, 1)
    return "%d" % r if r == int(r) else "%.1f" % r


def _text(lines, x, y, w, h, align="center", valign="middle", pad=6):
    if not lines:
        return ""
    heights = [max(r[1] for r in ln) * 1.25 for ln in lines]
    total = sum(heights)
    cy = y + pad if valign == "top" else y + h - pad - total if valign == "bottom" else y + (h - total) / 2
    out = []
    for ln, lh in zip(lines, heights):
        tx, anchor = (x + pad, "start") if align == "left" else (x + w / 2, "middle")
        spans = "".join('<tspan font-size="%g"%s fill="%s">%s</tspan>' % (s, ' font-weight="700"' if b else "", c, escape(t, quote=False))
                        for t, s, b, c in ln)
        out.append('<text x="%s" y="%s" text-anchor="%s">%s</text>' % (_f(tx), _f(cy + lh * 0.8), anchor, spans))
        cy += lh
    return "".join(out)


def _dash(st):
    return ' stroke-dasharray="%s"' % st.get("dashPattern", "6 4") if st.get("dashed") == "1" else ""


def _shape(st, x, y, w, h):
    common = 'fill="%s" stroke="%s"%s' % (st.get("fillColor", "#FFFFFF"), st.get("strokeColor", "#000000"), _dash(st))
    shape = st.get("shape", "")
    if shape == "mxgraph.c4.person2":
        r = w * 0.2
        return ('<circle cx="%s" cy="%s" r="%s" %s/><rect x="%s" y="%s" width="%s" height="%s" rx="%s" %s/>'
                % (_f(x + w / 2), _f(y + r), _f(r), common, _f(x), _f(y + h * 0.36), _f(w), _f(h * 0.64), _f(w * 0.2), common))
    if shape == "cylinder3":
        ry, rx = float(st.get("size", 15)) * 0.6, w / 2
        body = tuple(_f(v) for v in (x, y + ry, x, y + h - ry, rx, ry, x + w, y + h - ry, x + w, y + ry, rx, ry, x, y + ry))
        return ('<path d="M%s,%s L%s,%s A%s,%s 0 0 0 %s,%s L%s,%s A%s,%s 0 0 0 %s,%s Z" %s/>' % (body + (common,))
                + '<ellipse cx="%s" cy="%s" rx="%s" ry="%s" %s/>' % (_f(x + rx), _f(y + ry), _f(rx), _f(ry), common))
    rx = 0
    if st.get("rounded") == "1":
        a = float(st.get("arcSize", 10))
        rx = a if st.get("absoluteArcSize") == "1" else min(w, h) * a / 100
    return '<rect x="%s" y="%s" width="%s" height="%s" rx="%s" %s/>' % (_f(x), _f(y), _f(w), _f(h), _f(rx), common)


def _label_box(st, x, y, w, h):
    shape = st.get("shape", "")
    if shape == "mxgraph.c4.person2":
        return x, y + h * 0.36, w, h * 0.64
    if shape == "cylinder3":
        ry = float(st.get("size", 15)) * 0.6
        return x, y + ry * 2, w, h - ry * 2
    return x, y, w, h


def page_svg(pg):
    """쪽 하나 → (svg 문자열, viewBox). 그리는 순서: 판 → 도형 → 선 → 선 라벨 → 도형 라벨."""
    shapes, texts, edges, labels, xs, ys = [], [], [], [], [], []
    for c in pg.cells:
        if c["kind"] != "vertex":
            continue
        st = parse_style(c["style"])
        x, y, w, h = c["x"], c["y"], c["w"], c["h"]
        xs += [x, x + w]
        ys += [y, y + h]
        if not st.get("text"):
            shapes.append(_shape(st, x, y, w, h))
        if c["value"]:
            lx, ly, lw, lh = _label_box(st, x, y, w, h)
            lines = label_lines(c["value"], float(st.get("fontSize", 12)), st.get("fontColor", "#000000"), lw - 12, bold=st.get("fontStyle") == "1")
            texts.append(_text(lines, lx, ly, lw, lh, align=st.get("align", "center"), valign=st.get("verticalAlign", "middle"),
                               pad=float(st.get("spacing", 6))))
    markers = {}
    for e in pg.cells:
        if e["kind"] != "edge":
            continue
        st = parse_style(e["style"])
        poly = pg.path(e)
        color = st.get("strokeColor", "#828282")
        # marker id 는 색 값에서 정한다. 같은 입력이면 같은 id 다
        marker = markers.setdefault(color, "arrow-%s-%s" % (pg.pid, color.lstrip("#").lower()))
        xs += [p[0] for p in poly]
        ys += [p[1] for p in poly]
        edges.append('<path d="M%s" fill="none" stroke="%s" stroke-width="%s"%s marker-end="url(#%s)"/>'
                     % (" L".join("%s,%s" % (_f(p[0]), _f(p[1])) for p in poly), color,
                        st.get("strokeWidth", "1"), _dash(st), marker))
        if e["value"]:
            lines = label_lines(e["value"], float(st.get("fontSize", 10)), st.get("fontColor", "#404040"), 0)
            lw = max(sum(text_w(t, s, b) for t, s, b, _ in ln) for ln in lines) + 6
            lh = sum(max(r[1] for r in ln) * 1.25 for ln in lines) + 2
            px, py = point_at(poly, e["pos"])
            labels.append('<rect x="%s" y="%s" width="%s" height="%s" fill="#FFFFFF" fill-opacity="0.92"/>'
                          % (_f(px - lw / 2), _f(py - lh / 2), _f(lw), _f(lh)))
            labels.append(_text(lines, px - lw / 2, py - lh / 2, lw, lh, pad=1))
    defs = "".join('<marker id="%s" viewBox="0 0 10 10" refX="9.5" refY="5" markerWidth="9" markerHeight="9" orient="auto">'
                   '<path d="M0,1 L10,5 L0,9 Z" fill="%s"/></marker>' % (mid, color) for color, mid in sorted(markers.items(), key=lambda t: t[1]))
    m = 40
    vx, vy = int(min(xs)) - m, int(min(ys)) - m
    vw, vh = int(max(xs) + 0.999) - int(min(xs)) + 2 * m, int(max(ys) + 0.999) - int(min(ys)) + 2 * m
    svg = ('<svg class="ovsvg" xmlns="http://www.w3.org/2000/svg" data-vb="%d %d %d %d" font-family=\'%s\' role="img" aria-label="%s">'
           '<defs>%s</defs><g class="vp">'
           '<rect x="%d" y="%d" width="%d" height="%d" rx="4" fill="#EEF1F5" stroke="#C9D1DB"/>%s%s%s%s</g></svg>') % (
        vx, vy, vw, vh, FONT, escape(pg.name), defs, vx, vy, vw, vh, "".join(shapes), "".join(edges), "".join(labels), "".join(texts))
    return svg


TOOLBAR = ('<div class="ovbar"><b>%s</b><button type="button" data-zo aria-label="축소">−</button><span data-z>100%%</span>'
           '<button type="button" data-zi aria-label="확대">+</button><button type="button" data-fit>맞춤</button>'
           '<button type="button" data-dl>SVG 저장</button><button type="button" data-max>크게 보기</button></div>')


def figure(pg, file_name, cls=""):
    """그림 틀 — 도구 막대 + 인라인 SVG. 이동·확대·저장은 assets/architecture.js 가 붙인다."""
    return '<figure class="ovfig%s" data-file="%s" aria-label="%s">%s%s</figure>' % (
        (" " + cls) if cls else "", escape(file_name), escape(pg.name), TOOLBAR % escape(pg.name), page_svg(pg))
