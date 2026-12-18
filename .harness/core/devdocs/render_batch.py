"""배치 작업 명세서 HTML (스펙 0073). 다른 산출물과 같은 HTML 한 장이다. 확인하지 못한 값은 짓지 않고 `미확인` 으로 둔다."""

from core.devdocs import batch as batch_mod
from core.devdocs.sequence import _norm

ROLE = {"tasklet": "Tasklet", "reader": "Reader", "processor": "Processor", "writer": "Writer"}
DEP_ORDER = ("internal-client", "external-client", "Mapper", "기타")
DEP_LABEL = {"internal-client": "서비스 간 호출 (internal-client)", "external-client": "외부 벤더 (external-client)",
             "Mapper": "DB (Mapper)", "기타": "기타"}
V_LABEL = {"FAIL": "실패", "WARN": "경고"}


def _when(cron):
    t = batch_mod.cron_text(cron)
    return t if t else "규칙 밖 식 (원문 참고)"


def _env_order(b):
    return b.get("envs") or ["-"]


# ── HTML 페이지 ────────────────────────────────────────────────────
# 기존 산출물과 같은 부품을 쓴다 — 검색·필터 툴바, 접이식 항목, 주소의 #앵커로 이동하면 그 항목이 열린다(docs.js).
def html_anchor(name):
    from core.devdocs.render import anchor
    return anchor("b", name)


def _hsched(j):
    if not j["schedules"]:
        return "매니페스트 없음"
    vals = {(s.get("schedule"), s.get("timeZone")) for s in j["schedules"].values()}
    if len(vals) == 1:
        sch, tz = next(iter(vals))
        return _when(sch) + ("" if tz else " · 시간대 미확인")
    return "환경마다 다름"


def _routes(md):
    """(서비스, HTTP 메서드, 경로) → API명세서 항목. 경로 변수 이름은 보지 않는다 (시퀀스다이어그램과 같은 대조)."""
    return {(a["service"], a["method"], _norm(a["path"])): a for a in md.get("apis") or []}


def _dep_html(d, routes):
    """의존성 한 건. internal-client 는 부르는 메서드마다 대상 내부 API 를 API명세서 항목으로 잇는다."""
    from core.devdocs.render import anchor, h
    if "calls" not in d:
        return "<div><code>%s</code></div>" % h(d["type"])
    if not d["calls"]:
        return '<div><code>%s</code> <span class="sub">부르는 메서드를 찾지 못했다</span></div>' % h(d["type"])
    items = []
    for c in d["calls"]:
        a = routes.get((c["service"], c["httpMethod"], _norm(c["path"])))
        route = "%s %s %s" % (c["service"] or "?", c["httpMethod"] or "", c["path"] or "")
        if a:
            tgt = "<a href='../api/index.html#%s'>%s</a> <span class='sub mono'>%s</span>" % (anchor("a", a["id"]), h(a.get("title") or a["name"]), h(route))
        elif c["path"]:
            tgt = "<span class='mono'>%s</span> <span class='sub'>API명세서에 없다</span>" % h(route)
        else:
            tgt = "<span class='sub'>대상 API 미확인</span>"
        items.append("<li><code>%s.%s</code> → %s</li>" % (h(d["type"]), h(c["method"]), tgt))
    return "<ul>%s</ul>" % "".join(items)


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


def _title(j):
    from core.devdocs.render import h
    if not j["title"]:
        return '<span class="badge s-UNKNOWN">이름 미확정</span>'
    if j.get("titleStatus") == "INFERRED":
        return '%s <span class="badge s-INFERRED" title="저장소 근거로 적은 초안 — %s 에서 status 를 지워 확정한다">추정</span>' % (
            h(j["title"]), h(batch_mod.GUIDES))
    return h(j["title"])


