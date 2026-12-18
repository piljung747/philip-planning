"""운영 매뉴얼 페이지 — 문서 지도 + 보기 영역(iframe), DB 변경 적용 (스펙 0080).

명세서 본문을 복제하지 않고 iframe 으로 그 페이지를 띄운다. 복제하면 다이어그램 렌더·요소 id·페이지 스크립트가
한 문서 안에서 부딪힌다 (ADR 0081 추기 28). iframe 안의 페이지는 `assets/ops-embed.js` 가 헤더·메뉴를 숨기고
높이·절 위치를 부모에게 알린다. 부모 쪽 동작은 `assets/operations.js` 다.
"""

import re

from core.devdocs import operations as ops_mod
from core.devdocs.render import _inline, h, md_to_html, page

DB_PAGE = "db-changes.html"
LINKS_PAGE = ops_mod.LINKS_PAGE


def _ev(rel, line=None):
    return '<span class="ev">%s%s</span>' % (h(rel), (":%d" % line) if line else "")


# ── 문서 지도 ───────────────────────────────────────────────────────
def _view_link(src, label, anchor=""):
    """스크립트가 꺼져도 링크로 동작하도록 href 는 실제 경로다. 스크립트는 data-view·data-anchor 로 iframe 에 띄운다."""
    return '<a href="%s%s" data-view="%s" data-anchor="%s">%s</a>' % (h(src), ("#" + h(anchor)) if anchor else "", h(src), h(anchor), h(label))


def _map(op):
    trs, extra_trs = [], []
    for r in op["map"]:
        src = "../" + r["page"]
        links = "<br>".join(_view_link(src, t, a) for a, t in r["anchors"])
        extra = ""
        if r["kind"] == "monitoring":
            extra = '<div class="sub">관련: %s</div>' % _view_link("../errors/index.html", "비즈니스 에러 코드 정의서")
        # 프로젝트 문서 줄(portal-guides.json)은 엔진 줄을 모두 쓴 뒤에 붙인다 (스펙 0121)
        (extra_trs if r.get("extra") else trs).append('<tr data-row="%s"><td><b>%s</b></td><td>%s</td><td>%s%s</td><td>%s</td></tr>'
                                                       % (h(src), h(r["when"]), _view_link(src, r["title"]), h(r["what"]), extra, links))
    trs.append('<tr data-row="%s"><td><b>DB 를 바꾼다</b></td><td>%s</td><td>적용 규칙과 DDL 목록을 본다.</td><td>%s<br>%s</td></tr>'
               % (DB_PAGE, _view_link(DB_PAGE, "DB 변경 적용"), _view_link(DB_PAGE, "적용 규칙", "rules"),
                  _view_link(DB_PAGE, "DDL 목록", "ddl-list")))
    trs.append('<tr data-row="%s"><td><b>운영 도구·문서를 찾는다</b></td><td>%s</td><td>저장소·서비스 주소·운영 도구·모니터링·협업 문서 링크를 본다.</td><td>%s</td></tr>'
               % (LINKS_PAGE, _view_link(LINKS_PAGE, "링크 모음"), _view_link(LINKS_PAGE, "링크 모음", "links")))
    trs += extra_trs
    return ('<p class="lead">상황에 맞는 줄에서 문서나 절을 누르면 표 아래에 그 문서가 열린다. '
            '전체 구성은 <a href="../architecture/index.html">소프트웨어 구성도</a> 에서 본다.</p>'
            '<div class="scroll"><table class="grid" id="ops-map"><thead><tr><th>이럴 때</th><th>문서</th><th>무엇을 보나</th>'
            '<th>바로 가기</th></tr></thead><tbody>%s</tbody></table></div>' % "".join(trs))


