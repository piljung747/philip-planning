"""로그 및 모니터링 명세서 HTML (스펙 0074). 다른 산출물과 같은 HTML 한 장이다.
코드에서 읽은 값(lib 상수·yml)과 사람이 적은 값(monitoring-guides.json)을 섞지 않고 출처를 표시한다.
사람이 적을 자리가 비어 있으면 짓지 않고 `미기재` 로 둔다."""

from core.devdocs import monitoring as mon_mod

V_LABEL = {"FAIL": "실패", "WARN": "경고"}
ISSUE_LABEL = {"noPattern": "레벨 칸 패턴 미확인", "collectorFields": "수집기 파싱 칸 불일치", "noMeaning": "MDC 키 뜻 미기재",
               "staleMeaning": "없는 MDC 키의 뜻", "noBaseUrl": "Grafana 주소 미기재", "depCodeDrift": "Dependency 코드 목록 불일치",
               "brokenRef": "장애 대응 단계의 패널 참조 깨짐", "feUnresolved": "프론트 Sentry 값 코드 확인 불가",
               "guideShape": "가이드 항목 모양 오류"}
SIGNAL_LABEL = {"logs": "로그", "traces": "추적", "metrics": "메트릭", "events": "k8s 이벤트", "errors": "오류 이벤트"}
MAX_QUERY = 220


def _h(s):
    from core.devdocs.render import h
    return h(s)


def _src(kind):
    """출처 표지 — 코드에서 읽은 값인지 사람이 적은 값인지."""
    return ('<span class="badge s-CONFIRMED" title="코드·설정에서 자동으로 읽었다">자동</span>' if kind == "auto" else
            '<span class="badge s-INFERRED" title="monitoring-guides.json 에 사람이 적는다">수기</span>')


def _missing(text="미기재"):
    return '<span class="badge s-UNKNOWN">%s</span>' % _h(text)


def _table(header, rows, cls="grid"):
    head = "".join("<th>%s</th>" % _h(c) for c in header)
    body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % c for c in r) for r in rows)
    return '<div class="scroll"><table class="%s"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (cls, head, body)


def _md_inline(s):
    """규약 표 셀의 `코드` 표기만 살린다 — 나머지는 글자 그대로."""
    import re
    out, last = [], 0
    for m in re.finditer(r"`([^`]+)`", s or ""):
        out.append(_h(s[last:m.start()]))
        out.append("<code>%s</code>" % _h(m.group(1)))
        last = m.end()
    out.append(_h((s or "")[last:]))
    return "".join(out)


def _setting_cell(v):
    if not v:
        return '<span class="sub">-</span>'
    if v.get("masked"):
        return _missing("값 가림")
    if v.get("placeholder"):
        return "<code>${%s}</code>%s" % (_h(v["placeholder"]), (" <span class='sub'>기본 %s</span>" % _h(v["default"])) if v.get("default") else "")
    return "<code>%s</code>" % _h(v.get("value"))


def _diagram(src, label):
    if not src:
        return ""
    return ('<figure class="mon-diagram" aria-label="%s"><div class="diagram" role="img" aria-label="%s"></div>'
            '<details><summary class="sub">Mermaid 원문</summary><pre class="mmd">%s</pre></details></figure>') % (_h(label), _h(label), _h(src))


def _dash_anchor(uid):
    from core.devdocs.render import anchor
    return anchor("d", uid or "-")


def _panel_link(base, uid, panel):
    if base and uid and panel and panel.get("id") is not None:
        return "%s/d/%s?viewPanel=%s" % (base, uid, panel["id"])
    return None


