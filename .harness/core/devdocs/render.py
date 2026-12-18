"""HTML 렌더 — 공통 셸(헤더·내비·검색·필터·상태 표시)과 산출물별 페이지 (스펙 0044~0048).

모든 페이지는 정적 HTML 이고 외부 네트워크 자원을 부르지 않는다. 화면 동작은 `assets/docs.js` 한 벌,
시퀀스 렌더는 번들 `assets/mermaid.min.js` 다. 페이지마다 `dd-manifest` JSON 을 실어 판정기가 "문서에
실린 항목" 을 HTML 에서 직접 읽는다 — 메타데이터 파일만 보면 HTML 이 낡은 경우를 놓친다.
"""

import html
import json
import re

from core.devdocs import changes
from core.devdocs.model import STATUS_LABEL

# ERD 는 안내 화면으로 잇고, 안내 화면의 버튼이 캔버스를 연다 (스펙 0079). 화면목록·검증 보고서는 페이지를 두지 않는다
# (요청자 2026-11-10 — 화면 분석은 API 교차 판정 재료로만, 판정 결과는 check 출력·--json·개요 한 줄로 본다)
NAV = [("index.html", "개요", "home"), ("erd/index.html", "ERD", "erd"), ("tables/index.html", "테이블명세서", "tables"),
       ("api/index.html", "API명세서", "apis"), ("sequences/index.html", "시퀀스다이어그램", "sequences"),
       ("glossary/index.html", "용어사전", "glossary"), ("errors/index.html", "비즈니스 에러 코드 정의서", "errors"),
       ("batch/index.html", "배치 작업 명세서", "batch"),
       ("monitoring/index.html", "로그 및 모니터링 명세서", "monitoring"),
       ("external/index.html", "외부시스템 연동 명세서", "external"),
       ("release/index.html", "형상관리 및 배포 명세서", "release"),
       ("config/index.html", "환경설정 명세서", "config"),
       ("architecture/index.html", "소프트웨어 구성도", "architecture"),
       ("security/security-report.html", "보안 검사", "security")]
# 운영 매뉴얼 접힘 그룹 — 구성도 다음 자리. 묶는 산출물은 문서 지도의 줄과 같다 (스펙 0080, operations.GROUP)
OPS_HOME = ("operations/index.html", "운영 매뉴얼", "operations")
OPS_AFTER = "architecture"


def _nav_link(up, href, label, current):
    return '<a href="%s%s"%s>%s</a>' % (up, href, ' aria-current="page"' if current else "", h(label))


def _ops_group(up, kind):
    from core.devdocs.operations import GROUP
    kids = dict((k, (href, label)) for href, label, k in NAV)
    here = kind == OPS_HOME[2]
    open_ = here or kind in GROUP
    extra = "".join(_nav_link(up, d["href"], d["title"], False) for d in PORTAL if d["place"] == "operations")
    return ('<details class="ops-group"%s><summary>%s</summary><div class="ops-children">%s%s</div></details>'
            % (" open" if open_ else "", _nav_link(up, OPS_HOME[0], OPS_HOME[1], here),
               "".join(_nav_link(up, kids[k][0], kids[k][1], k == kind) for k in GROUP), extra))


# 포털 프로젝트 문서 — portal-guides.json 의 extraDocs(검사를 통과한 항목). build 가 configure_portal 로 넣는다 (스펙 0121)
PORTAL = []


def configure_portal(docs):
    PORTAL[:] = list(docs or [])


def h(s):
    return html.escape("" if s is None else str(s), quote=True)


def anchor(prefix, ident):
    return "%s-%s" % (prefix, re.sub(r"[^A-Za-z0-9_.:-]+", "-", ident).strip("-"))


def status_badge(st, text=None):
    if not st:
        return ""
    return '<span class="badge s-%s" title="확인 상태">%s</span>' % (h(st), h(text or STATUS_LABEL.get(st, st)))


def verdict_badge(v):
    return '<span class="badge v-%s">%s</span>' % (h(v), h(v))


def evs(e):
    if not e:
        return ""
    if isinstance(e, list):
        return " ".join(evs(x) for x in e)
    if not e.get("file"):
        return ""
    return '<span class="ev">%s:%s</span>' % (h(e.get("file")), h(e.get("line")))


SEARCH_PAGE = "search.html"

# 사이트 설정 — 산출물 디렉토리의 site.json 에서 받는다(dev_docs.configure_site). 사람이 정하는 표시 설정이며 판정에 쓰지 않는다
#   name  머리·개요 제목의 이름(없으면 프로젝트 이름)  logo  머리 이름 자리에 싣는 SVG 본문(없으면 글자)
#   mark  파비콘·피드형 개요 아바타로 쓰는 SVG 의 산출물 기준 경로  feed  피드형 자산을 싣는가  prefix  피드형 커뮤니티 이름 앞머리
#   color 대표색(#RRGGBB) — 피드형 배너 그라데이션의 주색
#   tones 대표색의 톤 {dark, light, lighter} — 피드형 아이콘 톤
SITE = {"name": None, "logo": None, "mark": None, "feed": False, "prefix": "", "color": None, "tones": {}}


def configure_site(**kw):
    SITE.update({k: v for k, v in kw.items() if k in SITE})


def site_name(meta):
    return SITE.get("name") or meta.get("project")


def search_form(up, value=""):
    """머리 가운데 전체 검색창 — Enter 를 누르면 검색 전용 페이지(search.html?q=…)로 간다. 스크립트 없이도 이동한다."""
    return ('<form class="dd-gs" id="dd-gs" role="search" action="%s%s" method="get">'
            '<input type="search" name="q" id="dd-gq" value="%s" autocomplete="off" '
            'placeholder="전체 검색: API·테이블·용어·에러 코드 (Enter)" aria-label="개발 산출물 전체 검색"></form>'
            % (up, SEARCH_PAGE, h(value)))


def search_page(meta):
    """전체 검색 결과 페이지 — 본문은 비어 있고 docs.js 가 주소의 q 로 색인(assets/search-index.js)을 찾아 채운다."""
    body = ('<h1>전체 검색</h1>'
            '<p class="lead" id="dd-search-lead">머리의 검색창에 낱말을 넣고 Enter 를 누른다. 낱말을 띄어 쓰면 모두 들어 있는 항목만 찾는다.</p>'
            '<div id="dd-search" aria-live="polite"><noscript><p class="sub">검색 결과는 스크립트로 그린다. 브라우저에서 스크립트를 켠다.</p></noscript></div>')
    return page(meta, "search", "전체 검색", body, depth=0)


