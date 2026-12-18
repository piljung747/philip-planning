"""개발 산출물 개요 대시보드 (스펙 0057).

개요는 실행 보고서가 아니라 현황판이다. 위에서부터 프로젝트·마지막 생성 → 산출물 카드 → 정합성 검증 → 우선 확인할 문제 →
최근 변경 → 최근 실행 → 원본 버전·상세 순이다. 긴 목록은 접어 두고 원본 이력(history/runs.jsonl)은 그대로 둔다.
화면 분석은 교차 검증 재료일 뿐 산출물이 아니라 카드·공식 지표에 넣지 않는다.
"""

from core.devdocs import changes
from core.devdocs.render import anchor, h, page, site_name

VERDICTS = ("FAIL", "WARN", "NOT_VERIFIED", "PASS")
V_LABEL = {"FAIL": "실패", "WARN": "경고", "NOT_VERIFIED": "검증 못 함", "PASS": "통과"}
V_HELP = {"FAIL": "문서가 코드와 어긋났거나 깨졌다", "WARN": "확인이 필요한 부분이 있다",
          "NOT_VERIFIED": "대조할 재료가 없어 판정하지 못했다", "PASS": "코드와 맞는다"}
# 검증 항목의 영역 → 산출물. 교차 검증은 산출물 사이의 연결을 본다
AREA_PRODUCT = {"ERD": "erd", "테이블명세서": "tables", "API명세서": "apis", "API 예시": "apis", "시퀀스": "sequences",
                "에러 코드": "errors", "용어사전": "glossary", "교차 검증": "cross", "배치 작업 명세서": "batch", "로그 및 모니터링 명세서": "monitoring", "외부시스템 연동 명세서": "external", "형상관리 및 배포 명세서": "release", "환경설정 명세서": "config", "소프트웨어 구성도": "architecture", "운영 매뉴얼": "operations",
                "스키마 이력": "tables"}
PRODUCTS = (("erd", "ERD", "erd/index.html"), ("tables", "테이블명세서", "tables/index.html"), ("apis", "API명세서", "api/index.html"),
            ("sequences", "시퀀스다이어그램", "sequences/index.html"), ("glossary", "용어사전", "glossary/index.html"),
            ("errors", "비즈니스 에러 코드 정의서", "errors/index.html"),
            ("batch", "배치 작업 명세서", "batch/index.html"),
            ("monitoring", "로그 및 모니터링 명세서", "monitoring/index.html"),
            ("external", "외부시스템 연동 명세서", "external/index.html"),
            ("release", "형상관리 및 배포 명세서", "release/index.html"),
            ("config", "환경설정 명세서", "config/index.html"),
            ("architecture", "소프트웨어 구성도", "architecture/index.html"),
            ("operations", "운영 매뉴얼", "operations/index.html"))
KIND_PAGE = {"erd": ("erd/index.html", None), "tables": ("tables/index.html", "t"), "apis": ("api/index.html", "a"), "sequences": ("sequences/index.html", "f"),
             "errors": ("errors/index.html", "e"), "glossary": ("glossary/index.html", None),
             "batch": ("batch/index.html", "b"), "monitoring": ("monitoring/index.html", None),
             "external": ("external/index.html", "x"), "release": ("release/index.html", None),
             "config": ("config/index.html", None), "architecture": ("architecture/index.html", None),
             "operations": ("operations/db-changes.html", None)}
KIND_LABEL = {"erd": "ERD 관계", "tables": "테이블", "apis": "API", "sequences": "시퀀스", "errors": "오류코드", "glossary": "용어", "batch": "배치 Job", "monitoring": "로그·모니터링", "external": "외부 벤더", "release": "형상·배포", "config": "환경설정", "architecture": "구성도", "operations": "DDL"}


def _vbadge(v, n=None):
    return '<span class="badge v-%s">%s%s</span>' % (h(v), h(V_LABEL[v]), "" if n is None else " %d" % n)


def _when(at):
    return (at or "-").replace("T", " ")[:16]