def operations_page(meta, md):
    op = md.get("operations") or {}
    body = ['<h1>운영 매뉴얼</h1>',
            '<p class="lead">운영자가 볼 문서를 한 곳에서 고르는 페이지다. 배포·설정·장애·외부 연동은 각 명세서를 그대로 띄우고, '
            'DB 변경 절차는 저장소 문서(%s, %s)에서 옮겼다. 클러스터·DB 의 실제 상태는 읽지 않는다.</p>'
            % (_ev(ops_mod.PLAYBOOK), _ev(ops_mod.DDL_DIR)),
            '<h2 id="map">운영 문서 지도</h2>', _map(op),
            '<div class="ops-empty" id="ops-empty">위 표에서 문서나 절을 고르면 여기에 열린다.</div>',
            '<section class="ops-viewer" id="ops-viewer" hidden><div class="ops-viewer-bar"><b></b>'
            '<a class="ops-open" href="#" target="_blank" rel="noopener">새 창으로 열기 ↗</a>'
            '<button type="button" class="ops-close">닫기</button></div><iframe title="선택한 운영 문서"></iframe></section>']
    manifest = {"kind": "operations", "digest": md["digests"]["operations"],
                "items": {r["kind"]: [a for a, _ in r["anchors"]] for r in op.get("map") or []}}
    return page(meta, "operations", "운영 매뉴얼", "\n".join(body), manifest=manifest, scripts=("operations.js",))


# ── 링크 모음 ───────────────────────────────────────────────────────
def _link_cell(url):
    # http(s) 만 링크로 건다. 다른 스킴(javascript: 등)은 글자로만 보인다
    if not url:
        return '<span class="sub">미기재</span>'
    if re.match(r"^https?://", url, re.I):
        return '<a href="%s" target="_blank" rel="noopener">%s</a>' % (h(url), h(url))
    return '<span class="mono">%s</span>' % h(url)


def links_page(meta, groups, error=None):
    body = ['<h1>링크 모음</h1>',
            '<p class="lead">운영에 필요한 주소를 한 곳에 모았다. 주소는 사람이 %s 에 적는다. build 는 이 파일이 없을 때만 '
            '첫 판을 만들고, 그 뒤로는 고치지 않는다. 고친 뒤 <code>build --only=operations</code> 로 이 페이지를 다시 그린다. '
            '<a href="index.html">운영 매뉴얼</a> 의 한 장이다.</p>' % _ev(ops_mod.LINKS_FILE),
            '<div id="links"></div>']
    if error:
        body.append('<p class="note warn">%s 를 읽지 못했다: %s</p>' % (h(ops_mod.LINKS_FILE), h(error)))
    filled = total = 0
    for i, g in enumerate(groups, 1):
        rows = []
        for x in g["links"]:
            total += 1
            filled += bool(x["url"])
            rows.append('<tr><td>%s</td><td>%s</td><td>%s</td></tr>' % (h(x["name"]), _link_cell(x["url"]), h(x["note"])))
        body.append('<h2 id="links-%d">%s</h2>' % (i, h(g["title"])))
        body.append('<div class="scroll"><table class="grid"><colgroup><col style="width:28%%"><col style="width:42%%"><col></colgroup>'
                    '<thead><tr><th>이름</th><th>주소</th><th>메모</th></tr></thead>'
                    '<tbody>%s</tbody></table></div>' % ("".join(rows) or '<tr><td colspan="3" class="sub">링크가 없다</td></tr>'))
    if groups:
        body.insert(3, '<p class="sub">링크 %d개 중 주소를 적은 것 %d개.</p>' % (total, filled))
    return page(meta, "operations", "링크 모음", "\n".join(body), toc=[("links-%d" % i, g["title"]) for i, g in enumerate(groups, 1)])


# ── DB 변경 적용 ─────────────────────────────────────────────────────
def _rules(op):
    pb = op.get("playbook")
    if not pb or not pb.get("sections"):
        return ('<div id="rules"></div><h2>적용 규칙</h2><p class="note warn"><code>%s</code> 를 찾지 못해 규칙을 싣지 않았다. '
                '하네스 설치본의 플레이북이다.</p>' % h(ops_mod.PLAYBOOK))
    out = []
    for s in pb["sections"]:
        title = "적용 규칙" if s["id"] == "rules" else re.sub(r"^[A-Z]\.\s*", "", s["title"])
        out.append('<h2 id="%s">%s <span class="badge s-CONFIRMED" title="저장소 문서에서 그대로 옮겼다">자동</span></h2>'
                   '<p class="sub">원문 %s · %s</p>%s' % (h(s["id"]), h(title), _ev(pb["file"], s["line"]), h(s["title"]),
                                                       md_to_html(s["lines"], heading_shift=1)))
    if not any(s["id"] == "rules" for s in pb["sections"]):
        out.insert(0, '<div id="rules"></div>')
    return "\n".join(out)


