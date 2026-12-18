"""형상관리 및 배포 명세서 HTML (스펙 0076). 다른 산출물과 같은 HTML 한 장이다.
코드에서 읽은 값(워크플로·매니페스트·git 태그·머지 기록)과 사람이 적은 값(release-guides.json)을 섞지 않고 출처를 표시한다.
사람이 적을 자리가 비어 있으면 짓지 않고 `미기재` 로 둔다."""

from core.devdocs import release as rel_mod

ISSUE_LABEL = {"missingManifest": "환경 매니페스트 없음", "serviceListDrift": "서비스 목록 불일치", "portDrift": "컨테이너 포트 불일치",
               "imageRepo": "이미지 저장소 불일치", "noReleaseTag": "릴리스 태그 없음", "unknownBranchPrefix": "규칙 밖 브랜치 접두",
               "noGuideField": "가이드 미기재"}
KIND_ORDER = ("Deployment", "StatefulSet", "DaemonSet", "CronJob", "Job", "Service", "Ingress", "PersistentVolume", "PersistentVolumeClaim")
MAX_RUN = 400


def _h(s):
    from core.devdocs.render import h
    return h(s)


def _src(kind):
    return ('<span class="badge s-CONFIRMED" title="코드·설정·git 에서 자동으로 읽었다">자동</span>' if kind == "auto" else
            '<span class="badge s-INFERRED" title="release-guides.json 에 사람이 적는다">수기</span>')


def _missing(text="미기재"):
    return '<span class="badge s-UNKNOWN">%s</span>' % _h(text)


def _code(s):
    return "<code>%s</code>" % _h(s) if s not in (None, "", []) else '<span class="sub">-</span>'


def _table(header, rows, cls="grid"):
    head = "".join("<th>%s</th>" % _h(c) for c in header)
    body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % c for c in r) for r in rows)
    return '<div class="scroll"><table class="%s"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (cls, head, body)


def _diagram(src, label):
    if not src:
        return ""
    return ('<figure class="rel-diagram" aria-label="%s"><div class="diagram" role="img" aria-label="%s"></div>'
            '<details><summary class="sub">Mermaid 원문</summary><pre class="mmd">%s</pre></details></figure>') % (_h(label), _h(label), _h(src))


def _text(s):
    return _h(s) if s else _missing()


def _wf_anchor(f):
    from core.devdocs.render import anchor
    return anchor("w", f)


def _svc_anchor(s):
    from core.devdocs.render import anchor
    return anchor("s", s)