def batch_page(meta, md):
    from core.devdocs.render import evs, h, page, toolbar
    b = md.get("batch") or {}
    gfile = b.get("guidesFile", batch_mod.GUIDES)
    digest = (md.get("digests") or {}).get("batch")
    out = ['<h1>배치 작업 명세서</h1>']
    if not b.get("present"):
        out.append('<p class="lead">배치 Job 이 없다. <code>new JobBuilder(…)</code> 를 쓰는 설정 클래스를 찾지 못했다.</p>')
        return page(meta, "batch", "배치 작업 명세서", "\n".join(out), manifest={"kind": "batch", "digest": digest, "items": {}})
    jobs, issues = b["jobs"], b["issues"]
    by_job = {}
    for i in issues:
        by_job.setdefault(i["job"], []).append(i)
    fails = [i for i in issues if i["verdict"] == "FAIL"]
    warns = [i for i in issues if i["verdict"] == "WARN"]
    out.append('<p class="lead">Job %d개 · 스케줄러 매니페스트 %d개 (환경 %s). 원천은 Job 설정 클래스(<code>JobBuilder</code>)와 '
               '<code>deploy/%s/{환경}/*.yaml</code> 의 CronJob 이다. 이름·설명은 사람이 적는 <code>%s</code> 에서만 받고, '
               '확인하지 못한 값은 "미확인" 으로 둔다.</p>'
               % (len(jobs), len(b["manifests"]), h(", ".join(b["envs"]) or "-"), h("·".join(b["modules"])), h(gfile)))

    # 요약
    badges = []
    if fails:
        badges.append('<span class="badge v-FAIL">실패 %d</span>' % len(fails))
    if warns:
        badges.append('<span class="badge v-WARN">경고 %d</span>' % len(warns))
    out.append('<h2 id="b-summary">요약</h2><table class="grid kv"><tbody>')
    out.append("<tr><th>배치 모듈</th><td class=mono>%s</td></tr>" % h(", ".join(b["modules"])))
    out.append("<tr><th>Job</th><td>%d개 (Tasklet 스텝 %d · Chunk 스텝 %d)</td></tr>" % (
        len(jobs), sum(1 for j in jobs for s in j["steps"] if s["type"] == "Tasklet"),
        sum(1 for j in jobs for s in j["steps"] if s["type"] == "Chunk")))
    out.append("<tr><th>매니페스트</th><td>%d개 · 환경 %s</td></tr>" % (len(b["manifests"]), h(", ".join(b["envs"]) or "환경 디렉터리 없음")))
    out.append('<tr><th>점검 항목</th><td>%s <a href="#b-issues">목록으로</a></td></tr></tbody></table>'
               % (" ".join(badges) or '<span class="badge v-PASS">없음</span>'))

    # 실행 방식
    r = b.get("runner")
    out.append('<h2 id="b-runner">실행 방식</h2>')
    if r:
        how = []
        if r["args"]:
            how.append("실행 인자 <code>--job.name=&lt;Job&gt;</code>")
        if "JOB_NAME" in r["env"]:
            how.append("환경 변수 <code>JOB_NAME</code>" + (" (파라미터는 <code>PARAMS</code>)" if "PARAMS" in r["env"] else ""))
        out.append('<p>실행기 <code>%s</code> 가 Job 하나를 골라 실행하고 종료한다. %s</p>' % (h(r["class"]), evs(r["evidence"])))
        auto = ("<li>실행마다 자동으로 더하는 파라미터: %s (Job 이 읽는 값이 아니다)</li>"
                % ", ".join("<code>%s</code>" % h(p) for p in r["autoParams"])) if r["autoParams"] else ""
        out.append("<ul><li>Job 지정: %s</li>%s</ul>" % (" 또는 ".join(how) or "미확인", auto))
        if r["exitCodes"]:
            out.append('<details class="item" id="b-exit"><summary><span class="name">종료 코드</span>'
                       '<span class="sub">%s — 스케줄러가 성공·실패를 아는 통로</span></summary><div class="body">'
                       % h(" · ".join(str(c) for c in sorted({e["code"] for e in r["exitCodes"]}))))
            out.append('<table class="grid"><thead><tr><th>종료 코드</th><th>조건 (코드 원문)</th><th>근거</th></tr></thead><tbody>')
            for e in sorted(r["exitCodes"], key=lambda x: x["code"]):
                out.append("<tr><td class=num>%d</td><td class=mono>%s</td><td>%s</td></tr>" % (e["code"], h(e["when"]), evs(e["evidence"])))
            out.append("</tbody></table></div></details>")
    else:
        out.append('<p class="note warn">실행기(<code>CommandLineRunner</code> 구현체)를 찾지 못해 Job 지정 방식과 종료 코드를 확인하지 못했다.</p>')

    # Job 목록 → 상세
    out.append('<h2 id="b-jobs">Job</h2>')
    out.append('<table class="grid"><thead><tr><th>#</th><th>Job 이름</th><th>Job</th><th>스텝</th><th>주기</th><th>파라미터</th><th>점검</th></tr></thead><tbody>')
    for n, j in enumerate(jobs, 1):
        title = _title(j)
        out.append('<tr><td class=num>%d</td><td><a href="#%s">%s</a></td><td class=mono>%s</td><td>%s</td><td>%s</td><td class=mono>%s</td><td>%s</td></tr>' % (
            n, html_anchor(j["name"]), title, h(j["name"]), h(", ".join(s["type"] for s in j["steps"]) or "-"), h(_hsched(j)),
            h(", ".join(p["key"] for p in j["params"]) or "-"), _issue_badges(by_job.get(j["name"], []))))
    out.append("</tbody></table>")
    deps_all = [k for k in DEP_ORDER if any(d["kind"] == k for j in jobs for d in j["deps"])]
    out.append(toolbar("Job 이름·Job·클래스·파라미터 검색", [
        ("step", "스텝 유형", [(t, t) for t in sorted({s["type"] for j in jobs for s in j["steps"]})]),
        ("dep", "의존 대상", [(k, DEP_LABEL[k]) for k in deps_all]),
        ("issue", "점검", [("yes", "점검 항목 있음"), ("no", "점검 항목 없음")])]))
    routes = _routes(md)
    for j in jobs:
        out.append(_job_html(j, b, by_job.get(j["name"], []), routes))

    # 점검 항목
    out.append('<h2 id="b-issues">점검 항목</h2>')
    if not issues:
        out.append('<p class="sub">없음.</p>')
    else:
        names = {j["name"] for j in jobs}
        out.append('<table class="grid"><thead><tr><th>판정</th><th>Job</th><th>내용</th></tr></thead><tbody>')
        for i in fails + warns:
            if i["job"] in names:
                who = '<a href="#%s" class="mono">%s</a>' % (html_anchor(i["job"]), h(i["job"]))
            else:
                who = '<span class="mono">%s</span>' % h(i["job"] or "-")
            out.append("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (_vb(i["verdict"]), who, h(i["text"])))
        out.append("</tbody></table>")
        if any(i["kind"] in ("noGuide", "guessGuide", "staleGuide") for i in issues):
            out.append('<p class="note">이름이 없는 Job 은 <code>%s</code> 에 <code>{"guides": {"&lt;Job&gt;": {"name": "…", "description": "…"}}}</code> 로 적는다. '
                       '빈 후보는 <code>batch/job-guides.proposed.json</code> 에 있다.</p>' % h(gfile))
    manifest = {"kind": "batch", "digest": digest, "items": {j["name"]: batch_mod.signature(j) for j in jobs}}
    toc = ([("b-summary", "요약"), ("b-runner", "실행 방식"), ("b-jobs", "Job")]
           + [(html_anchor(j["name"]), j["title"] or j["name"]) for j in jobs] + [("b-issues", "점검 항목")])
    return page(meta, "batch", "배치 작업 명세서", "\n".join(out), manifest=manifest, toc=toc)


def _job_html(j, b, mine, routes):
    from core.devdocs.render import evs, h
    search = " ".join([j["name"], j["title"] or "", j["config"]] + [u["name"] for s in j["steps"] for u in s["units"]]
                      + [p["key"] for p in j["params"]] + [d["type"] for d in j["deps"]])
    title = _title(j)
    out = ['<details class="item" id="%s" data-row data-search="%s" data-step="%s" data-dep="%s" data-issue="%s"><summary>'
           '<span class="name mono">%s</span><span>%s</span><span class="sub">%s · 스텝 %d · 파라미터 %d</span>%s</summary><div class="body">'
           % (html_anchor(j["name"]), h(search), h(" ".join(sorted({s["type"] for s in j["steps"]}))),
              h(" ".join(sorted({d["kind"] for d in j["deps"]}))), "yes" if mine else "no",
              h(j["name"]), title, h(_hsched(j)), len(j["steps"]), len(j["params"]), (" " + _issue_badges(mine)) if mine else "")]
    if j["description"]:
        out.append("<p>%s</p>" % h(j["description"]))
    else:
        out.append('<p class="sub">설명 미확정 — <code>%s</code> 에 적는다.</p>' % h(b["guidesFile"]))
    out.append('<p class="sub">설정 <code>%s</code> %s</p>' % (h(j["config"]), evs(j["evidence"])))
    for i in mine:
        out.append('<p class="note %s">%s %s</p>' % ("fail" if i["verdict"] == "FAIL" else "warn", _vb(i["verdict"]), h(i["text"])))

    out.append('<h3>스텝</h3><table class="grid"><thead><tr><th>순서</th><th>유형</th><th>스텝</th><th>처리</th></tr></thead><tbody>')
    for n, s in enumerate(j["steps"], 1):
        units = "".join('<div>%s <code>%s</code><br>%s</div>' % (ROLE[u["role"]], h(u["name"]), evs(u["evidence"])) for u in s["units"]) or "미확인"
        typ = (s["type"] if s["type"] != "UNKNOWN" else "미확인") + (" (chunk %s)" % s["chunkSize"] if s.get("chunkSize") else "")
        out.append('<tr><td class=num>%d</td><td style="white-space:nowrap">%s</td><td><code>%s</code><br>%s</td><td>%s</td></tr>'
                   % (n, h(typ), h(s["name"]), evs(s["evidence"]), units))
    out.append("</tbody></table>")

    out.append("<h3>Job 파라미터</h3>")
    if j["params"]:
        out.append('<table class="grid"><thead><tr><th>키</th><th>읽는 곳</th><th>근거</th></tr></thead><tbody>%s</tbody></table>'
                   % "".join("<tr><td class=mono>%s</td><td class=mono>%s</td><td>%s</td></tr>"
                             % (h(p["key"]), h(p["readBy"]), evs(p["evidence"])) for p in j["params"]))
    else:
        out.append('<p class="sub">읽는 파라미터가 없다.</p>')

    out.append("<h3>의존성</h3>")
    if j["deps"]:
        rows = []
        for k in DEP_ORDER:
            ds = [d for d in j["deps"] if d["kind"] == k]
            if ds:
                rows.append("<tr><th>%s</th><td>%s</td></tr>" % (h(DEP_LABEL[k]), "".join(_dep_html(d, routes) for d in ds)))
        out.append('<table class="grid kv"><tbody>%s</tbody></table>' % "".join(rows))
    else:
        out.append('<p class="sub">주입받는 의존성이 없다.</p>')

    out.append("<h3>스케줄</h3>")
    if not j["schedules"]:
        out.append('<p class="sub">스케줄러 매니페스트가 없다. 스케줄은 확인하지 못했다.</p></div></details>')
        return "".join(out)
    diff = set(j["diffKeys"])

    def cell(k, v):
        return ('<td><span class="badge v-WARN" title="환경마다 다른 값">%s</span></td>' % v) if k in diff else "<td>%s</td>" % v

    def num(v):
        return h(v) if v is not None else "-"

    files = {(m["env"] or "-"): m for m in j["manifests"]}
    out.append('<div class="scroll"><table class="grid"><thead><tr><th>환경</th><th>주기</th><th>크론 식</th><th>시간대</th><th>동시 실행</th>'
               '<th>시작 마감(초)</th><th>재시도</th><th>완료 후 보관(초)</th><th>매니페스트</th></tr></thead><tbody>')
    for e in _env_order(b):
        s = j["schedules"].get(e)
        if s is None:
            out.append('<tr><td>%s</td><td colspan="8"><span class="badge v-WARN">매니페스트 없음</span></td></tr>' % h(e))
            continue
        out.append("<tr><td>%s%s</td>%s%s%s%s<td class=num>%s</td><td class=num>%s</td><td class=num>%s</td><td>%s</td></tr>" % (
            h(e), ' <span class="badge">일시 중지</span>' if s.get("suspend") else "",
            cell("schedule", h(_when(s.get("schedule")))), cell("schedule", "<code>%s</code>" % h(s.get("schedule") or "-")),
            cell("timeZone", h(s.get("timeZone") or "클러스터 기본 시간대(미확인)")),
            cell("concurrencyPolicy", h(s.get("concurrencyPolicy") or "Allow(기본값)")),
            num(s.get("startingDeadlineSeconds")), num(s.get("backoffLimit")), num(s.get("ttlSecondsAfterFinished")),
            '<span class="ev">%s</span>' % h(files[e]["file"]) if e in files else "-"))
    out.append("</tbody></table></div>")
    if diff:
        out.append('<p class="sub">노란 칸은 환경마다 값이 다른 칸이다.</p>')
    notes = sorted({m["comment"] for m in j["manifests"] if m.get("comment")})
    if notes:
        out.append('<p class="sub">매니페스트 머리 주석: %s</p>' % " / ".join("“%s”" % h(c) for c in notes))
    out.append("</div></details>")
    return "".join(out)