def _ddl(op):
    d = op.get("ddl") or {}
    rows = d.get("rows") or []
    if not rows:
        why = "파일이 없다" if d.get("present") else "폴더가 없다"
        return ('<details class="ops-ddl-list" id="ddl-list" open><summary><h2>DDL 목록</h2></summary>'
                '<p class="sub"><code>%s</code> %s. DDL 파일 없음.</p></details>' % (h(ops_mod.DDL_DIR), why))
    c = ops_mod.counts(op)
    svcs = sorted({r["service"] for r in rows if r["service"]})
    link = lambda rel: '<code>%s</code>' % h(rel.rsplit("/", 1)[-1])
    trs = []
    for r in reversed(rows):
        undo = link(r["undo"]) if r["undo"] else '<span class="badge v-WARN">없음</span>'
        check = link(r["check"]) if r["check"] else '<span class="sub">-</span>'
        trs.append('<tr data-svc="%s" data-noundo="%s"><td class="mono nowrap">%s</td><td>%s</td><td>%s<div class="sub">%s</div></td>'
                   '<td>%s</td><td>%s</td><td>%s</td></tr>'
                   % (h(r["service"]), "1" if not r["undo"] else "", h(r["date"] or "-"),
                      h(r["service"]) or '<span class="sub">미표기</span>', link(r["apply"]), _inline(r["desc"]),
                      _inline(r["order"]) or '<span class="sub">미표기</span>', check, undo))
    return ('<details class="ops-ddl-list" id="ddl-list"><summary><h2>DDL 목록 %d건 '
            '<span class="badge s-CONFIRMED" title="docs/ddl 파일 머리 주석에서 읽었다">자동</span> '
            '<span class="badge v-WARN">되돌림 없음 %d</span></h2></summary>'
            '<p class="lead">%s 의 변경 %d건이다. 대상 DB 와 내용·적용 순서는 각 파일 머리 주석에서 읽었다. 확인 SQL(<code>-check.sql</code>)이 '
            '있는 변경은 %d건, 되돌림 SQL(<code>-undo.sql</code>)이 없는 변경은 %d건이다. <b>환경별 적용 여부는 DB 를 읽지 않으므로 '
            '이 표에 없다.</b></p>'
            '<div class="toolbar"><label>대상 DB <select id="ops-ddl-svc"><option value="">전체</option>%s</select></label> '
            '<label><input type="checkbox" id="ops-ddl-noundo"> 되돌림 없는 것만</label></div>'
            '<div class="scroll"><table class="grid" id="ops-ddl"><thead><tr><th>날짜</th><th>대상 DB</th><th>파일·내용</th>'
            '<th>적용 순서</th><th>확인 SQL</th><th>되돌림 SQL</th></tr></thead><tbody>%s</tbody></table></div></details>'
            % (c["ddl"], c["noUndo"], _ev(ops_mod.DDL_DIR), c["ddl"], c["withCheck"], c["noUndo"],
               "".join('<option value="%s">%s</option>' % (h(s), h(s)) for s in svcs), "".join(trs)))


def db_changes_page(meta, md):
    op = md.get("operations") or {}
    body = ['<h1>DB 변경 적용</h1>',
            '<p class="lead">DB 변경 규칙은 %s 에서, DDL 목록은 %s 파일 머리 주석에서 읽었다. 환경별 적용 여부는 DB 를 읽지 않으므로 '
            '싣지 않는다. <a href="index.html">운영 매뉴얼</a> 의 한 장이다.</p>' % (_ev(ops_mod.PLAYBOOK), _ev(ops_mod.DDL_DIR)),
            _rules(op), _ddl(op)]
    toc = [(s["id"], "적용 규칙" if s["id"] == "rules" else "파괴적 변경")
           for s in (op.get("playbook") or {}).get("sections") or []] + [("ddl-list", "DDL 목록")]
    manifest = {"kind": "operations-db", "digest": md["digests"]["operations"], "items": ops_mod.signature(op)}
    return page(meta, "operations", "DB 변경 적용", "\n".join(body), manifest=manifest, scripts=("operations.js",), toc=toc)