def _product_page(key):
    return dict((k, href) for k, _, href in PRODUCTS).get(key)


def index_page(meta, md, report, history):
    checks = (report or {}).get("checks") or []
    summary = (report or {}).get("summary") or {}
    out = [_header(meta, summary, checks)]
    ov = _system_overview(meta, md)
    out.append(ov)
    out.append(_product_cards(md, checks, history, meta))
    out.append(_verification(summary, checks))
    out.append(_issues(checks))
    out.append(_recent_changes(history))
    out.append(_recent_runs(history))
    out.append(_details(meta, md, history))
    return page(meta, "home", "개요", "\n".join(x for x in out if x), depth=0, scripts=("architecture.js",) if ov else ())


# 0. 시스템 개요 — 소프트웨어 구성도의 "0. 개요" 쪽. 구성도가 없으면 절을 내지 않는다 (스펙 0081) ─────────
def _system_overview(meta, md):
    from core.devdocs import drawio_architecture as drawio
    from core.devdocs.render_architecture import figure_block
    pages = drawio.build_pages(md.get("architecture") or {}, meta.get("project"))
    if not pages:
        return ""
    return ('<section class="dash" id="system-overview"><h2>시스템 개요</h2>'
            '<p class="sub">시스템 전체를 구역으로 나눠 한눈에 보인다(C4 표기 아님). 자세한 구성은 <a href="architecture/index.html">소프트웨어 구성도</a>에 있다. '
            'Ctrl(맥은 ⌘) + 휠로 확대, 끌어서 이동, 더블클릭으로 화면에 맞춘다.</p>'
            # 원본은 구성도 페이지 맨 위에서 내려받는다. 앵커로 보내면 스크롤이 내려간 채 열려 어색하다 (스펙 0115)
            '<p class="sub">편집용 원본(draw.io)은 <a href="architecture/index.html">소프트웨어 구성도</a> 맨 위에서 내려받는다.</p>%s</section>'
            % figure_block(pages[0], meta.get("project")))


# 1. 프로젝트 정보 · 마지막 생성 ────────────────────────────────────
def _header(meta, s, checks):
    fail, warn, nv = s.get("FAIL", 0), s.get("WARN", 0), s.get("NOT_VERIFIED", 0)
    if not checks:
        verdict = "아직 정합성 검증 결과가 없다."
    elif fail:
        verdict = "코드와 어긋난 문제가 <strong>%d건</strong> 있다. 아래 '우선 확인할 문제' 부터 본다." % fail
    elif warn:
        verdict = "어긋난 문제는 없고, 확인이 필요한 경고가 %d건 있다." % warn
    else:
        verdict = "모든 검증 항목이 통과했다."
    if nv:
        verdict += " 재료가 없어 판정하지 못한 항목이 %d건이다." % nv
    b = (meta.get("sources") or {}).get("backend") or {}
    return ('<header class="dash-head"><h1>%s 개발 산출물</h1>'
            '<p class="meta-line">마지막 생성 <strong>%s</strong> · 코드 버전 <span class="mono">%s</span>%s</p>'
            '<p class="verdict-line">%s</p>'
            '<p class="sub">코드에서 자동으로 만든 문서다. 확인하지 못한 값은 지어내지 않고 상태로 표시한다.</p></header>'
            % (h(site_name(meta)), h(_when(meta.get("generatedAt"))), h(meta.get("version") or "-"),
               " · 미커밋 변경 포함" if b.get("dirty") else "", verdict))


# 2. 산출물 카드 ────────────────────────────────────────────────────
def _last_change(history, kind):
    """그 산출물의 항목이 실제로 바뀐 마지막 실행 시각. 같은 내용으로 다시 만든 실행은 세지 않는다."""
    last, prev = None, None
    for r in history or []:
        ver = r.get("version")
        regen = bool(ver) and ver == prev and not str(ver).endswith("-dirty")   # 코드 같음 — 생성 규칙 차이는 세지 않는다
        prev = ver or prev
        ch = r.get("changes") or {}
        v = ch.get(kind) or {}
        if (ch.get("initial") and kind in (ch.get("counts") or {})) or (not regen and (v.get("added") or v.get("removed") or v.get("changed"))):
            last = r["at"]
    if last:
        return last
    first = next((r for r in history or [] if kind in (r.get("written") or [])), None)
    return first["at"] if first else None


