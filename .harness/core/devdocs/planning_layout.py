"""화면 정의서의 `## 화면 배치` — 저해상도 와이어프레임의 구조 문법과 그리기 (스펙 0123 · ADR h0112).

화면마다 의도한 배치를 문서에 적고, 이 모듈은 적힌 구조만 그린다. 문장 속 낱말로 구조를 추측하지 않는다.
색·글꼴·장식은 정하지 않는다 — 흰색·회색·검은색과 단순한 선뿐이다. 검토용 번호는 서비스 화면의 요소와 다른 모양이다.

문법 (들여쓰기 2칸이 한 단계):

    ### 기본 · PC                     ← 변형: <상태 이름> · PC|모바일. `기본` 은 정상 상태다
    - 영역 머리띠 (가로 양끝)          ← 영역 <이름> (<배치 낱말>…). 이름은 명세용이라 화면에 그리지 않는다
      - 메뉴: 예약 현황* | 내 예약      ← * 는 현재 위치
      - 주버튼: 예약 만들기 (3)        ← 끝의 (번호) 는 검토용 번호다
    - 표: 이름 | 수용 인원 | 행동
      - 행: 회의실 A | 8명 | [수정] [사용 중지]   ← [글자] 는 그 칸의 버튼
      - 주버튼: 저장 중 (처리 중)       ← 끝의 (비활성)·(처리 중) 은 조작 가능 여부다. 칸 속은 `[수정 (비활성)]`
    ### 입력 오류 · PC · 부분           ← 부분: 바뀌는 영역만 그린 와이어프레임
    ### 제안 UI-11 · 모바일             ← UI 결정 제안의 시안. 화면 상태 표에 없어도 된다
    ### 설명
    3. 예약 만들기                     ← 번호. 이름 뒤 `: 요약` 은 선택이다
       - 동작: 예약 만들기 화면으로 간다  ← 항목 하나에 뜻 하나. 항목 이름은 NOTE_KEYS·NOTE_BASIS 중 하나
       - 근거: FN-001 기본 흐름 4      ← 근거·출처·질문은 패널에서 접어 둔다
    ### PC와 모바일
    - 달라지는 구조와 같은 작업
"""

import re

from core.devdocs.render import h

LAYOUT_SECTION = "화면 배치"
DEVICES = ("PC", "모바일")
NOTES, DIFF = "설명", "PC와 모바일"
# 영역의 배치 낱말 — 가로·세로는 방향, 나머지는 자리와 모양이다
ARRANGE = ("가로", "세로", "양끝", "가운데", "오른쪽", "격자2", "격자3", "사이드", "카드", "대화상자", "아래 고정", "덮개", "스크롤")
# 요소 끝의 조작 가능 여부 — 서비스 화면에서 그 요소를 지금 쓸 수 있는지다
FLAGS = ("비활성", "처리 중")
# 설명 항목 — 앞은 패널에 바로 보이는 행동·조건, 뒤는 접어 두는 근거다 (스펙 0125)
NOTE_KEYS = ("입력", "선택지", "범위", "형식", "길이", "중복", "검증", "동작", "이동", "전달값", "초기값", "입력값", "표시 조건",
             "제한", "오류", "해제", "처리 중", "결과", "포커스", "영향", "복귀", "기기", "조건", "예외")
NOTE_BASIS = ("근거", "출처", "정책", "결정", "질문")
# 화면 상태의 화면 변화 — 기본 화면과 무엇이 다른가. 앞의 것일수록 큰 변화이고, 영역·조작·확인은 그려서 보인다 (스펙 0125)
STATE_CHANGES = {"이동": "다른 화면으로 간다", "확인": "확인 영역이나 대화상자가 열린다", "영역": "영역이 더해지거나 사라진다",
                 "조작": "입력·버튼을 쓸 수 있는지가 바뀐다", "문구": "같은 배치에서 문구만 바뀐다", "없음": "기본 화면과 같다"}


def state_changes(text):
    """화면 변화 칸 → 종류 목록(큰 변화 먼저). 모르는 낱말은 뒤에 남겨 판정기가 잡는다."""
    parts = [p.strip() for p in re.split(r"[·,]", text or "") if p.strip()]
    order = list(STATE_CHANGES)
    return sorted(parts, key=lambda p: order.index(p) if p in order else len(order))


PROPOSAL_RX = re.compile(r"^제안\s+(UI-\d{2})$")
# 요소 종류 — 값이 있는 입력류는 `이름 = 값` 이다
LEAVES = ("제목", "소제목", "글", "보조글", "안내", "오류", "성공", "버튼", "주버튼", "링크", "입력", "여러 줄", "선택",
          "날짜", "시각", "확인란", "메뉴", "탭", "표", "행", "목록", "항목", "시간표", "구분선", "빈칸")
FIELDS = ("입력", "여러 줄", "선택", "날짜", "시각")
VARIANT_RX = re.compile(r"^(.+?)\s*·\s*(PC|모바일)(?:\s*·\s*(부분))?$")
FLAG_RX = re.compile(r"\s*\((%s)\)\s*$" % "|".join(FLAGS))
# 줄 끝의 `(제안 UI-13)` — 이 영역·요소가 아직 정하지 않은 UI 결정을 따른다. 그 자리에 제안 표시를 그린다 (스펙 0126)
TAG_RX = re.compile(r"\s*\(제안\s+(UI-\d{2}(?:\s*,\s*UI-\d{2})*)\)\s*$")
# 설명 항목 값 앞의 `제안 UI-14:` — 그 항목은 정하지 않은 결정의 내용이다
ITEM_PROPOSAL_RX = re.compile(r"^제안\s+(UI-\d{2})\s*[:：]\s*(.*)$")
# 검토 번호 — `3` 은 그룹(화면에 늘 보이는 번호), `3-1` 은 그 안의 하위 요소다 (스펙 0127)
NOTE_ID = r"\d{1,2}(?:-\d{1,2})?"
NOTE_RX = re.compile(r"\s*\((%s)\)\s*$" % NOTE_ID)
LINKS = "연관 동작"
LINK_HEADER = ["원인", "발생 조건", "영향", "값 처리", "보이는 변화", "근거"]