# ── 절 ─────────────────────────────────────────────────────────
def _sec_format(m):
    from core.devdocs.render import evs
    p = m["pattern"]
    out = ['<h2 id="format">1. 로그 형식 %s</h2>' % _src("auto")]
    if not p["value"]:
        out.append('<p class="note warn">공통 lib jar 에서 레벨 칸 패턴을 찾지 못했다. %s</p>' % _missing("확인 불가"))
    else:
        out.append('<p class="lead">로그 한 줄은 Spring Boot 기본 콘솔 형식 안에 아래 <b>레벨 칸</b>이 들어간 모양이다. '
                   '레벨 칸 패턴은 %s 이 정한다.</p>' % ("저장소 yml 의 <code>logging.pattern.level</code>" if p["source"] == "yml" else "공통 lib(observability)의 기본값"))
        out.append('<pre class="code">%s</pre><p>%s</p>' % (_h(p["value"]), evs(p["evidence"])))
        sample = ",".join("<%s>" % f["key"] for f in p["fields"])
        out.append('<pre class="code">&lt;시각&gt;  INFO [%s] &lt;pid&gt; --- [&lt;앱&gt;] [&lt;스레드&gt;] &lt;로거&gt; : &lt;메시지&gt;</pre>' % _h(sample))
        rows = [[str(f["index"]), "<code>%s</code>" % _h(f["raw"]),
                 {"mdc": "MDC", "property": "설정 속성", "literal": "고정 글자"}[f["kind"]],
                 "<a href='#%s'>%s</a>" % (_h("mdc-" + f["key"]), _h(f["key"])) if f["kind"] == "mdc" else "<code>%s</code>" % _h(f["key"])]
                for f in p["fields"]]
        out.append("<h3>레벨 칸의 칸별 원천</h3>" + _table(("칸", "패턴", "원천", "키"), rows))
    lib = m["library"]
    if lib["lines"]:
        logger_of = lib["loggers"]
        rows = [["<code>%s</code>" % _h(ln["class"]), "<code>%s</code>" % _h(logger_of.get(ln["class"]) or "-"), "<code>%s</code>" % _h(ln["format"])]
                for ln in lib["lines"]]
        out.append("<h3>로그 종류별 메시지 모양</h3><p class='sub'>공통 lib 이 남기는 줄의 메시지 부분이다. "
                   "<code>{}</code> 자리에 값이 들어간다. 접근·감사 로그는 로거 이름으로 <code>log_type</code> 을 가른다.</p>"
                   + _table(("남기는 클래스", "로거", "메시지 형식"), rows))
    out.append("<p class='sub'>읽은 jar: %s</p>" % (", ".join("<code>%s</code>" % _h(j) for j in lib["jars"]) or _missing("없음")))
    return "\n".join(out)


def _sec_mdc(m):
    from core.devdocs.render import evs
    out = ['<h2 id="mdc">2. MDC 키와 뜻 %s %s</h2>' % (_src("auto"), _src("guide")),
           '<p class="lead">키 목록과 값 집합은 공통 lib 상수에서 읽고, 뜻과 넣는 곳은 <code>monitoring/monitoring-guides.json</code> 의 <code>mdc</code> 에서 받는다.</p>']
    rows = []
    for r in m["mdc"]:
        vals = ", ".join("<code>%s</code>" % _h(v) for v in r["values"]) + ((" <span class='sub'>(%s)</span>" % _h(r["valuesFrom"])) if r["valuesFrom"] else "")
        rows.append(['<span id="%s"><code>%s</code></span>' % (_h("mdc-" + r["key"]), _h(r["key"])),
                     '<span class="badge ck-yes">레벨 칸</span>' if r["inPattern"] else '<span class="sub">MDC 만</span>',
                     vals or '<span class="sub">-</span>', _h(r["meaning"]) if r["meaning"] else _missing(),
                     _h(r["setBy"]) if r["setBy"] else '<span class="sub">-</span>',
                     ("<code>%s</code> " % _h(r["constant"]) if r["constant"] else "") + evs(r["evidence"])])
    out.append(_table(("키", "로그 줄", "값", "뜻", "넣는 곳", "정의"), rows))
    return "\n".join(out)


