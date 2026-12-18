"""테이블명세서의 스키마 변경 이력 영역 (스펙 0061).

기본 화면은 날짜·유형·대상·요약·검증 상태 한 줄이다. 펼치면 변경 전후(바뀐 항목만), 근거 커밋, DDL, 영향 후보가 나온다.
긴 SQL 은 접힌 개발자 상세에만 둔다. 테이블별 목록은 펼칠 때 그린다(data-lazy) — 이벤트가 천 건이 넘어도 첫 화면이 가볍다.
"""

from core.devdocs.render import anchor, h
from core.devdocs.schema_history import FIELD_LABEL, LABEL, action_of, summary

ACTION_LABEL = {"add": "추가", "modify": "수정", "drop": "삭제", "baseline": "기준선"}
SHOW_FIELDS = ("type", "nullable", "default", "onUpdate", "autoIncrement", "logical", "description")


def ev_anchor(e):
    return "ev-" + e["id"]


def _date(e):
    return ((e.get("commit") or {}).get("at") or "")[:10]


def _status(e):
    """검증 상태 — 스키마 판본 비교와 DB 적용은 따로다. DB 적용은 읽을 수 없어 늘 미확인이다."""
    src = e.get("source")
    if src == "worktree":
        main = '<span class="badge v-WARN">미커밋</span>'
    elif src == "baseline":
        main = '<span class="badge">기준선</span>'
    elif src == "snapshot":
        main = '<span class="badge v-PASS">스냅샷 비교</span>'
    else:
        main = '<span class="badge v-PASS" title="커밋된 두 판본의 schema.sql 을 비교했다">Git 확인</span>'
    if e.get("reachable") is False:
        main += ' <span class="badge v-WARN" title="지금 HEAD 의 이력에 이 커밋이 없다">현재 이력에 없음</span>'
    return main


def _risk(e):
    if not e.get("risk"):
        return ""
    return ' <span class="badge v-WARN" title="데이터 영향은 확인하지 않았다">위험 후보</span>'


def row(e, with_table=False):
    """한 줄 요약 — 목록의 summary."""
    tgt = e.get("target") or ""
    text = summary(e)
    if tgt and text.startswith(tgt + " "):   # 대상은 앞 칸에 굵게 보인다 — 요약에서 되풀이하지 않는다
        text = text[len(tgt) + 1:]
    return ('<span class="sh-date">%s</span><span class="badge sh-t-%s">%s</span>%s<span class="mono sh-tgt">%s</span>'
            '<span class="sh-sum">%s</span><span class="sh-st">%s%s</span>'
            % (h(_date(e) or "-"), action_of(e), h(LABEL.get(e["type"], e["type"])),
               ('<span class="mono">%s</span>' % h(e["table"])) if with_table else "",
               h(tgt), h(text), _status(e), _risk(e)))


def _attrs(e):
    commit = e.get("commit") or {}
    search = " ".join(filter(None, [e["table"], e.get("target"), e.get("renameFrom"), summary(e), commit.get("sha")] +
                         [i["sha"] for i in commit.get("introduced") or []] + [d["migration"] for d in e.get("ddl") or [] if d.get("role", "apply") == "apply"]))
    return 'data-sh-row data-date="%s" data-action="%s" data-type="%s" data-search="%s"' % (
        h(_date(e)), action_of(e), h(e["type"]), h(search.lower()))


