"""ERD 렌더 — 안내 화면(erd/index.html)·캔버스(erd/canvas.html)·데이터(erd/erd-data.js) (스펙 0079).

안내 화면은 산출물 공통 레이아웃 안에 두고, 캔버스는 화면 전체를 쓰는 단독 페이지다. 캔버스 동작은
`assets/erd.js` 한 벌이고 외부 라이브러리를 부르지 않는다.
"""

import json

from core.devdocs import erd
from core.devdocs.render import h, page, search_form


def _type(c):
    return erd.col_type(c) + (" UNSIGNED" if c.get("unsigned") else "")


def data(meta, md):
    """캔버스가 읽는 window.ERD — 화면에 필요한 값만 싣는다."""
    e = md.get("erd") or {}
    tables = [{"name": t["name"], "service": t["service"], "logical": t["logical"], "description": t.get("description") or "",
               "notes": t.get("purpose") or [], "pk": list(t["primaryKey"]),
               "columns": [{"name": c["name"], "type": _type(c), "nullable": c["nullable"], "auto": c.get("autoIncrement", False),
                            "default": c.get("default"), "logical": c["logical"], "description": c.get("description") or ""}
                           for c in t["columns"]],
               "uniques": [{"name": u["name"], "cols": u["columns"]} for u in t["uniques"]],
               "indexes": [{"name": i["name"], "cols": i["columns"], "unique": i["unique"], "note": i.get("note")} for i in t["indexes"]]}
              for t in md["tables"]]
    rels = [{k: r.get(k) for k in ("from", "cols", "to", "toCols", "kind", "name", "evidence", "verified", "crossService", "card")}
            for r in e.get("relations") or []]
    return {"project": meta.get("project"), "version": meta.get("version"), "generated": meta.get("generatedAt"),
            "services": sorted({t["service"] for t in md["tables"]}), "tables": tables, "ghosts": e.get("ghosts") or [],
            "relations": rels, "guide": {"relationNotice": e.get("notice")}, "layout": e.get("layout") or {}}


def data_js(meta, md):
    body = json.dumps(data(meta, md), ensure_ascii=False, sort_keys=True, indent=1).replace("</", "<\\/")
    return "/* dev-docs 가 schema.sql 과 erd/erd-guides.json 에서 만든 ERD 데이터 (스펙 0079). 손으로 고치지 않는다 */\nwindow.ERD = %s;\n" % body


def index_page(meta, md):
    e = md.get("erd") or {}
    rels = e.get("relations") or []
    services = sorted({t["service"] for t in md["tables"]})
    cards = [("서비스", len(services)), ("테이블", len(md["tables"])), ("컬럼", sum(len(t["columns"]) for t in md["tables"])),
             ("관계", len(rels)), ("서비스 간 관계", sum(1 for r in rels if r["crossService"]))]
    unverified = sum(1 for r in rels if r["kind"] != erd.FK and not r["verified"])
    out = ['<h1>ERD</h1>',
           '<p class="lead">서비스별 <code>schema.sql</code> 에서 테이블·컬럼·관계를 읽어 한 장의 캔버스에 펼친 ERD 다. '
           '담은 서비스: %s.</p>' % h(", ".join(services) or "-"),
           '<div class="cards">%s</div>' % "".join('<div class="card"><div class="k">%s</div><div class="v">%d</div></div>' % (h(k), v)
                                                  for k, v in cards),
           '<p><a class="erd-open" href="canvas.html">ERD 캔버스 열기 →</a></p>']
    if e.get("notice"):
        out.append('<div class="erd-notice" id="erd-notice">%s</div>' % h(e["notice"]))
    if unverified:
        out.append('<p class="note">코드 근거를 확인하지 못한 관계가 %d건 있다. 캔버스에서 <span class="badge s-INFERRED">추정(미검증)</span> '
                   '배지로 보인다.</p>' % unverified)
    out.append('<h2>캔버스 사용법</h2><ul class="erd-how">'
               '<li>휠로 확대·축소하고, 빈 곳을 끌어 화면을 옮긴다. 테이블 머리를 끌면 배치가 바뀌고 그 위치는 브라우저에 저장된다.</li>'
               '<li>테이블을 누르면 연결된 테이블과 관계만 남고, 오른쪽 패널에 컬럼·참조·인덱스·설계 메모가 나온다. '
               '패널은 경계선을 끌어 폭을 바꾸고, × 버튼이나 Esc 로 닫는다.</li>'
               '<li>도구 막대에서 논리명·물리명, 컬럼 표시 범위(전체·키만·제목만), 같은 서비스·서비스 간 관계선과 서비스별 표시를 바꾼다.</li>'
               '<li>"배치 내보내기" 는 지금 배치를 JSON 으로 보인다. 그 값을 <code>erd/erd-guides.json</code> 의 <code>layout</code> 에 '
               '붙여 넣으면 모두가 같은 배치로 연다.</li>'
               '<li>주소 끝에 <code>#테이블명</code> 을 붙이면 그 테이블을 고른 상태로 열린다.</li></ul>')
    out.append('<p class="sub">FK 제약이 없는 관계는 mapper XML 의 JOIN 이나 <code>erd/erd-guides.json</code> 에 적은 코드 근거로 확인했다. '
               '캔버스에서 관계선이나 FK 배지에 마우스를 올리면 근거가 보인다.</p>')
    manifest = {"kind": "erd", "digest": md["digests"].get("erd"), "items": erd.signature(md)}
    return page(meta, "erd", "ERD", "\n".join(out), manifest=manifest)