def _product_cards(md, checks, history, meta):
    st = md.get("stats") or {}
    er = md.get("erd") or {}
    rels = er.get("relations") or []
    cnt = {
        "erd": ("테이블 %d · 관계 %d" % (len(md["tables"]), len(rels)),
                "서비스 간 %d · 추정 %d" % (sum(1 for r in rels if r["crossService"]), sum(1 for r in rels if not r["verified"]))),
        "tables": ("테이블 %d" % len(md["tables"]), "컬럼 %d" % st.get("컬럼", 0)),
        "apis": ("API %d" % len(md["apis"]), "외부 %d · 내부 %d" % (st.get("API(외부)", 0), st.get("API(내부)", 0))),
        "sequences": ("업무 흐름 %d" % len(md["sequences"]), "확정한 흐름만 그린다"),
        "glossary": ("표준 용어 %d" % len((md.get("glossary") or {}).get("terms") or []), "원본 claude_docs/glossary.md"),
        "errors": ("오류코드 %d" % len((md.get("errors") or {}).get("codes") or []), "오류코드 상수 기준"),
    }
    bt = md.get("batch") or {}
    cnt["batch"] = (("Job %d" % len(bt["jobs"]), "매니페스트 %d · 환경 %s" % (len(bt["manifests"]), ", ".join(bt["envs"]) or "-"))
                    if bt.get("present") else ("Job 없음", "JobBuilder 설정을 찾지 못했다"))
    mo = md.get("monitoring") or {}
    cnt["monitoring"] = (("MDC 키 %d" % len(mo["mdc"]), "레벨 칸 %d · 대시보드 %d" % (len(mo["pattern"]["fields"]), len(mo["dashboards"])))
                         if mo.get("present") else ("관측성 재료 없음", "lib jar·가이드를 찾지 못했다"))
    xt = md.get("external") or {}
    cnt["external"] = (("벤더 %d" % len(xt["vendors"]), "웹훅 %d · 연산 %d" % (len(xt["webhooks"]), sum(len(c["operations"]) for v in xt["vendors"] for c in v["clients"])))
                       if xt.get("present") else ("외부 연동 없음", "mode 전환 설정을 찾지 못했다"))
    rl = md.get("release") or {}
    cnt["release"] = (("워크플로 %d" % len(rl["workflows"]), "브랜치 %d · 매니페스트 %d · 태그 묶음 %d" % (len((rl.get("mapping") or {}).get("rows") or []),
                                                                                   len(rl["manifests"]), len(rl["tags"] or [])))
                      if rl.get("present") else ("배포 재료 없음", "워크플로·매니페스트를 찾지 못했다"))
    cf = md.get("config") or {}
    cnt["config"] = (("앱 %d · 환경 %d" % (len(cf["apps"]), len(cf["envs"])), "환경 변수 %d · 로컬 준비 %d" % (len(cf["envVars"]), len(cf.get("local") or [])))
                     if cf.get("present") else ("앱 yml 없음", "apps/*/src/main/resources 를 찾지 못했다"))
    ar = md.get("architecture") or {}
    cnt["architecture"] = (("컨테이너 %d" % sum(1 for e in ar["elements"] if e["kind"] != "external"),
                            "외부 시스템 %d · 컴포넌트 %d" % (sum(1 for e in ar["elements"] if e["kind"] == "external"), len(ar["components"])))
                           if ar.get("present") else ("앱 모듈 없음", "settings.gradle 의 :apps: 를 찾지 못했다"))
    from core.devdocs import operations
    oc = operations.counts(md.get("operations"))
    cnt["operations"] = ("절차 1 · 연결 명세서 %d" % oc["map"], "DDL %d (되돌림 없음 %d)" % (oc["ddl"], oc["noUndo"]))
    cards = []
    for key, name, href in PRODUCTS:
        mine = [c for c in checks if AREA_PRODUCT.get(c["area"]) == key]
        worst = next((v for v in VERDICTS if any(c["verdict"] == v for c in mine)), None)
        tally = " ".join(_vbadge(v, sum(1 for c in mine if c["verdict"] == v)) for v in ("FAIL", "WARN", "NOT_VERIFIED")
                         if any(c["verdict"] == v for c in mine))
        state = (tally or _vbadge("PASS")) if worst else '<span class="badge v-NOT_VERIFIED">검증 항목 없음</span>'
        main, sub0 = cnt[key]
        sub = "%s · 내용 변경 %s" % (sub0, _when(_last_change(history, key)))
        body = '<a class="pc-name" href="%s">%s</a>' % (h(href), h(name))
        cards.append('<div class="pcard v-%s">%s<div class="pc-count">%s</div><div class="pc-sub">%s</div><div class="pc-state">%s</div></div>'
                     % (h(worst or "NONE"), body, h(main), h(sub), state))
    from core.devdocs import portal
    for d in portal.of(md, card=True):
        # 프로젝트 문서는 엔진이 판정하지 않는다 — 판정 대신 표지만 단다 (스펙 0121)
        cards.append('<div class="pcard v-NONE pc-extra"><a class="pc-name" href="%s">%s</a><div class="pc-count">프로젝트 문서</div>'
                     '<div class="pc-sub mono">%s</div><div class="pc-state"><span class="badge s-INFERRED">프로젝트 문서</span></div></div>'
                     % (h(d["href"]), h(d["title"]), h(d["href"])))
    cards.append(_security_card(meta.get("security")))
    return '<section class="dash"><h2>산출물</h2><div class="pcards">%s</div></section>' % "".join(cards)