def _compare(e):
    """변경 전후 — 바뀐 항목만 강조하고, 같은 값은 반복하지 않는다."""
    ch = e.get("changes") or []
    b, a = e.get("before"), e.get("after")
    rows = []
    if ch:
        for c in ch:
            if c["field"] == "unique" and not c["before"] and not c["after"]:
                continue   # 일반 인덱스의 UNIQUE N → 없음 은 바뀐 것이 아니다
            rows.append("<tr class=chg><th>%s</th><td class=mono>%s</td><td class=mono>%s</td></tr>"
                        % (h(FIELD_LABEL.get(c["field"], c["field"])), h(_v(c["before"])), h(_v(c["after"]))))
    elif a and not b:
        for k in SHOW_FIELDS + ("columns", "unique", "refTable", "refColumns", "primaryKey"):
            if k in a and a[k] not in (None, False, [], ""):
                rows.append("<tr class=chg><th>%s</th><td class=sub>없음</td><td class=mono>%s</td></tr>" % (h(FIELD_LABEL.get(k, k)), h(_v(a[k]))))
    elif b and not a:
        for k in SHOW_FIELDS + ("columns", "unique", "refTable", "refColumns", "primaryKey"):
            if k in b and b[k] not in (None, False, [], ""):
                rows.append("<tr class=chg><th>%s</th><td class=mono>%s</td><td class=sub>없음</td></tr>" % (h(FIELD_LABEL.get(k, k)), h(_v(b[k]))))
    if not rows:
        return '<p class="sub">비교할 값이 없다.</p>'
    same = ""
    if e.get("targetKind") == "column" and b and a and ch:
        keep = [k for k in ("type", "nullable") if b.get(k) == a.get(k)]
        if keep:
            same = '<p class="sub">그대로인 값: %s</p>' % h(" · ".join("%s %s" % (FIELD_LABEL[k], _v(a[k])) for k in keep))
    return ('<table class="grid sh-cmp"><thead><tr><th>항목</th><th>변경 전</th><th>변경 후</th></tr></thead><tbody>%s</tbody></table>%s'
            % ("".join(rows), same))


def _v(x):
    if x is None or x == "":
        return "없음"
    if isinstance(x, bool):
        return "Y" if x else "N"
    if isinstance(x, list):
        return ", ".join(map(str, x)) or "없음"
    return str(x)


def detail(e, md, related):
    commit = e.get("commit") or {}
    v = e.get("verify") or {}
    out = [_compare(e)]
    notes = []
    if e["type"] == "TABLE_CREATED":
        notes.append("이 저장소의 schema.sql 에 정의가 처음 나타난 커밋이다. 실제 DB 에 테이블을 만든 날짜가 아니다.")
    if e["type"] == "BASELINE":
        notes.append("현재 구조를 기준선으로 등록했다. 이전 변경 이력은 확인되지 않았다.")
    if e.get("renameFrom"):
        notes.append("이름 변경: %s → %s (DDL 의 이름 변경 문장으로 확정)" % (e["renameFrom"], e["target"]))
    if e.get("renameCandidate"):
        notes.append("같은 변경에서 %s 컬럼이 삭제됐고 타입이 같다. 이름 변경일 수 있지만 근거 DDL 이 없어 삭제+추가로 둔다." % e["renameCandidate"])
    if e.get("risk"):
        notes.append("위험 후보: %s. 실제 데이터 영향은 확인하지 않았다." % ", ".join(e["risk"]))
    if notes:
        out.append('<ul class="sh-notes">%s</ul>' % "".join("<li>%s</li>" % h(n) for n in notes))
    out.append('<p class="sub">검증: %s · %s · DB 적용 미확인</p>' % (
        {"CONFIRMED": "Git 판본 비교로 확인", "UNCOMMITTED": "커밋 전 작업 트리", "BASELINE": "기준선"}.get(v.get("schema"), v.get("schema") or "-"),
        "같은 변경의 DDL %s" % ", ".join(d["migration"] for d in e["ddl"] if d.get("role", "apply") == "apply")
        if v.get("migration") == "LINKED" else "같은 변경에 적용 DDL 없음"))
    if commit.get("sha"):
        intro = commit.get("introduced") or []
        out.append('<p>근거 커밋 <code>%s</code> %s · %s%s</p>' % (
            h(commit["sha"]), h((commit.get("at") or "")[:16].replace("T", " ")), h(commit.get("subject")),
            ("<br><span class=sub>머지가 들여온 커밋: %s</span>" % h(", ".join("%s %s" % (i["sha"], i["subject"][:60]) for i in intro))) if intro else ""))
    imp = _impact(e, md)
    if imp:
        out.append('<p class="sh-imp">영향 후보 (코드에서 확인한 연결): %s</p>' % imp)
    if related:
        out.append('<p class="sub">같은 커밋의 다른 변경: %s</p>' % ", ".join(
            '<a href="#%s">%s %s</a>' % (ev_anchor(r), h(LABEL.get(r["type"], r["type"])), h(r.get("target") or ""))
            for r in related[:5]) + (" 외 %d건" % (len(related) - 5) if len(related) > 5 else ""))
    dev = []
    for d in e.get("ddl") or []:
        dev.append("<li><code>%s</code> %s<pre class=mono-wrap>%s</pre></li>" % (
            h(d["file"]), {"undo": '<span class="badge">되돌리기</span>', "check": '<span class="badge">확인용</span>'}.get(d.get("role"), ""), h(d["sql"])))
    if dev:
        out.append('<details class="ref"><summary>개발자 상세 — DDL 원문</summary><ul>%s</ul></details>' % "".join(dev))
    return "".join(out)


