"""소프트웨어 구성도 HTML (스펙 0078·0081·0115). C4 의 세 단계(컨텍스트·컨테이너·컴포넌트)를 엔진이 배치한 인라인 SVG 로 그리고,
그림마다 아래에 색 정의 표(계층·통신)와 표를 싣는다. 그림은 보기 위한 것이고, 표는 근거·대조를 위한 것이다.
편집용 원본은 같은 셀 모델에서 쓴 `<프로젝트>-architecture.drawio` 다. 개요(0)는 산출물 개요의 `시스템 개요` 절에 있다.
사람이 적을 자리가 비어 있으면 짓지 않고 `미기재` 로 둔다."""

from core.devdocs import architecture as arch_mod
from core.devdocs import drawio_architecture as drawio
from core.devdocs import svg_architecture as svg

ISSUE_LABEL = {"routeUnresolved": "대상을 정하지 못한 라우트", "uriMissing": "주소 키 없는 서비스 호출", "uriUnused": "호출 없는 주소 키",
               "noPeople": "사람(액터) 미기재", "staleGuide": "수집 결과에 없는 가이드 키", "noLabel": "선 위 문구 없음",
               "guessLabel": "선 위 문구 추정"}


def _h(s):
    from core.devdocs.render import h
    return h(s)


def _src(kind):
    return ('<span class="badge s-CONFIRMED" title="코드·설정에서 자동으로 읽었다">자동</span>' if kind == "auto" else
            '<span class="badge s-INFERRED" title="architecture-guides.json 에 사람이 적는다">수기</span>')


def _missing(text="미기재"):
    return '<span class="badge s-UNKNOWN">%s</span>' % _h(text)


def _table(header, rows, cls="grid"):
    head = "".join("<th>%s</th>" % _h(c) for c in header)
    body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % c for c in r) for r in rows)
    return '<div class="scroll"><table class="%s"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (cls, head, body)


def legend_tables(pg):
    """색 정의 범례. 그림 안에 넣으면 그림과 함께 줄어 읽을 수 없어서 그림 틀 아래 HTML 표로 붙인다. 첫 칸은 색 견본이다 (스펙 0115)."""
    out = []
    for lg in pg.legends:
        def cell(i, c):
            if i == 0 and lg.get("swatch"):
                return drawio.swatch_html(lg["swatch"], c)
            if i == 0 or (i == 1 and lg.get("swatch")):
                return "<b>%s</b>" % _h(c)
            return _missing() if c is None else _h(c)
        rows = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % cell(i, c) for i, c in enumerate(r)) for r in lg["rows"])
        out.append('<div class="ovlegend" data-legend="%s"><p class="ovlegend-t"><b>%s</b></p><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
                   % (_h(lg["kind"]), _h(lg["title"]), "".join("<th>%s</th>" % _h(x) for x in lg["headers"]), rows))
    return "".join(out)


def figure_block(pg, project):
    """그림 하나: 그림 틀(도구 막대 + 인라인 SVG)과 색 정의 범례. 편집용 원본은 페이지 맨 위 한 곳에서 내려받는다 (스펙 0115)."""
    name = drawio.drawio_name(project)
    cls = "ovfig-overview" if pg.pid == "overview" else ""   # 개요는 틀 높이가 다르다 (720px, 나머지 820px)
    return svg.figure(pg, "%s-%s.svg" % (name[:-len(".drawio")], pg.pid), cls) + legend_tables(pg)


def download_block(pages, project):
    """편집용 원본 내려받기 — 페이지 맨 위에 하나만 둔다 (스펙 0115).

    `file://` 로 연 페이지에서는 크롬 계열 브라우저가 링크의 download 속성을 무시하고 `.drawio` 를 문서로 연다.
    그래서 build 가 쓰는 것과 같은 XML 을 `drawio-src` 에 싣고, architecture.js 가 그 내용으로 내려준다.
    href 는 서버로 열 때와 스크립트가 꺼졌을 때 쓰는 실제 파일 경로다. 셀 값은 속성으로 이스케이프되어 `</script` 가
    나오지 않지만, 나오면 싣지 않고 링크만 둔다."""
    if not pages:
        return ""
    name = drawio.drawio_name(project)
    xml = drawio.drawio_xml(pages)
    src = "" if "</script" in xml.lower() else '<script type="text/plain" id="drawio-src">%s</script>' % xml
    return ('<div class="drawio-download" id="drawio-download"><p class="sub"><b>편집용 원본</b> '
            '<a class="drawio-btn" href="%s" download="%s">draw.io 파일 내려받기</a> %s · %d쪽(%s ~ %s). '
            'draw.io 에서 열어 쪽을 골라 고친다.</p></div>%s'
            % (_h(name), _h(name), _h(name), len(pages), _h(pages[0].name), _h(pages[-1].name), src))