def shell_page(title, site, brand, meta_html, nav_html, body, depth=1, head_scripts=(), scripts=(), manifest=None, search=False,
               logo=None, mark=None, feed_prefix=None, color=None, tones=None, styles=()):
    """화면 셸 — 머리·좌측 메뉴·본문·맨 위로 버튼과 공용 자산(docs.css·docs.js). 산출물 종류를 모른다.

    dev-docs(`page`)와 기획 문서 렌더가 함께 쓴다 (ADR 0087 결정 3). `meta_html`·`nav_html` 은 이미 이스케이프된 HTML 이다.
    `logo` 는 머리 이름 자리에 그대로 싣는 SVG, `mark` 는 파비콘 경로(산출물 기준)다. `feed_prefix` 가 None 이 아니면
    피드형 자산(feed.css·feed.js)과 형식 전환 한 줄을 싣는다 — 기본 화면은 문서형이고, 고른 형식은 브라우저에 남는다."""
    up = "../" * depth
    feed = feed_prefix is not None
    html_attr = ' data-feed-prefix="%s"' % h(feed_prefix) if feed else ""
    css_vars = ["--fd-brand:%s" % color] if color else []
    css_vars += ["--fd-brand-%s:%s" % (k, v) for k, v in sorted((tones or {}).items())]
    if css_vars:
        html_attr += ' style="%s"' % h(";".join(css_vars))
    extra_head = ""
    if mark:
        extra_head += '<link rel="icon" type="image/svg+xml" href="%s%s" data-mark>\n' % (up, h(mark))
    if feed:
        extra_head += ('<link rel="stylesheet" href="%sassets/feed.css">\n'
                       "<script>try{if(localStorage.getItem('dd-view')==='feed')document.documentElement.classList.add('fd')}catch(e){}</script>\n" % up)
    if logo:
        brand_html = '<a class="brand has-logo" href="%sindex.html" aria-label="%s" title="%s" data-site="%s">%s</a>' % (
            up, h(brand), h(brand), h(site), logo)
    else:
        brand_html = '<a class="brand" href="%sindex.html" data-site="%s">%s</a>' % (up, h(site), h(brand))
    man = ""
    if manifest is not None:
        man = '<script type="application/json" id="dd-manifest">%s</script>' % \
              json.dumps(manifest, ensure_ascii=False, sort_keys=True).replace("</", "<\\/")
    head_js = "".join('<script src="%sassets/%s"></script>\n' % (up, s) for s in head_scripts)
    js = "".join('<script src="%sassets/%s"></script>' % (up, s) for s in scripts)
    css = "".join('<link rel="stylesheet" href="%sassets/%s">\n' % (up, s) for s in styles)
    if feed:
        js += '<script src="%sassets/feed.js"></script>' % up
    return """<!doctype html>
<html lang="ko"%(html_attr)s>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(title)s · %(site)s</title>
<link rel="stylesheet" href="%(up)sassets/docs.css">
%(css)s%(extra_head)s%(head_js)s</head>
<body>
<a class="skip" href="#main">본문 바로가기</a>
<header class="dd-header">
  %(brand_html)s
  %(search)s
  <button type="button" id="dd-theme" aria-label="밝기 전환">테마</button>
</header>
<div class="dd-layout">
<nav class="dd-nav" aria-label="산출물">%(nav)s<div class="nav-meta">%(meta)s</div></nav>
<main id="main">
%(body)s
</main>
</div>
<button type="button" id="dd-top" class="dd-top" aria-label="맨 위로" title="맨 위로" hidden>↑</button>
%(man)s
<script src="%(up)sassets/docs.js"></script>%(js)s
</body>
</html>
""" % {"title": h(title), "site": h(site), "up": up, "head_js": head_js, "brand_html": brand_html, "meta": meta_html,
       "html_attr": html_attr, "extra_head": extra_head,
       "nav": nav_html, "body": body, "man": man, "js": js, "css": css, "search": search_form(up) if search else ""}


def page(meta, kind, title, body, depth=1, manifest=None, scripts=(), toc=()):
    from core.devdocs.operations import GROUP
    up = "../" * depth
    nav = []
    for href, label, k in NAV:
        if k in GROUP:
            continue
        if k == "security" and not meta.get("security"):
            # 보안 보고서는 security-check 가 쓴다 — dev-docs 가 만들지 않으므로 없으면 잇지 않는다 (스펙 0071)
            nav.append('<span class="nav-off" title="security-check 를 돌리면 생긴다">%s (검사 전)</span>' % h(label))
            continue
        nav.append(_nav_link(up, href, label, k == kind))
        if k == OPS_AFTER:
            nav.append(_ops_group(up, kind))
    mine = [d for d in PORTAL if d["place"] == "nav"]
    if mine:
        nav.append('<div class="sub nav-extra">프로젝트 문서</div>')
        nav += [_nav_link(up, d["href"], d["title"], False) for d in mine]
    if toc:
        nav.append('<div class="sub">이 문서</div><div class="toc">')
        nav += ['<a href="#%s">%s</a>' % (h(a), h(t)) for a, t in toc]
        nav.append("</div>")
    src = meta.get("sources", {})
    src_txt = " · ".join("%s %s%s" % (k, v.get("commit") or "-", "*" if v.get("dirty") else "")
                         for k, v in src.items() if v)
    meta_html = "버전 <span class=\"mono\">%s</span> · 생성 %s · 하네스 %s<br>기준 %s" % (
        h(meta.get("version") or "커밋 없음"), h(meta.get("generatedAt")), h(meta.get("harnessVersion")), h(src_txt or "-"))
    name = site_name(meta)
    return shell_page(title, name, "%s 개발 산출물" % ("" if name is None else name),
                      meta_html, "".join(nav), body, depth=depth, head_scripts=("ops-embed.js",), scripts=scripts, search=True,
                      manifest=manifest, logo=SITE.get("logo"), mark=SITE.get("mark"),
                      feed_prefix=SITE.get("prefix") or "" if SITE.get("feed") else None, color=SITE.get("color"), tones=SITE.get("tones"))


# ── 사람이 쓴 Markdown ─────────────────────────────────────────────
# 운영 매뉴얼(render_operations)과 기획 문서 렌더(render_planning)가 함께 쓴다 (ADR 0087 결정 4).
def _inline(s):
    codes = []

    def keep(m):
        codes.append("<code>%s</code>" % h(m.group(1)))
        return "\x00%d\x00" % (len(codes) - 1)

    s = re.sub(r"`([^`]+)`", keep, s)
    s = h(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], s)


_ITEM = re.compile(r"^\s*([-*]|\d+\.)\s+")