def _impact(e, md):
    t = next((x for x in md["tables"] if x["name"] == e["table"] and x["service"] == e["service"]), None)
    if not t:
        return ""
    parts = []
    if t.get("apis"):
        parts.append("API %d개" % len(t["apis"]))
    seqs = [s for s in md.get("sequences") or [] if e["table"] in ((s.get("refs") or {}).get("tables") or [])]
    if seqs:
        parts.append("시퀀스 %d개" % len(seqs))
    refs = ((md.get("_schemaView") or {}).get("colRefs") or {}).get("%s/%s" % (e["service"], e["table"]), {}).get(e.get("target") or "")
    if refs:
        parts.append("이 컬럼을 쓰는 Mapper %s" % ", ".join(r.split("/")[-1] for r in refs[:4]))
    return h(" · ".join(parts))


def events_list(events, md, empty, with_table=False, page_size=10, containers=None):
    """이벤트 목록 + 필터. 같은 컴포넌트를 전체 목록과 테이블별 목록이 함께 쓴다."""
    if not events:
        return '<p class="sub sh-empty">%s</p>' % h(empty)
    by_commit = {}
    for e in events:
        by_commit.setdefault(((e.get("commit") or {}).get("sha"), e["tableId"]), []).append(e)
    types = sorted({e["type"] for e in events}, key=lambda t: list(LABEL).index(t) if t in LABEL else 99)
    ctl = ('<div class="sh-ctl">'
           '<input type="search" data-sh-q placeholder="컬럼·요약·커밋·Migration 검색" aria-label="이력 검색">'
           '<select data-sh-type aria-label="변경 유형"><option value="">유형 전체</option>%s</select>'
           '<select data-sh-action aria-label="변경 구분"><option value="">추가·수정·삭제</option>%s</select>'
           '<label>기간 <input type="date" data-sh-from aria-label="시작일"></label><label>~ <input type="date" data-sh-to aria-label="종료일"></label>'
           '<select data-sh-sort aria-label="정렬"><option value="new">최신순</option><option value="old">과거순</option></select>'
           '<span class="sub" data-sh-count></span></div>'
           % ("".join('<option value="%s">%s</option>' % (t, h(LABEL.get(t, t))) for t in types),
              "".join('<option value="%s">%s</option>' % (k, v) for k, v in ACTION_LABEL.items() if any(action_of(e) == k for e in events))))
    items = []
    for i, e in enumerate(events):
        rel = [r for r in by_commit[((e.get("commit") or {}).get("sha"), e["tableId"])] if r is not e]
        if with_table:
            items.append('<div class="sh-row" %s data-i="%d"><a class="sh-link" href="#%s" data-sh-goto="%s" data-sh-table="%s">%s</a></div>'
                         % (_attrs(e), i, ev_anchor(e), ev_anchor(e), (containers or {}).get(e["tableId"]) or anchor("t", e["table"]), row(e, True)))
        else:
            items.append('<details class="sh-ev" id="%s" %s data-i="%d"><summary>%s</summary><div class="body">%s</div></details>'
                         % (ev_anchor(e), _attrs(e), i, row(e), detail(e, md, rel)))
    return '<div class="sh" data-sh data-size="%d">%s<div class="sh-items">%s</div><nav class="sh-pager" data-sh-pager></nav></div>' % (
        page_size, ctl, "".join(items))


