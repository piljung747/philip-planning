"""보안 검사 보고서 HTML·실행 이력·포털 카드 요약 (스펙 0071, ADR 0082).

`security-check` 가 JSON·SARIF 와 함께 사람이 읽는 `security-report.html` 을 쓰고, 실행마다
`history/runs.jsonl` 에 한 줄을 더한다. dev-docs 포털이 있으면 개요 카드가 `portal_summary` 를 읽는다.

HTML 은 한 파일로 열린다: 스타일은 인라인이고 스크립트·외부 자원이 없다. 포털 없는 FE 저장소에서도
같은 파일이 단독으로 열린다. 코드 발췌는 싣지 않는다 — 엔진이 가린 발췌라도 화면에 둘 이유가 없다.
"""

import html
import json
from pathlib import Path

REPORT_HTML = "security-report.html"
HISTORY = "history/runs.jsonl"
SEV_ORDER = ["critical", "high", "medium", "low", "info"]
SEV_LABEL = {"critical": "치명", "high": "높음", "medium": "중간", "low": "낮음", "info": "정보"}
GATE_LABEL = {"fail": "FAIL", "warn": "WARN", "none": "-"}


def h(s):
    return html.escape("" if s is None else str(s), quote=True)


def changes(prev, cur):
    """이전 실행 대비 변화. 모드가 다르면 범위가 달라 비교하지 않는다 (None)."""
    if not prev or sorted(prev.get("modes") or []) != sorted(cur.get("modes") or []):
        return None
    before = {f.get("id"): f for f in prev.get("findings") or []}
    after = {f["id"]: f for f in cur.get("findings") or []}
    return {"previous_at": prev.get("generated_at"),
            "new": sorted(i for i in after if i not in before),
            "resolved": sorted(i for i in before if i not in after),
            "status_changed": [{"id": i, "from": before[i].get("status"), "to": after[i].get("status")}
                               for i in sorted(after) if i in before and before[i].get("status") != after[i].get("status")]}


def history_row(report, diff):
    c = report.get("counts") or {}
    return {"at": report.get("generated_at"), "revision": report.get("revision"), "modes": report.get("modes"),
            "verdict": report.get("verdict"), "exit": report.get("exit"),
            "fail": c.get("fail", 0), "warn": c.get("warn", 0), "total": c.get("total", 0),
            "by_severity": c.get("by_severity") or {},
            "new": None if diff is None else len(diff["new"]),
            "resolved": None if diff is None else len(diff["resolved"])}