def note_key(n):
    """번호의 정렬 열쇠 — `3` < `3-1` < `3-2` < `4`."""
    return tuple(int(x) for x in str(n).split("-"))


def group_of(n):
    return str(n).split("-")[0]
AREA_RX = re.compile(r"^영역\s+(.*?)\s*(?:\(([^()]*)\))?$")
LEAF_RX = re.compile(r"^([^:：]+?)\s*[:：]\s*(.*)$")
BTN_RX = re.compile(r"\[([^\[\]]+?)(?:\s*\((%s)\))?(?:\s*\((\d{1,2}(?:-\d{1,2})?)\))?\]" % "|".join(FLAGS))


def _subsections(lines):
    out, cur = [], None
    for line in lines:
        if line.startswith("### "):
            cur = (line[4:].strip(), [])
            out.append(cur)
        elif cur is not None:
            cur[1].append(line)
    return out


def _tree(lines, errors, where):
    """들여쓴 목록 → 마디 [{kind, name, arrange, text, note, children}]."""
    root, stack = [], [(-1, None)]
    for raw in lines:
        if not raw.strip():
            continue
        m = re.match(r"^(\s*)[-*]\s+(.*)$", raw.rstrip())
        if not m:
            errors.append("%s 의 `%s` 는 `- 종류: 내용` 이나 `- 영역 이름 (배치)` 목록이 아니다" % (where, raw.strip()))
            continue
        depth, body = len(m.group(1).replace("\t", "  ")) // 2, m.group(2).strip()
        note = None
        nm = NOTE_RX.search(body)
        if nm:
            note, body = nm.group(1), body[:nm.start()].rstrip()
        tag = None
        tm = TAG_RX.search(body)
        if tm:
            tag, body = [x.strip() for x in tm.group(1).split(",")], body[:tm.start()].rstrip()
        am = AREA_RX.match(body)
        if am:
            arrange = [a.strip() for a in re.split(r"[ ,·]+", am.group(2) or "") if a.strip()]
            bad = [a for a in arrange if a not in ARRANGE and not (a == "고정" or a == "아래")]
            arrange = [("아래 고정" if a in ("아래", "고정") else a) for a in arrange]
            if bad:
                errors.append("%s 의 영역 `%s` 의 배치 `%s` 는 %s 중 하나가 아니다" % (where, am.group(1), " ".join(bad), "·".join(ARRANGE)))
            node = {"kind": "영역", "name": am.group(1), "arrange": list(dict.fromkeys(arrange)), "text": "", "note": note,
                    "tag": tag, "children": []}
        else:
            flag = None
            fm = FLAG_RX.search(body)
            if fm:
                flag, body = fm.group(1), body[:fm.start()].rstrip()
            lm = LEAF_RX.match(body)
            if not lm or lm.group(1).strip() not in LEAVES:
                errors.append("%s 의 `%s` 의 종류는 %s 중 하나다" % (where, body, "·".join(LEAVES)))
                continue
            node = {"kind": lm.group(1).strip(), "name": "", "arrange": [], "text": lm.group(2).strip(), "note": note,
                    "flag": flag, "tag": tag, "children": []}
        while stack[-1][0] >= depth:
            stack.pop()
        parent = stack[-1][1]
        (parent["children"] if parent else root).append(node)
        stack.append((depth, node))
    for node in _walk(root):
        if node["kind"] == "영역" and not node["children"]:
            errors.append("%s 의 영역 `%s` 에 요소가 없다" % (where, node["name"]))
    return root


def _walk(nodes):
    for n in nodes:
        yield n
        yield from _walk(n["children"])


def parse_layout(lines):
    """`## 화면 배치` 본문 → {"variants": [{state, device, nodes}], "notes": {번호: 설명}, "diff": [줄], "errors": [문구]}."""
    errors, variants, notes, diff, links = [], [], {}, [], []
    for title, body in _subsections(lines):
        if title == NOTES:
            last = None
            for line in body:
                m = re.match(r"^(%s)\.\s+(.+)$" % NOTE_ID, line.strip()) if not line.startswith((" ", "\t")) else None
                d = re.match(r"^\s+[-*]\s+([^:：]+)[:：]\s*(.+)$", line)
                if m:
                    head = m.group(2).strip()
                    name, sep, text = head.partition(": ")
                    last = m.group(1)
                    notes[last] = {"name": name.strip() if sep else head, "text": text.strip() if sep else "",
                                   "items": [], "basis": [], "bare": not sep}
                elif d and last is not None:
                    key, val = d.group(1).strip(), d.group(2).strip()
                    if key in NOTE_BASIS:
                        notes[last]["basis"].append((key, val))
                    elif key in NOTE_KEYS:
                        notes[last]["items"].append((key, val))
                    else:
                        errors.append("`### 설명` %s번의 항목 `%s` 는 %s 중 하나가 아니다" % (last, key, "·".join(NOTE_KEYS + NOTE_BASIS)))
                elif line.strip():
                    errors.append("`### 설명` 의 `%s` 는 `1. 이름` 이나 그 아래 `- 동작: …` 항목 줄이 아니다" % line.strip())
            for x in notes.values():
                # 항목 없이 한 줄만 쓴 예전 설명은 이름이 아니라 설명 글이다
                if x.pop("bare") and not x["items"] and not x["basis"]:
                    x["text"], x["name"] = x["name"], ""
            continue
        if title == DIFF:
            diff = [re.sub(r"^[-*]\s+", "", l.strip()) for l in body if l.strip()]
            continue
        if title == LINKS:
            rows = [[c.strip() for c in l.strip().strip("|").split("|")] for l in body if l.strip().startswith("|")]
            rows = [r for r in rows if not set("".join(r)) <= set("-: ")]
            if rows and rows[0] != LINK_HEADER:
                errors.append("`### 연관 동작` 표의 머리 행이 %s 가 아니다" % " | ".join(LINK_HEADER))
            else:
                links = [dict(zip(LINK_HEADER, r)) for r in rows[1:]]
            continue
        m = VARIANT_RX.match(title)
        if not m:
            errors.append("`### %s` 는 `<상태> · PC`·`<상태> · 모바일`·`설명`·`PC와 모바일` 중 하나가 아니다" % title)
            continue
        nodes = _tree(body, errors, "`### %s`" % title)
        variants.append({"state": m.group(1).strip(), "device": m.group(2), "part": bool(m.group(3)), "nodes": nodes})
    return {"variants": variants, "notes": notes, "diff": diff, "links": links, "errors": errors}