def md_to_html(lines, heading_shift=1):
    """사람이 쓴 문서(운영 매뉴얼·기획 문서) 범위를 HTML 로 옮긴다 — 제목·문단·목록(하위 목록·목록 안 코드 블록)·표·코드 블록·인용.

    목록 안의 글과 코드 블록은 원문 순서대로 둔다. 절차의 명령과 설명 순서가 바뀌면 안 된다."""
    out, i, n = [], 0, len(lines)
    while i < n:
        ln = lines[i]
        if ln.startswith("```"):
            j = i + 1
            while j < n and not lines[j].startswith("```"):
                j += 1
            out.append('<pre class="code wrap">%s</pre>' % h("\n".join(lines[i + 1:j])))
            i = j + 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*)", ln)
        if m:
            lv = min(6, len(m.group(1)) + heading_shift)
            out.append("<h%d>%s</h%d>" % (lv, _inline(m.group(2)), lv))
            i += 1
            continue
        if ln.startswith("|"):
            rows = []
            while i < n and lines[i].startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            head, body = rows[0], [r for r in rows[1:] if not all(re.fullmatch(r":?-+:?", c) for c in r)]
            out.append('<div class="scroll"><table class="grid"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
                       % ("".join("<th>%s</th>" % _inline(c) for c in head),
                          "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % _inline(c) for c in r) for r in body)))
            continue
        if _ITEM.match(ln):
            tag = "ol" if re.match(r"^\s*\d+\.", ln) else "ul"
            items = []
            # 항목의 기준 들여쓰기는 첫 항목의 것이다. 들여쓴 줄로 시작하는 목록을 하위 항목으로 읽으면 붙을 항목이 없다
            base = len(ln) - len(ln.lstrip())
            while i < n and lines[i].strip():
                cur = lines[i]
                if _ITEM.match(cur) and len(cur) - len(cur.lstrip()) < base + 2:
                    items.append([_ITEM.sub("", cur)])
                    i += 1
                elif cur.lstrip().startswith("```"):
                    j = i + 1
                    while j < n and not lines[j].lstrip().startswith("```"):
                        j += 1
                    items[-1].append(("code", [x[3:] if x.startswith("   ") else x for x in lines[i + 1:j]]))
                    i = j + 1
                elif re.match(r"^\s{2,}[-*]\s+", cur):
                    items[-1].append(("sub", re.sub(r"^\s*[-*]\s+", "", cur)))
                    i += 1
                else:
                    items[-1].append(cur.strip())
                    i += 1
            parts = []
            for it in items:
                body, buf, subs = [], [], []
                for x in it:
                    if isinstance(x, tuple) and x[0] == "sub":
                        subs.append(x[1])
                        continue
                    if isinstance(x, tuple):
                        if buf:
                            body.append(_inline(" ".join(buf)))
                            buf = []
                        body.append('<pre class="code wrap">%s</pre>' % h("\n".join(x[1])))
                        continue
                    buf.append(x)
                if buf:
                    body.append(_inline(" ".join(buf)))
                if subs:
                    body.append("<ul>%s</ul>" % "".join("<li>%s</li>" % _inline(s) for s in subs))
                parts.append("<li>%s</li>" % "".join(body))
            out.append("<%s>%s</%s>" % (tag, "".join(parts), tag))
            continue
        if ln.startswith(">"):
            buf = []
            while i < n and lines[i].startswith(">"):
                buf.append(lines[i].lstrip("> ").strip())
                i += 1
            out.append('<p class="note">%s</p>' % _inline(" ".join(buf)))
            continue
        if not ln.strip():
            i += 1
            continue
        # 첫 줄은 무조건 문단에 넣는다. `#3`·`#######` 처럼 제목도 아닌데 멈춤 패턴에 걸리는 줄에서 제자리를 돌지 않게
        buf = [ln.strip()]
        i += 1
        while i < n and lines[i].strip() and not re.match(r"^(#|\||```|>|\s*([-*]|\d+\.)\s)", lines[i]):
            buf.append(lines[i].strip())
            i += 1
        out.append("<p>%s</p>" % _inline(" ".join(buf)))
    return "\n".join(out)


def toolbar(placeholder, filters=(), expand=True):
    parts = ['<div class="toolbar" role="search">',
             '<input type="search" id="dd-q" placeholder="%s" aria-label="검색">' % h(placeholder)]
    for key, label, options in filters:
        parts.append('<select data-filter="%s" aria-label="%s"><option value="">%s 전체</option>%s</select>'
                     % (h(key), h(label), h(label), "".join('<option value="%s">%s</option>' % (h(v), h(t))
                                                            for v, t in options)))
    if expand:
        parts.append('<button type="button" id="dd-expand" aria-pressed="false">모두 펼치기</button>')
    parts.append('<span class="count" id="dd-count" aria-live="polite"></span></div>')
    return "".join(parts)


def _type_text(c):
    t = c["type"]
    if c.get("length") is not None:
        t += "(%s%s)" % (c["length"], ",%s" % c["scale"] if c.get("scale") is not None else "")
    if c.get("unsigned"):
        t += " UNSIGNED"
    return t


# ── 테이블명세서 ─────────────────────────────────────────────────────
def tables_page(meta, md):
    from core.devdocs import erd, render_schema_history   # 그 모듈이 render 를 쓴다 — 위에서 들이면 순환한다
    tables = md["tables"]
    services = sorted({t["service"] for t in tables})
    out = ['<h1>테이블명세서</h1><p class="lead">%d개 서비스 · 테이블 %d개 · 컬럼 %d개. 원천은 각 서비스 '
           '<code>schema.sql</code> 이고 논리명은 <code>COMMENT</code> 다. 설명이 없는 칸은 지어내지 않고 '
           '"확인 불가" 로 둔다.</p>' % (len(services), len(tables), sum(len(t["columns"]) for t in tables))]
    if (md.get("erd") or {}).get("present"):
        out.append('<p class="note">테이블 사이의 관계는 <a href="../erd/index.html">ERD</a> 와 같은 목록이다. FK 제약이 없는 관계는 '
                   '코드 근거를 함께 싣고, 근거가 없으면 추정으로 표시한다.</p>')
    out.append(render_schema_history.overview(md))
    out.append(toolbar("테이블명·컬럼명·논리명 검색", [("service", "서비스", [(s, s) for s in services])]))
    by_name = {t["name"]: t for t in tables}
    for t in tables:
        aid = anchor("t", t["name"])
        search = " ".join([t["name"], t["logical"] or ""] + [c["name"] + " " + (c["logical"] or "") for c in t["columns"]])
        out.append('<details class="item" id="%s" data-row data-service="%s" data-search="%s"><summary>'
                   '<span class="name mono">%s</span><span>%s</span><span class="badge">%s</span>'
                   '<span class="sub">컬럼 %d · FK %d · 인덱스 %d</span>%s</summary><div class="body">'
                   % (aid, h(t["service"]), h(search), h(t["name"]), h(t["logical"] or "(논리명 없음)"), h(t["service"]),
                      len(t["columns"]), len(t["foreignKeys"]), len(t["indexes"]),
                      "" if t["logicalStatus"] == "CONFIRMED" else status_badge(t["logicalStatus"])))
        if t.get("description"):
            out.append("<p>%s</p>" % h(t["description"]))
        if t.get("purpose"):
            out.append('<p class="sub">%s</p>' % "<br>".join(h(p) for p in t["purpose"]))
        out.append('<div class="scroll"><table class="grid"><thead><tr><th>#</th><th>컬럼명</th><th>논리명</th><th>타입</th>'
                   '<th>키</th><th>NULL</th><th>기본값</th><th>설명</th></tr></thead><tbody>')
        rel_out, rel_in = erd.relations_of(md, t["name"])
        refs = {r["cols"][0]: r for r in rel_out if r["kind"] != erd.FK}
        for i, c in enumerate(t["columns"], 1):
            keys = []
            if c["pk"]:
                keys.append('<span class="badge pk">PK</span>')
            if c.get("fk"):
                keys.append('<a class="badge fk" href="#%s" title="물리 FK">FK → %s</a>'
                            % (anchor("t", c["fk"]["table"]), h(c["fk"]["table"])))
            if c["name"] in refs:
                keys.append(_ref_badge(refs[c["name"]], by_name))
            if c.get("unique"):
                keys.append('<span class="badge">UQ</span>')
            if c.get("autoIncrement"):
                keys.append('<span class="badge">AI</span>')
            logical = h(c["logical"]) if c["logical"] else status_badge("UNKNOWN")
            out.append("<tr><td class=num>%d</td><td class=mono>%s</td><td>%s</td><td class=mono>%s</td><td>%s</td>"
                       "<td>%s</td><td class=mono>%s</td><td>%s</td></tr>"
                       % (i, h(c["name"]), logical, h(_type_text(c)), " ".join(keys), "Y" if c["nullable"] else "N",
                          h(c["default"] or "") + (" ON UPDATE " + h(c["onUpdate"]) if c.get("onUpdate") else ""),
                          h(c.get("description") or "")))
        out.append("</tbody></table></div>")
        if t["indexes"] or t["uniques"]:
            out.append('<h3>인덱스·제약</h3><table class="grid"><thead><tr><th>이름</th><th>종류</th><th>컬럼</th></tr></thead><tbody>')
            for u in t["uniques"]:
                out.append("<tr><td class=mono>%s</td><td>UNIQUE</td><td class=mono>%s</td></tr>" % (h(u["name"]), h(", ".join(u["columns"]))))
            for ix in t["indexes"]:
                if not ix["unique"]:
                    out.append("<tr><td class=mono>%s</td><td>INDEX</td><td class=mono>%s</td></tr>" % (h(ix["name"]), h(", ".join(ix["columns"]))))
            out.append("</tbody></table>")
        rel = []
        for f in t["foreignKeys"]:
            rel.append("<li>%s → <a href='#%s'>%s</a>(%s) <span class='badge fk'>물리 FK</span>%s</li>"
                       % (h(", ".join(f["columns"])), anchor("t", f["refTable"]), h(f["refTable"]), h(", ".join(f["refColumns"])),
                          (" ON DELETE " + h(f["onDelete"])) if f.get("onDelete") else ""))
        for r in rel_out:
            if r["kind"] != erd.FK:
                rel.append("<li>%s → %s %s</li>" % (h(", ".join(r["cols"])), _ref_target(r, by_name), _ref_note(r)))
        for r in rel_in:
            rel.append("<li><a href='#%s'>%s</a>.%s → 이 테이블 <span class='badge %s'>참조됨%s</span>%s</li>"
                       % (anchor("t", r["from"]), h(r["from"]), h(", ".join(r["cols"])), "fk" if r["kind"] == erd.FK else "lfk",
                          "" if r["kind"] == erd.FK else " (FK 제약 없음)", (" " + _ref_note(r)) if r["kind"] != erd.FK else ""))
        if rel:
            out.append("<h3>관계</h3><ul>%s</ul>" % "".join(rel))
        links = []
        if t["mappers"]:
            links.append("<h3>Mapper</h3><ul>%s</ul>" % "".join("<li class=mono>%s <span class=badge>%s</span> %s</li>"
                         % (h(m["mapper"]), h(m["op"]), evs(m["evidence"])) for m in t["mappers"][:40]))
            if len(t["mappers"]) > 40:
                links.append("<p class=sub>외 %d건</p>" % (len(t["mappers"]) - 40))
        if t.get("apis"):
            links.append("<h3>관련 API</h3><ul>%s</ul>" % "".join("<li><a href='../api/index.html#%s'>%s</a></li>"
                         % (anchor("a", a), h(a)) for a in t["apis"]))
        if t["entities"]:
            links.append("<h3>엔티티</h3><ul>%s</ul>" % "".join("<li class=mono>%s %s</li>" % (h(e["name"]), evs(ev_of(e)))
                                                              for e in t["entities"]))
        out.extend(links)
        out.append(render_schema_history.table_section(md, t))
        out.append("<p>원본: %s</p></div></details>" % evs(t["evidence"]))
    manifest = {"kind": "tables", "digest": md["digests"]["tables"],
                "items": {t["name"]: [c["name"] + ":" + _type_text(c) + (":PK" if c["pk"] else "") +
                                      (":FK>" + c["fk"]["table"] if c.get("fk") else "") for c in t["columns"]]
                          for t in tables}}
    return page(meta, "tables", "테이블명세서", "\n".join(out), manifest=manifest,
                scripts=("schema-history.js",) if md.get("_schemaView") else ())


def _ref_target(r, by_name):
    """FK 제약 없는 관계의 대상 — 이 문서에 있는 테이블이면 앵커로 잇는다."""
    name = "%s.%s" % (r["to"], ",".join(r["toCols"]))
    if r["to"] in by_name:
        return "<a href='#%s'>%s</a>" % (anchor("t", r["to"]), h(name))
    return "%s %s" % (h(r.get("toService") or "?"), h("?" if r["to"].startswith("?") else name))


def _ref_note(r):
    """근거 문장 또는 추정 배지 (스펙 0079). ERD 와 같은 근거다."""
    if r.get("evidence"):
        return "<span class='badge lfk'>FK 제약 없음</span> <span class='sub'>근거: %s</span>" % h(r["evidence"])
    return "<span class='badge lfk'>FK 제약 없음</span> %s" % status_badge("INFERRED", "추정(미검증)")


def _ref_badge(r, by_name):
    tip = ("FK 제약 없는 관계 — 근거: %s" % r["evidence"]) if r.get("evidence") else "FK 제약 없는 관계 — 코드 근거 없음(추정)"
    label = "참조 → %s" % (r["to"] if r["to"] in by_name else "%s.%s" % (r.get("toService") or "?", "?" if r["to"].startswith("?") else r["to"]))
    if r["to"] in by_name:
        return '<a class="badge lfk" href="#%s" title="%s">%s</a>' % (anchor("t", r["to"]), h(tip), h(label))
    return '<span class="badge lfk" title="%s">%s</span>' % (h(tip), h(label))


def ev_of(e):
    return {"file": e["file"], "line": e["line"]}


# ── API명세서 ───────────────────────────────────────────────────────
def _fields_table(rows, cols=("name", "type", "required", "validations")):
    if not rows:
        return '<p class="sub">없음</p>'
    out = ['<div class="scroll"><table class="grid"><thead><tr><th>필드</th><th>타입</th><th>필수</th><th>검증</th><th>허용값</th></tr></thead><tbody>']
    for f in rows:
        req = "-" if f.get("required") is None else ("Y" if f.get("required") else "N")
        extra = status_badge(f["status"]) if f.get("status") else ""
        out.append("<tr><td class=mono>%s %s</td><td class=mono>%s</td><td>%s</td><td class=mono>%s</td><td class=mono>%s</td></tr>"
                   % (h(f.get("wireName") or f["name"]), extra, h(f.get("type")), req, h(" ".join(f.get("validations") or [])),
                      h(", ".join(f.get("enum") or []))))
    out.append("</tbody></table></div>")
    return "".join(out)


_SAMPLE = {"String": "예시", "Long": 1, "long": 1, "Integer": 1, "int": 1, "Boolean": True, "boolean": True,
           "BigDecimal": 1.0, "Double": 1.0, "double": 1.0, "LocalDate": "2026-01-01", "LocalDateTime": "2026-01-01T00:00:00",
           "OffsetDateTime": "2026-01-01T00:00:00+09:00", "Instant": "2026-01-01T00:00:00Z"}


def _example(fields):
    """필드 목록으로 만든 **예시** JSON (값은 타입별 자리표시)."""
    root = {}
    for f in fields:
        if f.get("status"):
            continue
        parts = f["name"].split(".")
        cur = root
        for i, p in enumerate(parts):
            arr = p.endswith("[]")
            key = p[:-2] if arr else p
            if i == len(parts) - 1:
                base = re.sub(r"<.*", "", f["type"] or "")
                val = (f.get("enum") or [None])[0] or _SAMPLE.get(base, _SAMPLE.get(re.sub(r"^(List|Set)<(.+)>$", r"\2", f["type"] or ""), None))
                if re.match(r"^(List|Set)<", f["type"] or ""):
                    val = [val] if val is not None else []
                cur.setdefault(key, val if val is not None else {})
            else:
                if arr:
                    lst = cur.setdefault(key, [{}])
                    cur = lst[0] if lst and isinstance(lst[0], dict) else {}
                else:
                    nxt = cur.setdefault(key, {})
                    cur = nxt if isinstance(nxt, dict) else {}
    return root


def _sample(f):
    """필드 하나의 예시 값 — 기본값, 허용값의 첫 값, 타입별 자리표시 순이다."""
    if f.get("default") not in (None, ""):
        return f["default"]
    if f.get("enum"):
        return f["enum"][0]
    t = re.sub(r"^(List|Set)<(.+)>$", r"\2", f.get("type") or "")
    v = _SAMPLE.get(re.sub(r"<.*", "", t))
    return "예시" if v is None else v


def _qv(v):
    return str(v).lower() if isinstance(v, bool) else ("" if v is None else str(v))


def _merge(base, over):
    """타입 예시(base) 위에 e2e 실제 값(over)을 얹는다. 배열·값은 통째로 바꾼다."""
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            out[k] = _merge(base.get(k), v) if isinstance(v, dict) else v
        return out
    return over


def request_example(a):
    """HTTP 요청 예시 — e2e 소스에 리터럴로 남은 실제 값이 먼저고, 없는 칸은 타입·허용값 자리표시다 (스펙 0045 A9·A10)."""
    ex = (a.get("examples") or {}).get("request") or {}
    if ex.get("from") in ("capture", "test"):
        return _req_text(ex["request"])
    p = a["params"]
    e2e = a.get("e2eExample") or {}
    path = a["path"]
    for name, v in (e2e.get("path") or {}).items():
        path = re.sub(r"\{%s(?::[^}]*)?\}" % re.escape(name), _qv(v), path)
    for f in p["path"]:
        path = path.replace("{%s}" % (f.get("wireName") or f["name"]), str(_sample(f)))
    path = re.sub(r"\{(\w+)(?::[^}]*)?\}", lambda m: "1" if m.group(1).lower().endswith("id") else "예시", path)
    q, seen = [], set()
    for k, v in (e2e.get("query") or {}).items():
        q.append("%s=%s" % (k, _qv(v)))
        seen.add(k)
    for f in p["query"]:
        name = f.get("wireName") or f["name"]
        if f.get("status") or "." in f["name"] or name in seen:
            continue
        # 읽는 문서라 값을 퍼센트 인코딩하지 않는다 — 한글 자리표시가 %EC… 로 바뀌면 예시를 읽을 수 없다
        q.append("%s=%s" % (name, _qv(_sample(f))))
    lines = ["%s %s%s" % (a["method"], path, ("?" + "&".join(q)) if q else "")]
    hdr = e2e.get("headers") or {}
    for f in p["header"]:
        name = f.get("wireName") or f["name"]
        lines.append("%s: %s" % (name, hdr.get(name, _sample(f))))
    body = p.get("body")
    if body:
        if body.get("fields") or isinstance(e2e.get("body"), dict):
            data = _example(body.get("fields") or [])
            if e2e.get("body") is not None:
                data = _merge(data, e2e["body"])
            lines += ["Content-Type: application/json", "", json.dumps(data, ensure_ascii=False, indent=2)]
        else:
            # 본문을 DTO 가 아니라 원문(String 등)으로 받는다 — 필드를 지어내지 않는다
            lines += ["", "(%s 원문 본문)" % body["type"]]
    return "\n".join(lines)


def _req_text(r):
    """캡처·테스트 소스의 요청 → HTTP 요청 예시 문자열. 값은 받은 그대로이고 지어 넣지 않는다."""
    q = r.get("query")
    if isinstance(q, dict):
        q = "&".join("%s=%s" % (k, _qv(v)) for k, v in q.items())
    lines = ["%s %s%s" % (r.get("method"), r.get("uri"), ("?" + q) if q else "")]
    lines += ["%s: %s" % (k, v) for k, v in (r.get("headers") or {}).items()]
    if r.get("params"):
        lines += ["", "&".join("%s=%s" % (k, v) for k, v in r["params"].items())]
    b = r.get("body")
    if b is not None:
        lines += ["", b if isinstance(b, str) else json.dumps(b, ensure_ascii=False, indent=2)]
    return "\n".join(lines)


def _schema_body(a):
    r = a["response"]
    if not r["fields"]:
        return None
    body = _example(r["fields"])
    body = [body] if r["many"] else body
    return {"code": "000000", "message": "성공", "data": body} if r["enveloped"] else body


def _responses_html(a, aid):
    """응답 예시 탭 — 상태 코드마다 하나. 실행 캡처는 전체 본문, 테스트 단언은 단언한 필드만, DTO 구조는 자리표시다."""
    rs = (a.get("examples") or {}).get("responses") or [{"kind": "success", "status": 200, "verification": "SCHEMA_ONLY", "scope": "schema"}]
    tabs, panels = [], []
    for i, r in enumerate(rs):
        pid = "%s-rs%d" % (aid, i)
        name = "%s %s%s" % (r["status"], "성공" if r["kind"] == "success" else "오류", (" " + str(r["code"])) if r.get("code") and r["kind"] == "error" else "")
        tabs.append('<button type="button" role="tab" data-tab="%s" aria-selected="%s">%s</button>'
                    % (pid, "true" if i == 0 else "false", h(name)))
        body = ['<div class="ex-panel" data-panel="%s"%s><p>%s' % (pid, "" if i == 0 else " hidden", ex_badge(r["verification"]))]
        t = r.get("test") or {}
        src = ("%s.%s" % (t.get("class"), t.get("method"))) if t else ""
        if r["scope"] == "full":
            mock = " · Mock 으로 바꾼 의존: %s" % ", ".join(r["mocks"]) if r.get("mocks") else ""
            body.append(' <span class="sub">테스트 실행 캡처 · %s%s · 민감값은 가렸다</span></p>' % (h(src), h(mock)))
            b = r.get("body")
            text = b if isinstance(b, str) else json.dumps(b, ensure_ascii=False, indent=2)
            body.append('<pre class="code"><button class="copy" type="button" data-copy="%s-src">복사</button><span id="%s-src">%s</span></pre>'
                        % (pid, pid, h(text if b is not None else "(빈 본문)")))
        elif r["scope"] == "partial":
            body.append(' <span class="sub">테스트가 단언한 값만 근거다. 전체 응답은 확인하지 않았다 · %s %s:%s</span></p>'
                        % (h(src), h(t.get("file")), h(t.get("line"))))
            fields = r.get("fields") or {}
            body.append('<table class="grid"><thead><tr><th>단언한 필드</th><th>값</th></tr></thead><tbody>%s</tbody></table>'
                        % ("".join("<tr><td class=mono>%s</td><td class=mono>%s</td></tr>" % (h(k), h(json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v))
                                   for k, v in fields.items()) or '<tr><td colspan="2" class="sub">상태 코드만 단언했다</td></tr>'))
        else:
            sb = _schema_body(a)
            body.append(' <span class="sub">테스트 기반 예시가 없다. DTO 구조로 만든 자리표시이며 실제 응답이 아니다</span></p>')
            if sb is not None:
                body.append('<pre class="code"><button class="copy" type="button" data-copy="%s-src">복사</button><span id="%s-src">%s</span></pre>'
                            % (pid, pid, h(json.dumps(sb, ensure_ascii=False, indent=2))))
        body.append("</div>")
        panels.append("".join(body))
    return ('<p><strong>응답 예시</strong></p><div class="ex-tabs" role="tablist" data-tabs>%s</div>%s'
            % ("".join(tabs), "".join(panels)))


def _test_evidence_html(a):
    ex = a.get("examples") or {}
    tests, cap = ex.get("tests") or [], ex.get("captured")
    if not tests and not cap:
        return '<p class="sub">테스트 근거: 이 API 를 부르는 테스트를 찾지 못했다. 예시는 테스트로 확인한 값이 아니다.</p>'
    rows = []
    for c in tests:
        st = c.get("status")
        rows.append("<tr><td class=mono>%s.%s%s</td><td>%s</td><td>%s</td><td class=mono>%s</td></tr>"
                    % (h(c["class"]), h(c.get("method")), "" if c.get("isTest") else " (도우미)", evs({"file": c["file"], "line": c["line"]}),
                       h(st if st is not None else "-"), h(", ".join("%s=%s" % (k, v) for k, v in (c.get("asserted") or {}).items())[:160] or "-")))
    capt = ""
    if cap:
        run = cap.get("run") or {}
        state = "낡음 — 캡처 뒤에 컨트롤러·DTO·테스트가 바뀌어 최신 검증으로 보지 않는다" if cap.get("stale") else "최신"
        capt = ('<p class="sub">실행 캡처: %s · 커밋 <code>%s</code> · %s · %s · 테스트 %s</p>'
                % (h(run.get("runId")), h(run.get("commit")), h(run.get("at")), h(state),
                   h(", ".join("%s.%s(%s)" % (t["class"], t["method"], "통과" if t.get("ok") else "실패") for t in cap.get("tests") or [])[:400])))
    more = ex.get("testCount", len(tests)) - len(tests)
    return ('<details class="evidence"><summary>테스트 근거 (호출 %d건)</summary>%s<table class="grid"><thead><tr><th>테스트</th><th>위치</th>'
            '<th>기대 상태</th><th>단언</th></tr></thead><tbody>%s</tbody></table>%s</details>'
            % (ex.get("testCount", len(tests)), capt, "".join(rows), ('<p class="sub">외 %d건</p>' % more) if more > 0 else ""))


def ex_badge(v):
    from core.devdocs.api_examples import LABEL
    return '<span class="badge x-%s" title="%s">%s</span>' % (h(v), h(v), h(LABEL.get(v, v)))


def example_note(a):
    """요청 예시 값의 출처 한 줄."""
    ex = (a.get("examples") or {}).get("request") or {}
    if ex.get("from") == "capture":
        t = ex["test"]
        return "예시: 테스트 실행에서 캡처한 실제 요청 · %s.%s (%s) · 민감값은 <REDACTED> 로 가렸다" % (t["class"], t["method"], t.get("file") or "-")
    if ex.get("from") == "test":
        t = ex["test"]
        return "예시: 테스트 소스의 리터럴 값 %s:%s (%s) · 변수로 만든 값은 {값} 이다" % (t["file"], t["line"], t["method"])
    e2e = a.get("e2eExample")
    if not e2e or not e2e.get("literals"):
        return "예시: e2e 소스에 이 API 의 리터럴 값이 없어 타입·허용값 자리표시다"
    holes = [x for x in e2e.get("holes") or [] if x != "header:Authorization"]
    return "예시: e2e 실제 값 %s%s · 나머지 칸은 타입·허용값 자리표시, 비밀번호·토큰은 가렸다" % (
        "%s:%s" % (e2e["evidence"]["file"], e2e["evidence"]["line"]),
        (" (e2e 에서 변수라 자리표시: %s)" % ", ".join(holes[:8])) if holes else "")


def _api_error_verification(a, code):
    """이 API 에서 이 오류코드를 확인한 근거 — 실행 캡처 > 테스트 단언 > 없음."""
    ex = a.get("examples") or {}
    for r in ex.get("responses") or []:
        if r.get("kind") == "error" and str(r.get("code")) == str(code) and r["verification"] in ("RUNTIME_VERIFIED", "MOCK_VERIFIED"):
            return '<span class="badge x-%s">실행 검증</span>' % r["verification"]
    if any(str((c.get("asserted") or {}).get("$.code")) == str(code) for c in ex.get("tests") or []):
        return '<span class="badge x-TEST_ASSERTED">테스트 단언</span>'
    return '<span class="badge x-NOT_VERIFIED">미검증</span>'


def apis_page(meta, md):
    apis = md["apis"]
    services = sorted({a["service"] for a in apis})
    methods = ["GET", "POST", "PUT", "PATCH", "DELETE"]
    out = ['<h1>API명세서</h1><p class="lead">구현된 핸들러 %d개 (외부 %d · 내부 %d). 경로·메서드·파라미터·검증·권한·오류 코드는 '
           '코드에서 읽었다. 요청·응답 예시마다 근거를 표시한다: <strong>실행 검증</strong>(테스트 실행 캡처), '
           '<strong>실행 검증(Mock 의존)</strong>(이웃 서비스·벤더를 Mock 으로 바꾼 실행), <strong>테스트 단언</strong>(테스트가 단언한 필드만), '
           '<strong>테스트 데이터</strong>(테스트·e2e 소스의 리터럴), <strong>DTO 구조만</strong>(타입 자리표시이며 실제 값이 아니다).</p>'
           % (len(apis), sum(1 for a in apis if not a["internal"]), sum(1 for a in apis if a["internal"]))]
    out.append(toolbar("API 명칭·URL·핸들러 검색", [("service", "서비스", [(s, s) for s in services]),
                                               ("method", "메서드", [(m, m) for m in methods]),
                                               ("scope", "구분", [("external", "외부"), ("internal", "내부")]),
                                               ("auth", "인증", [("public", "공개"), ("auth", "인증 필요"), ("admin", "관리자 메뉴"),
                                                                ("unknown", "확인 불가")])]))
    for a in apis:
        aid = anchor("a", a["id"])
        au = a["auth"]
        auth_key = "unknown" if a["authStatus"] == "UNKNOWN" else ("admin" if au.get("adminMenu") else
                                                                    ("public" if au.get("authenticated") is False else "auth"))
        auth_txt = []
        if au.get("internal"):
            auth_txt.append("내부 호출")
        elif au.get("authenticated") is False:
            auth_txt.append("공개")
        elif au.get("authenticated"):
            auth_txt.append("인증 필요" + (" (%s)" % ",".join(au["roles"]) if au.get("roles") else ""))
        if au.get("adminMenu"):
            auth_txt.append("메뉴 %s [%s]" % (au["adminMenu"], "/".join(au["adminActions"])))
        if au.get("exempt"):
            auth_txt.append("메뉴 권한 면제")
        out.append('<details class="item" id="%s" data-row data-service="%s" data-method="%s" data-scope="%s" data-auth="%s" '
                   'data-search="%s"><summary><span class="badge m-%s">%s</span><span class="name">%s</span>%s'
                   '<span class="sub mono">%s</span><span class="badge">%s</span>%s</summary><div class="body">'
                   % (aid, h(a["service"]), h(a["method"]), "internal" if a["internal"] else "external", auth_key,
                      h(" ".join([a.get("title") or "", a["path"], a["handler"], a["controller"], a["service"]])),
                      h(a["method"]), h(a["method"]), h(a.get("title") or a["handler"]),
                      "" if a.get("titleStatus") == "CONFIRMED" else status_badge("INFERRED", "명칭 추정"),
                      h(a["path"]), h(a["service"]),
                      status_badge(a["authStatus"], "권한 확인 불가") if a["authStatus"] == "UNKNOWN" else ""))
        out.append('<table class="grid"><tbody>'
                   '<tr><th>API 명칭</th><td>%s %s</td></tr>'
                   '<tr><th>메서드·URL</th><td class=mono>%s %s</td></tr>'
                   '<tr><th>핸들러</th><td class=mono>%s.%s</td></tr>'
                   '<tr><th>API ID</th><td class=mono>%s</td></tr>'
                   '<tr><th>인증·권한</th><td>%s %s</td></tr>'
                   '<tr><th>응답 봉투</th><td>%s</td></tr>%s'
                   '<tr><th>구현</th><td>%s %s</td></tr></tbody></table>'
                   % (h(a.get("title") or "-"), status_badge(a.get("titleStatus"), "명칭 확정" if a.get("titleStatus") == "CONFIRMED"
                                                              else "추정 — %s" % (a.get("titleSource") or "")),
                      h(a["method"]), h(a["path"]), h(a["controller"]), h(a["handler"]),
                      h(a["id"]), h(" · ".join(auth_txt) or "-"), evs(au.get("evidence")),
                      "ApiResponse 봉투(@DatauApiResponse)" if a["response"]["enveloped"] else "없음(원본 반환)",
                      ("<tr><th>조건부 등록</th><td class=mono>%s</td></tr>" % h(a["condition"])) if a.get("condition") else "",
                      status_badge(a["status"]), evs(a["evidence"])))
        p = a["params"]
        out.append("<h3>요청</h3>")
        for label, rows in (("Path", p["path"]), ("Query", p["query"]), ("Header", p["header"])):
            if rows:
                out.append("<p><strong>%s</strong></p>%s" % (label, _fields_table(rows)))
        if p["body"]:
            out.append("<p><strong>Body</strong> <code>%s</code></p>%s" % (h(p["body"]["type"]), _fields_table(p["body"].get("fields") or [])))
        if not any((p["path"], p["query"], p["header"], p["body"])):
            out.append('<p class="sub">파라미터 없음</p>')
        rq = (a.get("examples") or {}).get("request") or {}
        out.append('<p><strong>요청 예시</strong> %s</p><pre class="code wrap" id="%s-req"><button class="copy" type="button" data-copy="%s-req-src">복사</button>'
                   '<span id="%s-req-src">%s</span></pre><p class="sub">%s</p>'
                   % (ex_badge(rq.get("status") or "SCHEMA_ONLY"), aid, aid, aid, h(request_example(a)), h(example_note(a))))
        r = a["response"]
        out.append("<h3>응답</h3><p>200 · <code>%s</code></p>%s" % (h(r["type"]), _fields_table(r["fields"])))
        out.append(_responses_html(a, aid))
        out.append(_test_evidence_html(a))
        if a["errors"]:
            out.append('<h3>업무 오류</h3><p class="sub">코드를 누르면 <a href="../errors/index.html">비즈니스 에러 코드 정의서</a>로 간다. '
                       '검증은 이 API 에서 그 코드를 테스트로 확인했는지다.</p><table class="grid"><thead><tr><th>HTTP</th><th>코드</th><th>상수</th><th>메시지</th>'
                       '<th>발생 조건</th><th>검증</th><th>던지는 곳</th></tr></thead><tbody>')
            known = {c["name"]: c for c in (md.get("errors") or {}).get("codes") or []}
            for e in a["errors"]:
                c = known.get(e["name"])
                ver = _api_error_verification(a, e.get("code"))
                at = ((e.get("evidence") or {}).get("file"), (e.get("evidence") or {}).get("line"))
                site = next((s for s in (c or {}).get("sites") or []
                             if ((s["evidence"] or {}).get("file"), (s["evidence"] or {}).get("line")) == at), None)
                cond = None if not site or not site.get("condition") else (
                    "%s<div class='sub mono'>%s</div>" % (h(site["condition"]), h(site.get("conditionCode") or "")))
                if e.get("observed"):
                    cond = "<span class='sub'>호출 흐름에서 찾지 못했다(권한 확인·공통 처리·다른 서비스·정적 도우미 등). 테스트로 확인했다</span>"
                out.append("<tr><td>%s</td><td class=mono>%s</td><td class=mono>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                           % (h(e["httpStatus"] or "-"),
                              ("<a href='../errors/index.html#%s'>%s</a>" % (anchor("e", e["name"]), h(e["code"] or e["name"]))) if c else h(e["code"] or "-"),
                              h(e["name"]), h(e["message"] or ""), cond or "-", ver, evs(e["evidence"])))
            out.append("</tbody></table>")
        trace = []
        if a.get("service_entry"):
            trace.append("<li>서비스: <code>%s</code></li>" % h(a["service_entry"]))
        if a["tables"]:
            trace.append("<li>테이블: %s</li>" % ", ".join("<a href='../tables/index.html#%s'>%s</a>" % (anchor("t", t), h(t)) for t in a["tables"]))
        for f in a["feign"]:
            tg = f.get("target") or {}
            trace.append("<li>서비스 간 호출: <code>%s.%s</code> → %s %s %s</li>"
                         % (h(f["client"]), h(f["method"]), h(tg.get("service") or "?"), h(tg.get("method") or ""), h(tg.get("path") or "")))
        for x in a["external"]:
            trace.append("<li>외부 연동: <code>%s.%s</code></li>" % (h(x["client"]), h(x["method"])))
        if a.get("screens"):
            trace.append("<li>화면: %s</li>" % ", ".join("<code>%s</code>" % h(s) for s in a["screens"]))
        if a.get("sequences"):
            trace.append("<li>시퀀스: %s</li>" % ", ".join("<a href='../sequences/index.html#%s'>%s</a>" % (anchor("f", s), h(s)) for s in a["sequences"]))
        if trace:
            out.append("<h3>추적</h3><ul>%s</ul>" % "".join(trace))
        out.append("</div></details>")
    manifest = {"kind": "apis", "digest": md["digests"]["apis"],
                "items": {a["id"]: "%s %s" % (a["method"], a["path"]) for a in apis},
                "titles": {a["id"]: a.get("title") for a in apis}}
    return page(meta, "apis", "API명세서", "\n".join(out), manifest=manifest)


# ── 시퀀스 ─────────────────────────────────────────────────────────
_AREA_LABEL = {"user": "사용자", "fe": "Frontend", "be": "Backend", "db": "Database", "ext": "External"}


def _seq_verdict(s):
    syn = s["syntax"]
    if syn["builtin"] or syn.get("mermaid") == "FAIL":
        return "FAIL"
    return "PASS" if syn.get("mermaid") == "PASS" else "NOT_VERIFIED"


def _seq_view(s, view):
    """보기 하나 — 도구 막대·그림·원본. 보기마다 그림 상자가 따로 있어 전환해도 다시 그리지 않는다."""
    fid = anchor("f", s["id"])
    key = s["id"] if view == "technical" else "%s.%s" % (s["id"], view)
    first = view == next(iter(s["views"]))
    q = (s.get("quality") or {}).get(view) or {"checks": [], "verdict": "PASS", "metrics": {}}
    r = (s.get("render") or {}).get(view)
    rtxt = ""
    if r:
        rtxt = ("렌더 실패: %s" % r.get("error")) if not r.get("ok") else \
            "렌더 %dx%d · 참여자 %d · 겹침 %d · 잘림 %d" % (r["width"], r["height"], r["participants"], r["overlaps"], len(r["clipped"]))
    out = ['<div class="seq-view" data-view="%s"%s>' % (h(view), "" if first else " hidden"),
           '<div class="toolbar seq-tools"><span class="zoom"><button type="button" data-zoom-step="-0.2" aria-label="축소">−</button>'
           '<button type="button" data-zoom-step="0" aria-label="원래 크기">100%%</button>'
           '<button type="button" data-zoom-step="0.2" aria-label="확대">+</button></span>'
           '<button type="button" data-fit>화면 맞춤</button><button type="button" data-full>전체 화면</button>'
           '<button type="button" data-svg="%s">SVG 내보내기</button><a href="%s.mmd" download>.mmd 받기</a></div>' % (h(key), h(key)),
           '<div class="diagram" role="img" aria-label="%s %s 시퀀스다이어그램"><p class="sub">펼치면 렌더한다</p></div>'
           % (h(s["name"]), h(s["viewLabels"][view])),
           '<p class="sub">가독성 점검 %s · 참여자 %s · 메시지 %s · Note %s%s</p>'
           % (verdict_badge(q["verdict"]), q["metrics"].get("participants", "-"), q["metrics"].get("messages", "-"),
              q["metrics"].get("notes", "-"), (" · " + h(rtxt)) if rtxt else "")]
    weak = [c for c in q["checks"] if not c["ok"]]
    if weak:
        out.append('<ul class="sub">%s</ul>' % "".join("<li>%s: %s</li>" % (h(c["item"]), h(c["detail"])) for c in weak))
    if r and r.get("clipped"):
        out.append('<p class="note warn">잘린 글자: %s</p>' % h(", ".join(r["clipped"][:5])))
    out.append('<details><summary>Mermaid 원본</summary><pre class="code mmd-wrap"><button class="copy" type="button" data-copy="%s-%s-src">복사</button>'
               '<span id="%s-%s-src">%s</span></pre></details><pre class="mmd" hidden>%s</pre></div>'
               % (fid, view, fid, view, h(s["views"][view]), h(s["views"][view])))
    return "".join(out)


def _storage_cell(r):
    if not r:
        return "-"
    txt = "DB 접근 %d · Redis 접근 %d · 저장소 %s · 서비스 간 호출 %d 중 내부 추적 %d" % (
        r["db"], r["redis"], ", ".join(r["storages"]) or "없음", r["feign"], r["followed"])
    if r["unverifiedServices"]:
        txt += " · 내부 구현 미확인: %s" % ", ".join(r["unverifiedServices"])
    return "%s %s" % (verdict_badge(r["verdict"]), h(txt))


def sequences_page(meta, md, flows_def):
    seqs = md["sequences"]
    defined = len(flows_def)
    confirmed = sum(1 for f in flows_def if f.get("confirmed"))
    src = " · ".join("%s %s%s" % (k, v.get("commit") or "-", "*" if v.get("dirty") else "") for k, v in meta.get("sources", {}).items() if v)
    out = ['<h1>시퀀스다이어그램</h1><p class="lead">흐름 정의 %d건 중 확정 %d건을 그렸다. 화살표는 코드의 호출 체인에서만 나오고, '
           '정책 Note 는 근거 위치를 확인한 것만 넣는다. 기술 시퀀스는 화면·게이트웨이·API·서비스·DB 를, 비즈니스 시퀀스는 '
           '업무 주체와 상태 변경만 보인다. 원본 <code>.mmd</code> 는 이 폴더에 있다.</p>' % (defined, confirmed)]
    if not seqs:
        out.append('<p class="note warn">확정된 흐름이 없다. <code>sequences/flows.json</code> 에서 <code>"confirmed": true</code> 로 확정한 흐름만 생성한다.</p>')
    # 흐름 목록 표는 두지 않는다 — 아래 접이식 항목이 같은 이름·상태·구문 판정을 보이고 검색창으로 거른다 (요청자 2026-11-24)
    out.append(toolbar("흐름명·API·화면 검색", expand=False))
    for s in seqs:
        fid = anchor("f", s["id"])
        out.append('<details class="item flow" id="%s" data-row data-search="%s"><summary><span class="name">%s</span>'
                   '<span class="sub mono">%s</span>%s <span class="sub">구문 검증</span> %s</summary><div class="body">'
                   % (fid, h(" ".join([s["name"], s["id"]] + s["refs"]["apis"] + s["refs"]["screens"])), h(s["name"]), h(s["id"]),
                      status_badge(s["status"]), verdict_badge(_seq_verdict(s))))
        for e in s["errors"]:
            out.append('<p class="note fail">%s</p>' % h(e))
        for e in s["syntax"]["builtin"]:
            out.append('<p class="note fail">구문: %s</p>' % h(e))
        if s["syntax"].get("mermaidError"):
            out.append('<p class="note fail">Mermaid parse: %s</p>' % h(s["syntax"]["mermaidError"]))
        if len(s["views"]) > 1:
            out.append('<div class="seq-tabs" role="tablist" aria-label="다이어그램 유형">%s</div>' % "".join(
                '<button type="button" role="tab" data-view-tab="%s" aria-selected="%s">%s 시퀀스</button>'
                % (v, "true" if i == 0 else "false", s["viewLabels"][v]) for i, v in enumerate(s["views"])))
        out += [_seq_view(s, v) for v in s["views"]]
        # 다이어그램 밖의 정보 — 그림에는 핵심 흐름만 두고 설명·근거·전체 예외는 여기 둔다
        rows = [("업무명", h(s["name"])), ("유형", h(" · ".join(s["viewLabels"][v] + " 시퀀스" for v in s["views"]))),
                ("업무 설명", h(s["description"]) or '<span class="sub">미기재 (flows.json description)</span>'),
                ("시작 조건", h(s.get("start")) or '<span class="sub">미기재 (flows.json start)</span>'),
                ("정상 처리 결과", "<br>".join("%s · <code>%s</code>" % (h(r["text"]), h(r["response"])) for r in s.get("results") or []) or "-"),
                ("상태 변경", "<br>".join(h("%s %s" % (w["op"], ", ".join(w["tables"]) or w.get("text") or "")) for w in s.get("writes") or []) or "-"),
                ("저장소·서비스 간 추적", _storage_cell(s.get("storage"))),
                ("생성 기준", "%s · 버전 <code>%s</code> · %s" % (h(meta.get("generatedAt")), h(meta.get("version") or "-"), h(src))),
                ("구현 확인 상태", status_badge(s["status"]))]
        out.append('<h3>업무 정보</h3><table class="grid kv"><tbody>%s</tbody></table>'
                   % "".join("<tr><th>%s</th><td>%s</td></tr>" % (k, v) for k, v in rows))
        if s.get("participants"):
            out.append('<h3>주요 참여자</h3><table class="grid parts"><thead><tr><th>표시명</th><th>영역</th><th>원본</th><th>근거</th></tr></thead><tbody>%s</tbody></table>'
                       % "".join("<tr><td>%s</td><td>%s</td><td class=mono>%s</td><td>%s</td></tr>"
                                 % (h(p["label"]), h(_AREA_LABEL.get(p["area"], p["area"])), h(p.get("cls") or "-"), evs(p.get("evidence")))
                                 for p in s["participants"]))
        if s.get("storageAccess"):
            out.append('<h3>저장소 접근</h3><p class="sub">그림의 저장소 화살표마다 실제 쿼리·Redis 연산과 코드 위치다. '
                       '여러 쿼리를 한 화살표로 합친 곳은 여기서 나눠 본다.</p><table class="grid"><thead><tr><th>API</th><th>저장소</th>'
                       '<th>동작</th><th>대상</th><th>쿼리·연산</th><th>TTL</th><th>근거</th></tr></thead><tbody>%s</tbody></table>'
                       % "".join("<tr><td class=mono>%s</td><td>%s</td><td>%s</td><td class=mono>%s</td><td class=mono>%s</td><td>%s</td><td>%s</td></tr>"
                                 % (h(x["api"].split(".")[-1]), h(x["store"]), h(x["op"]), h(x["target"]), h(x["detail"]),
                                    h(x["ttl"] or "-"), evs(x.get("evidence"))) for x in s["storageAccess"]))
        if s.get("notes"):
            out.append('<h3>정책 Note</h3><ul>%s</ul>' % "".join("<li>%s %s</li>" % (h(n["text"]), evs(n["evidence"])) for n in s["notes"]))
        if s.get("exceptions"):
            out.append('<h3>주요 예외 결과</h3><table class="grid"><thead><tr><th>API</th><th>오류</th><th>HTTP</th><th>코드</th><th>메시지</th><th>그림</th><th>근거</th></tr></thead><tbody>%s</tbody></table>'
                       % "".join("<tr><td class=mono>%s</td><td class=mono>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                                 % (h(e["api"].split(".")[-1]), ("<a href='../errors/index.html#%s'>%s</a>" % (anchor("e", e["name"]), h(e["name"])))
                                    if e.get("code") else h(e["name"]), h(e["httpStatus"] or "-"), h(e["code"] or "-"),
                                    h(e["message"] or "확인 불가"), "표시" if e["shown"] else "묶음", evs(e["evidence"]))
                                 for e in s["exceptions"]))
        rel = []
        if s["refs"]["apis"]:
            rel.append("<li>API: %s</li>" % ", ".join("<a href='../api/index.html#%s'>%s</a>" % (anchor("a", a), h(a)) for a in s["refs"]["apis"]))
        if s["refs"]["screens"]:
            rel.append("<li>화면: %s</li>" % ", ".join("<code>%s</code>" % h(x) for x in s["refs"]["screens"]))
        if s["refs"]["tables"]:
            rel.append("<li>테이블: %s</li>" % ", ".join("<a href='../tables/index.html#%s'>%s</a>" % (anchor("t", t), h(t)) for t in s["refs"]["tables"]))
        rel.append("<li>원본 코드 근거: %s</li>" % evs(s["refs"]["evidence"]))
        out.append("<h3>관련</h3><ul>%s</ul></div></details>" % "".join(rel))
    manifest = {"kind": "sequences", "digest": md["digests"]["sequences"],
                "items": {s["id"]: s["refs"]["apis"] for s in seqs}}
    return page(meta, "sequences", "시퀀스다이어그램", "\n".join(out), manifest=manifest,
                scripts=("mermaid.min.js", "sequences.js"), toc=[(anchor("f", s["id"]), s["name"]) for s in seqs])


