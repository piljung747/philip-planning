"""외부시스템 연동 명세서 HTML (스펙 0075). 다른 산출물과 같은 HTML 한 장이다.
확인하지 못한 값은 짓지 않고 `미확인` 으로 둔다. 비밀값은 분석 단계에서 이미 가려져 있다 — 여기서는 자리 이름만 보인다."""

from core.devdocs import external as ext

V_LABEL = {"FAIL": "실패", "WARN": "경고"}
SHOW_CALLERS = 6


def anchor_of(key):
    from core.devdocs.render import anchor
    return anchor("x", key)


def _vb(v):
    return '<span class="badge v-%s">%s</span>' % (v, V_LABEL[v])


def _issue_badges(mine):
    f = sum(1 for i in mine if i["verdict"] == "FAIL")
    w = sum(1 for i in mine if i["verdict"] == "WARN")
    out = []
    if f:
        out.append('<span class="badge v-FAIL">실패 %d</span>' % f)
    if w:
        out.append('<span class="badge v-WARN">경고 %d</span>' % w)
    return " ".join(out) or '<span class="sub">-</span>'


def _title(v):
    from core.devdocs.render import h
    if not v["title"]:
        return '<span class="badge s-UNKNOWN">이름 미확정</span>'
    if v.get("titleStatus") == "INFERRED":
        return '%s <span class="badge s-INFERRED" title="%s 에서 추정 — vendor-guides.json 으로 확정한다">추정</span>' % (
            h(v["title"]), h(v.get("titleSource") or ""))
    return h(v["title"])


def _api_link(c):
    """호출 API 한 건 — API명세서의 해당 항목 앵커로 잇는다 (요청자 확정 2026-11-16)."""
    from core.devdocs.render import anchor, h
    label = h(c.get("title") or "")
    route = "%s %s" % (c["method"], c["path"])
    return ("<a href='../api/index.html#%s'>%s</a> <span class='sub mono'>%s · %s</span>"
            % (anchor("a", c["api"]), label or h(route), h(c["service"]), h(route) if label else ""))


def _callers_html(callers):
    if not callers:
        return '<span class="sub">없음</span>'
    items = ["<li>%s</li>" % _api_link(c) for c in sorted(callers, key=lambda c: (c["service"], c["path"], c["method"]))]
    if len(items) <= SHOW_CALLERS:
        return "<ul class='tight'>%s</ul>" % "".join(items)
    return ("<ul class='tight'>%s</ul><details><summary class='sub'>%d건 더 보기</summary><ul class='tight'>%s</ul></details>"
            % ("".join(items[:SHOW_CALLERS]), len(items) - SHOW_CALLERS, "".join(items[SHOW_CALLERS:])))


def _auth_text(c):
    if c["transport"] != "HTTP":
        return "벤더 SDK·기타 (HTTP 아님)"
    if not c["auth"]:
        return "미확인"
    return ", ".join(("%s (%s)" % (a["scheme"], a["header"])) if a["scheme"] != "헤더" else "헤더 %s" % a["header"] for a in c["auth"])


def _mode_summary(v):
    """배포 환경별 실효 mode 요약 — 앱마다 다르면 앱 이름을 붙인다."""
    envs = v.get("deployEnvs") or []
    if not envs:
        return "배포 매니페스트 없음"
    parts = []
    for e in envs:
        per = {app: a["deploy"][e]["value"] or "?" for app, a in sorted(v["apps"].items()) if e in a["deploy"]}
        if len(set(per.values())) <= 1:
            parts.append("%s %s" % (e, next(iter(per.values()), "-")))
        else:
            # 서비스마다 다르면 서비스 이름을 붙인다 — 같은 벤더를 한 서비스만 실연동하는 경우가 있다
            parts.append("%s %s" % (e, ", ".join("%s %s" % (app.replace("-service", ""), val) for app, val in per.items())))
    return " · ".join(parts)


def _mval(c):
    from core.devdocs.render import h
    val = c.get("value") or "미확인"
    cls = "v-PASS" if val == "live" else "s-UNKNOWN" if val == "stub" else ""
    return '<span class="badge %s">%s</span>' % (cls, h(val))


def _setting_val(c):
    from core.devdocs.render import h
    if c is None:
        return '<span class="sub">-</span>'
    if c.get("masked"):
        return ('<span class="badge">값 숨김</span> <code>${%s}</code>' % h(c["placeholder"])) if c.get("placeholder") else '<span class="badge">값 숨김</span>'
    if c.get("placeholder"):
        return "<code>${%s}</code>%s" % (h(c["placeholder"]), (" 기본 <code>%s</code>" % h(c["default"])) if c.get("default") else "")
    return "<code>%s</code>" % h(c.get("value"))