# ── 절 ─────────────────────────────────────────────────────────
def _sec_branches(r):
    from core.devdocs.render import evs
    mp, g = r["mapping"], r["guide"]
    out = ['<h2 id="branches">1. 브랜치·환경 매핑 %s %s</h2>' % (_src("auto"), _src("guide"))]
    out.append(_diagram(rel_mod.mermaid_branches(r), "브랜치 흐름도"))
    if mp:
        out.append('<p class="lead">배포 브랜치와 환경은 %s 의 <code>%s</code> job · <b>%s</b> step 이 <code>github.ref_name</code> 으로 가른다. %s</p>'
                   % (_code(mp["workflow"]), _h(mp["job"]), _h(mp["step"]), evs(mp["evidence"])))
    else:
        out.append('<p class="note warn">워크플로에서 <code>case "${{ github.ref_name }}"</code> 가지를 찾지 못했다. %s 아래 표는 가이드 값만 싣는다.</p>' % _missing("확인 불가"))
    gmap = {b.get("name"): b for b in g["branches"]}
    names = [x["branch"] for x in (mp or {}).get("rows", [])] + [b.get("name") for b in g["branches"] if b.get("name") not in {x["branch"] for x in (mp or {}).get("rows", [])}]
    vals = {x["branch"]: x["values"] for x in (mp or {}).get("rows", [])}
    keys = (mp or {}).get("keys") or []
    rows = []
    for n in names:
        b = gmap.get(n) or {}
        rows.append(["<b><code>%s</code></b>%s" % (_h(n), " <span class='badge ck-yes'>push 트리거</span>" if n in r["pushBranches"] else ""),
                     _text(b.get("role")), _h(", ".join("작업 브랜치" if x == "work" else str(x) for x in rel_mod._as_list(b.get("mergeFrom")))) or _missing(), _text(b.get("mergeMethod"))]
                    + [_code(vals.get(n, {}).get(k)) for k in keys])
    out.append(_table(["브랜치", "역할 (수기)", "합쳐 오는 곳 (수기)", "머지 방식 (수기)"] + keys, rows))

    rules = g["branchRules"]
    out.append("<h3>브랜치 접두 규칙 %s %s</h3>" % (_src("guide"), _src("auto")))
    if rules.get("pattern"):
        out.append("<p>형식 <code>%s</code>%s</p>" % (_h(rules["pattern"]), (" · " + _h(rules["notes"])) if rules.get("notes") else ""))
    # 머지 건수·날짜·예시는 싣지 않는다 — PR 이 머지될 때마다 바뀌어 규칙 문서가 흔들린다. 머지 기록은 규칙 밖 접두 판정(6절)에만 쓴다
    mg = r["merges"]
    if mg is None:
        out.append("<p>%s</p>" % _missing("git 머지 기록을 읽지 못했다"))
    pref = rules.get("prefixes") or []
    outside = sorted(i["target"] for i in r["issues"] if i["kind"] == "unknownBranchPrefix")
    if pref:
        first = {x["prefix"]: x["examples"] for x in (mg or {}).get("rows", [])}

        def examples(p):
            # 가이드 예시가 이긴다. 없으면 그 접두로 가장 먼저 머지된 브랜치 — 최근 것이 아니라 바뀌지 않는다
            if p.get("examples"):
                return ", ".join(_code(x) for x in p["examples"]) + " " + _src("guide")
            xs = first.get(p.get("prefix")) or []
            return (", ".join(_code(e["branch"]) for e in xs) + " " + _src("auto")) if xs else '<span class="sub">-</span>'

        out.append(_table(("접두", "용도 (수기)", "예시"), [["<code>%s/</code>" % _h(p.get("prefix")), _text(p.get("use")), examples(p)] for p in pref]))
    else:
        out.append("<p>%s</p>" % _missing())
    if mg is not None and pref:
        out.append("<p class='sub'>머지 커밋 제목 <code>Merge pull request #N from &lt;조직&gt;/&lt;브랜치&gt;</code> 의 <code>/</code> 앞을 규칙과 대조한다%s. "
                   "squash·rebase 머지는 대조하지 못한다. 결과: %s</p>"
                   % ((" (%s 이후)" % _h(mg["since"])) if mg.get("since") else "",
                      ("<a href='#issues'>규칙 밖 접두 %s</a>" % ", ".join(_code(x + "/") for x in outside)) if outside else "규칙 밖 접두 없음"))
    if rules.get("ignore"):
        out.append("<p class='sub'>대조에서 뺀 이름: %s</p>" % ", ".join(_code(x) for x in rules["ignore"]))
    return "\n".join(out)