def node_notes(variant):
    """변형의 (번호, 마디) — 요소·영역·행의 번호, 표 칸 끝의 번호, 칸 속 버튼 `[수정 (5-1)]` 의 번호."""
    out = []
    for n in _walk(variant["nodes"]):
        if n["note"]:
            out.append((n["note"], n))
        if n["kind"] in ("행", "항목"):
            for c in n["text"].split("|"):
                m = NOTE_RX.search(c)
                if m and n["kind"] == "행":
                    out.append((m.group(1), n))
                for b in BTN_RX.finditer(c):
                    if b.group(3):
                        out.append((b.group(3), n))
    return out


def note_counts(variant):
    """변형 하나에서 번호마다 가리키는 요소 수."""
    out = {}
    for n, _ in node_notes(variant):
        out[n] = out.get(n, 0) + 1
    return out


def used_notes(layout):
    """와이어프레임이 가리키는 검토 번호."""
    return sorted({n for v in layout["variants"] for n, _ in node_notes(v)}, key=note_key)


# ── 그리기 ────────────────────────────────────────────────────────────

FLAG_CLASS = {"비활성": "lo-off", "처리 중": "lo-busy"}


def _flag_attr(flag):
    """조작 가능 여부 — 쓸 수 없는 요소는 점선과 빗금, 처리 중인 요소는 진행 표시다. 화면 판독기에도 알린다."""
    if not flag:
        return "", ""
    return " " + FLAG_CLASS[flag], (' aria-disabled="true"' if flag == "비활성" else ' aria-busy="true"')


def _btn(text, cls, flag):
    extra, aria = _flag_attr(flag)
    busy = '<span class="lo-spin" aria-hidden="true">◌</span>' if flag == "처리 중" else ""
    return '<span class="lo-btn%s%s"%s>%s%s</span>' % (cls, extra, aria, busy, h(text))


def _inline(text):
    """글 속 `[버튼]` 은 작은 버튼(`[버튼 (비활성)]` 은 쓸 수 없는 버튼), `*` 로 끝나는 메뉴·탭 항목은 현재 위치다."""
    out, last = [], 0
    for m in BTN_RX.finditer(text):
        out.append(h(text[last:m.start()]))
        out.append(_mark(_btn(m.group(1), " lo-btn--sm", m.group(2)), m.group(3)))
        last = m.end()
    out.append(h(text[last:]))
    return "".join(out)


def _mark(html_text, note):
    """대상 요소의 첫 태그에 검토 번호를 속성으로 단다. 요소를 감싸거나 글을 더하지 않는다 — 번호는 오버레이가 그린다."""
    if not note:
        return html_text
    # 그룹 번호는 화면에 늘 보이는 번호, 하위 번호는 그룹을 고를 때만 보이는 번호다
    attr = "data-lo-sub" if "-" in str(note) else "data-lo-note"
    return re.sub(r"^<(\w+)", lambda m: '<%s %s="%s"' % (m.group(1), attr, note), html_text, count=1)


def _field(kind, text, flag=None):
    name, _, value = text.partition("=")
    name, value = name.strip(), value.strip()
    req = name.endswith("*")
    label = h(name.rstrip("*").strip()) + (' <span class="lo-req">필수</span>' if req else "")
    shown = h(value) if value else '<span class="lo-ph">%s</span>' % ("선택하세요" if kind == "선택" else "입력하세요")
    caret = {"선택": " ▾", "날짜": " ▾", "시각": " ▾"}.get(kind, "")
    extra, aria = _flag_attr(flag)
    box = '<span class="lo-box%s%s"%s>%s%s</span>' % (" lo-box--multi" if kind == "여러 줄" else "", extra, aria, shown, caret)
    return '<label class="lo-field"><span class="lo-label">%s</span>%s</label>' % (label, box)


def _items(text, cls):
    parts = [p.strip() for p in text.split("|") if p.strip()]
    return '<div class="%s">%s</div>' % (cls, "".join(
        '<span class="%s">%s</span>' % ("lo-cur" if p.endswith("*") else "", h(p.rstrip("*").strip())) for p in parts))


MOBILE_WIDTHS = (360, 390, 430)
TT_TIME_RX = re.compile(r"^(다음 날\s*)?(\d{1,2}):(\d{2})$")
TT_HOUR_PX = 88         # 한 시간의 폭 — 30분 칸에도 상태 글자가 들어가는 폭이다. 하루를 틀 폭에 줄여 넣지 않는다


def _minutes(text):
    m = TT_TIME_RX.match((text or "").strip())
    return None if not m else (24 * 60 if m.group(1) else 0) + int(m.group(2)) * 60 + int(m.group(3))