SEC_STATE = {"FAIL": "FAIL", "WARN": "WARN", "PASS": "PASS", "NOT_RUN": "NOT_VERIFIED"}


def _security_card(sec):
    """보안 검사 카드 (스펙 0071). 판정은 security-check 의 것이고 이 카드는 마지막 결과를 옮겨 보인다."""
    name = "보안 검사"
    if not sec:
        return ('<div class="pcard v-NONE"><span class="pc-name">%s</span><div class="pc-count">검사 전</div>'
                '<div class="pc-sub">security-check 를 돌리면 생긴다</div>'
                '<div class="pc-state"><span class="badge v-NOT_VERIFIED">결과 없음</span></div></div>' % h(name))
    v = sec.get("verdict") or "NOT_RUN"
    body = ('<a class="pc-name" href="security/security-report.html">%s</a>' % h(name)) if sec.get("html") else '<span class="pc-name">%s</span>' % h(name)
    return ('<div class="pcard v-%s">%s<div class="pc-count">%s</div><div class="pc-sub">차단 %d · 검토 %d · 미실행 %d · 모드 %s · 마지막 검사 %s</div>'
            '<div class="pc-state"><span class="badge v-%s">%s</span></div></div>'
            % (h(SEC_STATE.get(v, "NOT_VERIFIED")), body, h(v), sec.get("fail", 0), sec.get("warn", 0), sec.get("not_run", 0),
               h(",".join(sec.get("modes") or []) or "-"), h(_when(sec.get("at"))), h(SEC_STATE.get(v, "NOT_VERIFIED")), h(v)))