def _sec_level(m):
    from core.devdocs.render import evs
    out = ['<h2 id="level">3. 레벨 정책 %s</h2>' % _src("auto"),
           '<p class="lead">원본은 <code>claude_docs/conventions/logging.md</code> 다. 이 절은 그 표의 사본이다.</p>']
    if not m["levelTables"]:
        out.append("<p>%s</p>" % _missing("규약 문서에 레벨 표가 없다"))
    for t in m["levelTables"]:
        out.append("<h3>%s</h3>" % _h(t["title"]))
        out.append(_table(t["header"], [[_md_inline(c) for c in r] for r in t["rows"]]) + "<p>%s</p>" % evs(t["evidence"]))
    return "\n".join(out)


def _sec_settings(m):
    from core.devdocs.render import evs
    st = m["settings"]
    out = ['<h2 id="settings">4. 환경별 로그·추적 설정 %s</h2>' % _src("auto"),
           '<p class="lead">공통 <code>application-common*.yml</code> 의 값이다. <code>${…}</code> 는 Vault 등에서 주입되는 자리 이름만 보인다. '
           '빈 칸은 그 환경 파일에 키가 없다는 뜻이고, 그러면 기본 파일 값 또는 아래 라이브러리 기본값을 쓴다.</p>']
    rows = [["<code>%s</code>" % _h(r["key"])] + [_setting_cell(r["values"].get(e)) for e in st["envs"]] for r in st["rows"]]
    out.append(_table(["키"] + st["envs"], rows))
    lib = m["library"]
    if lib["defaults"]:
        rows = [["<code>%s</code>" % _h(d["key"]), "<code>%s</code>" % _h(d["value"]) if d["value"] else '<span class="sub">코드 상수(문자열 아님)</span>']
                for d in lib["defaults"]]
        out.append("<h3>라이브러리 기본값</h3><p class='sub'>observability 가 키가 없을 때만 넣는 값이다. yml 에 같은 키가 있으면 yml 이 이긴다.</p>"
                   + _table(("키", "값"), rows))
    if st["apps"]:
        rows = [[_h(a["app"]), _h(a["env"]), "<code>%s</code>" % _h(a["key"]), _setting_cell(a), evs(a["evidence"])] for a in st["apps"]]
        out.append("<details><summary><b>앱별 재정의 %d건</b></summary>%s</details>" % (len(rows), _table(("앱", "환경", "키", "값", "근거"), rows)))
    return "\n".join(out)