# ── 개요 ───────────────────────────────────────────────────────────
_CH_KINDS = (("tables", "테이블"), ("apis", "API"), ("sequences", "시퀀스"), ("errors", "오류코드"), ("glossary", "용어"), ("batch", "배치 Job"), ("monitoring", "로그·모니터링"), ("external", "외부 벤더"), ("release", "형상·배포"), ("config", "환경설정"), ("architecture", "구성도"), ("operations", "DDL"))


def change_history(history):
    """버전(커밋)별 항목 변경 — 바뀐 항목이 있는 build 만 새 것부터 보인다 (요청자 2026-11-10)."""
    rows = [r for r in history if r.get("changes") and changes.count(r["changes"])]
    out = ['<h2>변경 이력</h2>']
    if not rows:
        out.append('<p class="sub">기록된 항목 변경이 없다. build 가 직전 메타데이터와 비교해 남긴다.</p>')
        return out
    for i, r in enumerate(rows[-30:][::-1]):
        ch = r["changes"]
        srcs = r.get("sources") or {}
        fe = (srcs.get("frontend") or {}).get("commit")
        head = '<span class="mono">%s</span> · %s%s' % (h(r.get("version") or r["runId"]), h(r["at"]),
                                                        (' · 프론트 <span class="mono">%s</span>' % h(fe)) if fe else "")
        if ch.get("initial"):
            c = ch["counts"]
            out.append('<details class="change"%s><summary>%s · 최초 생성 (테이블 %d · API %d · 시퀀스 %d)</summary></details>'
                       % (" open" if i == 0 else "", head, c["tables"], c["apis"], c["sequences"]))
            continue
        summ, body = [], []
        for k, label in _CH_KINDS:
            v = ch.get(k) or {"added": [], "removed": [], "changed": []}
            n = (len(v["added"]), len(v["removed"]), len(v["changed"]))
            if not any(n):
                continue
            summ.append("%s +%d −%d ~%d" % (label, n[0], n[1], n[2]))
            lis = ['<li><span class="tag add">추가</span> %s</li>' % h(x) for x in v["added"]]
            lis += ['<li><span class="tag del">삭제</span> %s</li>' % h(x) for x in v["removed"]]
            lis += ['<li><span class="tag mod">변경</span> %s%s</li>' % (h(x["item"]), (' <span class="sub">— %s</span>' % h(x["detail"])) if x["detail"] else "")
                    for x in v["changed"]]
            body.append('<h3>%s</h3><ul class="changes">%s</ul>' % (h(label), "".join(lis)))
        out.append('<details class="change"%s><summary>%s · %s</summary>%s</details>'
                   % (" open" if i == 0 else "", head, h(" · ".join(summ)), "".join(body)))
    return out


def index_page(meta, md, report, history):
    """개요 대시보드 — 구성은 render_index 가 맡는다 (스펙 0057)."""
    from core.devdocs import render_index
    return render_index.index_page(meta, md, report, history)