def canvas_page(meta):
    return """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ERD 캔버스 · %(project)s</title>
<link rel="stylesheet" href="../assets/docs.css">
<link rel="stylesheet" href="../assets/erd.css">
</head>
<body class="erd-full">
<header class="dd-header">
  <a class="brand" href="../index.html">%(project)s 개발 산출물</a>
  <span class="nav-erd"><b>ERD</b> <a href="index.html">ERD 안내</a></span>
  %(search)s
  <button type="button" id="dd-theme" aria-label="밝기 전환">테마</button>
</header>
<div class="erd-bar">
  <div class="grp"><input type="search" id="q" placeholder="테이블·컬럼 검색 (Enter 로 이동)" aria-label="검색"></div>
  <div class="grp"><span class="lbl">이름</span>
    <div class="seg" id="seg-label"><button data-v="logical" aria-pressed="true">논리명</button><button data-v="physical">물리명</button></div></div>
  <div class="grp"><span class="lbl">컬럼</span>
    <div class="seg" id="seg-cols"><button data-v="all" aria-pressed="true">전체</button><button data-v="keys">키만</button><button data-v="none">제목만</button></div></div>
  <div class="grp"><span class="lbl">FK</span>
    <label><input type="checkbox" data-kind="fk,logical"><span class="sw"></span>같은 서비스</label>
    <label><input type="checkbox" data-kind="cross" checked><span class="sw"></span>서비스 간</label></div>
  <div class="grp" id="svc-filter"><span class="lbl">서비스</span></div>
  <div class="grp"><button id="fit">화면 맞춤</button><button id="reset" title="브라우저에 저장한 위치를 지우고 가이드 배치·자동 배치로 되돌린다">자동 배치</button>
    <button id="export" title="지금 배치를 erd-guides.json 의 layout 모양으로 보인다">배치 내보내기</button></div>
</div>
<div class="erd-main">
  <div class="erd-canvas" id="canvas">
    <svg id="svg" aria-label="ERD 캔버스"><defs></defs><g id="vp"><g id="frames"></g><g id="edges"></g><g id="nodes"></g></g></svg>
    <div class="hint">휠: 확대·축소 · 빈 곳 끌기: 이동 · 테이블 머리 끌기: 배치 · 클릭: 연결만 보기</div>
    <div class="zoom-ind" id="zoom">100%%</div>
  </div>
  <div class="erd-split" id="split" hidden role="separator" aria-orientation="vertical" aria-label="패널 폭 조절" title="끌어서 패널 폭 조절 · 두 번 누르면 기본 폭"></div>
  <aside class="erd-side" id="side" hidden></aside>
</div>
<div class="erd-dialog" id="export-dialog" hidden role="dialog" aria-label="배치 내보내기">
  <div class="box">
    <b>배치 내보내기</b>
    <span>아래 JSON 의 <code>layout</code> 을 <code>erd/erd-guides.json</code> 에 붙여 넣고 build 를 다시 돌린다.</span>
    <textarea readonly></textarea>
    <div class="row"><button type="button" data-copy>복사</button><button type="button" data-close>닫기</button></div>
  </div>
</div>
<script src="erd-data.js"></script>
<script src="../assets/erd.js"></script>
</body>
</html>
""" % {"project": h(meta.get("project")), "search": search_form("../")}