def _sec_collection(m):
    c = m["collection"]
    auto = any(n.get("auto") for n in (c or {}).get("nodes") or [])
    out = ['<h2 id="collection">5. 수집 경로와 LGTM 구성 %s%s</h2>' % (_src("guide"), " " + _src("auto") if auto else "")]
    if not c:
        out.append('<p class="note warn">monitoring-guides.json 의 <code>collection</code> 이 비어 있다. %s</p>' % _missing())
        return "\n".join(out)
    if c.get("summary"):
        out.append('<p class="lead">%s</p>' % _h(c["summary"]))
    out.append(_diagram(mon_mod.mermaid_collection(m), "수집 경로 흐름도"))
    out.append("<p class='sub'>선 색: %s. 앱 노드의 서비스 목록은 코드에서 읽었다.</p>" %
               " · ".join("<span class='sig sig-%s'>%s</span>" % (k, v) for k, v in SIGNAL_LABEL.items()))
    if c.get("nodes"):
        rows = [[_h(n.get("label") or n["id"]), _h(n.get("group") or "-"), _h(n.get("role") or "") or _missing(),
                 _h(n.get("where") or "") or _missing(), _h(n.get("notes") or "")] for n in c["nodes"]]
        out.append("<h3>구성 요소</h3>" + _table(("이름", "위치 묶음", "역할", "주소·위치", "비고"), rows))
        if auto:
            out.append("<p class='sub'>프론트 오류 수집 노드(<code>fe-&lt;앱&gt;-browser</code>·<code>fe-&lt;앱&gt;-server</code>·<code>sentry</code>)는 "
                       "8절에서 읽은 값으로 자동으로 더했다. 가이드 <code>collection.nodes</code> 에 같은 id 로 적으면 가이드 값이 이긴다.</p>")
    if c.get("edges"):
        lab = {n["id"]: n.get("label") or n["id"] for n in c.get("nodes") or []}
        rows = [[_h(lab.get(e["from"], e["from"])), _h(lab.get(e["to"], e["to"])), _h(SIGNAL_LABEL.get(e.get("signal"), e.get("signal") or "-")),
                 _h(e.get("label") or ""), _h(e.get("notes") or "")] for e in c["edges"]]
        out.append("<h3>연결</h3>" + _table(("보내는 쪽", "받는 쪽", "신호", "방식", "비고"), rows))
    labels = c.get("lokiLabels") or []
    if labels:
        rows = [["<code>%s</code>" % _h(x["name"]), _h({"label": "인덱스 라벨", "structured": "구조화 메타데이터"}.get(x.get("kind"), x.get("kind") or "-")),
                 _h(x.get("source") or ""), _h(x.get("values") or "")] for x in labels]
        out.append("<h3>Loki 라벨</h3><p class='sub'>LogQL 의 <code>{…}</code> 안에는 인덱스 라벨만 쓴다. 구조화 메타데이터는 <code>| 이름=\"값\"</code> 으로 거른다.</p>"
                   + _table(("이름", "종류", "원천", "값"), rows))
    parser = c.get("parser") or {}
    if parser:
        pf = parser.get("levelFields") or []
        app = [f["key"] for f in m["pattern"]["fields"]]
        mismatch = pf and app and len(pf) != len(app)
        out.append("<h3>수집기 파싱</h3>")
        if parser.get("notes"):
            out.append("<p>%s</p>" % _h(parser["notes"]))
        n = max(len(pf), len(app))
        rows = [[str(i + 1), "<code>%s</code>" % _h(app[i]) if i < len(app) else _missing("없음"),
                 "<code>%s</code>" % _h(pf[i]) if i < len(pf) else _missing("없음")] for i in range(n)]
        out.append(_table(("칸", "앱이 쓰는 칸 (자동)", "수집기가 읽는 칸 (수기)"), rows))
        if mismatch:
            out.append('<p class="note fail">칸 수가 다르다. 앱 로그 패턴이 바뀐 채로 배포되면 수집기가 trace_id·span_id 를 다른 칸에서 읽는다.</p>')
        if parser.get("source"):
            out.append("<p class='sub'>수집기 설정 위치: %s</p>" % _h(parser["source"]))
    return "\n".join(out)