def _sec_versions(r, meta):
    from core.devdocs.render import evs
    out = ['<h2 id="versions">2. 버전·태그·릴리스 %s %s</h2>' % (_src("auto"), _src("guide"))]
    rp, v = r["releasePlease"], r["guide"]["versioning"]
    out.append("<h3>버전 산정 규칙</h3>")
    if rp:
        out.append("<p>%s 이 있다. 릴리스 PR 을 머지하면 아래 패키지의 버전과 태그가 정해진다. %s</p>" % (_code(rp["file"]), _src("auto")))
        out.append(_table(("경로", "컴포넌트", "release-type", "태그 형식", "현재 버전"),
                          [[_code(p["path"]), _h(p["component"]), _h(p["releaseType"] or "-"), _code(p["tagFormat"]), _code(p["version"])] for p in rp["packages"]]))
    else:
        out.append("<p class='sub'>release-please 설정이 없다. 규칙은 가이드 <code>versioning</code> 과 아래 배포 스크립트 머리 주석에서 읽는다.</p>")
    if v:
        if v.get("summary"):
            out.append("<p>%s %s</p>" % (_h(v["summary"]), _src("guide")))
        if v.get("rules"):
            out.append(_table(("조건", "결과"), [[_h(x.get("when")), _h(x.get("then"))] for x in v["rules"]]))
        if v.get("tagFormat"):
            out.append("<p>태그 형식 <code>%s</code></p>" % _h(v["tagFormat"]))
    elif not rp:
        out.append("<p>%s</p>" % _missing())
    for s in r["scripts"]:
        used = ", ".join("%s · %s" % (_h(u["job"]), _h(u["step"])) for u in s["usedBy"])
        out.append("<details open><summary><b>%s</b> <span class='sub'>머리 주석 사본 · 부르는 곳 %s</span></summary>%s</details>"
                   % (_h(s["path"]), used or "-", "<pre class='code'>%s</pre>" % _h(s["header"]) if s["header"] else _missing("머리 주석 없음")))
    if r["adrs"]:
        out.append("<h3>근거 결정</h3>" + _table(("ADR", "제목", "파일"),
                                               [[_code("ADR " + a["number"]), _h(a["title"]) if a["title"] else _missing("파일 없음"), _code(a["file"])] for a in r["adrs"]]))
    out.append("<h3>서비스별 릴리스 태그 %s</h3>" % _src("auto"))
    tags = r["tags"]
    if tags is None:
        out.append("<p>%s</p>" % _missing("git 태그를 읽지 못했다"))
    elif not tags:
        out.append("<p>%s</p>" % _missing("semver 태그 없음"))
    else:
        # 배포마다 바뀌는 값이라 "최신" 이라 쓰지 않고 이 문서를 만든 날을 기준일로 밝힌다. 지금 상태는 Release 링크가 원본이다 (요청자 2026-11-17)
        web = r.get("web")
        base = (meta.get("generatedAt") or "")[:10] or "-"

        def rel_link(text, path):
            return "<a href='%s' target='_blank' rel='noopener'>%s ↗</a>" % (_h("%s/%s" % (web["url"], path)), text) if web else text

        out.append("<p class='sub'><b>%s 기준</b> (이 문서를 만든 날). 태그 <code>&lt;이름&gt;-v&lt;semver&gt;</code> 를 이름으로 묶었고 마지막 태그는 semver 순이다. "
                   "build 를 돌린 저장소의 로컬 태그를 읽으므로 <code>git fetch --tags</code> 를 하지 않았으면 빠진 태그가 있을 수 있다. "
                   "지금 상태는 이름을 눌러 GitHub Releases 에서 본다.</p>" % _h(base))
        out.append(_table(("이름", "마지막 태그 (%s 기준)" % base, "태그 수 (%s 기준)" % base, "첫 태그"),
                          [[rel_link(_h(t["name"]), "releases?q=%s-v&expanded=true" % t["name"]),
                            rel_link(_code(t["latest"]), "releases/tag/%s" % t["latest"]), str(t["count"]),
                            "%s <span class='sub'>%s</span>" % (_code(t["first"]), _h(t["firstDate"]))]
                           for t in tags]))
    if r["buildTags"] or r["imageBase"]:
        out.append("<h3>이미지 태그</h3>")
        if r["imageBase"]:
            out.append("<p>이미지 기준 주소 <code>%s</code> = %s</p>" % (_h(r["imageBase"]["key"]), _code(r["imageBase"]["value"])))
        for b in r["buildTags"]:
            out.append("<p>%s · %s: <code>%s</code> %s</p>" % (_h(b["job"]), _h(b["step"]), _h(b["tags"]), evs(b["evidence"])))
    return "\n".join(out)


def _trigger_text(t):
    parts = [t["event"]]
    for k in ("branches", "tags", "types", "workflows", "paths"):
        if t.get(k):
            parts.append("%s: %s" % (k, ", ".join(t[k])))
    if t.get("inputs"):
        parts.append("입력: " + ", ".join("%s%s" % (i["name"], (" (%s)" % "·".join(i["options"])) if i["options"] else "") for i in t["inputs"]))
    return " · ".join(parts)


def _perm_text(p):
    if p is None:
        return "-"
    if isinstance(p, dict):
        return ", ".join("%s: %s" % kv for kv in p.items())
    return str(p)


