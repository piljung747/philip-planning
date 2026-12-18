"""용어사전·비즈니스 에러 코드 정의서 페이지 (스펙 0052·0053·0054). 공통 레이아웃·배지·검색은 render.py 를 그대로 쓴다."""

import re

from core.devdocs.render import anchor, evs, h, page, status_badge, toolbar

VLABEL = {"RUNTIME_VERIFIED": "실행 검증", "MOCK_VERIFIED": "실행 검증(Mock 의존)", "TEST_ASSERTED": "테스트 단언",
          "STATUS_ONLY": "HTTP 상태만 확인", "NOT_VERIFIED": "테스트 미검증"}
CHECKS = (("exists", "테스트 존재"), ("executed", "테스트 실행 성공"), ("http", "HTTP 상태 검증"), ("code", "비즈니스 에러 코드 검증"),
          ("message", "사용자 메시지 검증"), ("body", "실제 응답 본문 검증"))


def vbadge(v):
    return '<span class="badge x-%s">%s</span>' % (h(v), h(VLABEL.get(v, v)))


def err_anchor(name):
    return anchor("e", name)


def src(meta, e, label=None):
    """코드 근거 바로가기 — 기본 화면은 파일 이름:줄, 전체 경로는 툴팁이다. GitHub 기준 주소가 없으면 경로만 보인다."""
    if not e or not e.get("file"):
        return ""
    short = label or "%s:%s" % (e["file"].split("/")[-1], e.get("line"))
    full = "%s:%s" % (e["file"], e.get("line"))
    base = meta.get("sourceBase")
    if base:
        return '<a class="ev src" href="%s%s#L%s" target="_blank" rel="noopener" title="%s">%s</a>' % (
            h(base), h(e["file"]), h(e.get("line")), h(full), h(short))
    return '<span class="ev src" title="%s">%s</span>' % (h(full), h(short))