# 3. 정합성 검증 ─────────────────────────────────────────────────────
def _verification(s, checks):
    if not checks:
        return '<section class="dash"><h2>정합성 검증</h2><p class="sub">검증 결과가 없다. <code>dev-docs check --record</code> 로 남긴다.</p></section>'
    total = sum(s.get(v, 0) for v in VERDICTS)
    judged = s.get("PASS", 0) + s.get("WARN", 0) + s.get("FAIL", 0)
    rate = (s.get("PASS", 0) / judged * 100) if judged else 0
    bar = "".join('<span class="seg v-%s" style="width:%.2f%%" title="%s %d"></span>' % (v, s.get(v, 0) / total * 100, V_LABEL[v], s.get(v, 0))
                  for v in VERDICTS if s.get(v))
    cards = "".join('<div class="vcard v-%s"><div class="k">%s</div><div class="v">%d</div><div class="sub">%s</div></div>'
                    % (v, h(V_LABEL[v]), s.get(v, 0), h(V_HELP[v])) for v in VERDICTS)
    groups = []
    for area in dict.fromkeys(c["area"] for c in checks):
        mine = [c for c in checks if c["area"] == area]
        worst = next(v for v in VERDICTS if any(c["verdict"] == v for c in mine))
        href = _product_page(AREA_PRODUCT.get(area))
        rows = "".join('<li>%s %s%s</li>' % (_vbadge(c["verdict"]), h(c["name"]),
                                            ('<div class="sub det">%s</div>' % h(c["detail"])) if c["detail"] and c["verdict"] != "PASS" else "")
                       for c in sorted(mine, key=lambda c: VERDICTS.index(c["verdict"])))
        groups.append('<details class="vgroup"><summary>%s <strong>%s</strong> <span class="sub">%d개 항목%s</span></summary><ul class="vlist">%s</ul></details>'
                      % (_vbadge(worst), h(area), len(mine), (' · <a href="%s">문서 열기</a>' % h(href)) if href else "", rows))
    return ('<section class="dash"><h2>정합성 검증</h2><div class="vcards">%s</div><div class="vbar" role="img" aria-label="판정 분포">%s</div>'
            '<p class="sub">통과율 %.0f%% = 통과 %d ÷ 판정한 항목 %d(통과+경고+실패). 검증 못 함 %d건은 대조할 재료가 없어 분모에서 뺐다. 전체 검증 항목은 %d개다.</p>'
            '<details class="ref"><summary>영역별 검증 결과</summary>%s</details></section>'
            % (cards, bar, rate, s.get("PASS", 0), judged, s.get("NOT_VERIFIED", 0), total, "".join(groups)))


# 4. 우선 확인할 문제 ─────────────────────────────────────────────────
def _issues(checks):
    probs = [c for c in checks if c["verdict"] != "PASS"]
    if not probs:
        return '<section class="dash"><h2>우선 확인할 문제</h2><p class="sub">없다.</p></section>' if checks else ""
    probs.sort(key=lambda c: VERDICTS.index(c["verdict"]))

    def row(c):
        key = AREA_PRODUCT.get(c["area"])
        href = _product_page(key)
        prod = dict((k, n) for k, n, _ in PRODUCTS).get(key, "산출물 사이 연결" if key == "cross" else c["area"])
        det = c["detail"] or ""
        short = det if len(det) <= 140 else det[:139] + "…"
        return ('<li class="issue v-%s">%s <span class="what">%s</span><div class="where">영향: %s%s</div>%s</li>'
                % (h(c["verdict"]), _vbadge(c["verdict"]), h(c["name"]), (' <a href="%s">%s</a>' % (h(href), h(prod))) if href else h(prod),
                   "", ('<details class="det"><summary class="sub">%s</summary><div class="mono-wrap">%s</div></details>' % (h(short), h(det))
                        if len(det) > 140 else ('<div class="sub det">%s</div>' % h(det) if det else ""))))
    # 실패는 모두, 경고는 4건까지 바로 보인다 — 나머지는 접는다
    fails = [c for c in probs if c["verdict"] == "FAIL"]
    others = [c for c in probs if c["verdict"] != "FAIL"]
    top, rest = fails + others[:4], others[4:]
    return ('<section class="dash"><h2>우선 확인할 문제 <span class="sub">실패 → 경고 → 검증 못 함 순</span></h2><ul class="issues">%s</ul>%s</section>'
            % ("".join(row(c) for c in top),
               ('<details class="ref"><summary>나머지 %d건</summary><ul class="issues">%s</ul></details>' % (len(rest), "".join(row(c) for c in rest))) if rest else ""))