def _sec_pipeline(r):
    from core.devdocs.render import evs
    out = ['<h2 id="pipeline">3. CI/CD 파이프라인 %s</h2>' % _src("auto"),
           '<p class="lead"><code>.github/workflows/</code> 의 워크플로다. secret 은 이름만 싣고 값과 secret 을 담은 <code>env</code> 값은 싣지 않는다. '
           '점선 step 은 조건(<code>if</code>)이 붙은 step 이다.</p>']
    rows = [["<a href='#%s'>%s</a>" % (_h(_wf_anchor(w["file"])), _h(w["name"])), _code(w["file"]),
             "<br>".join(_h(_trigger_text(t)) for t in w["triggers"]) or "-", str(len(w["jobs"])),
             ", ".join(_code(s) for s in w["secrets"]) or "-", "<span class='badge ck-yes'>배포</span>" if w["deploys"] else ""] for w in r["workflows"]]
    out.append(_table(("워크플로", "파일", "트리거", "job", "secret 이름", ""), rows))
    for w in sorted(r["workflows"], key=lambda w: not w["deploys"]):
        out.append('<details class="item" id="%s"%s><summary><span class="name">%s</span><span class="sub mono">%s</span></summary><div class="body">'
                   % (_h(_wf_anchor(w["file"])), " open" if w["deploys"] else "", _h(w["name"]), _h(w["file"])))
        if w.get("error"):
            out.append('<p class="note fail">%s</p>' % _h(w["error"]))
        if w["deploys"]:
            out.append(_diagram(rel_mod.mermaid_pipeline(w), "%s 파이프라인" % w["name"]))
        if w["env"]:
            out.append("<h4>워크플로 env</h4>" + _table(("키", "값"), [[_code(k), _missing("secret") if v.get("masked") else _code(v.get("value"))]
                                                                 for k, v in w["env"].items()]))
        if w.get("permissions"):
            out.append("<p>권한 %s</p>" % _h(_perm_text(w["permissions"])))
        for j in w["jobs"]:
            meta = []
            if j["needs"]:
                meta.append("needs %s" % ", ".join(_code(n) for n in j["needs"]))
            if j["if"]:
                meta.append("조건 %s" % _code(j["if"]))
            if j["environment"]:
                meta.append("environment %s" % _code(j["environment"]))
            if j["concurrency"]:
                meta.append("concurrency %s%s" % (_code(j["concurrency"]["group"]), " (진행 중 취소)" if str(j["concurrency"]["cancelInProgress"]) == "true" else ""))
            if j["matrix"]:
                meta.append("matrix %s" % ", ".join("%s=%s" % (_h(k), _code(v)) for k, v in j["matrix"].items()))
            if j["permissions"]:
                meta.append("권한 %s" % _h(_perm_text(j["permissions"])))
            out.append("<h4>job <code>%s</code> · %s %s</h4><p class='sub'>%s</p>" % (_h(j["id"]), _h(j["name"]), evs(j["evidence"]), " · ".join(meta) or "-"))
            if j["steps"]:
                srows = []
                for i, s in enumerate(j["steps"], 1):
                    act = _code(s["uses"]) if s["uses"] else ""
                    if s["run"]:
                        run = s["run"] if len(s["run"]) <= MAX_RUN else s["run"][:MAX_RUN] + "\n…"
                        act += "<details><summary class='sub'>run %d줄</summary><pre class='code'>%s</pre></details>" % (s["run"].count("\n") + 1, _h(run))
                    if s["with"]:
                        act += "<div class='sub'>%s</div>" % " · ".join("%s=%s" % (_h(k), _code(v if len(str(v)) <= 160 else str(v)[:160] + "…")) for k, v in s["with"].items())
                    srows.append([str(i), _h(s["name"]), _code(s["if"]) if s["if"] else "", act or "-", evs(s["evidence"])])
                out.append(_table(("#", "step", "조건", "동작", "근거"), srows))
        out.append("</div></details>")
    return "\n".join(out)


def _res_cell(m):
    k = m["kind"]
    bits = []
    if k in ("Deployment", "StatefulSet", "DaemonSet", "CronJob", "Job"):
        if m.get("replicas") is not None:
            bits.append("replicas %s" % _h(m["replicas"]))
        if m.get("strategy"):
            bits.append(_h(m["strategy"]))
        if m.get("schedule"):
            bits.append("schedule <code>%s</code>" % _h(m["schedule"]))
        if m.get("ports"):
            bits.append("포트 %s" % _h(",".join(m["ports"])))
        if m.get("imageRepo"):
            bits.append("이미지 <code>%s</code>%s" % (_h(m["imageRepo"]), (":<code>%s</code>" % _h(m["imageTag"])) if m.get("imageTag") else ""))
        if m.get("nodeSelector"):
            bits.append("노드 <code>%s</code>" % _h(m["nodeSelector"]))
        if m.get("readiness") or m.get("liveness"):
            bits.append("probe %s / %s" % (_code(m.get("readiness")), _code(m.get("liveness"))))
        if m.get("serviceAccount"):
            bits.append("SA <code>%s</code>" % _h(m["serviceAccount"]))
        if m.get("resources"):
            bits.append("자원 %s" % _h("; ".join("%s %s" % (a, ",".join("%s=%s" % kv for kv in b.items())) for a, b in m["resources"].items())))
        bits.append("env %d개" % m.get("envCount", 0))
    elif k == "Service":
        bits.append("%s %s" % (_h(m.get("type")), _h(", ".join(m.get("ports") or []))))
    elif k == "Ingress":
        bits.append("호스트 %s%s" % (", ".join(_code(x) for x in m.get("hosts") or []) or "-", " · TLS" if m.get("tls") else ""))
    else:
        bits.append("용량 %s %s" % (_h(m.get("storage") or "-"), _h(",".join(m.get("accessModes") or []))))
    return " · ".join(bits)