def _sec_dashboards(m):
    g = m["grafana"]
    base = g["baseUrl"]
    doc = g.get("accessDoc")
    out = ['<h2 id="dashboards">6. 대시보드 %s %s</h2>' % (_src("guide"), _src("auto"))]
    if base:
        addr = "<a href='%s' target='_blank' rel='noopener'>%s ↗</a>" % (_h(base), _h(base))
    elif doc:
        addr = ("<a href='%s' target='_blank' rel='noopener'>%s ↗</a><div class='sub'>실제 주소는 저장소에 두지 않고 이 문서에 적는다</div>"
                % (_h(doc["url"]), _h(doc.get("title") or "접속 안내 문서")))
    else:
        addr = _missing("링크 미기재")
    out.append("<div class='cards'><div class='card'><div class='k'>Grafana 주소</div><div>%s</div></div>"
               "<div class='card'><div class='k'>폴더</div><div>%s</div></div></div>"
               % (addr,
                  _h((g.get("folder") or {}).get("title") or "") or _missing()))
    out.append('<div class="note"><b>대시보드 구성 확인 방법.</b> %s<br>'
               'Viewer 권한으로 대시보드 JSON 을 내보내 <code>monitoring/dashboards/&lt;uid&gt;.json</code> 에 두면 다음 build 때 '
               '변수·패널·쿼리가 아래에 자동으로 실린다. UI 에서는 대시보드 → Export → Export as JSON, '
               'API 로는 <code>GET {Grafana}/api/dashboards/uid/&lt;uid&gt;</code> 응답을 그대로 저장한다. 토큰은 저장소와 산출물에 남기지 않는다.<br>'
               '<b>내보낸 JSON 은 커밋 대상이다.</b> 내보낸 시점의 사본이라 Grafana 에서 대시보드가 바뀌어도 엔진은 알아채지 못한다. '
               'Grafana 에서 대시보드를 고친 사람이 JSON 을 다시 내보내 커밋한다.</div>'
               % (_h(g.get("viewerNote") or "")))
    if not m["dashboards"]:
        out.append("<p>%s</p>" % _missing("대시보드 없음"))
    for d in m["dashboards"]:
        ex = d["export"]
        if d["url"]:
            link = "<a href='%s' target='_blank' rel='noopener'>열기 ↗</a>" % _h(d["url"])
        elif doc:
            link = ("<span class='sub'>%s 의 대시보드 표에서 「%s」 확인</span> <a href='%s' target='_blank' rel='noopener'>문서 ↗</a>"
                    % (_h(doc.get("title") or "접속 안내 문서"), _h(d["title"]), _h(doc["url"])))
        else:
            link = _missing("링크 미기재")
        out.append('<details class="item" id="%s"><summary><span class="name">%s</span><span class="sub mono">%s</span> %s %s</summary><div class="body">'
                   % (_h(_dash_anchor(d["uid"])), _h(d["title"]), _h(d["uid"]), link,
                      ("<span class='badge s-CONFIRMED'>패널 %d</span>" % len(ex["panels"])) if ex else _missing("구성 미확인")))
        out.append("<p><b>용도</b> %s</p>" % (_h(d["purpose"]) if d["purpose"] else _missing()))
        if d["keyPanels"]:
            pmap = {p["title"]: p for p in (ex or {}).get("panels", [])}
            rows = []
            for kp in d["keyPanels"]:
                pl = _panel_link(base, d["uid"], pmap.get(kp.get("title")))
                rows.append([("<a href='%s' target='_blank' rel='noopener'>%s ↗</a>" % (_h(pl), _h(kp.get("title")))) if pl else _h(kp.get("title")),
                             _h(kp.get("why") or "") or _missing(), _h(kp.get("read") or "")])
            out.append("<h4>중요 패널</h4>" + _table(("패널", "왜 보는가", "읽는 법"), rows))
        if ex:
            if ex["variables"]:
                out.append("<h4>변수</h4>" + _table(("이름", "종류", "값 출처"), [["<code>$%s</code>" % _h(v["name"]), _h(v["type"]), "<code>%s</code>" % _h(v["query"]) if v["query"] else "-"]
                                                                          for v in ex["variables"]]))
            rows = []
            for p in ex["panels"]:
                q = p["queries"][0] if p["queries"] else ""
                q = q if len(q) <= MAX_QUERY else q[:MAX_QUERY] + "…"
                rows.append([_h(p["row"] or ""), _h(p["title"]), _h(p["type"]), _h(p["datasource"] or "-"),
                             "<code>%s</code>%s" % (_h(q), (" <span class='sub'>외 %d</span>" % (len(p["queries"]) - 1)) if len(p["queries"]) > 1 else "") if q else "-"])
            out.append("<details><summary>전체 패널 %d개 <span class='sub'>(%s)</span></summary>%s</details>"
                       % (len(rows), _h(ex["file"]), _table(("행", "패널", "형태", "데이터 소스", "쿼리(첫 번째)"), rows)))
        out.append("</div></details>")
    return "\n".join(out)