# 5. 최근 변경 ────────────────────────────────────────────────────────
def _events(history):
    """실제로 바뀐 것이 있는 실행만 — 항목 추가·삭제·수정과 검증 상태 변경. 같은 내용으로 다시 만든 실행은 빠진다."""
    ev, prev_checks, prev_ver = [], None, None
    for r in history or []:
        # 코드 버전이 직전 실행과 같으면(미커밋 변경 없음) 달라진 결과는 코드가 아니라 생성 규칙의 차이다
        ver = r.get("version")
        regen = bool(ver) and ver == prev_ver and not str(ver).endswith("-dirty")
        prev_ver = ver or prev_ver
        ch = r.get("changes") or {}
        vchg = []
        cur = r.get("checks")
        if cur is not None and prev_checks is not None:
            for k in sorted(set(cur) | set(prev_checks)):
                if cur.get(k) != prev_checks.get(k):
                    vchg.append((k.split("|", 1)[-1].replace("N", "n"), k.split("|")[0], prev_checks.get(k), cur.get(k)))
        if cur is not None:
            prev_checks = cur
        if changes.count(ch) or vchg:
            ev.append((r, ch, vchg, regen))
    return ev


def _recent_changes(history):
    allev = _events(history)
    ev = [(r, ch, v) for r, ch, v, regen in allev if not regen]
    regen = [(r, ch, v) for r, ch, v, g in allev if g]
    if not allev:
        return '<section class="dash"><h2>최근 변경</h2><p class="sub">기록된 변경이 없다. build 가 직전 결과와 비교해 남긴다.</p></section>'
    seen = {}
    for r, ch, _ in ev + regen:
        for k in KIND_PAGE:
            for x in (ch.get(k) or {}).get("changed") or []:
                seen[(k, x["item"])] = seen.get((k, x["item"]), 0) + 1

    def item(kind, label, keys, tag, x=None):
        page_, pre = KIND_PAGE[kind]
        key = (keys or {}).get(label)
        href = ("%s#%s" % (page_, anchor(pre, key)) if pre and key else
                "%s?q=%s" % (page_, h(label.split("|")[0])) if kind == "glossary" else page_)
        rep = seen.get((kind, label), 0)
        diff = ""
        if x and x.get("diff"):
            diff = ('<details class="ba"><summary class="sub">변경 전후 보기</summary><table class="grid"><thead><tr><th>칸</th><th>전</th><th>후</th></tr></thead><tbody>%s</tbody></table></details>'
                    % "".join("<tr><td>%s</td><td class=mono-wrap>%s</td><td class=mono-wrap>%s</td></tr>" % (h(d["field"]), h(d["before"]), h(d["after"])) for d in x["diff"]))
        return ('<li><span class="tag %s">%s</span> <a href="%s">%s</a>%s%s%s</li>'
                % (tag, {"add": "추가", "del": "삭제", "mod": "수정"}[tag], h(href), h(label),
                   (' <span class="sub">— %s</span>' % h(x["detail"])) if x and x.get("detail") else "",
                   (' <span class="badge">최근 %d회 수정</span>' % rep) if rep > 1 and tag == "mod" else "", diff))

    def block(r, ch, vchg, open_=False):
        chips, body = [], []
        if ch.get("initial"):
            c = ch["counts"]
            chips.append("최초 생성")
            body.append('<p class="sub">처음 만들었다: %s</p>' % h(" · ".join("%s %d" % (KIND_LABEL.get(k, k), v) for k, v in c.items())))
        for k in KIND_PAGE:
            v = ch.get(k) or {}
            n = (len(v.get("added") or []), len(v.get("removed") or []), len(v.get("changed") or []))
            if not any(n):
                continue
            chips.append("%s %s" % (KIND_LABEL[k], " ".join(x for x in ("+%d" % n[0] if n[0] else "", "−%d" % n[1] if n[1] else "", "수정 %d" % n[2] if n[2] else "") if x)))
            lis = [item(k, x, v.get("keys"), "add") for x in v.get("added") or []] + [item(k, x, v.get("keys"), "del") for x in v.get("removed") or []] + \
                  [item(k, x["item"], v.get("keys"), "mod", x) for x in v.get("changed") or []]
            body.append('<h3>%s</h3><ul class="changes">%s</ul>' % (h(KIND_LABEL[k]), "".join(lis[:60]) + ("<li class=sub>외 %d건</li>" % (len(lis) - 60) if len(lis) > 60 else "")))
        if vchg:
            chips.append("검증 상태 %d" % len(vchg))
            body.append('<h3>검증 상태 변경</h3><ul class="changes">%s</ul>' % "".join(
                '<li><span class="tag mod">검증</span> [%s] %s: %s → %s</li>' % (h(a), h(n), _vbadge(o) if o else "없음", _vbadge(nw) if nw else "없음")
                for n, a, o, nw in vchg[:30]))
        return ('<details class="change"%s><summary><span class="when">%s</span> <span class="mono">%s</span> · %s</summary>%s</details>'
                % (" open" if open_ else "", h(_when(r["at"])), h(r.get("version") or r["runId"]), h(" · ".join(chips)), "".join(body)))

    latest = ev[-5:][::-1]
    older = ev[:-5][::-1]
    return ('<section class="dash"><h2>최근 변경 <span class="sub">코드가 바뀐 실행 %d건 중 최근 5건</span></h2>%s%s%s</section>'
            % (len(ev), "".join(block(r, ch, v) for r, ch, v in latest) or '<p class="sub">코드 변경으로 달라진 항목이 없다.</p>',
               ('<details class="ref"><summary>이전 변경 %d건</summary>%s</details>' % (len(older), "".join(block(r, ch, v) for r, ch, v in older))) if older else "",
               ('<details class="ref"><summary>생성 규칙 변경에 따른 차이 %d건 — 코드는 같고 생성기가 달라져 결과가 바뀐 실행</summary>%s</details>'
                % (len(regen), "".join(block(r, ch, v) for r, ch, v in regen[::-1][:20]))) if regen else ""))