def external_page(meta, md):
    from core.devdocs.render import h, page, toolbar
    x = md.get("external") or {}
    digest = (md.get("digests") or {}).get("external")
    out = ['<h1>외부시스템 연동 명세서</h1>']
    if not x.get("present"):
        out.append('<p class="lead">외부 연동이 없다. <code>@ConfigurationProperties</code> prefix 의 <code>.mode</code> 로 스텁·실연동을 가르는 코드를 찾지 못했다.</p>')
        return page(meta, "external", "외부시스템 연동 명세서", "\n".join(out), manifest={"kind": "external", "digest": digest, "items": {}})
    vendors, hooks, issues = x["vendors"], x["webhooks"], x["issues"]
    by_v = {}
    for i in issues:
        by_v.setdefault(i["vendor"], []).append(i)
    fails = [i for i in issues if i["verdict"] == "FAIL"]
    warns = [i for i in issues if i["verdict"] == "WARN"]
    out.append('<p class="lead">외부 벤더 %d곳 · 수신 웹훅 %d개. 벤더는 <code>@ConfigurationProperties</code> prefix 아래 <code>mode</code> 값(<code>stub</code>·<code>live</code>)으로 '
               '스텁과 실연동을 가르는 코드에서 찾았다. 환경별 모드는 <code>application*.yml</code> 과 <code>deploy/{서비스}</code> 매니페스트의 환경 변수에서 읽었다. '
               '이름·용도는 사람이 적는 <code>%s</code> 에서만 받고, 비밀값은 싣지 않는다(자리 이름만).</p>' % (len(vendors), len(hooks), h(x["guidesFile"])))

    badges = []
    if fails:
        badges.append('<span class="badge v-FAIL">실패 %d</span>' % len(fails))
    if warns:
        badges.append('<span class="badge v-WARN">경고 %d</span>' % len(warns))
    out.append('<h2 id="x-summary">요약</h2><table class="grid kv"><tbody>')
    out.append("<tr><th>벤더</th><td>%d곳 (HTTP %d · SDK·기타 %d)</td></tr>" % (
        len(vendors), sum(1 for v in vendors if any(c["transport"] == "HTTP" for c in v["clients"])),
        sum(1 for v in vendors if not any(c["transport"] == "HTTP" for c in v["clients"]))))
    out.append("<tr><th>벤더 연산</th><td>%d개</td></tr>" % sum(len(c["operations"]) for v in vendors for c in v["clients"]))
    out.append("<tr><th>수신 웹훅</th><td>%d개 <a href=\"#x-webhooks\">목록으로</a></td></tr>" % len(hooks))
    out.append('<tr><th>점검 항목</th><td>%s <a href="#x-issues">목록으로</a></td></tr></tbody></table>'
               % (" ".join(badges) or '<span class="badge v-PASS">없음</span>'))

    out.append('<h2 id="x-vendors">벤더</h2>')
    out.append('<table class="grid"><thead><tr><th>#</th><th>벤더</th><th>키</th><th>연동 방식</th><th>인증</th><th>쓰는 서비스</th>'
               '<th>환경별 모드</th><th>호출 API</th><th>점검</th></tr></thead><tbody>')
    for n, v in enumerate(vendors, 1):
        apis = {c["api"] for p in v["ports"] for m in p["methods"] for c in m["callers"]} | \
               {c["api"] for cl in v["clients"] for o in cl["operations"] for c in o.get("callers") or []}
        out.append('<tr><td class=num>%d</td><td><a href="#%s">%s</a></td><td class=mono>%s</td><td>%s</td><td>%s</td><td class=mono>%s</td>'
                   '<td>%s</td><td class=num>%d</td><td>%s</td></tr>' % (
                       n, anchor_of(v["key"]), _title(v), h(v["key"]),
                       h(", ".join(sorted({c["transport"] for c in v["clients"]})) or "미확인"),
                       h("; ".join(_auth_text(c) for c in v["clients"]) or "미확인"),
                       h(", ".join(sorted(v["apps"])) or "-"), h(_mode_summary(v)), len(apis), _issue_badges(by_v.get(v["key"], []))))
    out.append("</tbody></table>")
    out.append(toolbar("벤더·키·클래스·경로·API 검색", [
        ("transport", "연동 방식", [("HTTP", "HTTP"), ("SDK", "SDK·기타")]),
        ("app", "쓰는 서비스", [(a, a) for a in sorted({a for v in vendors for a in v["apps"]})]),
        ("issue", "점검", [("yes", "점검 항목 있음"), ("no", "점검 항목 없음")])]))
    for v in vendors:
        out.append(_vendor_html(v, by_v.get(v["key"], []), [w for w in hooks if w["vendor"] == v["key"]], x["guidesFile"]))

    out.append('<h2 id="x-webhooks">수신 웹훅</h2>')
    out.append(_hooks_html(hooks, vendors) if hooks else '<p class="sub">게이트웨이 공개 경로 가운데 벤더에 연결되는 웹훅이 없다.</p>')

    out.append('<h2 id="x-issues">점검 항목</h2>')
    if not issues:
        out.append('<p class="sub">없음.</p>')
    else:
        keys = {v["key"] for v in vendors}
        out.append('<table class="grid"><thead><tr><th>판정</th><th>벤더</th><th>내용</th></tr></thead><tbody>')
        for i in fails + warns:
            who = ('<a href="#%s" class="mono">%s</a>' % (anchor_of(i["vendor"]), h(i["vendor"]))) if i["vendor"] in keys \
                else '<span class="mono">%s</span>' % h(i["vendor"] or "-")
            out.append("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (_vb(i["verdict"]), who, h(i["text"])))
        out.append("</tbody></table>")
        if any(i["kind"] in ("noGuide", "staleGuide") for i in issues):
            out.append('<p class="note">벤더 이름·용도는 <code>%s</code> 의 <code>{"guides": {"&lt;키&gt;": {"name": "…", "description": "…", "contact": "…"}}}</code> 에 있다. '
                       '추정 이름은 엔진이 같은 파일에 <code>status: "추정"</code> 으로 채워 두었다 — 고친 뒤 status 를 지우거나 <code>"확정"</code> 으로 바꾼다. 자동 연결이 틀린 웹훅은 같은 파일의 '
                       '<code>{"webhooks": {"&lt;경로&gt;": "&lt;키&gt;"}}</code> 로 지정한다.</p>' % h(x["guidesFile"]))
    manifest = {"kind": "external", "digest": digest, "items": {v["key"]: ext.signature(v) for v in vendors}}
    toc = ([("x-summary", "요약"), ("x-vendors", "벤더")] + [(anchor_of(v["key"]), v["title"] or v["key"]) for v in vendors]
           + [("x-webhooks", "수신 웹훅"), ("x-issues", "점검 항목")])
    return page(meta, "external", "외부시스템 연동 명세서", "\n".join(out), manifest=manifest, toc=toc)


def _vendor_html(v, mine, hooks, gfile):
    from core.devdocs.render import evs, h
    search = " ".join([v["key"], v["title"] or "", v["prefix"]] + [p["name"] for p in v["ports"]] + [c["name"] for c in v["clients"]]
                      + [path for c in v["clients"] for o in c["operations"] for path in o["paths"]])
    transport = "HTTP" if any(c["transport"] == "HTTP" for c in v["clients"]) else "SDK"
    out = ['<details class="item" id="%s" data-row data-search="%s" data-transport="%s" data-app="%s" data-issue="%s"><summary>'
           '<span class="name mono">%s</span><span>%s</span><span class="sub">%s · 포트 %d · 연산 %d</span>%s</summary><div class="body">'
           % (anchor_of(v["key"]), h(search), transport, h(" ".join(sorted(v["apps"]))), "yes" if mine else "no",
              h(v["key"]), _title(v), h(_mode_summary(v)), len(v["ports"]), sum(len(c["operations"]) for c in v["clients"]),
              (" " + _issue_badges(mine)) if mine else "")]
    if v["description"] and v.get("titleStatus") == "INFERRED":
        out.append('<p>%s <span class="sub">(%s 메모 — 용도는 <code>%s</code> 에 적는다)</span></p>' % (h(v["description"]), h(v.get("titleSource") or ""), h(gfile)))
    elif v["description"]:
        out.append("<p>%s</p>" % h(v["description"]))
    else:
        out.append('<p class="sub">용도 미확정 — <code>%s</code> 에 적는다.</p>' % h(gfile))
    if v.get("contact"):
        out.append('<p class="sub">담당·연락처 메모: %s</p>' % h(v["contact"]))
    out.append('<p class="sub">설정 prefix <code>%s</code> · 전환 속성 <code>%s</code> · 설정 클래스 %s</p>' % (
        h(v["prefix"]), h(v["modeProperty"]), ", ".join("<code>%s</code> %s" % (h(p["name"]), evs(p["evidence"])) for p in v["propsClasses"])))
    for i in mine:
        out.append('<p class="note %s">%s %s</p>' % ("fail" if i["verdict"] == "FAIL" else "warn", _vb(i["verdict"]), h(i["text"])))

    # 벤더 연산 (클라이언트)
    out.append("<h3>벤더 연산</h3>")
    if not v["clients"]:
        out.append('<p class="sub">실연동 클라이언트를 찾지 못했다.</p>')
    for c in v["clients"]:
        out.append('<p><code>%s</code> <span class="sub">%s · %s · 인증 %s</span> %s</p>' % (
            h(c["name"]), h(c["module"]), h(c["transport"] if c["transport"] == "HTTP" else "벤더 SDK·기타"), h(_auth_text(c)), evs(c["evidence"])))
        out.append('<table class="grid"><thead><tr><th>연산</th><th>HTTP</th><th>벤더 경로</th><th>거치는 포트</th><th>호출하는 우리 API</th></tr></thead><tbody>')
        for o in c["operations"]:
            paths = "<br>".join("<code>%s</code>" % h(p) for p in o["paths"]) or '<span class="sub">%s</span>' % h(ext.NO_PATH)
            out.append("<tr><td><code>%s</code><br>%s</td><td>%s</td><td>%s</td><td class=mono>%s</td><td>%s</td></tr>" % (
                h(o["method"]), evs(o["evidence"]), h(o["httpMethod"] or ("-" if c["transport"] != "HTTP" else "미확인")), paths,
                "<br>".join(h(x) for x in o.get("via") or []) or '<span class="sub">-</span>', _callers_html(o.get("callers") or [])))
        out.append("</tbody></table>")

    # 포트
    out.append("<h3>포트 (스텁·실연동 전환)</h3>")
    if v["ports"]:
        out.append('<table class="grid"><thead><tr><th>포트</th><th>스텁 구현</th><th>실연동 구현</th><th>메서드 → 벤더 연산</th><th>호출하는 우리 API</th></tr></thead><tbody>')
        for p in v["ports"]:
            impl = lambda xs: "<br>".join("<code>%s</code>%s %s" % (h(x["class"]), " <span class='badge'>기본</span>" if x["matchIfMissing"] else "", evs(x["evidence"])) for x in xs) or '<span class="badge v-WARN">없음</span>'
            rows = p["methods"] or [{"name": "-", "clientCalls": [], "callers": []}]
            for k, m in enumerate(rows):
                head = ('<td rowspan="%d"><code>%s</code><br><span class="sub">%s</span> %s</td><td rowspan="%d">%s</td><td rowspan="%d">%s</td>'
                        % (len(rows), h(p["name"]), h(p["module"] or ""), evs(p.get("evidence")), len(rows), impl(p["stub"]), len(rows), impl(p["live"]))) if k == 0 else ""
                calls = ", ".join("%s.%s" % (c["client"], c["method"]) for c in m["clientCalls"]) or "-"
                # 벤더 연산 표와 겹치므로 접어 둔다
                who = ('<details><summary class="sub">%d건</summary>%s</details>' % (len(m["callers"]), _callers_html(m["callers"]))
                       if m["callers"] else '<span class="sub">없음</span>')
                out.append("<tr>%s<td><code>%s</code> → <span class=mono>%s</span></td><td>%s</td></tr>" % (head, h(m["name"]), h(calls), who))
        out.append("</tbody></table>")
    else:
        out.append('<p class="sub">포트가 없다. 클라이언트를 직접 주입받는다.</p>')
    others = [s for s in v["switches"] if not s["port"]]
    if others:
        out.append('<details><summary class="sub">그 밖의 전환 지점 %d개</summary><table class="grid"><thead><tr><th>지점</th><th>서는 값</th><th>근거</th></tr></thead><tbody>%s</tbody></table></details>' % (
            len(others), "".join("<tr><td class=mono>%s</td><td>%s%s</td><td>%s</td></tr>" % (
                h(s["name"]), h(s["value"] or "-"), " (값이 없을 때도)" if s["matchIfMissing"] else "", evs(s["evidence"])) for s in others)))

    # 환경별 모드
    out.append("<h3>환경별 모드</h3>")
    if v["apps"]:
        # 이 벤더의 mode 를 적은 프로파일 문서만 칸으로 둔다 — 다른 설정만 있는 프로파일은 빈 칸만 만든다
        profs = [p for p in v["profiles"] if p == "기본" or any(p in a["modes"] for a in v["apps"].values())]
        envs = v.get("deployEnvs") or []
        out.append('<div class="scroll"><table class="grid"><thead><tr><th>서비스</th>%s%s</tr></thead><tbody>' % (
            "".join("<th>yml %s</th>" % h(p) for p in profs), "".join("<th>배포 %s</th>" % h(e) for e in envs)))
        for app, a in sorted(v["apps"].items()):
            cells = []
            for p in profs:
                c = a["modes"].get(p)
                if c is None:
                    cells.append('<td><span class="sub">-</span></td>')
                else:
                    extra = (" <span class='sub'>${%s}</span>" % h(c["env"])) if c.get("env") else ""
                    cells.append("<td>%s%s %s</td>" % (_mval(c), extra, evs(c["evidence"])))
            for e in envs:
                c = a["deploy"].get(e)
                cells.append("<td>%s <span class='sub'>%s</span> %s</td>" % (_mval(c), h(c["source"]), evs(c.get("evidence"))) if c else '<td><span class="sub">매니페스트 없음</span></td>')
            out.append("<tr><td class=mono>%s</td>%s</tr>" % (h(app), "".join(cells)))
        out.append("</tbody></table></div>")
        out.append('<p class="sub">배포 칸은 매니페스트 환경 변수가 있으면 그 값, 없으면 같은 이름 프로파일 문서, 그것도 없으면 yml 기본값이다.</p>')
    else:
        out.append('<p class="sub">이 벤더를 쓰는 서비스의 yml 을 찾지 못했다.</p>')

    # 설정 키
    out.append("<h3>설정 키</h3>")
    apps = sorted(v["apps"])
    if v["settings"]:
        out.append('<div class="scroll"><table class="grid"><thead><tr><th>키</th>%s</tr></thead><tbody>' % "".join("<th>%s (기본)</th>" % h(a) for a in apps))
        for s in v["settings"]:
            cells = []
            for a in apps:
                vals = v["apps"][a]["settings"].get(s["key"]) or {}
                c = vals.get("기본") or (next(iter(vals.values())) if vals else None)
                cells.append("<td>%s</td>" % _setting_val(c))
            out.append("<tr><td class=mono>%s</td>%s</tr>" % (h(s["key"]), "".join(cells)))
        out.append("</tbody></table></div>")
    else:
        out.append('<p class="sub">설정 클래스의 필드를 읽지 못했다.</p>')
    if v["vault"]:
        out.append('<p class="sub">Vault 키 (이름만): %s</p>' % ", ".join(
            "<code>%s</code> <span class='sub'>%s</span>" % (h(q["name"]), h("·".join(q["envs"]))) for q in v["vault"]))

    if hooks:
        out.append("<h3>수신 웹훅</h3><ul>%s</ul>" % "".join(
            "<li><code>%s %s</code> → %s</li>" % (h(w["httpMethod"] or ""), h(w["path"]),
                                                  _api_link({"api": w["api"], "service": w["service"], "method": w["httpMethod"], "path": w["path"], "title": None})
                                                  if w["api"] else '<span class="sub">받는 API 미확인</span>') for w in hooks))
    out.append("</div></details>")
    return "".join(out)


def _hooks_html(hooks, vendors):
    from core.devdocs.render import evs, h
    names = {v["key"]: v for v in vendors}
    out = ['<table class="grid"><thead><tr><th>경로</th><th>벤더</th><th>받는 서비스·API</th><th>검증 헤더</th><th>서는 모드</th><th>게이트웨이 라우트</th><th>연결 근거</th></tr></thead><tbody>']
    for w in hooks:
        v = names.get(w["vendor"])
        who = '<a href="#%s">%s</a>' % (anchor_of(v["key"]), _title(v)) if v else '<span class="badge v-WARN">미연결</span>'
        api = _api_link({"api": w["api"], "service": w["service"], "method": w["httpMethod"], "path": w["path"], "title": w["handler"]}) if w["api"] else '<span class="sub">미확인</span>'
        route = ('<code>%s</code> <span class="sub">%s%s</span>' % (h(w["route"]), "정확 일치" if w["routeExact"] else "패턴",
                                                                   " · " + ",".join(w["routeMethods"]) if w["routeMethods"] else " · 메서드 제한 없음")) if w["route"] else '<span class="sub">라우트 미확인</span>'
        out.append("<tr><td class=mono>%s %s</td><td>%s</td><td>%s</td><td class=mono>%s</td><td>%s</td><td>%s</td><td>%s %s</td></tr>" % (
            h(w["httpMethod"] or ""), h(w["path"]), who, api, h(", ".join(w["headers"]) or "-"),
            h(w["mode"] or "항상"), route, h(w["linkedBy"] or "-"), evs(w["evidence"])))
    out.append("</tbody></table>")
    return "".join(out)