def commits_list(allev, containers, md):
    """전체 목록은 커밋 단위로 접는다 — 한 커밋이 테이블 수십 개를 바꿔도 한 줄이다. 테이블을 누르면 그 테이블의 이력을 그 커밋으로 걸러 연다."""
    groups = {}
    for e in allev:
        c = e.get("commit") or {}
        groups.setdefault(c.get("sha") or e.get("source"), []).append(e)
    items = []
    for i, (sha, es) in enumerate(sorted(groups.items(), key=lambda kv: (kv[1][0].get("commit") or {}).get("at") or "", reverse=True)):
        c = es[0].get("commit") or {}
        acts = {}
        for e in es:
            acts[action_of(e)] = acts.get(action_of(e), 0) + 1
        tabs = {}
        for e in es:
            tabs.setdefault((e["tableId"], e["service"], e["table"]), []).append(e)
        migs = sorted({d["migration"] for e in es for d in e.get("ddl") or [] if d.get("role", "apply") == "apply"})
        search = " ".join([sha or "", c.get("subject") or ""] + [i2["sha"] for i2 in c.get("introduced") or []] +
                          [k[2] for k in tabs] + migs + [e.get("target") or "" for e in es]).lower()
        links = " ".join('<a href="#" data-sh-goto="" data-sh-commit="%s" data-sh-table="%s">%s <span class="sub">%d</span></a>'
                         % (h(sha or ""), containers.get(k[0]) or anchor("t", k[2]), h(k[2]), len(v)) for k, v in sorted(tabs.items(), key=lambda kv: kv[0][2]))
        items.append('<details class="sh-ev" data-sh-row data-i="%d" data-date="%s" data-search="%s"><summary>'
                     '<span class="sh-date">%s</span><code>%s</code><span class="sh-sum">%s</span>'
                     '<span class="sh-st"><span class="sub">테이블 %d · %s</span> %s</span></summary><div class="body">'
                     '<p class="sh-tabs">%s</p>%s%s</div></details>'
                     % (i, h(_date(es[0])), h(search), h(_date(es[0]) or "-"), h(sha or "-"), h((c.get("subject") or "")[:120]),
                        len(tabs), h(" · ".join("%s %d" % (ACTION_LABEL[k], n) for k, n in sorted(acts.items()))), _status(es[0]),
                        links, ('<p class="sub">DDL·Migration: %s</p>' % h(", ".join(migs))) if migs else "",
                        ('<p class="sub">머지가 들여온 커밋: %s</p>' % h(", ".join(x["sha"] for x in c.get("introduced") or [])))
                        if c.get("introduced") else ""))
    ctl = ('<div class="sh-ctl"><input type="search" data-sh-q placeholder="커밋·테이블·컬럼·Migration 검색" aria-label="이력 검색">'
           '<label>기간 <input type="date" data-sh-from aria-label="시작일"></label><label>~ <input type="date" data-sh-to aria-label="종료일"></label>'
           '<select data-sh-sort aria-label="정렬"><option value="new">최신순</option><option value="old">과거순</option></select>'
           '<span class="sub" data-sh-count></span></div>')
    return '<div class="sh" data-sh data-size="15">%s<div class="sh-items">%s</div><nav class="sh-pager" data-sh-pager></nav></div>' % (ctl, "".join(items))