def _fig(pages, pid, project):
    pg = next((p for p in pages if p.pid == pid), None)
    return figure_block(pg, project) if pg else ""


def _ev(e):
    from core.devdocs.render import evs
    return evs(e) if e else '<span class="sub">-</span>'


def _desc(x):
    return _h(x["description"]) if x.get("description") else _missing()


def _name(els, key):
    e = els.get(key)
    return _h(e["name"]) if e else "<code>%s</code>" % _h(key)


def _api_links(ids, amap):
    from core.devdocs.render import anchor
    if not ids:
        return '<span class="sub">-</span>'
    items = "".join("<li><a href='../api/index.html#%s'>%s</a> <span class='sub mono'>%s %s</span></li>"
                    % (anchor("a", i), _h((amap.get(i) or {}).get("title") or i), _h((amap.get(i) or {}).get("method") or ""),
                       _h((amap.get(i) or {}).get("path") or "")) for i in ids)
    return "<details><summary>%d개</summary><ul class='plain'>%s</ul></details>" % (len(ids), items)


def _table_links(names):
    from core.devdocs.render import anchor
    if not names:
        return '<span class="sub">-</span>'
    items = ", ".join("<a href='../tables/index.html#%s'><code>%s</code></a>" % (anchor("t", n), _h(n)) for n in names)
    return "<details><summary>%d개</summary>%s</details>" % (len(names), items)


# ── 절 ─────────────────────────────────────────────────────────
def _sec_context(a, project, pages):
    from core.devdocs.render import anchor
    els = {e["key"]: e for e in a["elements"]}
    out = ['<h2 id="context">1. 시스템 컨텍스트</h2>',
           "<p class='sub'>시스템을 상자 하나로 보고, 그 시스템을 쓰는 사람과 시스템이 기대는 외부 시스템만 그린다.</p>"]
    out.append(_fig(pages, "context", project))
    out.append("<h3>사람 %s</h3>" % _src("guide"))
    if a["people"]:
        rows = [[_h(p["name"]), _desc(p), ", ".join(_name(els, u) for u in p["uses"]) or '<span class="sub">-</span>'] for p in a["people"]]
        out.append(_table(("사람", "설명", "쓰는 웹 앱"), rows))
    else:
        out.append("<p>%s <code>%s</code> 의 <code>people</code> 에 적는다.</p>" % (_missing(), _h(a["guidesFile"])))
    ext = [e for e in a["elements"] if e["kind"] == "external"]
    out.append("<h3>외부 시스템</h3>")
    if ext:
        rows = []
        for e in ext:
            users = sorted({r["from"] for r in a["relations"] if r["to"] == e["key"]} | {r["to"] for r in a["relations"] if r["from"] == e["key"]})
            link = ("<a href='../external/index.html#%s'>%s</a>" % (anchor("x", e["key"]), _h(e["name"]))) if e.get("vendor") else _h(e["name"])
            rows.append([link, _desc(e), ", ".join(_name(els, u) for u in users), _src("auto" if e["source"] == "auto" else "guide")])
        out.append(_table(("외부 시스템", "설명", "주고받는 구성 요소", "출처"), rows))
    else:
        out.append("<p>없음</p>")
    return "\n".join(out)