def _sec_incident(m):
    from core.devdocs.render import anchor, evs
    out = ['<h2 id="incident">7. 에러 발생 시 필수 모니터링 항목 %s %s</h2>' % (_src("guide"), _src("auto"))]
    steps = m["incident"]
    base = m["grafana"]["baseUrl"]
    dmap = {d["uid"]: d for d in m["dashboards"]}
    if steps:
        out.append(_diagram(mon_mod.mermaid_incident(m), "장애 대응 순서"))
        rows = []
        for i, s in enumerate(steps):
            d = dmap.get(s.get("dashboard"))
            where = "-"
            if s.get("dashboard"):
                panel = next((p for p in ((d or {}).get("export") or {}).get("panels", []) if p["title"] == s.get("panel")), None)
                pl = _panel_link(base, s["dashboard"], panel)
                where = "<a href='#%s'>%s</a>" % (_h(_dash_anchor(s["dashboard"])), _h(d["title"] if d else s["dashboard"]))
                if s.get("panel"):
                    where += " · " + (("<a href='%s' target='_blank' rel='noopener'>%s ↗</a>" % (_h(pl), _h(s["panel"]))) if pl else _h(s["panel"]))
            rows.append([_h(s.get("step") or i + 1), "<b>%s</b>" % _h(s.get("title") or ""), _h(s.get("check") or "") or _missing(), where,
                         "<code>%s</code>" % _h(s["query"]) if s.get("query") else "-", _h(s.get("next") or "")])
        out.append(_table(("순서", "항목", "확인할 것", "어디서", "조회식", "이상하면"), rows))
    else:
        out.append('<p class="note warn">monitoring-guides.json 의 <code>incident</code> 가 비어 있다. %s</p>' % _missing())
    dep = m["dependencyCodes"]
    out.append("<h3>외부·내부 의존 실패 코드 (HTTP 502·503) %s</h3>" % _src("auto"))
    out.append("<p class='sub'>이 코드로 감싼 <code>BizException</code> 은 <code>exception_kind=dependency</code>, 레벨 WARN 으로 남는다. "
               "대시보드의 Dependency Exception 조회식이 이 목록과 같아야 한다.</p>")
    if dep:
        rows = [["<a href='../errors/index.html#%s'>%s</a>" % (_h(anchor("e", c["name"])), _h(c["code"] or "-")), "<code>%s</code>" % _h(c["name"]),
                 _h(c["httpStatus"]), _h(c["message"] or "")] for c in dep]
        out.append(_table(("코드", "상수", "HTTP", "메시지"), rows))
    else:
        out.append("<p>%s</p>" % _missing("없음"))
    if m["markers"]:
        out.append("<h3>로그 표식 %s</h3><p class='sub'>특정 사건만 고르는 고정 문구다. 문구를 바꾸면 이 문구로 거르던 조회·대시보드가 말없이 빈다.</p>" % _src("auto"))
        rows = [["<code>%s</code>" % _h(x["value"]), _h(x["service"]), "<code>%s</code>" % _h(x["evidence"].get("symbol")),
                 "<code>|= \"%s\"</code>" % _h(x["value"]), evs(x["evidence"])] for x in m["markers"]]
        out.append(_table(("표식", "서비스", "상수", "Loki 조건", "근거"), rows))
    return "\n".join(out)


def _fe_cell(v):
    if v is None:
        return _missing("코드 확인 불가")
    return _h(v)