def _sec_targets(r):
    from core.devdocs.render import evs
    out = ['<h2 id="targets">4. 배포 대상 %s</h2>' % _src("auto"),
           '<p class="lead"><code>deploy/</code> 아래 매니페스트를 서비스 × 환경으로 묶었다. 환경 변수 값·Vault 키는 '
           '<a href="../config/index.html">환경설정 명세서</a>, CronJob 주기와 Job 내용은 <a href="../batch/index.html">배치 작업 명세서</a>에 있다. '
           '매니페스트의 이미지 태그는 자리표시이고 배포 때 워크플로가 이번 태그로 바꾼다.</p>']
    for d in r["dockerfiles"]:
        out.append("<p>이미지 빌드 %s: <code>FROM %s</code>%s%s</p>" % (_code(d["file"]), _h(", ".join(d["from"])),
                                                                 (" · ARG %s" % ", ".join(_code(a) for a in d["args"])) if d["args"] else "",
                                                                 (" · ENTRYPOINT <code>%s</code>" % _h(d["entrypoint"])) if d["entrypoint"] else ""))
    envs = r["envs"] or sorted({m["env"] for m in r["manifests"]})
    by = {}
    for m in r["manifests"]:
        by.setdefault(m["service"], {}).setdefault(m["env"], []).append(m)
    svcs = sorted(set(r["apps"]) | set(by))
    rows = []
    for s in svcs:
        cells = []
        for e in envs:
            ms = by.get(s, {}).get(e) or []
            if not ms:
                cells.append('<span class="badge v-WARN">없음</span>' if s in r["apps"] else "-")
                continue
            cnt = {}
            for m in ms:
                cnt[m["kind"]] = cnt.get(m["kind"], 0) + 1
            cells.append(", ".join("%s%s" % (_h(k), (" ×%d" % c) if c > 1 else "") for k, c in sorted(cnt.items(), key=lambda kv: KIND_ORDER.index(kv[0]) if kv[0] in KIND_ORDER else 99)))
        rows.append(["<a href='#%s'>%s</a>" % (_h(_svc_anchor(s)), _h(s)), _code(r["ports"].get(s))] + cells)
    out.append(_table(["서비스", "server.port"] + envs, rows))
    for s in svcs:
        if s not in by:
            continue
        out.append('<details class="item" id="%s"><summary><span class="name">%s</span><span class="sub">매니페스트 %d건</span></summary><div class="body">'
                   % (_h(_svc_anchor(s)), _h(s), sum(len(x) for x in by[s].values())))
        rows = []
        for e in envs + sorted(set(by[s]) - set(envs)):
            for m in sorted(by[s].get(e) or [], key=lambda m: (KIND_ORDER.index(m["kind"]) if m["kind"] in KIND_ORDER else 99, m["name"] or "")):
                rows.append([_h(e), _h(m["kind"]), _code(m["name"]), _res_cell(m), evs(m["evidence"])])
        out.append(_table(("환경", "종류", "이름", "내용", "근거"), rows))
        out.append("</div></details>")
    return "\n".join(out)