def _sec_container(a, project, pages):
    els = {e["key"]: e for e in a["elements"]}
    out = ['<h2 id="container">2. 컨테이너</h2>',
           "<p class='sub'>따로 배포·실행되는 단위(웹 앱·게이트웨이·서비스·배치)와 저장소, 그 사이의 호출을 그린다. "
           "관측성 인프라는 로그 및 모니터링 명세서, 비밀값 저장소는 환경설정 명세서, 배포 파이프라인은 형상관리 및 배포 명세서에 있다.</p>"]
    out.append(_fig(pages, "container", project))
    out.append("<h3>구성 요소 %s</h3>" % _src("auto"))
    rows = []
    for e in a["elements"]:
        if e["kind"] == "external":
            continue
        extra = []
        if e.get("port"):
            extra.append("포트 %d" % e["port"])
        if e.get("tables"):
            extra.append("테이블 %d" % e["tables"])
        if e.get("ref"):
            extra.append("접속 <code>%s</code>" % _h(e["ref"]))
        if e.get("screens"):
            extra.append("화면 %d" % e["screens"])
        if e.get("mounts"):
            extra.append("마운트 " + ", ".join("<code>%s</code>" % _h(m) for m in e["mounts"]))
        rows.append([_h(e["name"]) + (" " + _src("guide") if e["nameSource"] == "guide" else ""), _h(arch_mod.KIND_LABEL.get(e["kind"], e["kind"])),
                     _h(e.get("tech") or "-"), " · ".join(extra) or '<span class="sub">-</span>', _desc(e), _ev(e.get("evidence"))])
    out.append(_table(("이름", "종류", "기술", "속성", "설명", "근거"), rows))

    # 서비스 간 호출 행렬. Feign 호출은 위 컨테이너 그림에 파란 선으로 그렸고, 행렬은 같은 호출을 한눈에 본다 (스펙 0081·0115)
    apps = [e["key"] for e in a["elements"] if e["kind"] in ("service", "batch")]
    feign = {(r["from"], r["to"]): r for r in a["relations"] if r["kind"] == "feign"}
    callee = [x for x in apps if any(k[1] == x for k in feign)]
    caller = [x for x in apps if any(k[0] == x for k in feign)]
    out.append('<h3 id="calls">서비스 간 호출 %s</h3>' % _src("auto"))
    if feign:
        out.append("<p class='sub'>Feign 호출은 위 컨테이너 그림에 파란 선으로 그렸고, 무엇 때문에 부르는지는 선 위 문구에 있다. "
                   "이 표는 같은 호출을 한눈에 보는 매트릭스다. 행이 부르는 쪽, 열이 불리는 쪽이고, 칸의 숫자는 부르는 쪽이 import 한 클라이언트가 가진 엔드포인트 수다.</p>")
        head = ["부르는 쪽 ↓ · 불리는 쪽 →"] + [els[x]["name"] for x in callee]
        rows = []
        for f in caller:
            rows.append([_h(els[f]["name"])] + [("<span title='%s'>%d</span>" % (_h(feign[(f, t)]["text"]), feign[(f, t)]["count"]) if (f, t) in feign else
                                                 '<span class="sub">·</span>') for t in callee])
        out.append(_table(head, rows))
    else:
        out.append("<p>서비스 간 호출이 없다.</p>")
    return "\n".join(out)


def _sec_component(a, md, pages, project):
    from core.devdocs.render import anchor
    els = {e["key"]: e for e in a["elements"]}
    amap = {x["id"]: x for x in md.get("apis") or []}
    out = ['<h2 id="component">3. 컴포넌트</h2>',
           "<p class='sub'>앱마다 한 장이다. 컴포넌트는 도메인 패키지(<code>api|internal/v&lt;n&gt;/&lt;도메인&gt;</code>)이고, 배치 앱은 Job 이다. "
           "같은 도메인의 외부 API 와 내부 API 는 한 컴포넌트로 묶는다.</p>"]
    for e in a["elements"]:
        if e["kind"] not in ("service", "batch", "gateway"):
            continue
        comps = [c for c in a["components"] if c["app"] == e["key"]]
        if not comps:
            continue
        out.append('<h3 id="%s">%s <span class="sub">컴포넌트 %d</span></h3>' % (anchor("c", e["key"]), _h(e["name"]), len(comps)))
        out.append(_fig(pages, "comp-%s" % e["key"], project))
        rows = []
        for c in comps:
            if c["kind"] == "job":
                name = "<a href='../batch/index.html#%s'>%s</a>" % (anchor("b", c["domain"]), _h(c["name"]))
            else:
                name = _h(c["name"]) + (" " + _src("guide") if c["nameSource"] == "guide" else "")
            outs = ", ".join("%s <span class='sub'>%d</span>" % (_name(els, t), len(v)) for t, v in c["feign"].items())
            ins = ", ".join(_name(els, s) for s in c["callers"])
            rows.append([name, "<code>%s</code>" % _h(c["package"] or "-"), _api_links(c["public"], amap), _api_links(c["internal"], amap),
                         ins or '<span class="sub">-</span>', outs or '<span class="sub">-</span>',
                         ", ".join(_name(els, v) for v in c["vendors"]) or '<span class="sub">-</span>',
                         _table_links(c["tables"]), "사용" if c["redis"] else '<span class="sub">-</span>'])
        out.append(_table(("컴포넌트", "패키지", "외부 API", "내부 API", "부르는 서비스", "부르는 대상", "외부 시스템", "테이블", "Redis"), rows))
    return "\n".join(out)