# 6. 최근 실행 ────────────────────────────────────────────────────────
def _runs_grouped(history):
    """같은 버전·같은 판정·데이터 변경 없는 연속 실행은 한 줄로 묶는다 — 재생성과 실제 변경을 가른다."""
    groups = []
    for r in history or []:
        changed = [KIND_LABEL.get(k, k) for k in KIND_PAGE
                   if any(((r.get("changes") or {}).get(k) or {}).get(x) for x in ("added", "removed", "changed"))]
        if (r.get("changes") or {}).get("initial"):
            changed = ["최초 생성"]
        sig = (r.get("version"), r.get("action"), tuple(sorted((r.get("verdicts") or {}).items())))
        if groups and not changed and not groups[-1]["changed"] and groups[-1]["sig"] == sig:
            groups[-1]["n"] += 1
            groups[-1]["last"] = r
            continue
        groups.append({"sig": sig, "first": r, "last": r, "n": 1, "changed": changed})
    # 같은 코드 버전에서 결과만 달라진 실행 — 실제 데이터 변경과 구분해 표시한다
    prev = None
    for g in groups:
        ver = g["last"].get("version")
        g["regen"] = bool(g["changed"]) and prev is not None and ver == prev and not str(ver).endswith("-dirty")
        prev = ver
    return groups