def kt(s):
    """조건·설명 문장 — 백틱으로 감싼 코드 조각을 <code> 로 보인다."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", h(s or ""))


def yes(v):
    if v is True:
        return '<span class="badge ck-yes">확인</span>'
    if v is False:
        return '<span class="badge ck-no">다름</span>'
    return '<span class="badge ck-none">없음</span>'


def _api_link(r):
    return "<a href='../api/index.html#%s'>%s</a>" % (anchor("a", r["id"]), h(r["name"]))


def _sec_badge(c):
    n = sum(1 for x in c.get("security") or [] if x["level"].startswith("검토"))
    return '<span class="badge sec">보안 검토 %d</span>' % n if n else ""


# ── 비즈니스 에러 코드 정의서 ──────────────────────────────────────
def errors_page(meta, md):
    cat = md["errors"]
    codes = cat["codes"]
    apis = {a["id"]: a for a in md["apis"]}
    names = {a["id"]: a.get("title") or a["name"] for a in md["apis"]}
    services = sorted({s for c in codes for s in c["services"]})
    statuses = sorted({str(c["httpStatus"]) for c in codes if c["httpStatus"]})
    bands = sorted({c["band"] for c in codes if c.get("band")})
    doms = sorted({(c["domain"]["key"], c["domain"]["label"]) for c in codes})
    n_code = sum(1 for c in codes if c["verification"] in ("RUNTIME_VERIFIED", "MOCK_VERIFIED", "TEST_ASSERTED"))
    n_guide = sum(1 for c in codes if (c["plain"].get("guide") or {}).get("status") == "확정")
    sec = [(c, x) for c in codes for x in c.get("security") or [] if x["level"].startswith("검토")]
    out = ['<h1>비즈니스 에러 코드 정의서</h1><p class="lead">오류마다 무슨 뜻인지, 언제 나는지, 어떻게 대응하는지를 먼저 보인다. '
           '코드·테스트 같은 기술 정보는 오류를 펼친 뒤 <strong>개발자 상세</strong>에 있다. 사용자 메시지는 실제 응답 그대로다. '
           '<strong>추정</strong>·<strong>검토 전 제안</strong> 표시가 붙은 문장은 확정이 아니다.</p>',
           '<div class="cards">'
           '<div class="card"><div class="k">오류코드</div><div class="v">%d</div></div>'
           '<div class="card"><div class="k">테스트로 코드까지 확인</div><div class="v">%d</div></div>'
           '<div class="card"><div class="k">쉬운 설명 검토 완료</div><div class="v">%d</div></div>'
           '<div class="card"><div class="k">보안 검토 필요</div><div class="v">%d</div></div></div>'
           % (len(codes), n_code, n_guide, len(sec))]
    out.append(toolbar("에러 코드·오류명·사용자 메시지 검색", filters=[
        ("domain", "업무 분류", [(k, "%s (%s)" % (l, k)) for k, l in doms]), ("service", "서비스", [(s, s) for s in services]),
        ("band", "코드 대역", [(b, b) for b in bands]), ("http", "HTTP", [(s, s) for s in statuses]),
        ("verify", "검증", list(VLABEL.items())),
        ("issue", "점검", [("issue", "점검 항목 있음"), ("unused", "미사용"), ("mismatch", "응답 불일치"), ("security", "보안 검토"),
                          ("noguide", "쉬운 설명 미검토")])]))
    out.append('<div id="err-list" data-pager="20">%s</div><nav class="pager" id="dd-pager" aria-label="페이지"></nav>'
               % "".join(_code_item(meta, c, apis, names, md) for c in codes))
    # 기술 참고 — 접힌 채로 둔다
    if sec:
        out.append('<details class="ref" id="security"><summary>보안 검토 항목 %d건 — 코드 근거로 올린 의심이며 확정이 아니다</summary>'
                   '<div class="scroll"><table class="grid"><thead><tr><th>오류</th><th>종류</th><th>판정</th><th>내용</th><th>근거</th></tr></thead><tbody>%s</tbody></table></div></details>'
                   % (len(sec), "".join("<tr><td><a href='#%s'>%s</a></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                                        % (err_anchor(c["name"]), h(c["code"]), h(x["kind"]), h(x["level"]), kt(x["detail"]), src(meta, x.get("evidence")))
                                        for c, x in sec)))
    ref = []
    if cat["handlers"]:
        ref.append('<h3>저장소 안의 예외 처리기</h3><div class="scroll"><table class="grid"><thead><tr><th>서비스</th><th>처리기</th><th>받는 예외</th><th>응답 상태</th><th>근거</th></tr></thead><tbody>%s</tbody></table></div>'
                   % "".join("<tr><td>%s</td><td class=mono>%s.%s</td><td class=mono>%s</td><td>%s</td><td>%s</td></tr>"
                             % (h(x["service"]), h(x["class"]), h(x["method"]), h(", ".join(x["handles"])), h(x["status"]), src(meta, x["evidence"]))
                             for x in cat["handlers"]))
    if cat.get("library"):
        # 공통 lib 의 표준 오류 — 프로젝트 코드 목록과 섞지 않는다. 값은 프로젝트 재정의, 없으면 libs/ jar 기본값이다 (이슈 #371)
        def origin(x):
            if x.get("overriddenBy"):
                return "프로젝트 재정의 <code>%s</code>" % h(x["overriddenBy"])
            if not x.get("code"):
                return "값을 읽지 못함 (libs/ 에 공통 lib jar 가 없다)"
            f = (x.get("evidence") or {}).get("file") or ""                    # jar!클래스 — 저장소 파일이 아니라 링크하지 않는다
            return '공통 lib jar <span class="ev src" title="%s">%s</span>' % (h(f), h(f.split("!")[0].split("/")[-1]))
        ref.append('<h3>라이브러리 공통 코드</h3><div class="scroll"><table class="grid"><thead><tr><th>이름</th><th>코드</th><th>HTTP</th><th>메시지</th>'
                   '<th>값의 출처</th><th>던지는 곳</th></tr></thead><tbody>%s</tbody></table></div>'
                   % "".join("<tr><td class=mono>%s</td><td class=mono>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%d %s</td></tr>"
                             % (h(x["name"]), h(x["code"] or "-"), h(x["httpStatus"] or "-"), h(x["message"] or "-"), origin(x),
                                len(x["sites"]), " ".join(src(meta, s["evidence"]) for s in x["sites"][:2]))
                             for x in cat["library"]))
    if cat["undefined"] or cat["observedUndefined"]:
        rows = ["<li><code>%s</code> — 오류코드 상수에 없다. 던지는 곳 %d · API %d (라이브러리 공통 코드일 수 있다) %s</li>"
                % (h(u["name"]), len(u["sites"]), len(u["apis"]), " ".join(src(meta, s["evidence"]) for s in u["sites"][:2])) for u in cat["undefined"]]
        rows += ["<li>테스트 응답의 코드 <code>%s</code> — 정의에 없다 (%s)</li>" % (h(o["code"]), h(", ".join(sorted({names.get(i["api"], i["api"]) for i in o["items"]}))))
                 for o in cat["observedUndefined"]]
        ref.append('<h3>정의되지 않은 오류</h3><ul>%s</ul>' % "".join(rows))
    if ref:
        out.append('<details class="ref"><summary>개발자 참고 — 예외 처리기·라이브러리 공통 코드·정의되지 않은 오류</summary>%s</details>' % "".join(ref))
    manifest = {"kind": "errors", "digest": md["digests"]["errors"], "items": {c["name"]: c["code"] for c in codes}}
    return page(meta, "errors", "비즈니스 에러 코드 정의서", "\n".join(out), manifest=manifest)


def _tag(text, cls="s-INFERRED"):
    return ' <span class="badge %s">%s</span>' % (cls, h(text))


def _code_item(meta, c, apis, names, md):
    p = c["plain"]
    g = p.get("guide") or {}
    use_g = bool(g) and not g.get("stale")
    tags = ["issue"] if c["issues"] else []
    if not c["sites"] and not c["references"]:
        tags.append("unused")
    if c["mismatch"]:
        tags.append("mismatch")
    if _sec_badge(c):
        tags.append("security")
    if g.get("status") != "확정":
        tags.append("noguide")
    cid = err_anchor(c["name"])
    title = (g.get("title") if use_g else None) or p["title"] or c["name"]
    summary = (g.get("summary") if use_g else None) or p["summary"]
    search = " ".join([c["code"] or "", c["name"], title, summary, c["message"] or ""] + [s["condition"] or "" for s in c["sites"]])
    head = ('<summary><span class="code">%s</span><span class="ttl" title="%s">%s</span><span class="desc">%s</span>'
            '<span class="tags"><span class="badge dom">%s</span>%s<span class="badge http">HTTP %s</span>%s</span></summary>'
            % (h(c["code"] or "-"), h(title), h(title if len(title) <= 24 else title[:23] + "…"), h(summary), h(c["domain"]["label"]),
               "".join('<span class="badge">%s</span>' % h(s) for s in c["services"][:2]), h(c["httpStatus"] or "-"), vbadge(c["verification"])))
    # ① 오류 설명
    gs = ""
    if g:
        gs = _tag("확정 · %s 검토" % g["reviewedBy"], "s-CONFIRMED") if g["status"] == "확정" else _tag("검토 전 제안")
        if g.get("stale"):
            gs += _tag("코드가 바뀌어 다시 검토 필요", "s-MISMATCH")
    tsrc = "" if (use_g and g.get("title")) or p["titleSource"] == "용어사전" else _tag("추정")
    s1 = ('<p class="lead1"><strong>%s</strong>%s</p><p>%s%s</p><p class="msg"><span class="k">사용자에게 보이는 메시지</span>%s</p>'
          % (h(title), tsrc, h(summary), gs if use_g and g.get("summary") else "", h(c["message"] or "-")))
    # ② 발생 상황
    sits = g.get("situations") if use_g and g.get("situations") else None
    if sits:
        s2 = "<ul>%s</ul>" % "".join("<li>%s%s %s</li>" % (h(x["text"]), _tag("코드 확인", "s-CONFIRMED") if x.get("evidence") else "", src(meta, _ev(x.get("evidence"))))
                                     for x in sits) + gs
    else:
        s2 = ("<ul>%s</ul>" % "".join("<li>%s</li>" % h(x["text"]) for x in p["situations"]) if p["situations"] else "") + \
             '<p class="need">상세 발생 조건 확인 필요 — 쉬운 문장의 발생 조건이 아직 검토되지 않았다. 코드상 조건은 개발자 상세에 있다.</p>'
    # ③ 대응 방법
    ug = g.get("userGuide") if use_g and g.get("userGuide") else None
    user = (h(ug) + gs) if ug else (h(p["userGuide"]["text"]) + (_tag(p["userGuide"]["source"], "s-CONFIRMED") if p["userGuide"]["source"] == "응답 메시지"
                                                                  else _tag("추정")))
    ops = g.get("opsChecks") if use_g and g.get("opsChecks") else p["opsChecks"]
    s3 = ('<div class="two"><div><div class="k">사용자 안내</div><p>%s</p></div><div><div class="k">개발자·운영자 점검</div><ul>%s</ul></div></div>'
          % (user, "".join("<li>%s %s</li>" % (kt(x["text"]), src(meta, _ev(x.get("evidence")))) for x in ops)))
    # ④ 관련 API
    refs = c["apiRefs"]
    if refs:
        s4 = '<div class="scroll"><table class="grid"><thead><tr><th>Method</th><th>URL</th><th>API 이름</th></tr></thead><tbody>%s</tbody></table></div>' % "".join(
            "<tr><td><span class='badge m-%s'>%s</span></td><td class=mono>%s</td><td>%s%s</td></tr>"
            % (h(r["method"]), h(r["method"]), h(r["path"]), _api_link(r), "" if r["source"] == "호출 체인" else _tag("테스트 응답에서 확인", "badge"))
            for r in refs[:8]) + ('<p class="sub">외 %d개는 개발자 상세</p>' % (len(refs) - 8) if len(refs) > 8 else "")
    else:
        s4 = '<p class="sub">화면 요청에서 닿는 API 가 없다 (내부 처리이거나 쓰이지 않는다)</p>'
    # ⑤ 테스트 요약
    rows = c["tests"]
    nt = len({((r.get("test") or {}).get("class"), (r.get("test") or {}).get("method")) for r in rows})
    s5 = '<p>%s 관련 테스트 %d건 · 실행 성공 %d건 · 테스트 코드 분석 %d건 · HTTP 상태만 확인 %d건</p>' % (
        vbadge(c["verification"]), nt, sum(1 for r in rows if r["kind"] == "runtime" and r["level"] != "NOT_VERIFIED"),
        sum(1 for r in rows if r["kind"] == "static"), sum(1 for r in rows if r["kind"] == "status"))
    if c["verification"] == "STATUS_ONLY":
        s5 += '<p class="sub">HTTP 상태만 확인한 테스트는 이 코드를 확인한 것이 아니다 — 같은 상태의 다른 오류일 수 있다.</p>'
    dev = "".join([_copy_row(cid, c), _s1(c), _s2(meta, c), _s3(meta, c, names), _s4(meta, c), _s5(c), _s6(meta, c, names), _s7(meta, c)])
    body = "".join(_box(n, t, x) for n, t, x in ((1, "오류 설명", s1), (2, "발생 상황", s2), (3, "대응 방법", s3), (4, "관련 API", s4), (5, "테스트 검증", s5)))
    if g.get("problems"):
        body += '<p class="need">가이드 점검: %s</p>' % h(" / ".join(g["problems"]))
    body += '<details class="dev" data-lazy><summary>개발자 상세 — 식별자·발생 위치·조건 원문·테스트·코드 근거</summary><template>%s</template></details>' % dev
    return ('<details class="item err" id="%s" data-row data-search="%s" data-service="%s" data-domain="%s" data-band="%s" data-http="%s" data-verify="%s" data-issue="%s">%s'
            '<div class="body">%s</div></details>'
            % (cid, h(search), h(" ".join(c["services"])), h(c["domain"]["key"]), h(c.get("band") or ""), h(c["httpStatus"] or ""),
               h(c["verification"]), h(" ".join(tags)), head, body))


def _box(n, title, inner):
    return '<section class="esec plain"><h4><span class="no">%s</span>%s</h4>%s</section>' % ("①②③④⑤"[n - 1], h(title), inner)


def _ev(s):
    if not s:
        return None
    m = re.match(r"^(.+):(\d+)$", str(s))
    return {"file": m.group(1), "line": int(m.group(2))} if m else None


def _copy_row(cid, c):
    btn = []
    for k, label, v in (("code", "코드", c["code"]), ("name", "식별자", c["name"]), ("msg", "메시지", c["message"])):
        if v:
            btn.append('<span class="cp"><span id="%s-%s">%s</span><button class="copy" type="button" data-copy="%s-%s">%s 복사</button></span>'
                       % (cid, k, h(v), cid, k, label))
    return '<div class="cprow">%s</div>' % "".join(btn)


def _sec(n, title, inner):
    return '<section class="esec"><h4><span class="no">%d</span>%s</h4>%s</section>' % (n, h(title), inner)


def _kv(rows):
    # 목록·표가 든 칸은 한 줄 전체를 쓴다 — 좁은 열에 끼면 세로로 길게 늘어난다
    return '<dl class="kvg">%s</dl>' % "".join('<div%s><dt>%s</dt><dd>%s</dd></div>' % (
        ' class="w"' if any(t in v for t in ("<ul", "<ol", "<table", "<p")) else "", h(k), v) for k, v in rows)


def _s1(c):
    name = h(c.get("displayName") or "-")
    if c.get("nameSource") and c["nameSource"] != "용어사전":
        name += ' <span class="badge s-INFERRED">추정</span>'
    return _sec(1, "오류 요약", _kv([
        ("에러 코드", "<code>%s</code>" % h(c["code"] or "-")), ("에러 식별자", "<code>%s</code>" % h(c["name"])),
        ("오류명", name + ('<div class="sub">%s</div>' % h(c["nameSource"]) if c.get("nameSource") else "")),
        ("HTTP Status", h(c["httpStatus"] or "-")), ("코드 대역", h(c.get("band") or "-")),
        ("서비스", h(", ".join(c["services"]) or "발생 지점 없음")), ("사용자 노출 메시지", h(c["message"] or "-")),
        ("검증 상태", vbadge(c["verification"])), ("확인 상태", status_badge(c["status"]))]))


def _s2(meta, c):
    desc = '<p>%s <span class="badge s-INFERRED">코드에서 구성</span></p>' % h(c["summary"])
    if c.get("description"):
        desc += '<p>%s <span class="badge s-CONFIRMED">용어사전 정의</span></p>' % h(c["description"][:600])
    causes = "".join('<li>%s <span class="sub mono">%s</span> %s</li>' % (kt(x["text"]), h(x["where"]) + (" · 코드 선택" if x["kind"] == "indirect" else ""),
                                                                        src(meta, x["evidence"])) for x in c["causes"])
    pol = "".join('<li><span class="badge">%s</span> %s %s</li>' % (h(p["kind"]), kt(p["text"]), src(meta, p.get("evidence"))) for p in c["policies"])
    g = c.get("glossary")
    gl = ("<a href='../glossary/index.html?q=%s'>연결됨 — %s</a> %s" % (h(c["name"]), h(g["term"]), src(meta, {"file": "claude_docs/glossary.md", "line": g["line"]}))
          if g else '<span class="sub">미등록 — 용어 일관성 점검 정보다. 오류 설명은 코드의 메시지·조건을 기준으로 쓴다</span>')
    return _sec(2, "설명 근거·발생 원인(코드)", desc + _kv([
        ("실제 발생 원인", "<ul>%s</ul>" % causes if causes else '<span class="sub">던지는 곳을 찾지 못했다</span>'),
        ("관련 비즈니스 정책", "<ul>%s</ul>" % pol if pol else '<span class="sub">코드 주석·스펙·ADR 에서 찾지 못했다</span>'),
        ("용어사전 연결", gl)]))


def _s3(meta, c, names):
    if not c["sites"]:
        refs = ", ".join(f.split("/")[-1] for f in c["references"][:3])
        return _sec(3, "발생 위치와 실제 조건", '<p class="sub">직접 던지거나 고르는 곳이 없다%s</p>' % ((" · 참조: " + h(refs)) if refs else ""))
    items = []
    for i, s in enumerate(c["sites"], 1):
        steps = "".join("<li><code>%s</code><div>%s</div></li>" % (h(p["code"]), kt(p["text"])) for p in s["conditions"])
        flows = "".join("<li>%s <span class='mono sub'>%s</span></li>" % (
            "<a href='../api/index.html#%s'>%s</a>" % (anchor("a", f["api"]), h(names.get(f["api"], f["api"]))), h(" → ".join(f["path"] + ([] if f["path"][-1:] == [s["owner"] + "." + s["method"]] else [s["owner"] + "." + s["method"]]))))
            for f in s.get("flows") or [])
        consts = ", ".join("<code>%s</code>" % h(x) for x in s["constants"])
        traces = "".join("<li><code>%s</code> %s</li>" % (h(t["call"]), src(meta, t["evidence"])) for t in s["traces"])
        callers = "".join("<li>%s · %s <code>%s</code> %s</li>" % (h(x["method"]), kt(x["condition"] or "조건 없음"), h(x["conditionCode"] or ""), src(meta, x["evidence"]))
                          for x in s.get("callers") or [])
        kv = [("조건 단계", "<ol class='steps'>%s</ol>" % steps if steps else '<span class="sub">메서드 안에는 조건이 없다 — 이 메서드가 불리면 던진다</span>')]
        if s.get("statement"):
            kv.append(("코드를 고르는 문장", "<code>%s</code>" % h(s["statement"])))
        if callers:
            kv.append(("이 메서드를 부르는 곳", "<ul>%s</ul>" % callers))
        if consts:
            kv.append(("관련 Enum·상수", consts))
        kv.append(("상위 호출 흐름", "<ul>%s</ul>" % flows if flows else '<span class="sub">API 호출 트리에서 닿는 경로가 없다 (배치·내부 경로이거나 7단계 밖)</span>'))
        kv.append(("예외 처리", kt((s.get("handler") or {}).get("text") or "-") + " " + src(meta, (s.get("handler") or {}).get("evidence"))))
        if traces:
            kv.append(("같은 분기의 감사·로그", "<ul>%s</ul>" % traces))
        items.append('<details class="site"%s><summary><span class="no">%d</span> <span class="mono">%s.%s</span> %s %s<div class="cond">%s</div></summary>%s</details>'
                     % (" open" if i == 1 else "", i, h(s["owner"]), h(s["method"]),
                        '<span class="badge">%s</span>' % ("throw " + h(s["exception"] or "") if s["kind"] == "throw" else "코드 선택"),
                        src(meta, s["evidence"]), kt(s["condition"] or "조건 없음 (메서드 진입 시)"), _kv(kv)))
    return _sec(3, "발생 위치와 실제 조건", "".join(items))


def _s4(meta, c):
    dv = c["devChecks"]
    ver = "".join("<li>%s <code>%s.%s</code> %s%s</li>" % (
        vbadge(v["level"]), h(v["test"]["class"]), h(v["test"]["method"]),
        '<span class="badge ck-yes">실행 통과</span>' if v["executed"] == "통과" else '<span class="badge ck-none">%s — 정적 분석</span>' % h(v["executed"]),
        ("<div class='cmd'><code id='%s-cmd%d'>%s</code><button class='copy' type='button' data-copy='%s-cmd%d'>복사</button></div>"
         % (err_anchor(c["name"]), i, h(v["command"]), err_anchor(c["name"]), i)) if v.get("command") else "")
        for i, v in enumerate(dv["verified"]))
    sug = "".join("<li>%s %s</li>" % (kt(x["text"]), src(meta, x.get("evidence"))) for x in dv["suggested"])
    r = c["retry"]
    return _sec(4, "사용자 안내 및 개발자 점검 방법", _kv([
        ("사용자 노출 메시지", h(c["message"] or "-")),
        ("재시도 가능 여부", h(r["text"]) + (' <span class="badge s-INFERRED">추정</span><div class="sub">%s</div>' % h(r["basis"]) if r.get("basis") else "")),
        ("검증된 재현 절차", "<ul>%s</ul>" % ver if ver else '<span class="sub">이 코드를 재현한다고 확인된 테스트가 없다</span>'),
        ("점검 제안", ('<p class="sub">코드 근거에서 만든 순서다. 실행으로 확인하지 않았다.</p><ol>%s</ol>' % sug) if sug else "-")]))


def _s5(c):
    if not c["apiRefs"]:
        return _sec(5, "관련 API", '<p class="sub">API 호출 트리에서 닿는 API 가 없다</p>')
    dup = {}
    for r in c["apiRefs"]:
        dup.setdefault(r["name"], []).append(r)
    rows = "".join("<tr><td><span class='badge m-%s'>%s</span></td><td class=mono>%s</td><td>%s%s</td><td>%s</td><td>%s</td></tr>"
                   % (h(r["method"]), h(r["method"]), h(r["path"]), _api_link(r),
                      ' <span class="sub">(같은 이름 %d개)</span>' % len(dup[r["name"]]) if len(dup[r["name"]]) > 1 else "",
                      h(r["service"]), h(r["source"])) for r in c["apiRefs"])
    return _sec(5, "관련 API", '<div class="scroll"><table class="grid"><thead><tr><th>Method</th><th>URL</th><th>API 이름</th><th>서비스</th><th>연결 근거</th></tr></thead>'
                               '<tbody>%s</tbody></table></div>' % rows)


def _test_table(meta, rows, names, kind):
    if not rows:
        return ""
    head = {"runtime": "실행 검증 (테스트 실행 캡처)", "static": "정적 분석 (테스트 코드의 단언)", "status": "HTTP 상태만 확인 — 코드 검증으로 세지 않는다"}[kind]
    body = "".join("<tr><td class=mono>%s.%s</td><td><a href='../api/index.html#%s'>%s</a></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                   % (h((r.get("test") or {}).get("class") or "-"), h((r.get("test") or {}).get("method") or "-"), anchor("a", r["api"]), h(names.get(r["api"], r["api"])),
                      h(r["executed"]), ("%s %s" % (h(r["status"]), yes(r["statusOk"]))) if r["status"] else yes(None),
                      yes(r["codeOk"]), yes(r["messageOk"]) + ("<div class='sub'>%s</div>" % h(r["message"]) if r.get("message") else ""),
                      h(r["body"] or "-"), src(meta, {"file": r["test"]["file"], "line": r["test"].get("line")}) if r.get("test") and r["test"].get("file") and r["test"].get("line") else "")
                   for r in rows)
    return ('<details class="tests"%s><summary>%s · %d건</summary><div class="scroll"><table class="grid"><thead><tr><th>테스트</th><th>API</th><th>실행</th><th>HTTP</th><th>코드</th>'
            '<th>메시지</th><th>본문</th><th>위치</th></tr></thead><tbody>%s</tbody></table></div></details>'
            % (" open" if kind != "status" else "", h(head), len(rows), body))


def _s6(meta, c, names):
    chk = "".join("<div class='chk'><span>%s</span>%s</div>" % (h(label), yes(True) if c["checks"].get(k) else yes(None)) for k, label in CHECKS)
    rows = c["tests"]
    return _sec(6, "테스트 검증 결과", '<div class="chks">%s</div>%s%s%s%s' % (
        chk,
        _test_table(meta, [r for r in rows if r["kind"] == "runtime"], names, "runtime"),
        _test_table(meta, [r for r in rows if r["kind"] == "static"], names, "static"),
        _test_table(meta, [r for r in rows if r["kind"] == "status"], names, "status"),
        '<p class="sub">이 코드를 응답한 테스트가 없다</p>' if not rows else ""))


def _s7(meta, c):
    refs = " ".join(src(meta, {"file": f, "line": 1}, f.split("/")[-1]) for f in c["references"])
    return _sec(7, "코드 및 정의 근거", _kv([
        ("정의", src(meta, c["evidence"]) + ' <span class="sub mono">%s.%s</span>' % (h(c.get("class") or ""), h(c["name"]))),
        ("참조하는 파일", refs or "-"),
        ("점검 항목", "<br>".join(h(i) for i in c["issues"]) or "-")]))


# ── 용어사전 ──────────────────────────────────────────────────────
def md_html(s):
    """원문 Markdown 을 안전하게 — 먼저 이스케이프하고 굵게·코드·링크만 살린다. 스크립트·HTML 은 글자로 남는다."""
    out = h(s or "")
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)

    def link(m):
        text, url = m.group(1), m.group(2)
        if re.match(r"^https?://", url):
            return '<a href="%s" target="_blank" rel="noopener">%s</a>' % (url, text)
        return text   # 저장소 상대 링크는 산출물 위치에서 열리지 않는다 — 글자만 남긴다

    out = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, out)
    # 짝을 잃은 기호 — 원문이 짝이 안 맞거나 문장 단위로 잘려 굵게·코드가 끊긴 경우다
    return out.replace("**", "").replace("`", "")


REVIEW_BADGE = {"용어 충돌": "s-MISMATCH", "검토 필요": "s-INFERRED", "확인 불가": "s-UNKNOWN"}
# 필터 값은 공백 없는 키다 — docs.js 가 data-* 값을 공백으로 나눠 비교한다
CAT_KEY = {"비즈니스": "biz", "개발 공통": "dev", "명명 규칙": "rule", "미분류": "none"}
REVIEW_KEY = {"용어 충돌": "conflict", "검토 필요": "review", "확인 불가": "unknown", "정의 확인": "def", "코드 사용 확인": "code"}
ORIGIN_KEY = {"하네스 공통": "harness", "프로젝트": "project"}
RULE_PART = re.compile(r"접미|접두|쓰지 않는다|쓴다|금지|위반|ADR \d|규칙|전용")


def glossary_page(meta, md):
    g = md["glossary"]
    terms = g["terms"]
    names = {a["id"]: a.get("title") or a["name"] for a in md["apis"]}
    seqs = {s["id"]: s.get("name") or s["id"] for s in md.get("sequences") or []}
    by_conf = {c["id"]: c for c in g["conflicts"]}
    cats = g.get("categories") or {}
    tops = sorted({t.get("topSection") or "-" for t in terms})
    out = ['<h1>용어사전</h1><p class="lead">이 서비스에서 쓰는 말의 뜻을 찾는 문서다. 목록에는 짧은 설명만 있고, 용어를 펼치면 원문 정의·관련 규칙·코드 근거가 나온다. '
           '원본은 <code>%s</code> 이고 이 페이지는 원본을 고치지 않는다. <span class="raw">흐린 글씨</span>는 쉬운 설명이 아직 없어 원문 첫 문장을 그대로 옮긴 것이다.</p>'
           % h(g["source"] or "용어사전 없음")]
    if not terms:
        out.append('<p class="note warn">용어사전 원본(claude_docs/glossary.md)이 없다.</p>')
    n_conf = sum(1 for t in terms if t["review"] == "용어 충돌")
    n_rev = sum(1 for t in terms if t["review"] == "검토 필요")
    out.append('<div class="cards">%s<div class="card"><div class="k">용어 충돌</div><div class="v">%d</div></div>'
               '<div class="card"><div class="k">검토 필요</div><div class="v">%d</div></div></div>'
               % ("".join('<div class="card"><div class="k">%s</div><div class="v">%d</div></div>' % (h(k), v) for k, v in
                          [("표준 용어", len(terms))] + [(c, cats.get(c, 0)) for c in ("비즈니스", "개발 공통", "명명 규칙", "미분류") if cats.get(c) or c != "미분류"]),
                  n_conf, n_rev))
    out.append(toolbar("한글·영문·유사어·설명 검색", filters=[
        ("category", "분류", [(CAT_KEY[c], c) for c in ("비즈니스", "개발 공통", "명명 규칙", "미분류") if cats.get(c)]),
        ("top", "원본 절", [("s%d" % i, x) for i, x in enumerate(tops)]),
        ("review", "검토", [("conflict", "용어 충돌"), ("review", "검토 필요"), ("unknown", "확인 불가"), ("noplain", "쉬운 설명 없음")]),
        ("origin", "출처", [("harness", "하네스 공통"), ("project", "프로젝트")])], expand=False))
    out.append('<div class="sorter" role="group" aria-label="정렬"><button type="button" data-sort="ko" aria-pressed="true">가나다순</button>'
               '<button type="button" data-sort="en" aria-pressed="false">영문순</button></div>')
    items = []
    for t in terms:
        gd = t.get("guide") or {}
        use_g = bool(gd.get("summary")) and not gd.get("stale")
        summary = gd["summary"] if use_g else t["summary"]
        excerpt = None if summary else (md_text_short(t["definition"]) if t["definition"] else None)
        en = (t["identifiers"] or [""])[0]
        badge = REVIEW_BADGE.get(t["review"])
        review_tags = [REVIEW_KEY[t["review"]]] + ([] if summary else ["noplain"])
        search = " ".join([t["term"]] + t["synonyms"] + t["identifiers"] + [summary or "", excerpt or ""])
        head = ('<summary><span class="ttl">%s</span><span class="en mono">%s</span><span class="desc%s">%s</span>'
                '<span class="tags"><span class="badge cat">%s</span>%s</span></summary>'
                % (h(t["term"]), h(en), "" if summary else " raw", h(summary or excerpt or ""), h(t["category"]),
                   '<span class="badge %s">%s</span>' % (badge, h(t["review"])) if badge else ""))
        items.append('<details class="item term" id="g-%d" data-row data-lazy data-search="%s" data-category="%s" data-top="%s" data-review="%s" '
                     'data-origin="%s" data-ko="%s" data-en="%s">%s<template><div class="body">%s</div></template></details>'
                     % (t["evidence"]["line"], h(search), CAT_KEY[t["category"]], "s%d" % tops.index(t.get("topSection") or "-"), h(" ".join(review_tags)),
                        ORIGIN_KEY[t["origin"]], h(t["term"]), h(en.lower()), head, _term_detail(meta, t, gd, use_g, names, seqs, by_conf)))
    out.append('<div id="terms" data-pager="20" data-sortable>%s</div><nav class="pager" id="dd-pager" aria-label="페이지"></nav>' % "".join(items))
    # 불일치 판정 — 갈래별로. 충돌이 아닌 차이도 근거와 함께 남긴다
    if g["conflicts"]:
        kinds = []
        for k in dict.fromkeys(c["kind"] for c in sorted(g["conflicts"], key=lambda c: (not c["isConflict"], not c["needsReview"]))):
            cs = [c for c in g["conflicts"] if c["kind"] == k]
            lvl = "용어 충돌" if cs[0]["isConflict"] else ("검토 필요" if cs[0]["needsReview"] else "충돌 아님")
            kinds.append('<details class="ref"><summary>%s %d건 <span class="badge %s">%s</span> <span class="sub">%s</span></summary>'
                         '<div class="scroll"><table class="grid"><thead><tr><th>대상</th><th>이름들</th><th>판단 근거</th><th>권장 조치</th><th>출처</th></tr></thead><tbody>%s</tbody></table></div></details>'
                         % (h(k), len(cs), REVIEW_BADGE.get(lvl, "s-CONFIRMED"), h(lvl), h(cs[0]["reason"]),
                            "".join("<tr><td class=mono>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                                    % (h(c["key"]), h(" / ".join(c["values"])), h(c["reason"]), h(c["action"]), src(meta, c.get("evidence")))
                                    for c in cs[:300]) + ("<tr><td colspan=5 class=sub>외 %d건 — 메타데이터에 전부 있다</td></tr>" % (len(cs) - 300) if len(cs) > 300 else "")))
        out.append('<h2 id="conflicts">용어 불일치 판정</h2><p class="sub">같은 뜻의 표기 차이·허용된 유사어·공통 낱말 재사용은 충돌로 세지 않는다. '
                   '표준 용어는 자동으로 바꾸지 않는다 — 담당자가 검토한다.</p>%s' % "".join(kinds))
    if g["codeOnly"]:
        out.append('<details class="ref" id="code-only"><summary>코드에만 있는 낱말 %d개 — 용어사전 미등록 후보</summary><p class="sub">정의는 짓지 않는다. 등록은 naming-check 절차로 한다.</p>'
                   '<table class="grid"><thead><tr><th>낱말</th><th>사용 수</th><th>예</th></tr></thead><tbody>%s</tbody></table></details>'
                   % (len(g["codeOnly"]), "".join("<tr><td class=mono>%s</td><td>%d</td><td class=mono>%s</td></tr>" % (
                       h(x["word"]), x["count"], h(", ".join((x["columns"] + x["tables"])[:3] or [names.get(a, a) for a in x["apis"][:2]])))
                       for x in g["codeOnly"])))
    manifest = {"kind": "glossary", "digest": md["digests"]["glossary"], "items": {"%s|%s" % (t["term"], (t["identifiers"] or [""])[0]): t["identifiers"] for t in terms}}
    return page(meta, "glossary", "용어사전", "\n".join(out), manifest=manifest)


def md_text_short(s, n=110):
    from core.devdocs.glossary import first_sentence
    t = first_sentence(s)
    return t if len(t) <= n else t[:n - 1] + "…"


def _term_detail(meta, t, gd, use_g, names, seqs, by_conf):
    rows = []
    src_label = {"원문 첫 문장": "원문 첫 문장", "원문 값으로 구성": "원문 값으로 구성"}.get(t["summarySource"])
    if use_g:
        rows.append(("쉬운 설명", h(gd["summary"]) + (' <span class="badge s-CONFIRMED">확정 · %s 검토</span>' % h(gd["reviewedBy"]) if gd["status"] == "확정"
                                                    else ' <span class="badge s-INFERRED">검토 전 제안</span>')))
    elif t["summary"]:
        rows.append(("쉬운 설명", h(t["summary"]) + ' <span class="badge">%s</span>' % h(src_label)))
    if gd.get("stale"):
        rows.append(("쉬운 설명 점검", '<span class="need">원문 행이 바뀌어 가이드를 숨겼다 — 다시 검토 필요</span>'))
    if t["definition"]:
        parts = re.split(r"(?<=[.다])\s+", t["definition"])
        rules = [p for p in parts if RULE_PART.search(p)]
        rows.append(("정의 (원문)", md_html(t["definition"])))
        if rules and len(rules) < len(parts):
            rows.append(("관련 개발 규칙", "<ul>%s</ul>" % "".join("<li>%s</li>" % md_html(r) for r in rules[:6])))
    else:
        rows.append(("정의 (원문)", '<span class="need">원본에 정의(비고)가 없다 — 검토 필요</span>'))
    if gd.get("example") and not gd.get("stale"):
        rows.append(("사용 예시", h(gd["example"])))
    if t["synonyms"]:
        rows.append(("유사어", h(", ".join(t["synonyms"]))))
    if t["forbidden"]:
        rows.append(("사용을 지양할 용어", " ".join("<code>%s</code>" % h(x) for x in t["forbidden"])))
    if t["identifiers"] or t.get("abbr"):
        parts = ["<code>%s</code>" % h(x) for x in t["identifiers"]] + (["약어 <code>%s</code>" % h(t["abbr"].strip("`"))] if t.get("abbr") else [])
        rows.append(("코드 식별자", " · ".join(parts)))
    rel = []
    if t["tables"]:
        rel.append("테이블 " + ", ".join("<a href='../tables/index.html#%s'>%s</a>" % (anchor("t", x), h(x)) for x in t["tables"]))
    if t["columns"]:
        rel.append("컬럼 " + ", ".join("<a href='../tables/index.html#%s'>%s</a>" % (anchor("t", x.split(".")[0]), h(x)) for x in t["columns"][:6])
                   + (" 외 %d" % (len(t["columns"]) - 6) if len(t["columns"]) > 6 else ""))
    if t["apis"]:
        rel.append("API " + ", ".join("<a href='../api/index.html#%s'>%s</a>" % (anchor("a", x), h(names.get(x, x))) for x in t["apis"][:4])
                   + (" 외 %d" % (t["apiCount"] - 4) if t["apiCount"] > 4 else ""))
    if t.get("errors"):
        rel.append("에러 코드 " + ", ".join("<a href='../errors/index.html#%s'>%s</a>" % (err_anchor(x), h(x)) for x in t["errors"]))
    if t.get("sequences"):
        rel.append("시퀀스 " + ", ".join("<a href='../sequences/index.html#%s'>%s</a>" % (anchor("f", x), h(seqs.get(x, x))) for x in t["sequences"]))
    if rel:
        rows.append(("관련 산출물", "<br>".join(rel)))
    conf = [by_conf[i] for i in t.get("conflictRefs") or [] if i in by_conf]
    if conf:
        rows.append(("불일치 판정", "<ul>%s</ul>" % "".join(
            "<li><strong>%s</strong> — %s · %s<br><span class='sub'>근거: %s · 권장: %s</span></li>"
            % (h(c["kind"]), h(" / ".join(c["values"])), " ".join(src(meta, d[2], "%s 정의" % d[0]) for d in c["definitions"][:4]), h(c["reason"]), h(c["action"]))
            for c in conf[:6])))
    rows.append(("분류", "%s <span class='sub'>%s · %s</span>" % (h(t["category"]), h(t["categoryReason"]), h(t["origin"]))))
    path = "%s:%s" % (t["evidence"]["file"], t["evidence"]["line"])
    rows.append(("출처", '%s <span class="sub">절: %s · 버전 %s</span> <span class="cp"><code id="g-%d-src">%s</code><button class="copy" type="button" data-copy="g-%d-src">경로 복사</button></span>'
                 '<details class="rawrow"><summary>원문 행 보기</summary><pre class="code wrap">%s</pre></details>'
                 % (src(meta, t["evidence"]), h(t["domain"]), h(meta.get("version") or "-"), t["evidence"]["line"], h(path), t["evidence"]["line"], h(t["raw"]))))
    rows.append(("검증 상태", h(t["review"])))
    return '<dl class="kvg">%s</dl>' % "".join('<div%s><dt>%s</dt><dd>%s</dd></div>' % (
        ' class="w"' if k in ("정의 (원문)", "관련 개발 규칙", "관련 산출물", "불일치 판정", "출처", "쉬운 설명") else "", h(k), v) for k, v in rows)