def _sec_approval(r):
    from core.devdocs.render import evs
    g = r["guide"]
    out = ['<h2 id="approval">5. 승인·롤백 %s %s</h2>' % (_src("auto"), _src("guide"))]
    out.append("<h3>승인 절차 %s</h3>" % _src("guide"))
    if g["approval"]:
        out.append(_table(("환경", "누가", "어떻게", "비고"), [[_code(a.get("env")), _text(a.get("who")), _text(a.get("how")), _h(a.get("notes") or "")]
                                                         for a in g["approval"]]))
    else:
        out.append("<p>%s</p>" % _missing())
    out.append("<h3>워크플로가 거는 승인 장치 %s</h3>" % _src("auto"))
    rows = [["배포 계정 목록", "%s <code>%s</code>" % (_h(d["workflow"]), _h(d["key"])), ", ".join(_code(a) for a in d["accounts"]), ""] for d in r["deployers"]]
    rows += [["계정 검사 step", "%s · %s" % (_h(x["job"]), _h(x["step"])), _code(x["if"]), evs(x["evidence"])] for x in r["guards"]]
    rows += [["Environment", "%s · %s" % (_h(x["workflow"]), _h(x["job"])), _code(x["expr"]), evs(x["evidence"])] for x in r["environments"]]
    out.append(_table(("장치", "위치", "값·조건", "근거"), rows) if rows else "<p>%s</p>" % _missing("없음"))
    out.append("<h3>롤백</h3>")
    rows = [["자동", "%s · %s" % (_h(x["job"]), _h(x["step"])), _code(x["if"]) if x["if"] else "항상", evs(x["evidence"])] for x in r["rollbacks"]]
    if rows:
        out.append(_table(("구분", "step", "조건", "근거"), rows))
    rb = g["rollback"]
    if rb.get("auto"):
        out.append("<p><b>자동 롤백</b> %s %s</p>" % (_h(rb["auto"]), _src("guide")))
    if rb.get("manual"):
        out.append("<p><b>수동 롤백</b> %s</p><ol>%s</ol>" % (_src("guide"), "".join("<li>%s</li>" % _h(x) for x in rb["manual"])))
    if not rb.get("manual"):
        out.append("<p><b>수동 롤백</b> %s</p>" % _missing())
    out.append("<h3>첫 배포 전 사람 작업</h3>")
    if r["humanWork"]:
        out.append("<p class='sub'>원본은 <code>deploy/README.md</code> 다. 이 문서는 절 제목만 싣는다.</p><ul>%s</ul>"
                   % "".join("<li>%s %s</li>" % (("<a href='%s' target='_blank' rel='noopener'>%s ↗</a>" % (_h(x["link"]), _h(x["title"]))) if x.get("link") else _h(x["title"]),
                                                  evs(x["evidence"])) for x in r["humanWork"]))
    else:
        out.append("<p>%s</p>" % _missing("deploy/README.md 에 사람 작업 절이 없다"))
    if g.get("notes"):
        out.append("<p class='note'>%s</p>" % _h(g["notes"]))
    return "\n".join(out)


def _sec_issues(r):
    out = ['<h2 id="issues">6. 판정 항목</h2>']
    if not r["issues"]:
        out.append("<p>없음</p>")
        return "\n".join(out)
    rows = [['<span class="badge v-WARN">경고</span>', _h(ISSUE_LABEL.get(i["kind"], i["kind"])), _code(i["target"]), _h(i["detail"])] for i in r["issues"]]
    out.append(_table(("판정", "항목", "대상", "내용"), rows))
    return "\n".join(out)


def release_page(meta, md):
    from core.devdocs.render import page
    r = md.get("release") or {}
    toc = [("branches", "1. 브랜치·환경 매핑"), ("versions", "2. 버전·태그·릴리스"), ("pipeline", "3. CI/CD 파이프라인"),
           ("targets", "4. 배포 대상"), ("approval", "5. 승인·롤백"), ("issues", "6. 판정 항목")]
    gm = r.get("guideMeta") or {}
    head = ['<h1>형상관리 및 배포 명세서</h1>',
            '<p class="lead">%s 은 워크플로·배포 매니페스트·git 태그·머지 기록에서 자동으로 읽은 값이고, %s 은 <code>release/release-guides.json</code> 에 사람이 적은 값이다. '
            '브랜치 보호·Environment 승인자 같은 GitHub 설정과 클러스터의 실제 상태는 읽지 않는다.</p>' % (_src("auto"), _src("guide")),
            "<p class='sub'>가이드 상태: %s · 검토 %s · 갱신 %s</p>" % (_h(gm.get("status") or "미기재"), _h(gm.get("reviewedBy") or "미검토"), _h(gm.get("updatedAt") or "-"))]
    if not r.get("present"):
        body = "\n".join(head + ["<p>%s</p>" % _missing("워크플로·매니페스트·가이드를 찾지 못했다")])
    else:
        body = "\n".join(head + [_sec_branches(r), _sec_versions(r, meta), _sec_pipeline(r), _sec_targets(r), _sec_approval(r), _sec_issues(r)])
    manifest = {"kind": "release", "digest": md["digests"]["release"], "items": rel_mod.signature(r) if r.get("present") else {}}
    return page(meta, "release", "형상관리 및 배포 명세서", body, manifest=manifest, scripts=("mermaid.min.js", "release.js"), toc=toc)