def _recent_runs(history):
    if not history:
        return ""
    groups = _runs_grouped(history)

    def delta(g, prev):
        if not prev:
            return "-"
        a, b = prev["last"].get("verdicts") or {}, g["last"].get("verdicts") or {}
        d = ["%s %+d" % (V_LABEL[v], (b.get(v, 0) - a.get(v, 0))) for v in ("FAIL", "WARN", "NOT_VERIFIED") if b.get(v, 0) != a.get(v, 0)]
        return " · ".join(d) or "판정 같음"

    rows = []
    for i in range(len(groups) - 1, -1, -1):
        g = groups[i]
        r = g["last"]
        srcs = r.get("sources") or {}
        v = r.get("verdicts") or {}
        rows.append("<tr><td>%s%s</td><td class=mono>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                    % (h(_when(r["at"])), ('<div class="sub">같은 내용으로 %d번 다시 생성</div>' % g["n"]) if g["n"] > 1 else "",
                       h(" / ".join("%s %s" % ({"backend": "BE", "frontend": "FE"}.get(k, k), (x or {}).get("commit") or "-") for k, x in srcs.items())),
                       h("%s · %s" % (r.get("action"), ", ".join(KIND_LABEL.get(k, k) for k in r.get("targets") or []) or "판정만")),
                       h((", ".join(g["changed"]) + (" (코드 같음 — 생성 규칙 차이)" if g.get("regen") else "")) if g["changed"] else "없음 — 데이터 변경 없이 다시 생성"),
                       " ".join(_vbadge(x, v.get(x, 0)) for x in ("FAIL", "WARN", "NOT_VERIFIED") if v.get(x)) or _vbadge("PASS"),
                       h(delta(g, groups[i - 1] if i > 0 else None))))
    head = '<thead><tr><th>시각</th><th>코드 버전</th><th>실행</th><th>실제 데이터 변경</th><th>판정</th><th>이전 대비</th></tr></thead>'
    raw = "".join("<tr><td>%s</td><td class=mono>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                  % (h(_when(r["at"])), h(r.get("runId")), h(r.get("action")), h(", ".join(r.get("written") or []) or "-"),
                     h(" ".join("%s %s" % (k, n) for k, n in sorted((r.get("verdicts") or {}).items()))))
                  for r in reversed(history))
    return ('<section class="dash"><h2>최근 실행 <span class="sub">실행 %d번 · 묶은 줄 %d개 중 최근 6개</span></h2>'
            '<div class="scroll"><table class="grid runs">%s<tbody>%s</tbody></table></div>'
            '<details class="ref"><summary>전체 실행 기록 %d건 (history/runs.jsonl)</summary><div class="scroll"><table class="grid"><thead><tr><th>시각</th><th>실행 ID</th><th>동작</th>'
            '<th>다시 쓴 산출물</th><th>판정</th></tr></thead><tbody>%s</tbody></table></div></details></section>'
            % (len(history), len(groups), head, "".join(rows[:6]), len(history), raw))


# 7. 원본 버전 · 상세 ─────────────────────────────────────────────────
def _details(meta, md, history):
    st = dict(md.get("stats") or {})
    screens = st.pop("화면", None)
    srcs = "".join("<tr><th>%s</th><td class=mono-wrap>%s · %s%s</td></tr>"
                   % (h({"backend": "백엔드", "frontend": "프론트엔드"}.get(k, k)), h(v.get("path")), h(v.get("commit")), " (미커밋 변경 있음)" if v.get("dirty") else "")
                   for k, v in (meta.get("sources") or {}).items() if v)
    stats = "".join("<tr><td>%s</td><td>%s</td></tr>" % (h(k), h(v)) for k, v in st.items())
    return ('<details class="ref"><summary>원본 코드 버전 · 상세 지표</summary><table class="grid"><tbody>%s<tr><th>생성기</th><td>harness dev-docs %s</td></tr></tbody></table>'
            '<h3>상세 지표</h3><p class="sub">항목 수와 확인 상태(코드에서 확인 · 추정 · 확인 불가 등) 분포다.</p><table class="grid"><tbody>%s</tbody></table>%s</details>'
            % (srcs, h(meta.get("harnessVersion")), stats,
               ('<p class="sub">화면 %d개는 API 와의 교차 검증 재료이며 산출물이 아니라 지표에 넣지 않았다.</p>' % screens) if screens is not None else ""))