def append_history(out_dir, row):
    f = Path(out_dir) / HISTORY
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def read_history(out_dir):
    f = Path(out_dir) / HISTORY
    rows = []
    if f.is_file():
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def portal_summary(out_dir):
    """dev-docs 개요 카드 재료. 보안 검사를 한 번도 돌리지 않았으면 None."""
    d = Path(out_dir)
    try:
        gate = json.loads((d / "security-gate-result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    c = gate.get("counts") or {}
    return {"verdict": gate.get("verdict"), "fail": c.get("fail", 0), "warn": c.get("warn", 0),
            "not_run": c.get("not_run", 0), "at": gate.get("generated_at"), "modes": gate.get("modes") or [],
            "html": (d / REPORT_HTML).is_file()}


CSS = """
:root{--bg:#fff;--fg:#1d1f23;--mute:#5d636e;--line:#d9dce1;--card:#f6f7f9;--fail:#b42318;--warn:#a15c07;--pass:#067647;--nr:#475467}
@media (prefers-color-scheme:dark){:root{--bg:#15171a;--fg:#e6e8eb;--mute:#a0a6b0;--line:#33373d;--card:#1e2125;--fail:#f97066;--warn:#fdb022;--pass:#47cd89;--nr:#98a2b3}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.55 system-ui,-apple-system,"Segoe UI","Malgun Gothic",sans-serif}
main{max-width:1280px;margin:0 auto;padding:24px 16px 48px}h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 10px}
.mute{color:var(--mute)}.mono{font-family:ui-monospace,Consolas,monospace;font-size:12.5px}a{color:inherit}
.verdict{display:inline-block;padding:2px 10px;border-radius:6px;font-weight:700;color:#fff}
.v-FAIL{background:var(--fail)}.v-WARN{background:var(--warn)}.v-PASS{background:var(--pass)}.v-NOT_RUN{background:var(--nr)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:10px}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px}.card b{font-size:20px;display:block}
.tablewrap{overflow-x:auto}table{border-collapse:collapse;width:100%}th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
th{background:var(--card);position:sticky;top:0}tr.g-fail td:first-child{border-left:3px solid var(--fail)}tr.g-warn td:first-child{border-left:3px solid var(--warn)}
th{white-space:nowrap}td.loc{word-break:break-all;min-width:180px;max-width:240px}td.w{min-width:200px}td.k{min-width:150px;word-break:break-word}td.n{white-space:nowrap}
details summary{cursor:pointer}ul{margin:4px 0;padding-left:20px}.nav{margin-bottom:16px}
"""


def _cards(report, gate):
    c = report.get("counts") or {}
    sev = c.get("by_severity") or {}
    st = c.get("by_status") or {}
    cards = ['<div class="card"><span class="mute">차단(FAIL)</span><b>%d</b></div>' % c.get("fail", 0),
             '<div class="card"><span class="mute">검토(WARN)</span><b>%d</b></div>' % c.get("warn", 0),
             '<div class="card"><span class="mute">미실행</span><b>%d</b></div>' % ((gate or {}).get("counts") or {}).get("not_run", 0)]
    sev_txt = " · ".join("%s %d" % (SEV_LABEL.get(k, k), sev[k]) for k in SEV_ORDER if sev.get(k)) or "없음"
    st_txt = " · ".join("%s %d" % (k, v) for k, v in sorted(st.items())) or "없음"
    cards.append('<div class="card"><span class="mute">심각도별</span><div>%s</div></div>' % h(sev_txt))
    cards.append('<div class="card"><span class="mute">확인 상태별</span><div>%s</div></div>' % h(st_txt))
    return '<div class="cards">%s</div>' % "".join(cards)


def _by_target(report):
    rows = ["<tr><td class=mono>%s</td><td>%s</td><td><span class=\"verdict v-%s\">%s</span></td><td>%d</td><td>%d</td></tr>"
            % (h(d), h(v.get("stack")), h(v.get("verdict")), h(v.get("verdict")), v.get("fail", 0), v.get("warn", 0))
            for d, v in sorted((report.get("by_target") or {}).items())]
    if not rows:
        return '<p class="mute">검사한 대상이 없다.</p>'
    return ('<div class="tablewrap"><table style="min-width:0"><thead><tr><th>대상</th><th>기술 스택</th><th>판정</th>'
            '<th>차단</th><th>검토</th></tr></thead><tbody>%s</tbody></table></div>' % "".join(rows))


def _status_cell(f):
    t = f.get("triage") or {}
    if not t:
        return h(f.get("status") or "미판정")
    return "%s<br><span class=mute>근거: %s · 확정 %s %s</span>" % (h(f.get("status")), h(t.get("basis")), h(t.get("by")), h(t.get("at")))


def _findings(report):
    order = {"fail": 0, "warn": 1, "none": 2}
    fs = sorted(report.get("findings") or [], key=lambda f: (order.get(f.get("gate"), 3),
                                                            SEV_ORDER.index(f["severity"]) if f.get("severity") in SEV_ORDER else 9,
                                                            f.get("file") or "", f.get("line") or 0))
    if not fs:
        return '<p class="mute">탐지가 없다.</p>'
    rows = []
    for f in fs:
        cat = f.get("category") or {}
        kind = " · ".join(x for x in (cat.get("cwe"), cat.get("owasp")) if x) or "-"
        loc = "%s:%s" % (f.get("file") or "-", f.get("line") or "-")
        rows.append(
            '<tr class="g-%s"><td class=n>%s</td><td class=n>%s</td><td class=k>%s<br><span class="mono mute">%s</span></td><td class=n>%s</td><td class=n>%s</td>'
            '<td class="mono loc">%s</td><td class=w>%s<br><span class=mute>%s</span></td><td class=w>%s</td><td class=w>%s</td><td class=n>%s</td>'
            '<td class="mono n">%s</td></tr>'
            % (h(f.get("gate")), h(GATE_LABEL.get(f.get("gate"), "-")), h(f.get("stack")), h(kind), h(f.get("rule")),
               h(SEV_LABEL.get(f.get("severity"), f.get("severity"))), h(", ".join(f.get("tools") or [])), h(loc),
               h(f.get("title")), h(f.get("cause") if f.get("cause") != f.get("title") else ""), _status_cell(f), h(f.get("recommendation") or "-"),
               h(f.get("verification") or "-"), h((f.get("id") or "")[:16])))
    return ('<div class="tablewrap"><table><thead><tr><th>판정</th><th>기술 스택</th><th>취약점 유형</th><th>심각도</th>'
            '<th>탐지 도구</th><th>파일:줄</th><th>원인</th><th>확인 상태와 근거</th><th>권장 수정</th>'
            '<th>수정·재검증 결과</th><th>지문</th></tr></thead><tbody>%s</tbody></table></div>' % "".join(rows))


def _not_run(report, gate):
    nr = [s for s in report.get("steps") or [] if s.get("status") == "not_run"]
    items = ["<li><b>%s</b> %s · <span class=mono>%s</span> — %s</li>" % (h(s.get("tool")), h(s.get("stack")), h(s.get("target")), h(s.get("detail")))
             for s in nr]
    items += ["<li>%s</li>" % h(e) for e in report.get("errors") or []]
    un = ["<li><span class=mono>%s</span> %s — %s</li>" % (h(u.get("dir")), h(u.get("kind")), h(u.get("reason")))
          for u in report.get("unsupported") or []]
    out = ['<h2 id="not-run">미실행 검사</h2>',
           ("<p>아래 검사는 돌지 않았다. 미실행은 통과가 아니다.</p><ul>%s</ul>" % "".join(items)) if items
           else '<p class="mute">요청한 검사가 모두 실행됐다.</p>',
           '<h2 id="unsupported">지원하지 않는 대상</h2>',
           ("<p>Spring Boot·Next.js 가 아니라 검사하지 않았다.</p><ul>%s</ul>" % "".join(un)) if un
           else '<p class="mute">없다.</p>']
    return "".join(out)


def _changes(report):
    d = report.get("changes")
    if d is None:
        return '<h2 id="changes">이전 실행 대비 변화</h2><p class="mute">비교할 이전 실행이 없거나 모드가 달라 비교하지 않았다.</p>'
    by_id = {f["id"]: f for f in report.get("findings") or []}

    def label(i):
        f = by_id.get(i)
        return "<li class=mono>%s %s</li>" % (h(i[:16]), h("%s:%s %s" % (f["file"], f["line"], f["rule"])) if f else "")

    parts = ['<h2 id="changes">이전 실행 대비 변화</h2><p>%s 실행과 비교: 새 탐지 <b>%d</b> · 해소 <b>%d</b> · 상태 변경 <b>%d</b></p>'
             % (h((d.get("previous_at") or "-").replace("T", " ")[:16]), len(d["new"]), len(d["resolved"]), len(d["status_changed"]))]
    if d["new"]:
        parts.append("<details><summary>새 탐지</summary><ul>%s</ul></details>" % "".join(label(i) for i in d["new"]))
    if d["resolved"]:
        parts.append("<details><summary>해소</summary><ul>%s</ul></details>" % "".join("<li class=mono>%s</li>" % h(i[:16]) for i in d["resolved"]))
    if d["status_changed"]:
        parts.append("<details><summary>상태 변경</summary><ul>%s</ul></details>" % "".join(
            "<li><span class=mono>%s</span> %s → %s</li>" % (h(x["id"][:16]), h(x["from"]), h(x["to"])) for x in d["status_changed"]))
    return "".join(parts)


def _verification(report):
    v = report.get("verification") or []
    if not v:
        return ""
    rows = "".join("<tr><td class=mono>%s</td><td class=mono>%s:%s</td><td>%s</td><td>%s</td></tr>"
                   % (h((x.get("id") or "")[:16]), h(x.get("file")), h(x.get("line")), h(x.get("rule")), h(x.get("result"))) for x in v)
    return ('<h2 id="verify">재검증</h2><p>해소 %d · 잔존 %d</p><div class="tablewrap"><table style="min-width:0"><thead><tr>'
            '<th>지문</th><th>파일:줄</th><th>규칙</th><th>결과</th></tr></thead><tbody>%s</tbody></table></div>'
            % (sum(x.get("result") == "해소" for x in v), sum(x.get("result") == "잔존" for x in v), rows))


def _history(rows):
    if not rows:
        return ""
    body = "".join("<tr><td>%s</td><td class=mono>%s</td><td>%s</td><td><span class=\"verdict v-%s\">%s</span></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                   % (h((r.get("at") or "-").replace("T", " ")[:16]), h(r.get("revision")), h(",".join(r.get("modes") or [])),
                      h(r.get("verdict")), h(r.get("verdict")), r.get("fail", 0), r.get("warn", 0),
                      "-" if r.get("new") is None else r["new"], "-" if r.get("resolved") is None else r["resolved"])
                   for r in reversed(rows[-20:]))
    return ('<h2 id="history">실행 이력</h2><p class="mute">최근 20회. 원본은 <span class=mono>%s</span> 이다.</p><div class="tablewrap">'
            '<table style="min-width:0"><thead><tr><th>시각</th><th>코드 버전</th><th>모드</th><th>판정</th><th>차단</th><th>검토</th>'
            '<th>새 탐지</th><th>해소</th></tr></thead><tbody>%s</tbody></table></div>' % (HISTORY, body))


def render(report, gate, history_rows, portal=False):
    verdict = report.get("verdict") or "NOT_RUN"
    nav = '<p class="nav"><a href="../index.html">← 개발 산출물 개요</a></p>' if portal else ""
    proposals = report.get("proposals")
    prop = ""
    if proposals:
        prop = ('<p class="mute">판정 제안 %d건이 있다(판정에는 쓰지 않는다). 형식 오류 %d건.</p>'
                % (proposals.get("items", 0), len(proposals.get("errors") or [])))
    body = [nav,
            '<h1>보안 검사 보고서</h1>',
            '<p class="mute">생성 %s · 코드 버전 <span class=mono>%s</span> · 모드 %s%s</p>'
            % (h((report.get("generated_at") or "-").replace("T", " ")[:19]), h(report.get("revision") or "-"),
               h(",".join(report.get("modes") or [])), (" · 기준 <span class=mono>%s</span>" % h(report["base"])) if report.get("base") else ""),
            '<h2 id="summary">판정 요약</h2><p><span class="verdict v-%s">%s</span> %s</p>'
            % (h(verdict), h(verdict), {"FAIL": "차단 정책 대상이나 사람이 확인됨으로 확정한 취약점이 있다.",
                                        "WARN": "차단 대상은 없고 검토가 필요한 탐지가 있다.",
                                        "PASS": "요청한 검사가 모두 수행됐고 차단·검토 대상이 없다.",
                                        "NOT_RUN": "필요한 검사가 돌지 않았다. 미실행은 통과가 아니다."}.get(verdict, "")),
            _cards(report, gate), prop,
            '<h2 id="targets">스택별 판정</h2>', _by_target(report),
            _not_run(report, gate),
            _changes(report),
            '<h2 id="findings">취약점</h2>',
            '<p class="mute">비밀정보는 원문을 싣지 않는다. 확정은 판정 대장(<span class=mono>triage.json</span>)에서 사람이 한다.</p>',
            _findings(report),
            _verification(report),
            _history(history_rows)]
    return """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>보안 검사 보고서</title>
<style>%s</style>
</head>
<body>
<main>
%s
</main>
</body>
</html>
""" % (CSS, "\n".join(x for x in body if x))