def table_section(md, t):
    sv = md.get("_schemaView")
    if not sv:
        return ""
    key = "%s/%s" % (t["service"], t["name"])
    tid = (sv.get("ids") or {}).get(key)
    events = (sv.get("byTable") or {}).get(tid, []) if tid else []
    pend = (sv.get("pending") or {}).get(key, [])
    if sv.get("baselineOnly") and events:
        empty_note = "현재 구조를 기준선으로 등록했습니다. 이전 변경 이력은 확인되지 않았습니다."
    else:
        empty_note = "기록된 스키마 변경 이력이 없습니다."
    last = _date(events[0]) if events else ""
    head = "변경 이력 %d건%s%s" % (len(events), (" · 최근 %s" % last) if last else "", " · 미커밋 %d건" % len(pend) if pend else "")
    body = []
    if pend:
        body.append('<div class="note warn">커밋되지 않은 구조 차이 %d건이 있다. 커밋되면 이력에 기록된다: %s</div>'
                    % (len(pend), h(" · ".join("%s %s" % (LABEL.get(e["type"], e["type"]), e.get("target") or "") for e in pend[:6]))))
    if sv.get("baselineOnly") and events:
        body.append('<p class="sub">%s</p>' % h(empty_note))
    body.append(events_list(events, md, empty_note))
    return ('<details class="ref sh-wrap" id="%s" data-lazy><summary>%s</summary><template><div class="body">%s</div></template></details>'
            % (anchor("sh", key), h(head), "".join(body)))


def overview(md):
    """페이지 위쪽 — 전체 최근 변경과 삭제된 테이블. 행을 누르면 그 테이블의 이벤트로 간다."""
    sv = md.get("_schemaView")
    if not sv:
        return ""
    allev = [e for es in sv["byTable"].values() for e in es]
    allev.sort(key=lambda e: ((e.get("commit") or {}).get("at") or "", e["table"]), reverse=True)
    pend = sum(len(v) for v in sv["pending"].values())
    src = ("Git 에 커밋된 schema.sql 판본을 차례로 비교해 복원했다(기준 %s). 문서를 다시 생성해도 이력은 늘지 않는다."
           % (sv.get("lastCommit") or "")[:8]) if sv.get("git") else "Git 이력이 없어 실행 때마다 저장한 스냅샷끼리 비교한다."
    parts = ['<section class="dash sh-top"><h2>스키마 변경 이력</h2>',
             '<p class="sub">테이블 정의(컬럼·키·인덱스·설명)의 변경 이력이다. 데이터 변경과 문서 생성 이력과는 다르다. %s '
             'DB 에 실제로 적용됐는지는 읽을 수 없어 모두 미확인이다. 저장 위치: <code>history/schema/</code></p>' % h(src)]
    if sv.get("note"):
        parts.append('<div class="note warn">%s</div>' % h(sv["note"]))
    if pend:
        parts.append('<div class="note warn">커밋되지 않은 구조 차이 %d건 — 커밋된 뒤 다음 생성에서 기록된다.</div>' % pend)
    containers = {d["tableId"]: anchor("td", d["key"]) for d in sv["dropped"]}
    ncommit = len({(e.get("commit") or {}).get("sha") for e in allev})
    parts.append('<details class="ref" data-lazy><summary>커밋별 변경 %d건 · 이벤트 %d건 · 테이블 %d개 (검색·기간)</summary><template><div class="body">%s</div></template></details>'
                 % (ncommit, len(allev), len(sv["byTable"]), commits_list(allev, containers, md)))
    if sv["dropped"]:
        rows = []
        for d in sv["dropped"]:
            es = sv["byTable"].get(d["tableId"], [])
            rows.append('<details class="item sh-dropped" id="%s"><summary><span class="name mono">%s</span><span class="badge">%s</span>'
                        '<span class="sub">삭제 %s · 이력 %d건</span></summary><div class="body">%s</div></details>'
                        % (anchor("td", d["key"]), h(d["name"]), h(d["service"]), h(_date(es[0]) if es else "-"), len(es),
                           '<details class="ref" data-lazy><summary>변경 이력</summary><template><div class="body">%s</div></template></details>'
                           % events_list(es, md, "기록된 스키마 변경 이력이 없습니다.")))
        parts.append('<details class="ref" id="sh-dropped"><summary>삭제된 테이블 %d개 — 이력은 보존한다</summary>%s</details>' % (len(rows), "".join(rows)))
    parts.append("</section>")
    return "".join(parts)