def _timetable(spec, ctx):
    """시간표 — 예시 데이터의 첫 칸(행 이름)·시작·종료·상태로 그린다. 한 시간의 폭을 고정하고 틀 안에서 가로로 넘긴다.
    `보이는 범위 08:00~20:00` 은 처음 보이는 범위, `지금 10:15` 는 현재 시각 선, `선택 <행> <시작>` 은 누른 칸의
    전체 정보를 그 행 아래에 펼친 모습이다. `채움 <상태>, <상태>` 는 차 있는 칸, `빗금 <상태>, <상태>` 는 쓸 수 없는 칸의
    상태 이름이다 — 어느 상태가 그런지는 문서가 정한다. 칸에는 상태 글자를 늘 쓰고 다른 값은 칸 폭이 될 때만 쓴다."""
    rows = ctx.get("sample") or []
    if not rows or not {"시작", "종료", "상태"} <= set(rows[0]):
        return '<p class="lo-ph">예시 데이터에 시작·종료·상태 칸이 없다</p>'
    opts = {}
    for part in [p.strip() for p in spec.split("·")]:
        for key in ("보이는 범위", "지금", "선택", "채움", "빗금", "칸 글자"):
            if part.startswith(key + " "):
                opts[key] = part[len(key):].strip()
    first = next(iter(rows[0]))
    spans = [(r[first], _minutes(r["시작"]), _minutes(r["종료"]), r) for r in rows]
    spans = [s for s in spans if s[1] is not None and s[2] is not None and s[2] > s[1]]
    if not spans:
        return '<p class="lo-ph">예시 데이터의 시각을 읽지 못했다</p>'
    lo, hi = min(s[1] for s in spans) // 60 * 60, -(-max(s[2] for s in spans) // 60) * 60

    def px(m):
        return round((m - lo) * TT_HOUR_PX / 60)
    view = re.match(r"^(\d{1,2}:\d{2})\s*~\s*(\d{1,2}:\d{2})$", opts.get("보이는 범위", ""))
    start = px(_minutes(view.group(1))) if view else 0
    sel = opts.get("선택", "")
    tone = {s.strip(): "fill" for s in opts.get("채움", "").split(",") if s.strip()}
    tone.update({s.strip(): "hatch" for s in opts.get("빗금", "").split(",") if s.strip()})
    # `칸 글자 예약자, 부서` 는 칸 폭과 상관없이 칸 안에 함께 쓰는 값이다. 칸보다 길면 칸 끝에서 잘리고 전체는 펼침에서 본다
    shown = [s.strip() for s in opts.get("칸 글자", "").split(",") if s.strip()]
    ticks = "".join('<span class="lo-tt-tick" style="left:%dpx">%02d:00</span>' % (px(m), (m // 60) % 24)
                    for m in range(lo, hi, 60))
    now = _minutes(opts.get("지금", ""))
    now_line = ('<span class="lo-tt-now" style="left:%dpx"><b>지금 %s</b></span>' % (px(now), h(opts["지금"]))
                if now is not None else "")
    body = []
    for name in dict.fromkeys(s[0] for s in spans):
        blocks, detail = [], ""
        for _, a, b, r in (s for s in spans if s[0] == name):
            extra = [v for k, v in r.items() if k not in (first, "시작", "종료", "상태") and v and v != "-"]
            w = px(b) - px(a)
            chosen = bool(sel) and sel == "%s %s" % (name, r["시작"])
            if shown:
                label = h(r["상태"]) + "".join('<small>%s</small>' % h(r[c]) for c in shown if r.get(c) and r[c] != "-")
            else:
                label = h(r["상태"]) + ('<small>%s</small>' % h(extra[-1]) if extra and w >= TT_HOUR_PX * 1.5 else "")
            cls = (" lo-tt-block--" + tone[r["상태"]] if r["상태"] in tone else "") + (" lo-tt-block--sel" if chosen else "")
            blocks.append('<span class="lo-tt-block%s" data-status="%s" style="left:%dpx;width:%dpx" title="%s %s~%s">%s</span>'
                          % (cls, h(r["상태"]), px(a), w, h(r["상태"]), h(r["시작"]),
                             h(r["종료"]), label))
            if chosen:
                detail = ('<div class="lo-tt-detail"><b>%s %s~%s</b> %s</div>'
                          % (h(r["상태"]), h(r["시작"]), h(r["종료"]), h(" · ".join(extra))))
        body.append('<div class="lo-tt-row"><span class="lo-tt-name">%s</span><div class="lo-tt-track">%s</div></div>%s'
                    % (h(name), "".join(blocks), detail))
    end = "%02d:00" % (hi // 60) if hi <= 24 * 60 else "다음 날 %02d:00" % ((hi - 24 * 60) // 60)
    hint = ("%s부터 보이고 좌우로 넘겨 %02d:00~%s 를 본다" % (h(view.group(1)), lo // 60, end)
            if view else "좌우로 넘겨 %02d:00~%s 를 본다" % (lo // 60, end))
    return ('<div class="lo-tt" data-lo-scroll-x="%d"><div class="lo-tt-scroll" tabindex="0" role="region" aria-label="시간표">'
            '<div class="lo-tt-grid" style="--lo-tt-w:%dpx;--lo-tt-lines:%d"><div class="lo-tt-row lo-tt-axis"><span class="lo-tt-name"></span>'
            '<div class="lo-tt-track">%s%s</div></div>%s</div></div><p class="lo-tt-hint">%s</p></div>'
            % (start, px(hi), 1 + (len(shown) if shown else 1), ticks, now_line, "".join(body), hint))


def _leaf(node, ctx):
    k, t, flag = node["kind"], node["text"], node.get("flag")
    if k == "제목":
        return '<p class="lo-title">%s</p>' % _inline(t)
    if k == "소제목":
        return '<p class="lo-subtitle">%s</p>' % _inline(t)
    if k in ("글", "보조글"):
        return '<p class="lo-text%s">%s</p>' % (" lo-muted" if k == "보조글" else "", _inline(t))
    if k in ("안내", "오류", "성공"):
        mark = {"안내": "안내", "오류": "오류", "성공": "완료"}[k]
        return '<div class="lo-msg lo-msg--%s" role="%s"><b>%s</b> %s</div>' % (
            {"안내": "info", "오류": "error", "성공": "done"}[k], "alert" if k == "오류" else "status", mark, _inline(t))
    if k in ("버튼", "주버튼"):
        return _btn(t, " lo-btn--primary" if k == "주버튼" else "", flag)
    if k == "링크":
        return '<span class="lo-link">%s</span>' % h(t)
    if k in FIELDS:
        return _field(k, t, flag)
    if k == "확인란":
        name, _, value = t.partition("=")
        return '<span class="lo-check">%s %s</span>' % ("☑" if value.strip() in ("예", "선택") else "☐", h(name.strip()))
    if k == "메뉴":
        return _items(t, "lo-menu")
    if k == "탭":
        return _items(t, "lo-tabs")
    if k == "구분선":
        return '<hr class="lo-rule">'
    if k == "빈칸":
        return '<div class="lo-gap"></div>'
    if k == "시간표":
        return _timetable(t, ctx)
    if k == "표":
        head = [c.strip() for c in t.split("|")]
        rows = [r for r in node["children"] if r["kind"] == "행"]

        def cell(c):
            # 칸 끝의 (번호) 는 그 칸을 가리킨다. 행 끝의 번호는 행 전체다
            m = NOTE_RX.search(c)
            return _mark("<td>%s</td>" % _inline(c[:m.start()].strip() if m else c.strip()), int(m.group(1)) if m else None)
        body = "".join(_mark("<tr>%s</tr>" % "".join(cell(c) for c in r["text"].split("|")), r["note"]) for r in rows)
        return '<div class="lo-table-wrap"><table class="lo-table"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (
            "".join("<th>%s</th>" % h(c) for c in head), body)
    if k == "목록":
        items = "".join(_mark('<li class="lo-item">%s</li>' % _inline(c["text"]), c["note"])
                        for c in node["children"] if c["kind"] == "항목")
        return '<div class="lo-listwrap">%s<ul class="lo-list">%s</ul></div>' % (('<p class="lo-subtitle">%s</p>' % h(t)) if t else "", items)
    if k in ("행", "항목"):
        return '<div class="lo-item">%s</div>' % _inline(t)
    return ""


AREA_CLASS = {"아래 고정": "sticky", "격자2": "grid2", "격자3": "grid3", "스크롤": "scroll"}


def _tag(html_text, tag):
    """정하지 않은 결정을 따르는 영역·요소에 제안 표시를 단다. 표시는 검토 도구라 배치를 바꾸지 않는다."""
    if not tag:
        return html_text
    return re.sub(r"^<(\w+)", lambda m: '<%s data-lo-proposal="%s"' % (m.group(1), h(" ".join(tag))), html_text, count=1)


def _node(node, ctx):
    if node["kind"] == "영역":
        cls = " ".join("lo-a-" + AREA_CLASS.get(a, a) for a in node["arrange"])
        inner = "".join(_node(c, ctx) for c in node["children"])
        scroll = ' tabindex="0" role="region" aria-label="%s"' % h(node["name"]) if "스크롤" in node["arrange"] else ""
        return _tag(_mark('<div class="lo-area %s" data-area="%s"%s>%s</div>' % (cls, h(node["name"]), scroll, inner),
                          node["note"]), node.get("tag"))
    return _tag(_mark(_leaf(node, ctx), node["note"]), node.get("tag"))


def render_variant(variant, ctx, overlay=False):
    """변형 하나 — 기기 틀(PC 는 넓은 창, 모바일은 좁은 창) 안에 영역을 그린다. 틀 폭은 고정이라 바깥이 좁으면
    틀 안에서 스크롤한다. 부분 와이어프레임은 바뀌는 영역만 그리고 잘린 가장자리를 보인다.
    overlay 면 번호를 그릴 빈 층을 둔다(검토 도구 — 서비스 화면의 요소가 아니다)."""
    body = "".join(_node(n, ctx) for n in variant["nodes"])
    part = variant.get("part")
    return ('<figure class="lo-frame lo-frame--%s%s"><figcaption>%s · %s%s</figcaption>'
            '<div class="lo-canvas"><div class="lo-screen">%s%s</div></div></figure>'
            % ("pc" if variant["device"] == "PC" else "mobile", " lo-frame--part" if part else "",
               h(variant["state"]), h(variant["device"]), " · 부분" if part else "", body,
               '<div class="lo-overlay"></div>' if overlay else ""))


def _code(text):
    """설명 속 `글자` 를 코드 모양으로 — 백틱을 그대로 보이지 않는다."""
    return re.sub(r"`([^`]+)`", lambda m: "<code>%s</code>" % m.group(1), h(text))


def variant_notes(variant):
    """변형 하나가 가리키는 번호."""
    return sorted({n for n, _ in node_notes(variant)}, key=note_key)


def _item(value):
    """설명 항목 값 — `제안 UI-14: …` 는 제안 표시를 붙여 정한 내용과 구별한다."""
    m = ITEM_PROPOSAL_RX.match(value)
    if not m:
        return _code(value)
    return '<span class="lo-ptag">제안 %s</span> %s' % (h(m.group(1)), _code(m.group(2)))


def _field_rows(node, ctx):
    """입력 요소면 `## 입력 항목` 표의 그 항목 — 방식·필수·초기값·설명을 패널에 함께 보인다. 값은 표 한 곳에서만 관리한다."""
    if not node or node["kind"] not in FIELDS:
        return []
    label = node["text"].partition("=")[0].strip().rstrip("*").strip()
    row = (ctx.get("inputs") or {}).get(label)
    if not row:
        return []
    out = [("입력", "%s · %s" % (row.get("입력 방식", ""), row.get("필수", "")))]
    if row.get("초기값"):
        out.append(("초기값", row["초기값"]))
    if row.get("설명"):
        out.append(("항목 설명", row["설명"]))
    return out


def link_ids(cell):
    """연관 동작의 원인·영향 칸 — 설명 번호를 쉼표로 나열한다. 원인이 여럿이면 발생 조건이 `중 하나` 인지 `모두` 인지 말한다."""
    return [x.strip() for x in cell.split(",") if x.strip()]


# 오류가 보인 뒤의 사건 — 그 입력의 `- 해제:` 가 이미 말하는 경우다 (스펙 0132 `### 입력`)
AFTER_ERROR_RX = re.compile(r"거부된 뒤|오류가 보일 때|오류가 난 뒤|오류가 있을 때")


def _link_lines(layout, n, has_release=False):
    """`### 연관 동작` 표에서 이 번호가 원인이거나 영향을 받는 행 — 값을 바꿀 때 다른 요소에 생기는 일이다.
    (원인 쪽 행, 영향 받는 쪽 행) 두 묶음을 돌려준다. 원인이면서 영향도 받는 행은 원인 쪽으로 한 번만 보인다.
    이 요소에 `- 해제:` 가 있으면 오류가 보인 뒤 다른 칸을 바꾸는 영향 행은 뺀다 — 해제가 같은 일을 조건별로 이미 말한다.
    뺀 행은 상세 자료의 연관 동작 전체 표에 남는다 (스펙 0133)."""
    name = lambda i: "%s %s" % (i, layout["notes"].get(i, {}).get("name", ""))
    causes, hits = [], []
    for r in layout.get("links", []):
        cause, hit = link_ids(r["원인"]), link_ids(r["영향"])
        if n not in cause and n not in hit:
            continue
        if n not in cause and has_release and AFTER_ERROR_RX.search(r["발생 조건"]):
            continue
        tag = re.search(r"제안\s+(UI-\d{2})", r["근거"])
        mark = ('<span class="lo-ptag">제안 %s</span> ' % h(tag.group(1))) if tag else (
            '<span class="lo-ptag">미결정</span> ' if "[미결정]" in r["근거"] else "")
        if n in cause:
            body = "%s → %s: %s. %s" % (_code(r["발생 조건"]), h(", ".join(name(i) for i in hit)), _code(r["값 처리"]),
                                         _code(r["보이는 변화"]))
            causes.append('<li><span class="lo-pk">바꾸면</span><span>%s%s</span></li>' % (mark, body))
        else:
            body = "%s: %s → %s. %s" % (h(", ".join(name(i) for i in cause)), _code(r["발생 조건"]), _code(r["값 처리"]),
                                         _code(r["보이는 변화"]))
            hits.append('<li><span class="lo-pk">다른 칸 변경</span><span>%s%s</span></li>' % (mark, body))
    return "".join(causes), "".join(hits)


FLAG_WORDS = {"비활성": "이 상태에서는 쓸 수 없다", "처리 중": "이 상태에서는 처리하는 중이다"}


def _panel_item(layout, n, node, ctx, subs="", base=None):
    """설명 한 항목. base 는 기본 화면에 같은 번호가 있을 때 그 요소의 조작 표시(없으면 "")이고, None 이면 기본 화면이다.
    기본 화면에도 있는 요소는 상태 화면에서 전문을 다시 펼쳐 놓지 않는다: 기본과 달라진 점(조작 표시)을 먼저 보이고,
    공통 설명은 같은 패널 안의 펼치기로 둔다. 상태 화면에만 있는 요소는 전문을 보인다 (스펙 0132)."""
    x = layout["notes"].get(n)
    if not x:
        return subs
    keys = {k for k, _ in x["items"]}
    li = lambda k, v, cls="": '<li%s><span class="lo-pk">%s</span><span>%s</span></li>' % (cls, h(PANEL_LABEL.get(k, k)), v)
    groups = {g: [] for g, _ in PANEL_GROUPS}
    groups["value"] += [li(k, _code(v), ' class="lo-pfrom"') for k, v in _field_rows(node, ctx)]
    check, head = [], _summary_item(x)
    for k, v in x["items"]:
        if (k, v) == head:
            head = None     # 단추에 보인 핵심 한 줄은 펼친 설명에서 다시 쓰지 않는다
            continue
        g = "check" if k in CHECK_KEYS or (k == "입력값" and keys & {"검증", "오류"}) else ("value" if k in VALUE_KEYS else "act")
        (check if g == "check" else groups[g]).append((k, li(k, _item(v))))
    causes, hits = _link_lines(layout, n, "해제" in keys)
    # 처음 확인 → 오류 표시 → 오류 뒤 → 다른 칸이 바뀔 때 → 입력 유지 차례로 읽는다
    order = {"검증": 0, "오류": 1, "해제": 2, "연관": 3, "입력값": 4}
    check.append(("연관", hits))
    groups["check"] = [x for _, x in sorted(check, key=lambda kv: order.get(kv[0], 5))]
    groups["value"] = [x if isinstance(x, str) else x[1] for x in groups["value"]]
    groups["act"] = [x[1] for x in groups["act"]]
    groups["cause"].append(causes)
    # 값을 받지 않는 요소(버튼·안내)는 무엇을 하는지가 먼저다
    order = PANEL_GROUPS if keys & {"검증", "해제"} or groups["value"] else [PANEL_GROUPS[i] for i in (0, 2, 1, 3)]
    lines = "".join('<li class="lo-pg">%s</li>%s' % (h(title), "".join(groups[g]))
                    for g, title in order if "".join(groups[g]))
    basis = "".join('<li><span class="lo-pk">%s</span><span>%s</span></li>' % (h(k), _code(v)) for k, v in x["basis"])
    full = (('<ul class="lo-pl">%s</ul>' % lines) if lines else "") + (
        ('<details class="lo-pd"><summary>근거</summary><ul class="lo-pl">%s</ul></details>' % basis) if basis else "")
    same = base is not None
    if same:
        flag = (node or {}).get("flag") or ""
        diff = FLAG_WORDS.get(flag, "") if flag != base else ""
        full = ('<p class="lo-psame">%s</p><details class="lo-pcommon"><summary>공통 설명 보기</summary>%s</details>'
                % (h(diff) if diff else "설명은 기본 화면과 같다", full))
    # 고르는 단추는 번호·이름·핵심 한 줄만 담는다. 항목 목록과 근거 펼치기는 단추 밖이라 키 입력이 겹치지 않는다
    return ('<li class="lo-pi%s%s" data-n="%s"><button type="button" class="lo-psel" aria-pressed="false">'
            '<span class="lo-pn">%s</span><span class="lo-ph">%s%s</span></button><div class="lo-pt">%s</div>%s</li>'
            % (" lo-pi--sub" if "-" in n else "", " lo-pi--same" if same else "", h(n), h(n),
               ('<b class="lo-pname">%s</b>' % h(x["name"])) if x["name"] else "",
               ('<span class="lo-psum">%s</span>' % _code(_summary(x))) if _summary(x) else "", full, subs))


# 설명 패널의 묶음 — 고른 요소의 설명을 조건별로 모은다. 같은 규칙이 검증·해제·연관 동작에 흩어지지 않게 한다 (스펙 0133)
PANEL_GROUPS = (("value", "값과 선택지"), ("check", "확인과 오류"), ("act", "동작과 이동"), ("cause", "이 요소를 바꾸면"))
VALUE_KEYS = ("입력", "선택지", "범위", "형식", "길이", "중복", "초기값")
CHECK_KEYS = ("검증", "해제", "오류")
# 묶음 안에서 무엇의 설명인지 드러나게 고친 항목 이름 — 원본의 항목 이름은 그대로다
PANEL_LABEL = {"검증": "처음 확인", "해제": "오류 뒤", "입력값": "입력 유지"}
# 고르기 전에 보이는 핵심 한 줄 — 행동을 이해하는 데 먼저 필요한 항목 차례다. 값은 자르지 않고 그 항목 하나를 통째로 보인다.
# 값을 받는 요소는 무엇을 받는지가 먼저이고, 나머지는 무엇을 하는지가 먼저다
SUMMARY_KEYS = ("동작", "이동", "표시 조건", "선택지", "형식", "범위", "길이", "입력값")
FIELD_SUMMARY_KEYS = ("선택지", "형식", "범위", "길이") + SUMMARY_KEYS


def _summary_item(x):
    """핵심 한 줄로 쓸 설명 항목 (키, 값) — `1. 이름: 요약` 의 요약이 있으면 없다."""
    if x["text"]:
        return None
    keys = {k for k, _ in x["items"]}
    for key in FIELD_SUMMARY_KEYS if keys & set(FIELD_SUMMARY_KEYS[:4]) else SUMMARY_KEYS:
        for k, v in x["items"]:
            if k == key:
                return (k, v)
    return None


def _summary(x):
    """설명의 핵심 한 줄 — `1. 이름: 요약` 의 요약이 있으면 그것, 없으면 키 차례의 첫 항목이다."""
    item = _summary_item(x)
    if not item:
        return x["text"]
    k, v = item
    return ("→ " + re.sub(r"^MV-\d{2}\s*", "", v)) if k == "이동" else v


def _panel(layout, variant, ctx=None, base=None):
    """설명 패널 — 이 변형에 나오는 번호만. 그룹 번호 아래에 그 안의 하위 번호(3-1, 3-2)를 둔다.
    입력 요소는 `## 입력 항목` 표의 값과 `### 연관 동작` 의 행을 함께 보여 여러 표를 찾아 맞추지 않게 한다.
    base 는 기본 화면의 {번호: 조작 표시} 이고, 주면 상태 화면이라 기본과 같은 요소를 짧게 보인다."""
    ctx = ctx or {}
    nodes = {}
    for n, node in node_notes(variant):
        nodes.setdefault(n, node)
    used = sorted(nodes, key=note_key)
    pick = lambda n: None if base is None or n not in base else base[n]
    items = []
    for g in sorted({group_of(n) for n in used}, key=note_key):
        subs = "".join(_panel_item(layout, n, nodes.get(n), ctx, base=pick(n)) for n in used if "-" in n and group_of(n) == g)
        items.append(_panel_item(layout, g, nodes.get(g), ctx, ('<ol class="lo-psub">%s</ol>' % subs) if subs else "",
                                 base=pick(g)))
    # 모바일 틀의 폭을 바꿔 보는 검토 도구 — 서비스의 좁은 화면 폭 범위를 와이어프레임 안에서 확인한다
    widths = ('<span class="lo-widths" role="group" aria-label="모바일 틀 폭">%s</span>' % "".join(
        '<button type="button" data-w="%d" aria-pressed="%s">%d</button>' % (w, "true" if w == 360 else "false", w)
        for w in MOBILE_WIDTHS)) if variant["device"] == "모바일" else ""
    # 고르기 전에는 번호·이름·핵심 한 줄만 보이고, 고른 요소의 자세한 설명만 같은 자리에서 펼친다. 스크립트가 없으면 모두 펼친다
    return ('<aside class="lo-panel" aria-label="번호 설명"><div class="lo-tools">'
            '%s<label class="lo-switch"><input type="checkbox" class="lo-toggle" checked> 번호 표시</label>'
            '<label class="lo-switch"><input type="checkbox" class="lo-all"> 설명 모두 펼치기</label></div>'
            '<p class="lo-pnow" aria-live="polite">번호나 항목을 고르면 그 요소의 자세한 설명이 열린다.</p>'
            '<ol class="lo-plist">%s</ol></aside>' % (widths, "".join(items)))


def render_notes(layout, ctx=None):
    """컴포넌트 설명 전체 — 번호마다 패널과 같은 묶음으로 모두 펼친다. 상세 자료에서 한꺼번에 읽는 목록이다 (스펙 0133)."""
    ctx = ctx or {}
    nodes = {}
    for v in sorted(layout["variants"], key=lambda v: (v["state"] != "기본", DEVICES.index(v["device"]))):
        for n, node in node_notes(v):
            nodes.setdefault(n, node)
    nums = sorted(layout["notes"], key=note_key)
    items = []
    for g in sorted({group_of(n) for n in nums}, key=note_key):
        subs = "".join(_panel_item(layout, n, nodes.get(n), ctx) for n in nums if "-" in n and group_of(n) == g)
        items.append(_panel_item(layout, g, nodes.get(g), ctx, ('<ol class="lo-psub">%s</ol>' % subs) if subs else ""))
    return '<ol class="lo-plist lo-plist--all">%s</ol>' % "".join(items) if items else ""


def render_links(layout):
    """`### 연관 동작` 전체 표 — 화면 단위로 한 번 보인다."""
    rows = layout.get("links") or []
    if not rows:
        return ""
    name = lambda i: "%s %s" % (i, layout["notes"].get(i.strip(), {}).get("name", ""))
    body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % c for c in (
        h(", ".join(name(i) for i in link_ids(r["원인"]))), _code(r["발생 조건"]), h(", ".join(name(i) for i in link_ids(r["영향"]))),
        _code(r["값 처리"]),
        _code(r["보이는 변화"]), _item(r["근거"]) if r["근거"].startswith("제안") else _code(r["근거"]))) for r in rows)
    return ('<h3>연관 동작</h3><table class="grid"><thead><tr>%s</tr></thead><tbody>%s</tbody></table>'
            % ("".join("<th>%s</th>" % h(c) for c in LINK_HEADER), body))


def base_flags(layout, device=None):
    """기본 화면에 나오는 번호와 그 요소의 조작 표시 {번호: 표시}. device 가 있으면 그 기기의 기본 화면을 먼저 본다."""
    out = {}
    vs = [v for v in layout["variants"] if v["state"] == "기본"]
    vs.sort(key=lambda v: 0 if v["device"] == device else 1)
    for v in vs:
        for n, node in node_notes(v):
            out.setdefault(n, (node or {}).get("flag") or "")
    return out


def render_review(layout, state, ctx, scope, device=None, compact=False):
    """검토용 — 변형마다 왼쪽 와이어프레임과 오버레이 번호, 오른쪽 설명 패널. 좁으면 패널이 아래로 간다.
    scope 는 화면·상태·기기로 나눈 식별 범위라 다른 와이어프레임의 설명이 선택되지 않는다.
    device 를 주면 그 기기만, compact 면 기본 화면과 같은 요소의 설명을 짧게 보인다(상태 화면)."""
    vs = sorted([v for v in layout["variants"] if v["state"] == state and (not device or v["device"] == device)],
                key=lambda v: DEVICES.index(v["device"]))
    return "".join('<div class="lo-review lo-review--%s" data-lo-scope="%s">%s%s</div>'
                   % ("pc" if v["device"] == "PC" else "mobile", h("%s:%s:%s" % (scope, state, v["device"])),
                      render_variant(v, ctx, overlay=True),
                      _panel(layout, v, ctx, base_flags(layout, v["device"]) if compact and state != "기본" else None))
                   for v in vs)


def render_pair(layout, state, ctx):
    """한 상태의 PC·모바일 와이어프레임을 나란히(좁으면 위아래로) 둔다 — 번호 없이 미리보기로 쓴다."""
    vs = [v for v in layout["variants"] if v["state"] == state]
    vs.sort(key=lambda v: DEVICES.index(v["device"]))
    return '<div class="lo-pair">%s</div>' % "".join(render_variant(v, ctx) for v in vs) if vs else ""


def proposal_states(layout):
    """UI 결정 제안의 시안 변형 {상태 이름: UI ID}."""
    return {v["state"]: PROPOSAL_RX.match(v["state"]).group(1) for v in layout["variants"] if PROPOSAL_RX.match(v["state"])}


def dialog_order_issues(variant):
    """대화상자·덮개 안에서 판단 정보(표·목록·카드)보다 실행 버튼이 먼저 나오는 곳 — 위험한 행동 전에 영향을 읽게 한다."""
    out = []
    for area in (n for n in _walk(variant["nodes"]) if n["kind"] == "영역" and set(n["arrange"]) & {"대화상자", "덮개"}):
        seq = list(_walk(area["children"]))
        act = [i for i, n in enumerate(seq) if n["kind"] == "주버튼"]
        info = [i for i, n in enumerate(seq) if n["kind"] in ("표", "목록") or (n["kind"] == "영역" and "카드" in n["arrange"])]
        if act and info and act[0] < info[-1]:
            out.append((area["name"], seq[act[0]]["text"]))
    return out


def tags(variant):
    """변형의 제안 표시 {요소: UI ID} — 요소와 그 조상의 표시를 함께 본다."""
    out = []

    def walk(nodes, up):
        for n in nodes:
            here = up | set(n.get("tag") or [])
            out.append((n, here))
            walk(n["children"], here)
    walk(variant["nodes"], set())
    return out


def note_targets(variant):
    """번호마다 대상 마디와 그 대상(또는 조상)에 달린 제안 표시·비활성 여부 {번호: [(마디, 제안 ID 집합)]}."""
    out = {}
    here_of = {id(n): here for n, here in tags(variant)}
    for note, node in node_notes(variant):
        out.setdefault(note, []).append((node, here_of.get(id(node), set())))
    return out


def disabled_under(node):
    """마디나 그 안의 요소 가운데 쓸 수 없는 것이 있는가 — 칸 속 `[x (비활성)]` 도 센다."""
    for n in [node] + list(_walk(node["children"])):
        if n.get("flag") == "비활성" or any(m.group(2) == "비활성" for m in BTN_RX.finditer(n.get("text", ""))):
            return True
    return False


def primary_actions(variant):
    """변형의 주된 행동 글자 — PC 와 모바일이 같은 작업을 끝낼 수 있는지 대조한다."""
    return {n["text"] for n in _walk(variant["nodes"]) if n["kind"] == "주버튼" and n.get("flag") != "비활성"}