def _sec_issues(a):
    out = ['<h2 id="issues">4. 판정 항목</h2>']
    if not a["issues"]:
        out.append("<p>없음</p>")
        return "\n".join(out)
    rows = [['<span class="badge v-WARN">경고</span>', _h(ISSUE_LABEL.get(i["kind"], i["kind"])), "<code>%s</code>" % _h(i["target"]), _h(i["detail"]),
             _ev(i.get("evidence"))] for i in a["issues"]]
    out.append(_table(("판정", "항목", "대상", "내용", "근거"), rows))
    return "\n".join(out)


def label_notice(a):
    """선 위 문구 가운데 확정 전인 것(추정·없음)이 있으면 1절 앞에 한 문단으로 알린다. 모두 확정이면 빈 문자열이다 (스펙 0115)."""
    n_guess = sum(1 for i in a.get("issues") or [] if i["kind"] == "guessLabel")
    n_none = sum(1 for i in a.get("issues") or [] if i["kind"] == "noLabel")
    if not (n_guess or n_none):
        return ""
    s = "그림의 선 위 문구는 무엇 때문에 부르는지를 짧게 줄인 것이다."
    if n_guess:
        s += (' <span class="badge s-INFERRED" title="저장소 근거로 적은 초안 — labels 의 값을 문자열로 바꿔 확정한다">추정</span> %d개는 아직 확인 전 초안이다. '
              "<code>architecture-guides.json</code> 의 <code>labels</code> 에서 값을 문자열로 바꾸면 확정된다." % n_guess)
    if n_none:
        s += " 문구가 없는 선 %d개는 라벨 없이 그렸다. dev-docs 의 가이드 초안 단계를 돌려 채운다." % n_none
    return '<p class="label-notice">%s</p>' % s


def architecture_page(meta, md):
    from core.devdocs.render import page
    a = md.get("architecture") or {}
    project = meta.get("project") or "시스템"
    toc = [("context", "1. 시스템 컨텍스트"), ("container", "2. 컨테이너"), ("component", "3. 컴포넌트"), ("issues", "4. 판정 항목")]
    if not a.get("present"):
        body = "<h1>소프트웨어 구성도</h1><p>앱 모듈을 찾지 못했다 (<code>settings.gradle</code> 의 <code>:apps:</code>).</p>"
        return page(meta, "architecture", "소프트웨어 구성도", body, manifest={"kind": "architecture", "items": {}}, toc=())
    gm = a.get("guideMeta") or {}
    head = ['<h1>소프트웨어 구성도</h1>',
            '<p class="lead">C4 모델의 세 단계(시스템 컨텍스트·컨테이너·컴포넌트)다. %s 은 앱 모듈·호출 체인·Feign import·게이트웨이 라우트·스키마·배포 매니페스트에서 읽은 값이고, '
            '%s 은 <code>%s</code> 에 사람이 적은 값(사람·표시 이름·설명·호출 목적·선 위 문구·통신 방식·코드로 잡히지 않는 외부 시스템)이다. 건수는 문서를 만든 시점의 값이다.</p>'
            % (_src("auto"), _src("guide"), _h(a["guidesFile"])),
            "<p class='sub'>그림은 끌어서 이동하고 Ctrl(맥은 ⌘) + 휠로 확대·축소하며, 더블클릭하면 화면에 맞춘다. 시스템 전체를 구역으로 나눈 개요는 "
            "<a href='../index.html#system-overview'>산출물 개요</a>에 있다.</p>",
            "<p class='sub'>가이드 상태: %s · 검토 %s · 갱신 %s</p>" % (_h(gm.get("status") or "미기재"), _h(gm.get("reviewedBy") or "미검토"), _h(gm.get("updatedAt") or "-"))]
    pages = drawio.build_pages(a, project)
    head.append(download_block(pages, project))
    body = "\n".join(head + [label_notice(a), _sec_context(a, project, pages), _sec_container(a, project, pages), _sec_component(a, md, pages, project), _sec_issues(a)])
    manifest = {"kind": "architecture", "digest": md["digests"]["architecture"], "items": arch_mod.signature(a)}
    return page(meta, "architecture", "소프트웨어 구성도", body, manifest=manifest, scripts=("architecture.js",), toc=toc)