def _sec_frontend(m):
    """8절 프론트 오류 수집 — --fe 저장소의 Sentry 설정을 코드에서 읽은 값 (스펙 0120)."""
    from core.devdocs import fe_sentry
    from core.devdocs.render import evs
    fe = m.get("frontend") or {}
    out = ['<h2 id="fe-errors">8. 프론트 오류 수집 %s</h2>' % _src("auto")]
    if not fe.get("given"):
        out.append('<p class="note">프론트 저장소를 지정하지 않아 읽지 않았다. <code>build --fe=&lt;프론트 저장소&gt;</code> 로 지정한다.</p>')
        return "\n".join(out)
    apps = fe.get("apps") or []
    if not apps:
        out.append("<p>프론트 저장소에서 앱을 찾지 못했다.</p>")
        return "\n".join(out)
    out.append("<p class='sub'>앱마다 <code>package.json</code> 의 <code>@sentry/*</code> 의존, <code>next.config.*</code> 의 <code>withSentryConfig</code>, "
               "<code>instrumentation*.ts</code>, <code>Sentry.init</code> 옵션을 읽었다. 식별자는 같은 앱 안 import 한 단계까지만 따라가고, "
               "그 밖은 %s 로 둔다. DSN 값은 싣지 않는다.</p>" % _missing("코드 확인 불가"))
    rows = []
    for a in apps:
        if not a["present"]:
            rows.append([_h(a["app"]), _missing("미도입")] + [""] * (len(fe_sentry.FIELDS) - 1) + [""])
            continue
        envs = _fe_cell(a.get("envs"))
        if a.get("environment"):
            envs += "<div class='sub'>environment: %s</div>" % _h(a["environment"])
        cells = {"envs": envs}
        rows.append([_h(a["app"])] + [cells.get(k) or _fe_cell(a.get(k)) for k, _ in fe_sentry.FIELDS] + [evs(a.get("evidence"))])
    out.append(_table(("앱",) + tuple(label for _, label in fe_sentry.FIELDS) + ("근거",), rows))
    return "\n".join(out)


def _sec_issues(m):
    out = ['<h2 id="issues">9. 판정 항목</h2>']
    if not m["issues"]:
        out.append("<p>없음</p>")
        return "\n".join(out)
    rows = [['<span class="badge v-WARN">경고</span>', _h(ISSUE_LABEL.get(i["kind"], i["kind"])), "<code>%s</code>" % _h(i["target"]), _h(i["detail"])]
            for i in m["issues"]]
    out.append(_table(("판정", "항목", "대상", "내용"), rows))
    return "\n".join(out)


def monitoring_page(meta, md):
    from core.devdocs.render import page
    m = md.get("monitoring") or {}
    toc = [("format", "1. 로그 형식"), ("mdc", "2. MDC 키"), ("level", "3. 레벨 정책"), ("settings", "4. 환경별 설정"),
           ("collection", "5. 수집 경로·LGTM"), ("dashboards", "6. 대시보드"), ("incident", "7. 에러 시 필수 항목"), ("fe-errors", "8. 프론트 오류 수집"), ("issues", "9. 판정 항목")]
    gm = m.get("guideMeta") or {}
    head = ['<h1>로그 및 모니터링 명세서</h1>',
            '<p class="lead">%s 은 공통 lib jar·yml·규약 문서에서 자동으로 읽은 값이고, %s 은 <code>monitoring/monitoring-guides.json</code> 에 사람이 적은 값이다. '
            '수기 값은 저장소 밖 구성(수집기·Loki·Tempo·Mimir·Grafana)이라 코드와 대조되지 않는다.</p>' % (_src("auto"), _src("guide")),
            "<p class='sub'>가이드 상태: %s · 검토 %s · 갱신 %s</p>" % (_h(gm.get("status") or "미기재"), _h(gm.get("reviewedBy") or "미검토"), _h(gm.get("updatedAt") or "-"))]
    body = "\n".join(head + [_sec_format(m), _sec_mdc(m), _sec_level(m), _sec_settings(m), _sec_collection(m), _sec_dashboards(m),
                             _sec_incident(m), _sec_frontend(m), _sec_issues(m)])
    manifest = {"kind": "monitoring", "digest": md["digests"]["monitoring"], "items": mon_mod.signature(m)}
    return page(meta, "monitoring", "로그 및 모니터링 명세서", body, manifest=manifest, scripts=("mermaid.min.js", "monitoring.js"), toc=toc)
