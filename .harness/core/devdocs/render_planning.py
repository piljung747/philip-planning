"""기획 문서 HTML — 대시보드와 문서 유형별 고정 템플릿 (스펙 0089·0100·0101 · ADR 0087·0098·0099).

판정기 모듈을 import 하지 않는다. `plan_docs_check` 가 판정기의 계산(계산 상태·남은 표시·참조 기능·근거 요구·
검토 대상·인계 실패)을 담아 만든 화면용 dict 만 받는다. 여기서 상태·참조·인계를 다시 계산하면 판정기와 화면이
다른 답을 낼 수 있다. 흐름 그림은 원문 줄의 글자로만 만든다 (ADR 0098).

화면 규격은 두 곳에만 있다: 유형별 영역 순서(TEMPLATES)와 공통 컴포넌트 함수(comp_*). 문서 내용에 따라 영역이
생기거나 빠지지 않는다 — 내용이 없으면 '정보 없음' 이다 (ADR 0099). 특정 업무 영역의 낱말을 조건으로 쓰지 않는다.
"""

import json
import re
from urllib.parse import quote

from core.devdocs.planning_layout import (DEVICES, LAYOUT_SECTION, NOTE_ID, STATE_CHANGES, node_notes, note_key, parse_layout,
                                          proposal_states, render_links, render_notes, render_pair, render_review, state_changes)
from core.devdocs import planning_flow
from core.devdocs.render import _inline as md_inline, h, md_to_html, shell_page

MARKS = ("[가설]", "[미결정]")
PASS, DOC_FAIL, NOT_RUN = "통과", "문서 검증 FAIL", "미실행"
HANDOFF_FAIL, LATER, EXCLUDED = "미통과", "후속 출시", "출시 제외"
# 남은 결정의 분류 — (키, 안내 상자 색, 제목). 출시 전 결정만 경고 색이다 (스펙 0106 §2.2 · ADR h0103)
MARK_GROUPS = (("release", "undecided", "출시 전에 정할 것"), ("later", "muted", "후속 출시로 미룬 것"),
               ("design", "info", "개발 설계에서 정할 것"), ("ops", "info", "운영 준비에서 정할 것"))
MARK_OWNER = {"[미결정: 설계]": "design", "[미결정: 운영]": "ops"}
# 인계 판정 조건의 낱말 — 조건 코드만으로는 무엇이 막혔는지 읽을 수 없다 (스펙 0106 §2.3)
H_WORDS = {"H1": "기능 없음·폐기", "H2": "기능 미승인", "H3": "[가설]·[미결정] 남음", "H4": "근거 요구 문제",
           "H5": "참조 정책 미승인", "H6": "참조 정책에 미결정", "H7": "기술 검토 미통과", "H8": "비기능 요구서 미완료"}
APPROVED, REREVIEW = "승인", "재검토 필요"
EMPTY = "정보 없음"

# 화면에 싣는 문서 종류와 순서 — 요구에서 기능·정책으로, 검토서는 끝에 둔다 (스펙 0100 §2.1)
KINDS = (("RQD", "요구사항 정의서"), ("FN", "기능 정의서"), ("POL", "정책서"), ("NFR", "비기능 요구서"),
         ("PRE", "사전 검토서"), ("TR", "기술 검토서"), ("MAP", "화면 구조"), ("SCR", "화면 정의서"))
NORMATIVE_KINDS = ("FN", "POL", "NFR")

# 유형별 영역 순서 — 같은 유형의 화면은 모두 이 순서다 (스펙 0101 §2.3·§2.4). 바꾸면 기준 샘플이 함께 바뀐다
TEMPLATES = {
    # 대시보드는 서비스의 목적·사용자·출시 범위·지금 정할 것이 먼저이고, 문서 수·승인 수는 보조 정보다 (스펙 0109 §2.2)
    # 첫 화면은 서비스가 하는 일 → 검토할 화면 → 지금 정할 것 → 출시 범위와 기능 차례다. 문서 현황·전체 목록·검증 결과는
    # 문서 목록과 검증 자료 페이지로 옮기고 링크만 둔다 — 화면을 보려는 사람이 문서 관리 정보를 먼저 지나지 않는다 (스펙 0133)
    # 첫 화면은 어떤 서비스인가 → 어떤 화면을 보면 되는가 → 이번 출시에 무엇이 드는가 → 지금 정하거나 재검토할 것 차례다.
    # 생성 방식·엔진·검증 결과는 검토 본문에 싣지 않는다 (스펙 0139)
    "INDEX": (("purpose", "이 서비스가 하는 일"), ("screens", "검토할 화면"), ("scope", "이번 출시 범위"),
              ("attention", "지금 정하거나 재검토할 것")),
    "DOCS": (("status", "승인 현황"), ("browse", "전체 문서")),
    # 목적 → 대표 화면·흐름 → 핵심 제한 → 지금 정할 것 → 상세·전체 규칙 → 근거와 문서 정보 순이다 (스펙 0107 §2.2 · 0111 §2.3)
    # 기능은 목적 → 주요 동작 → 제한 → 정할 것 → 상세 조건 → 관련 문서 차례다. 참조 정책의 규칙은 정책서에서 읽는다 (스펙 0139)
    "FN": (("overview", "한눈에 보기"), ("preview", "화면 미리보기"), ("behavior", "동작 설명"), ("limits", "핵심 제한"),
           ("undecided", "정해야 할 것"), ("spec", "상세 기능 명세"), ("related", "관련 문서")),
    # 요구사항은 무엇을 왜 → 출시 범위의 요구 → 남은 결정 → 요구 사이 충돌 → 정해진 값의 근거(확인 항목과 답) 차례다.
    # 다음 단계에 넘기는 내용·검증 경위·출처 경위는 원본에 있다 (스펙 0139)
    # 확인 항목과 답 전체는 본문이 아니라 결정 근거 페이지(RQE)다. 본문에는 결과·남은 결정과 그리로 가는 링크만 둔다 (스펙 0140)
    "RQD": (("overview", "한눈에 보기"), ("scope", "출시 범위와 요구사항"), ("decide", "남은 결정"),
            ("conflicts", "요구사항 간 충돌"), ("evidence", "결정 근거")),
    "RQE": (("summary", "확인 항목 현황"), ("list", "확인 항목과 답")),
    "REQ": (("summary", "요구사항 요약"), ("content", "요구사항 내용"), ("criteria", "수용 기준"),
            ("related", "관련 기능"), ("questions", "확인 질문과 답변"), ("undecided", "미결정")),
    "POL": (("overview", "한눈에 보기"), ("core", "핵심 수치"), ("rules", "규칙 본문"), ("exceptions", "예외"),
            ("states", "상태 전이"), ("related", "관련 기능")),
    "NFR": (("summary", "요약"), ("core", "요구 항목"), ("rest", "그 밖의 절"), ("related", "관련 문서")),
    # 사전 검토는 지금 권고와 판단 → 남은 위험 → 그 판단의 전제 → 사람이 정하거나 준비할 것 → 검토 범위와 한계 차례다.
    # 위험과 외부 의존은 원본 절 차례 그대로라 원문의 '위 표' 같은 앞뒤 참조가 맞는다 (스펙 0140)
    "PRE": (("overview", "한눈에 보기"), ("risks", "남은 위험"), ("basis", "판단의 전제"), ("decide", "사람이 정하거나 준비할 것"),
            ("scope", "검토 범위와 한계"), ("related", "관련 문서")),
    "TR": (("overview", "한눈에 보기"), ("risks", "남은 위험"), ("decisions", "기획 문서에 반영할 점"),
           ("rest", "검토 범위"), ("related", "관련 문서")),
    # 위에서 아래로 읽는 순서다: 하는 일 → 기본 화면과 사용 흐름(이동·정상 상태는 그 단계에) → 문제가 생겼을 때(단계별)
    # → 아직 정할 것(있을 때만) → 상세 자료 링크 (스펙 0133)
    "SCR": (("purpose", "이 화면에서 하는 일"), ("flow", "기본 화면과 사용 흐름"), ("problems", "문제가 생겼을 때"),
            ("open", "아직 정할 것"), ("more", "상세 자료")),
    # 화면 정의서의 상세 자료 — 적용 중인 결정·결정 이력·컴포넌트 설명 전체·상세 표·연관 동작 전체·검증 결과.
    # 검토 본문에서 뺀 것을 지우지 않고 여기에 둔다
    # 상세 자료는 컴포넌트 설명 → 상세 명세 → 연관 동작 → 적용 중인 결정(결론만) → 상태 시뮬레이션 차례다. 결정 이력(질문·대안·
    # 대화 기록)과 검증 정보는 원본과 검증 자료에 있다 (스펙 0139)
    "SCRD": (("notes", "컴포넌트 설명 전체"), ("spec", "상세 명세"), ("links", "연관 동작 전체"), ("current", "적용 중인 결정"),
             ("sim", "구성 요소 상태 시뮬레이션")),
    # 검증 자료 — 판정 코드·경로·생성 정보. 대시보드는 사람이 정할 것만 남기고 여기로 잇는다 (스펙 0132)
    # 검토 본문에서 뺀 조건 코드·경로·판정기 문구는 작성자가 여기서 읽는다 (스펙 0132 · 0139)
    "CHECKS": (("summary", "요약"), ("fails", "실패"), ("handoff", "개발 인계 조건"), ("notes", "주의"), ("gen", "생성 정보")),
    # 화면 구조는 그림 셋이다: 어떤 화면이 있는가, 작업마다 어느 화면으로 가는가, 조건에 따라 어디로 갈리는가.
    # 긴 설명과 이동 전체 표는 상세 자료에 접어 둔다 (스펙 0134 · 0135)
    "MAP": (("structure", "전체 화면 구성"), ("tasks", "주요 작업별 이동"), ("conditions", "조건에 따라 달라지는 이동"),
            ("more", "상세 자료")),
}
UI_PROPOSAL = "[UI 제안]"
# 상세 기능 명세에 접어 싣는 절 — 기능 정의서 양식의 규범 절 순서다
FN_SPEC = ("사용자와 권한", "진입 조건", "기본 흐름", "예외 흐름", "입력 항목", "입력 검증 규칙", "처리 결과",
           "출력 항목", "완료 조건")
CORE = {"NFR": ("요구 항목",), "PRE": ("기술 실현성과 위험", "기존 기능 중복", "외부 시스템 의존")}
SKIP = {"NFR": ("비기능 ID", "이름", "상태"), "PRE": ("사전 검토 ID", "권고", "개략 규모", "사람이 정할 것")}
TR_EVIDENCE = ("검토 대상 지문", "검토한 저장소", "영향 범위")
# 검토용 본문에 싣지 않는 검토 근거 — 지문은 판정기가 쓰는 값이다 (스펙 0139)
TR_HIDDEN = ("검토 대상 지문",)
DATED_NOTE_RX = re.compile(r"\s*\([^()]*\d{4}-\d{2}-\d{2}[^()]*\)")


def strip_dated(text):
    """날짜가 든 괄호(언제 누가 답했고 다시 물었는지) — 결정의 경위라 검토 본문에서 뺀다. `(Q-01 답변)` 같은 근거 참조는 둔다 (스펙 0139)."""
    return DATED_NOTE_RX.sub("", text)


# 개발 인계를 막는 까닭을 코드·경로 없이 읽는 말로 (스펙 0139). 판정기의 문구는 검증 자료에 그대로 있다
def status_reasons(doc):
    out = []
    for c, _, _, m in doc.get("handoff") or []:
        if c == "H2":
            out.append("승인 뒤 내용이 바뀌어 다시 승인해야 한다" if doc.get("status") == REREVIEW else "아직 승인되지 않았다")
        elif c == "H7":
            out.append("기술 검토 뒤 내용이 바뀌어 기술 검토를 다시 해야 한다" if "바뀌었다" in m
                       else "기술 검토에서 막혔다" if "차단" in m else "기술 검토가 아직 없다" if "없다" in m
                       else "기술 검토를 다시 확인해야 한다")
        else:
            out.append({"H1": "개발로 넘길 기능이 아니다", "H3": "정하지 않은 내용이 남아 있다", "H4": "근거 요구를 확인해야 한다",
                        "H5": "참조한 정책이 승인되지 않았다", "H6": "참조한 정책에 정하지 않은 내용이 남아 있다",
                        "H8": "비기능 요구가 승인되지 않았거나 정하지 않은 내용이 남아 있다"}.get(c, "개발 인계 조건을 확인해야 한다"))
    return list(dict.fromkeys(out))


def comp_status(doc, view):
    """현재 상태 — 승인 배지와 막는 까닭. 첫 출시가 아닌 기능은 인계 대상이 아니라고 적는다 (스펙 0139)."""
    if doc.get("scope") in ("후속", "제외"):
        return comp_badge(doc["status"]) + ' <span class="pl-why">첫 출시 대상이 아니다</span>'
    why = status_reasons(doc)
    if not why:
        return comp_badge(doc["status"]) + (' <span class="pl-why">개발로 넘길 수 있다</span>' if doc.get("handoff") == [] else "")
    return comp_badge(doc["status"]) + ' <span class="pl-why">%s</span>' % h(" · ".join(why))
FOLD_ROWS = 10     # 이보다 행이 많은 표는 접어 둔다
LINK_RX = re.compile(r"(?<![A-Za-z0-9-])((?:FN|POL|NFR|RQD|PRE|TR|REQ|SCR)-\d{3}|Q-\d{2,3})(?!\d)")
STEP_RX = re.compile(r"^(\d+)\.\s+(.*)$")
STEP_REF_RX = re.compile(r"(\d+)\s*단계")
SENTENCE_RX = re.compile(r"^(.+?[.다])(\s|$)")


# ── 링크 ───────────────────────────────────────────────────────────

def _href(view, did, up):
    """문서·요구사항·확인 항목 ID → 화면 상대 경로. 없는 ID 면 None — 끊긴 링크를 만들지 않는다."""
    page = view["pages"].get(did)
    if page:
        return up + quote(page)
    owner, anchor = view.get("anchors", {}).get(did, (None, None))
    page = view["pages"].get(owner) if owner else None
    # 확인 항목의 행은 요구사항 정의서 본문이 아니라 결정 근거 페이지에 있다 (스펙 0140)
    if page and Q_RX.fullmatch(did):
        page = questions_page(page)
    return (up + quote(page) + "#" + anchor) if page else None


def _id_link(view, did, up):
    href = _href(view, did, up)
    return '<a href="%s">%s</a>' % (h(href), h(did)) if href else h(did)


def _link_ids(html_text, view, up):
    """본문 HTML 의 글자 안 문서 ID 를 링크로 바꾼다. 태그 속성과 이미 있는 링크 안은 건드리지 않는다."""
    out, in_a = [], 0
    for part in re.split(r"(<[^>]+>)", html_text):
        if part.startswith("<"):
            if re.match(r"<a[\s>]", part):
                in_a += 1
            elif part.startswith("</a"):
                in_a = max(0, in_a - 1)
            out.append(part)
        elif in_a or not part:
            out.append(part)
        else:
            out.append(LINK_RX.sub(lambda m: _id_link(view, m.group(1), up), part))
    return "".join(out)


def _mark(html_text):
    """변환이 끝난 HTML 에서 표시 글자를 같은 컴포넌트 모양으로 감싼다 — 어느 문서에서나 같다 (스펙 0101 §2.2)."""
    for m, cls in zip(MARKS + (UI_PROPOSAL,), ("hypothesis", "undecided", "proposal")):
        html_text = html_text.replace(m, '<mark class="pl-tag pl-tag--%s">%s</mark>' % (cls, m))
    return html_text


# 기획 문서의 저장소 경로(`docs/planning/requirements/RQD-001-x.md`)는 그 문서 ID 로 보이고 링크한다 — 경로는 작성자 정보다 (스펙 0139)
DOC_PATH_RX = re.compile(r"`docs/planning/[^`]*?/([A-Z]+-\d{3})[^`/]*\.md`")


def _md(lines, view, up):
    lines = [DOC_PATH_RX.sub(r"\1", l) for l in lines]
    return _mark(_link_ids(_fold_tables(md_to_html(lines, heading_shift=0)), view, up))


LIST_TAG_RX = re.compile(r"<(/?)(ol|ul|li)\b[^>]*>")
# 업무 흐름도의 노드가 가리키는 자리 — 그림이 있는 기능은 상세 기능 명세의 이 두 절에 단다 (스펙 0215)
FLOW_ANCHORS = {"기본 흐름": "flow-b", "예외 흐름": "flow-e"}


def _anchor_items(html_text, anchor, numbers):
    """바깥 목록의 항목에 차례로 `anchor-N` 자리를 단다 — 업무 흐름도의 노드가 이 줄을 가리킨다 (스펙 0215).
    항목 안에 든 목록의 항목은 세지 않는다."""
    nums, depth, out, pos = list(numbers), 0, [], 0
    for m in LIST_TAG_RX.finditer(html_text):
        closing, tag = m.group(1), m.group(2)
        if tag != "li":
            depth += -1 if closing else 1
        elif not closing and depth == 1 and nums:
            out.append(html_text[pos:m.start()] + '<li id="%s-%d">' % (anchor, nums.pop(0)))
            pos = m.end()
    return "".join(out) + html_text[pos:]


def _fold_tables(html_text):
    def wrap(m):
        n = m.group(0).count("<tr>") - 1
        if n <= FOLD_ROWS:
            return m.group(0)
        return comp_fold("표 %d행" % n, m.group(0))
    return re.sub(r'<div class="scroll"><table class="grid">.*?</table></div>', wrap, html_text, flags=re.S)


# ── 공통 컴포넌트 (스펙 0101 §2.2) ───────────────────────────────────

TONES = {APPROVED: "ok", "통과": "ok", "진행": "ok", REREVIEW: "fail", "차단": "fail", "보류": "fail",
         DOC_FAIL: "fail", "조건부 진행": "warn", "조건부": "warn", NOT_RUN: "warn", "검토 중": "info", "초안": "muted",
         "폐기": "muted", "MVP": "info", "후속": "muted", "제외": "muted", "미결정": "undecided",
         HANDOFF_FAIL: "fail", LATER: "muted", EXCLUDED: "muted", "확정": "ok", "제안": "undecided",
         "승인 근거 확인됨": "ok", "근거 확인 필요": "warn", "미결정": "undecided"}


def comp_badge(text):
    t = text or "-"
    tone = TONES.get(t, "fail" if re.fullmatch(r"[DH]\d+(·[DH]\d+)*", t) or t.startswith("FAIL") else "muted")
    return '<span class="pl-badge pl-badge--%s">%s</span>' % (tone, h(t))


def comp_header(title, did, name, rel=None, badges=()):
    """문서 머리 — 제목은 사람이 읽는 이름이고, ID 와 원본 경로는 보조 줄이다 (스펙 0107 §2.1)."""
    meta = ('<span class="pl-src">원본 <code>%s</code></span>' % h(rel)) if rel else ""
    ident = '<span class="pl-id">%s</span>' % h(did) if did else ""
    return ('<header class="pl-page-head"><p class="pl-kind">%s</p><h1>%s</h1>'
            '<div class="pl-head-meta">%s%s%s</div></header>' % (h(title), h(name or did), ident, "".join(badges), meta))


def comp_summary(rows):
    """요약 칸 — (이름, 이미 이스케이프된 HTML[, id]) 행. 값이 비면 '정보 없음' 이다."""
    cells = "".join('<div><dt>%s</dt><dd%s>%s</dd></div>' % (h(r[0]), ' id="%s"' % r[2] if len(r) > 2 else "",
                                                             r[1] or '<span class="pl-empty">%s</span>' % EMPTY)
                    for r in rows)
    return '<dl class="pl-summary">%s</dl>' % cells


def comp_empty(text=EMPTY):
    return '<p class="pl-empty">%s</p>' % h(text)


def comp_links(view, ids, up, with_names=True):
    """관련 문서 목록 — ID 와 이름. 없는 ID 는 글자로 남는다."""
    if not ids:
        return ""
    names = view.get("names", {})
    items = "".join('<li>%s%s</li>' % (_id_link(view, i, up), (' <span class="pl-name">%s</span>' % h(names[i]))
                                       if with_names and names.get(i) else "") for i in ids)
    return '<ul class="pl-links">%s</ul>' % items


def comp_inline_links(view, ids, up):
    return ", ".join(_id_link(view, i, up) for i in ids)


def comp_steps(items, view, up, anchor=""):
    """번호 단계 카드 — 첫 문장만 보이고 원문 전체는 펼쳐서 본다. anchor 가 있으면 단계마다 `anchor-N` 자리를 둔다."""
    out = []
    for n, line in items:
        text = STEP_RX.match(line).group(2)
        m = SENTENCE_RX.match(text)
        head = m.group(1) if m and len(m.group(1)) < len(text) else text
        more = comp_fold("원문", "<p>%s</p>" % _mark(_link_ids(h(text), view, up))) if head != text else ""
        out.append('<li class="pl-step"%s><span class="pl-step-n">%d</span><div><p>%s</p>%s</div></li>'
                   % (' id="%s-%d"' % (anchor, n) if anchor else "", n, _mark(_link_ids(h(head), view, up)), more))
    return '<ol class="pl-steps">%s</ol>' % "".join(out) if out else ""


def comp_callout(tone, title, body_html):
    """안내 상자 — 예외·미결정·가설·확인 요청·FAIL 이 모두 이 한 모양이다."""
    return '<div class="pl-callout pl-callout--%s"><p class="pl-callout-title">%s</p>%s</div>' % (tone, h(title), body_html)


def mark_group(doc, mark):
    """남은 표시 하나의 분류. 후속·제외 문서의 표시는 모두 후속 출시로 미룬 것이다 (ADR h0103 결정 2)."""
    if doc.get("scope") in ("후속", "제외"):
        return "later"
    return MARK_OWNER.get(mark, "release")


Q_RX = re.compile(r"Q-\d{2,3}")
DECISION_SECTION = "미결정 사항"


def decision_key(doc, line):
    """같은 결정인지 가르는 열쇠 — 확인 항목 ID 가 있으면 그 ID 들(문서를 넘어 같다), 없으면 그 문서의 그 줄이다."""
    qs = sorted(set(Q_RX.findall(line)))
    return ("q",) + tuple(qs) if qs else ("line", doc.get("id") or doc.get("file"), _plain(line))


def decisions(doc, marks=None):
    """남은 결정 {분류: ([(열쇠, 절, 줄)] 고유 항목, 본문 표시 수)} (스펙 0111 §2.3).

    고유 항목은 `미결정 사항` 절에서 표시가 있는 줄이다. 그 절에 표시가 없으면 확인 항목 ID 가 같은 표시를 하나로 세고,
    ID 가 없는 줄은 하나씩 센다. 본문 표시 수는 판정기가 센 표시 전부다(인계 판정이 보는 수와 같다)."""
    marks = doc["marks"] if marks is None else marks
    listed = [x for x in marks if x[0] == DECISION_SECTION]
    out = {}
    for sec, m, line in marks:
        out.setdefault(mark_group(doc, m), [[], 0])[1] += 1
    for sec, m, line in listed or marks:
        items = out[mark_group(doc, m)][0]
        key = decision_key(doc, line)
        if key not in [k for k, _, _ in items]:
            items.append((key, sec, line))
    return {k: (v[0], v[1]) for k, v in out.items()}


def _decision_title(title, unique, seen):
    return "%s %d건" % (title, unique) + (" · 본문 표시 %d곳" % seen if seen != unique else "")


def comp_marks(marks, doc=None):
    """남은 결정 — 분류마다 다른 안내 상자다. 고유 항목을 보이고, 같은 결정이 본문에 나온 줄은 펼쳐 본다 (스펙 0106 §2.2 · 0111 §2.3)."""
    doc = doc or {}
    got = decisions(doc, marks)
    out = []
    for key, tone, title in MARK_GROUPS:
        if key not in got:
            continue
        items, seen = got[key]
        body = "<ul>%s</ul>" % "".join('<li><b>%s</b> — %s</li>' % (h(sec), _mark(h(_plain(line)))) for _, sec, line in items)
        if seen != len(items):
            body += comp_fold("표시가 있는 줄 %d곳" % seen, "<ul>%s</ul>" % "".join(
                '<li><b>%s</b> — %s</li>' % (h(sec), _mark(h(_plain(line))))
                for sec, m, line in marks if mark_group(doc, m) == key))
        out.append(comp_callout(tone, _decision_title(title, len(items), seen), body))
    return "".join(out)


def comp_confirm(questions, view, up):
    """확인 요청 — 답이 없는 확인 항목."""
    open_q = [q for q in questions if not q.get("답변")]
    if not open_q:
        return ""
    items = "".join('<li>%s %s</li>' % (_id_link(view, q["ID"], up), h(q.get("질문", ""))) for q in open_q)
    return comp_callout("confirm", "답이 없는 확인 항목 %d건" % len(open_q), "<ul>%s</ul>" % items)


def comp_fold(title, body_html, open_=False, anchor=""):
    return '<details class="pl-fold"%s%s><summary>%s</summary><div class="pl-fold-body">%s</div></details>' % (
        ' id="%s"' % h(anchor) if anchor else "", " open" if open_ else "", h(title), body_html)


def sec_anchor(name):
    """원본 절로 가는 앵커 — 요약에서 상세의 그 절로 내려간다 (스펙 0107 §2.1)."""
    return "sec-" + re.sub(r"\s+", "-", name.strip())


def _doc_of(view, did):
    return next((x for x in view["docs"] if x["id"] == did), None)


def comp_preview(view, doc, up):
    """기능 정의서의 화면 미리보기 — 그 기능을 가리키는 화면 정의서의 와이어프레임. 없으면 왜 없는지 보인다 (스펙 0103 · 0114)."""
    scrs = [d for d in view["docs"] if d["kind"] == "SCR" and d["id"] in doc.get("screens", [])]
    if not scrs:
        if doc.get("screen_none"):
            return '<div class="pl-preview"><p class="pl-empty">화면이 필요 없는 기능이다: %s</p></div>' % h(doc["screen_none"])
        return '<div class="pl-preview"><p class="pl-empty">이 기능의 화면 정의서가 아직 없다.</p></div>'
    return "".join(_scr_preview(view, s, up) for s in sorted(scrs, key=lambda s: s["id"]))


def scr_layout(doc):
    return parse_layout(_sec(doc, LAYOUT_SECTION)) if _sec(doc, LAYOUT_SECTION) else None


def _layout_ctx(doc):
    """와이어프레임 그리기의 재료 — 시간표는 예시 데이터에서 만든다."""
    sample = _wf_table(doc, "예시 데이터")
    tones = {}
    for r in sample:
        if r.get("상태") and r["상태"] not in tones:
            tones[r["상태"]] = len(tones) % WF_TONES + 1
    # 입력 요소의 설명 패널은 `## 입력 항목` 표의 행을 함께 보인다 — 값은 그 표 한 곳에서 관리한다 (스펙 0127)
    inputs = {r.get("항목", "").strip(): r for r in _wf_table(doc, "입력 항목") if r.get("항목")}
    return {"timetable": _wf_timetable(sample, tones), "sample": sample, "inputs": inputs}


def _scr_preview(view, scr, up):
    lay = scr_layout(scr)
    if not lay or not lay["variants"]:
        return comp_wireframe(view, scr, up)
    return ('<div class="pl-preview-lo"><p class="pl-wf-head">%s %s</p>%s</div>'
            % (_id_link(view, scr["id"], up), h(scr["name"]), render_pair(lay, "기본", _layout_ctx(scr))))


# ── 와이어프레임 (스펙 0103 · ADR h0101) ─────────────────────────────
# 화면 정의서의 표만 읽는다. 시뮬레이션은 표 글자의 대응(요소 이름·상태 이름·상태 값)으로만 정한다.
WF_TIME_RX = re.compile(r"^(다음 날\s*)?(\d{1,2}):(\d{2})$")
WF_TONES = 6


def _wf_table(doc, name):
    rows = _table_rows(_sec(doc, name))
    return [dict(zip(rows[0], r)) for r in rows[1:]] if len(rows) > 1 else []


def _wf_minutes(text):
    m = WF_TIME_RX.match(text.strip())
    if not m:
        return None
    return (24 * 60 if m.group(1) else 0) + int(m.group(2)) * 60 + int(m.group(3))


UI_REF_RX = re.compile(r"(?<![A-Za-z0-9-])(UI-\d{2})(?!\d)")
# 결정 상태 → 와이어프레임 표시. 확정은 표시가 없다 — 정상 명세로 읽힌다 (스펙 0114 §2.3)
UI_FLAG = {"제안": ("proposal", "UI 제안"), "재검토 필요": ("undecided", "재검토"), "보류": ("hold", "보류"),
           "제외": ("undecided", "제외")}


def ui_decisions(doc):
    """화면 정의서의 UI 결정 {ID: 행}."""
    return {x["ID"]: x for x in doc.get("ui_decisions") or []}


def _wf_flags(row, dec=None):
    out = ""
    src = row.get("출처", "").strip()
    if src == UI_PROPOSAL:
        out += '<span class="pl-wf-flag pl-wf-flag--proposal">UI 제안</span>'
    for did in dict.fromkeys(UI_REF_RX.findall(src)):
        st = (dec or {}).get(did, {}).get("결정", "")
        if st in UI_FLAG:
            out += '<span class="pl-wf-flag pl-wf-flag--%s">%s %s</span>' % (UI_FLAG[st][0], h(UI_FLAG[st][1]), h(did))
    if MARKS[1] in " ".join(row.values()):
        out += '<span class="pl-wf-flag pl-wf-flag--undecided">미결정</span>'
    return out


def ui_replaced(dec):
    """확정한 결정이 대신한 결정 {대체된 ID: 대신한 ID}. 질문이 `UI-17 변경:` 으로 시작하는 확정 결정과 `제외` 한 대상의 쌍이다.
    특정 ID 를 보지 않는다 — 결정 상태와 질문 형식만으로 정한다 (스펙 0132)."""
    out = {}
    for x in dec.values():
        m = UI_CHANGE_RX.match(x.get("질문", ""))
        if m and x.get("결정") == "확정" and dec.get(m.group(1), {}).get("결정") == "제외":
            out[m.group(1)] = x["ID"]
    return out


def ui_status(x, dec):
    """결정 상태의 화면 글자. 내부 값(`제외`)은 그대로 두고, 대체 관계가 있으면 사람이 읽는 말로 바꾼다."""
    rep = ui_replaced(dec)
    if x["ID"] in rep:
        return "%s로 대체됨" % rep[x["ID"]]
    m = UI_CHANGE_RX.match(x.get("질문", ""))
    if m and rep.get(m.group(1)) == x["ID"]:
        return "확정 · %s 대체" % m.group(1)
    return x["결정"]


def ui_topic(x):
    """결정의 주제 — 질문에서 `UI-17 변경:` 머리를 뗀다. 대체 관계는 상태 글자가 말한다."""
    return UI_CHANGE_RX.sub("", x.get("질문", "")).strip()


def _status_chip(x, dec):
    text = ui_status(x, dec)
    tone = "done" if x["결정"] in ("확정", "보류") else ("past" if x["결정"] == "제외" else "open")
    return '<span class="pl-ui-st pl-ui-st--%s">%s</span>' % (tone, h(text))


def _ui_links(html_text, dec, page=""):
    """글 속 `UI-01` 을 그 결정으로 잇고 결정 상태를 붙인다. 대체된 결정은 무엇으로 대체됐는지 보인다."""
    def sub(m):
        x = dec.get(m.group(1))
        if not x:
            return m.group(0)
        return '<a href="%s#%s">%s</a> %s' % (h(page), m.group(1).lower(), m.group(1), _status_chip(x, dec))
    return UI_REF_RX.sub(sub, html_text)


def _wf_timetable(sample, tones):
    """시간표 — 예시 데이터의 첫 칸(행 이름)·시작·종료·상태. 칸이 없거나 시각을 읽지 못하면 ""."""
    if not sample or not {"시작", "종료", "상태"} <= set(sample[0]):
        return ""
    first = next(iter(sample[0]))
    spans = []
    for r in sample:
        a, b = _wf_minutes(r["시작"]), _wf_minutes(r["종료"])
        if a is None or b is None or b <= a:
            continue
        spans.append((r[first], a, b, r))
    if not spans:
        return ""
    lo, hi = min(s[1] for s in spans) // 60 * 60, -(-max(s[2] for s in spans) // 60) * 60
    span = hi - lo
    step = max(1, span // 60 // 8) * 60
    ticks = "".join('<span style="left:%.4f%%">%02d:00</span>' % ((m - lo) * 100 / span, (m // 60) % 24)
                    for m in range(lo, hi + 1, step))
    rows = []
    for name in dict.fromkeys(s[0] for s in spans):
        bars = []
        for _, a, b, r in (s for s in spans if s[0] == name):
            st = r["상태"]
            extra = " · ".join(v for k, v in r.items() if k not in (first, "시작", "종료", "상태") and v and v != "-")
            bars.append('<div class="pl-wf-bar pl-wf-tone-%d" data-wf-status="%s" style="left:%.4f%%;width:%.4f%%" '
                        'title="%s %s~%s"><b>%s</b>%s</div>'
                        % (tones[st], h(st), (a - lo) * 100 / span, (b - a) * 100 / span, h(st), h(r["시작"]),
                           h(r["종료"]), h(st), (" " + h(extra)) if extra else ""))
        rows.append('<div class="pl-wf-row"><span class="pl-wf-rowname">%s</span><div class="pl-wf-track">%s</div></div>'
                    % (h(name), "".join(bars)))
    legend = "".join('<span class="pl-wf-bar pl-wf-tone-%d pl-wf-key">%s</span>' % (i, h(k)) for k, i in tones.items())
    return ('<div class="pl-wf-scroll"><div class="pl-wf-timetable"><div class="pl-wf-row pl-wf-axis"><span></span>'
            '<div class="pl-wf-ticks">%s</div></div>%s</div></div><div class="pl-wf-legend">%s</div>'
            % (ticks, "".join(rows), legend))


def _wf_component(i, row, inputs, sample, tones, dec=None):
    name, kind = row.get("요소", ""), row.get("종류", "")
    flags = _wf_flags(row, dec)
    attr = 'data-wf-el="%d" tabindex="0"' % i
    if kind == "영역":
        return '<div class="pl-wf-c pl-wf-area" %s><span class="pl-wf-label">%s</span>%s</div>' % (attr, h(name), flags)
    if kind == "제목":
        return '<p class="pl-wf-c pl-wf-title" %s>%s%s</p>' % (attr, h(name), flags)
    if kind == "안내":
        return '<div class="pl-wf-c pl-wf-notice" %s>%s%s</div>' % (attr, h(name), flags)
    if kind == "버튼":
        return '<button type="button" class="pl-wf-c pl-wf-btn" %s>%s%s</button>' % (attr, h(name), flags)
    if kind in ("입력", "선택"):
        mode = next((x.get("입력 방식", "") for x in inputs if x.get("항목") and (x["항목"] in name or name in x["항목"])),
                    "선택" if kind == "선택" else "글자")
        field = ('<input type="date" class="pl-wf-date" aria-label="%s">' % h(name) if mode == "날짜"
                 else '<span class="pl-wf-field">%s</span>' % h(mode))
        return '<label class="pl-wf-c pl-wf-input" %s><span class="pl-wf-label">%s</span>%s%s</label>' % (
            attr, h(name), field, flags)
    if kind == "시간표":
        return '<div class="pl-wf-c pl-wf-tt" %s><span class="pl-wf-label">%s</span>%s%s</div>' % (
            attr, h(name), flags, _wf_timetable(sample, tones) or comp_empty("예시 데이터에 시작·종료·상태 칸이 없다"))
    if kind == "표":
        body = comp_table(list(sample[0]), [[h(v) for v in r.values()] for r in sample]) if sample else comp_empty()
        return '<div class="pl-wf-c pl-wf-table" %s><span class="pl-wf-label">%s</span>%s%s</div>' % (
            attr, h(name), flags, body)
    if kind == "목록":
        items = "".join("<li>%s</li>" % h(next(iter(r.values()))) for r in sample) if sample else ""
        return '<div class="pl-wf-c pl-wf-list" %s><span class="pl-wf-label">%s</span>%s<ul>%s</ul></div>' % (
            attr, h(name), flags, items)
    return '<span class="pl-wf-c pl-wf-chip" %s>%s%s</span>' % (attr, h(name), flags)


def comp_wireframe(view, scr, up):
    """화면설계서 — 화면 정의서 하나의 와이어프레임과 상태 시뮬레이션. 틀은 화면과 상관없이 같다 (스펙 0103 §2.3)."""
    comps, inputs = _wf_table(scr, "구성 요소"), _wf_table(scr, "입력 항목")
    actions, states, moves = _wf_table(scr, "동작"), _wf_table(scr, "화면 상태"), _wf_table(scr, "화면 이동")
    sample = _wf_table(scr, "예시 데이터")
    dec = ui_decisions(scr)
    tones = {}
    for r in sample:
        if r.get("상태") and r["상태"] not in tones:
            tones[r["상태"]] = len(tones) % WF_TONES + 1
    names = [c.get("요소", "") for c in comps]

    def hits(text):
        return [i for i, n in enumerate(names) if n and n in text]

    st_data = [{"name": s.get("상태", ""), "when": s.get("언제", ""), "show": s.get("보이는 것", ""),
                "els": hits(s.get("보이는 것", "")),
                "statuses": [k for k in tones if k in s.get("보이는 것", "") + " " + s.get("상태", "")]} for s in states]
    act_data = [{"els": hits(a.get("동작", "")), "what": a.get("동작", ""), "result": a.get("결과", ""),
                 "state": next((j for j, s in enumerate(states) if s.get("상태") and s["상태"] in a.get("결과", "")), -1)}
                for a in actions]
    buttons = "".join('<button type="button" data-wf-state="%d" aria-pressed="false">%s</button>' % (j, h(s["name"]))
                      for j, s in enumerate(st_data))
    infos = "".join('<div data-wf-info="%d"><p><b>%s</b> <span class="pl-name">%s</span></p><p>%s</p>'
                    '<p class="pl-wf-src">출처 %s</p></div>'
                    % (i, h(c.get("요소", "")), h(c.get("종류", "")), _mark(h(c.get("설명", ""))),
                       _ui_links(_mark(_link_ids(h(c.get("출처", "")), view, up)), dec, up + quote(detail_page(scr["page"]))))
                    for i, c in enumerate(comps))
    move_items = "".join('<li>%s → %s</li>' % (h(m.get("동작", "")), _link_ids(_mark(h(m.get("이동할 화면", ""))), view, up))
                         for m in moves)
    data = json.dumps({"states": st_data, "actions": act_data}, ensure_ascii=False, sort_keys=True).replace("</", "<\\/")
    return ('<div class="pl-wf" data-wf="%s">'
            '<div class="pl-wf-head"><span class="pl-id">%s</span> %s <span class="pl-name">관련 기능 %s</span></div>'
            '<p class="pl-wf-ribbon">예시 데이터 — 화면을 보이기 위한 예시이고 업무 규칙이 아니다. 서버에 연결하지 않는다. '
            '상태 전환은 모의 동작이고 실제 저장·처리·알림을 확인한 것이 아니다. 색·글꼴 같은 시각 디자인은 정하지 않았다.</p>'
            '<div class="pl-wf-states" role="group" aria-label="화면 상태">%s</div>'
            '<p class="pl-wf-size"><button type="button" data-wf-narrow aria-pressed="false">작은 화면 폭으로 보기</button></p>'
            '<div class="pl-wf-banner" role="status" hidden></div>'
            '<div class="pl-wf-body"><div class="pl-wf-frame">%s</div>'
            '<aside class="pl-wf-info"><p class="pl-empty">요소를 누르면 설명과 출처가 보인다</p></aside></div>'
            '<div class="pl-wf-infos" hidden>%s</div>'
            '<div class="pl-wf-moves"><p class="pl-wf-label">화면 이동</p>%s</div>'
            '<script type="application/json" class="pl-wf-data">%s</script></div>'
            % (h(scr["id"]), _id_link(view, scr["id"], up), h(scr["name"]),
               comp_inline_links(view, scr["scr_features"], up) or "-", buttons,
               "".join(_wf_component(i, c, inputs, sample, tones, dec) for i, c in enumerate(comps)) or comp_empty(),
               infos, ("<ul>%s</ul>" % move_items) if move_items else comp_empty(), data))


def comp_region(rid, title, body_html):
    return '<section class="pl-region" data-region="%s"><h2 id="r-%s">%s</h2>%s</section>' % (
        rid, rid, h(title), body_html or comp_empty())


def comp_toc(kind, regions=None):
    items = "".join('<li><a href="#r-%s">%s</a></li>' % (rid, h(t)) for rid, t in (regions or TEMPLATES[kind]))
    return '<nav class="pl-toc" aria-label="이 문서"><p class="pl-toc-title">목차</p><ol>%s</ol></nav>' % items


def comp_stats(items):
    """수 카드 묶음 — (이름, 값). 값이 없으면 '정보 없음' 이다."""
    cells = "".join('<div class="pl-stat"><p class="pl-stat-v">%s</p><p class="pl-stat-k">%s</p></div>'
                    % (h(str(v)) if v not in (None, "") else h(EMPTY), h(k)) for k, v in items)
    return '<div class="pl-stats">%s</div>' % cells


def comp_table(head, rows):
    trs = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % c for c in r) for r in rows)
    return ('<div class="scroll"><table class="grid"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
            % ("".join("<th>%s</th>" % h(c) for c in head), trs))


def comp_flow(svg, caption):
    """업무 흐름도 — 그림이 이미 SVG 라 스크립트 없이 보이고, 확대·이동 도구만 스크립트가 단다 (스펙 0130)."""
    return ('<figure class="pl-diagram pl-flow" data-done="1"><div class="diagram">%s</div><figcaption>%s</figcaption></figure>'
            % (svg, h(caption)))


def comp_diagram(src, caption):
    return ('<figure class="pl-diagram"><div class="diagram" role="img" aria-label="%s"></div>'
            '<pre class="mmd" hidden>%s</pre><figcaption>%s</figcaption></figure>' % (h(caption), h(src), h(caption)))


# 내용이 없으면 영역째 빼는 영역 — 빈 제목을 읽고 지나가지 않게 한다 (스펙 0133)
SKIP_EMPTY = {"SCR": ("problems", "open"), "MAP": ("tasks", "conditions"), "FN": ("undecided",),
              "POL": ("core", "exceptions", "states"), "RQD": ("decide", "conflicts", "evidence"), "TR": ("decisions", "rest"),
              "INDEX": ("attention",), "SCRD": ("current", "links", "sim"), "REQ": ("questions", "undecided"),
              "PRE": ("basis", "risks", "decide", "scope", "related")}


def _render(view, kind, regions, depth, current, title, diagrams=False, head=""):
    keep = [(rid, t) for rid, t in TEMPLATES[kind] if rid not in SKIP_EMPTY.get(kind, ()) or regions.get(rid)]
    body = head + comp_toc(kind, keep) + "".join(comp_region(rid, t, regions.get(rid, "")) for rid, t in keep)
    return _page(view, title, body, depth, current, diagrams, legacy=kind == "MAP")


# ── 셸·탐색 ─────────────────────────────────────────────────────────

def handoff_cell(doc, view):
    """개발 인계 칸 (ADR 0087 결정 5). 후속·제외 기능은 인계 대상이 아니라고 보인다 (스펙 0106 §2.3)."""
    if doc.get("scope") == "후속":
        return LATER
    if doc.get("scope") == "제외":
        return EXCLUDED
    if doc["handoff"] is None:
        return NOT_RUN if not view["handoff_ok"] else "-"
    if doc["handoff"]:
        return HANDOFF_FAIL
    return DOC_FAIL if view["fails"] else PASS


def comp_handoff(doc, view):
    # 조건 코드 대신 읽는 까닭을 쓴다 — 코드와 판정기 문구는 검증 자료에 있다 (스펙 0139)
    why = " · ".join(status_reasons(doc)) if handoff_cell(doc, view) == HANDOFF_FAIL else ""
    return comp_badge(handoff_cell(doc, view)) + (' <span class="pl-why">%s</span>' % h(why) if why else "")


def remaining(doc):
    """목록 칸의 남은 결정 — 고유 항목 수, 본문 표시가 더 많으면 괄호로 (`후속 5 (표시 17)`). 없으면 "-"."""
    got = decisions(doc)
    short = {"release": "출시 전", "later": "후속", "design": "설계", "ops": "운영"}
    return " · ".join("%s %d" % (short[k], len(got[k][0])) + (" (표시 %d)" % got[k][1] if got[k][1] != len(got[k][0]) else "")
                      for k, _, _ in MARK_GROUPS if k in got) or "-"


def _search_attr(d):
    return h(("%s %s" % (d["id"] or d["file"], d["name"])).lower())


def area_of(doc):
    """기능의 업무 묶음 — `업무 영역` 절, 없으면 사용자와 권한의 첫 역할이다 (스펙 0109 §2.1). (이름, 절에서 왔는가)."""
    if doc.get("area"):
        return doc["area"], True
    roles = _roles(doc)
    return (roles[0] if roles else "분류 없음"), False


def areas(view):
    """업무별 기능 [(업무, [기능])] — 기능 번호 순으로 처음 나온 업무부터다."""
    out = {}
    for d in view["docs"]:
        if d["kind"] == "FN":
            out.setdefault(area_of(d)[0], []).append(d)
    return list(out.items())


def _nav_link(up, d, current):
    # 사람이 읽는 이름이 먼저이고 ID 는 보조다 (스펙 0107 §2.1)
    return ('<a href="%s%s" data-row data-search="%s"%s>%s <span class="pl-name">%s</span></a>'
            % (up, h(quote(d["page"])), _search_attr(d), ' aria-current="page"' if d["page"] == current else "",
               h(d["name"] or d["id"] or d["file"]), h(d["id"] if d["name"] else "")))


def _nav(view, up, current):
    out = ['<button type="button" class="pl-menu" aria-expanded="false" aria-controls="pl-nav-body">메뉴</button>',
           '<div id="pl-nav-body" class="pl-nav-body">',
           '<input type="search" id="dd-q" class="pl-search" placeholder="ID·이름 검색" aria-label="문서 검색">',
           '<a href="%sindex.html"%s>대시보드</a>' % (up, ' aria-current="page"' if current == "index" else "")]
    groups = areas(view)
    if groups:
        out.append('<p class="pl-nav-label">업무별 기능</p>')
        for area, ds in groups:
            here = any(d["page"] == current for d in ds)
            out.append('<details class="pl-group"%s><summary>%s <span class="pl-n">%d</span></summary>'
                       % (" open" if here or current == "index" else "", h(area), len(ds)))
            out += [_nav_link(up, d, current) for d in ds]
            out.append("</details>")
    out.append('<p class="pl-nav-label">문서 종류별</p>')
    for kind, label in KINDS:
        docs = [d for d in view["docs"] if d["kind"] == kind]
        if not docs:
            continue
        here = kind != "FN" and any(d["page"] == current or any(r["page"] == current for r in d.get("req_detail", []))
                                    for d in docs)
        out.append('<details class="pl-group"%s><summary>%s <span class="pl-n">%d</span></summary>'
                   % (" open" if here else "", label, len(docs)))
        out += [_nav_link(up, d, current) for d in docs]
        out.append("</details>")
    out.append("</div>")
    return "".join(out)


def _page(view, title, body, depth, current, diagrams=False, legacy=False):
    up = "../" * depth
    meta = view["meta"]
    # 머리의 기준 커밋·생성 시각은 실행마다 바뀐다 — 재현성 비교는 data-volatile 안을 뺀다 (스펙 0101 §2.7)
    # 엔진 표시는 하네스 커밋마다 바뀌므로 함께 동적 값 자리에 둔다 (스펙 0106 §2.4)
    # 엔진·커밋·생성 시각과 판정 결과는 검증 자료 페이지에 있다. 머리에는 그리로 가는 링크만 둔다 (스펙 0111 §2.3 · 0132)
    # 검토 페이지의 머리에는 검증 자료로 가는 링크를 두지 않는다 — 검증 자료는 작성자가 직접 연다 (스펙 0139).
    # 화면 구조 페이지(legacy)는 스펙 0139 범위 밖이라 이전 머리를 그대로 쓴다
    meta_html = ('<a class="pl-gen" href="%schecks.html">검증 자료</a>' % up) if legacy or current == "checks" else ""
    scripts = ("mermaid.min.js", "planning.js") if diagrams else ("planning.js",)
    return shell_page(title, view["site"], view["site"], meta_html, _nav(view, up, current),
                      '<div class="pl-doc">%s</div>' % body, depth=depth, scripts=scripts, styles=("planning.css",))


def _engine_note(view):
    """화면을 만든 엔진이 저장소에 설치된 하네스와 다르면 알린다 (스펙 0106 §2.4)."""
    meta = view["meta"]
    if not meta.get("mismatch"):
        return ""
    return comp_callout("warn", "이 화면은 저장소에 설치된 하네스와 다른 엔진으로 만들었다",
                        "<p>화면을 만든 엔진: %s. 저장소에 설치된 하네스: %s. 저장소에서 <code>./harness plan-docs-check</code> 를 "
                        "돌린 결과와 다를 수 있다. 하네스를 다시 설치하거나 설치된 하네스로 다시 렌더한다.</p>"
                        % (h(meta.get("engine")), h(meta.get("installed"))))


def _purpose_blocks(lines):
    """`배경과 목표` 의 앞부분 — 둘째 문단까지와 그 사이의 표. 문단이 가리키는 표를 떼지 않는다 (스펙 0111 §2.3)."""
    out, cur, paras = [], [], 0
    for line in list(lines) + [""]:
        if line.strip():
            cur.append(line)
            continue
        if cur:
            out += cur + [""]
            paras += not cur[0].lstrip().startswith(("|", "- ", "* "))
            cur = []
            if paras >= 2:
                break
    return out


def comp_review_items(d):
    """원문 검토 사항 — 판정기가 찾은 원문의 어긋남. 화면은 어느 쪽이 맞는지 정하지 않는다 (스펙 0111 §2.2)."""
    items = d.get("review_items") or []
    if not items:
        return ""
    return comp_callout("muted", "원문 검토 사항 %d건" % len(items),
                        "<ul>%s</ul>" % "".join("<li>%s: 문단은 '%s' 라고 하지만 %s의 표에는 %d행이 있다. 맞는 쪽을 요청자가 정한다.</li>"
                                                 % (h(x["section"]), h(x["said"]), h(x["where"]),
                                                    x["rows"]) for x in items))


def drop_none_cols(lines, names=()):
    """Markdown 표에서 본문 칸이 모두 '없음'·'-'·빈 칸인 열과, 머리가 `names` 인 열을 뺀다. 표가 아닌 줄과 다른 열은
    그대로다 (스펙 0139)."""
    rows = [i for i, l in enumerate(lines) if l.strip().startswith("|")]
    if len(rows) < 3:
        return lines
    cells = {i: [c.strip() for c in lines[i].strip().strip("|").split("|")] for i in rows}
    width = len(cells[rows[0]])
    empty = [k for k in range(width) if all(k < len(cells[i]) and cells[i][k] in ("없음", "-", "") for i in rows[2:])
             or cells[rows[0]][k] in names]
    if not empty:
        return lines
    out = list(lines)
    for i in rows:
        out[i] = "| " + " | ".join(c for k, c in enumerate(cells[i]) if k not in empty) + " |"
    return out


def _rqd_purpose(view, d):
    """서비스 목적 — `서비스 요약` 이 있으면 그 문단, 없으면 `배경과 목표` 의 둘째 문단까지와 그 사이 표 (스펙 0109 §2.2 · 0111 §2.3)."""
    href = "%s#r-overview" % quote(d["page"])
    body = ('<p class="pl-lead">%s</p>' % _link_ids(h(d["summary"]), view, "") if d.get("summary")
            else _md(_purpose_blocks(_sec(d, "배경과 목표")), view, ""))
    return ('<h3><a href="%s">%s</a></h3>' % (h(href), h(d["name"])) + body + comp_review_items(d)
            + '<p class="pl-more"><a href="%s">배경과 목표 전체</a></p>' % h(href))


def _fn_item(view, d, up=""):
    return '<li><a href="%s%s">%s</a> <span class="pl-name">%s</span></li>' % (up, h(quote(d["page"])), h(d["name"]), h(d["id"]))


def _open_ui(d):
    """화면의 정할 UI 수 — `사용 흐름 2 · 구성·표현 3`. 없으면 "-"."""
    counts = {}
    for x in ui_decisions(d).values():
        if x["결정"] in ("제안", "재검토 필요"):
            counts[x["분류"]] = counts.get(x["분류"], 0) + 1
    return " · ".join("%s %d" % (c, counts[c]) for c in UI_CLASS_ORDER if c in counts) or "-"


def _first_sentence(text):
    """첫 문장 — 마침표로 끝나는 첫 문장을 통째로 돌려준다. 글자 수로 자르지 않는다."""
    head, sep, _ = text.partition(". ")
    return head + "." if sep else text


def _issue_rows(rows, up, view):
    return [[h(c), _id_link(view, i, up) if i else "-", h(r), h(m)] for c, i, r, m in rows]


def _count(doc, mark):
    return sum(1 for _, m, _ in doc["marks"] if m == mark)


# ── 대시보드 (스펙 0101 §2.4) ─────────────────────────────────────────

def _index_columns(kind):
    if kind in NORMATIVE_KINDS:
        last = "개발 인계" if kind == "FN" else "참조하는 기능"
        return ["ID", "이름", "문서 상태", "승인", "남은 결정", last]
    return {"RQD": ["ID", "이름", "요구사항 수"], "PRE": ["ID", "이름", "권고"],
            "TR": ["ID", "이름", "대상 기능", "판정"], "SCR": ["ID", "화면명", "문서 상태", "관련 기능"],
            "MAP": ["ID", "이름", "문서 상태"]}[kind]


def _index_cells(kind, d, view):
    if kind in NORMATIVE_KINDS:
        last = (comp_handoff(d, view) if kind == "FN"
                else "모든 기능" if kind == "NFR"
                else comp_inline_links(view, d["referrers"], "") or "-")
        return [h(d["state"] or "-"), comp_badge(d["status"]), h(remaining(d)), last]
    if kind == "RQD":
        return [str(len(d["reqs"]))]
    if kind == "PRE":
        return [comp_badge(d["verdict"])]
    if kind == "SCR":
        return [h(d["state"] or "-"), comp_inline_links(view, d["scr_features"], "") or "-"]
    if kind == "MAP":
        return [h(d["state"] or "-")]
    return [_id_link(view, d["target"], "") if d["target"] else "-", comp_badge(d["verdict"])]


def _scope_rows(view, fns, up=""):
    """이번 출시 기능 — 업무마다 기능, 하는 일, 화면, 상태 한 표다. 화면별 기능 연결·첫 출시 목록·업무별 기능을 합친 것이다.
    화면 칸은 화면 정의서, 화면이 필요 없는 자동 처리(이유), 아직 화면 정의가 필요한 기능을 나눠 적는다 (스펙 0139)."""
    out = []
    for area, ds in areas(view):
        ds = [d for d in ds if d in fns]
        if not ds:
            continue
        rows = []
        for d in ds:
            if d["screens"]:
                screen = comp_inline_links(view, d["screens"], up)
            elif d.get("screen_none"):
                screen = '화면 필요 없음 <span class="pl-why">%s</span>' % h(_first_sentence(d["screen_none"]))
            else:
                screen = '<span class="pl-badge pl-badge--undecided">화면 정의 필요</span>'
            rows.append(['<a href="%s%s">%s</a> <span class="pl-name">%s</span>' % (up, h(quote(d["page"])), h(d["name"]), h(d["id"])),
                         h(d["description"]) or '<span class="pl-empty">%s</span>' % EMPTY, screen, comp_status(d, view)])
        out.append("<h3>%s <span class=\"pl-count\">%d개</span></h3>" % (h(area), len(ds))
                   + comp_table(["기능", "하는 일", "화면", "상태"], rows))
    return "".join(out)


def index_page(view):
    docs = view["docs"]
    by = lambda k: [d for d in docs if d["kind"] == k]
    norm = [d for d in docs if d["kind"] in NORMATIVE_KINDS]
    fns = by("FN")
    first = [d for d in fns if d.get("scope") not in ("후속", "제외")]
    later = [d for d in fns if d.get("scope") in ("후속", "제외")]
    regions = {}
    rqds = by("RQD")
    users = "".join(_md(drop_none_cols(_sec(d, "사용자")), view, "") for d in rqds if _sec(d, "사용자"))
    regions["purpose"] = ("".join(_rqd_purpose(view, d) for d in rqds) or comp_empty("요구사항 정의서가 없다")) + (
        "<h3>주요 사용자</h3>" + users if users else "")
    regions["scope"] = (_scope_rows(view, first)
                        + ("<h3>다음 출시로 미룬 기능</h3><ul class=\"pl-links\">%s</ul>" % "".join(_fn_item(view, d) for d in later)
                           if later else "")
                        + '<p class="pl-more"><a href="documents.html">전체 문서 목록</a> — 요구사항·기능·정책·검토서를 종류별로 본다</p>')
    scrs = by("SCR")
    att = []
    if view["fails"]:
        att.append(comp_callout("fail", "형식 검사에서 고칠 것이 %d건 있다" % len(view["fails"]),
                                "<p>작성자가 고친 뒤 다시 만든다. 내용 검토는 그대로 해도 된다.</p>"))
    rere = [d for d in norm if d["status"] == REREVIEW]
    if rere:
        att.append(comp_callout("fail", "재검토 필요 %d건" % len(rere), '<ul class="pl-links">%s</ul>' % "".join(
            '<li>%s <span class="pl-name">%s</span> — %s</li>' % (
                _id_link(view, d["id"], ""), h(d["name"]),
                h(" · ".join(status_reasons(d)) or "승인 뒤 내용이 바뀌어 다시 승인해야 한다")) for d in rere)))
    for key, tone, title in MARK_GROUPS:
        # 여러 문서에 걸친 같은 결정은 하나로 센다 (스펙 0111 §2.3)
        per = [(d, decisions(d).get(key)) for d in norm]
        per = [(d, x) for d, x in per if x]
        if per:
            keys = {k for _, (items, _) in per for k, _, _ in items}
            items = "".join('<li>%s <span class="pl-name">%s</span> %s</li>'
                            % (_id_link(view, d["id"], ""), h(d["name"]), h("%d건" % len(x[0]))) for d, x in per)
            att.append(comp_callout(tone, "%s %d건" % (title, len(keys)), '<ul class="pl-links">%s</ul>' % items))
        if key == "release":
            for d in by("RQD"):
                att.append(comp_confirm(d.get("questions", []), view, ""))
    waiting = [(d, _open_ui(d)) for d in scrs if _open_ui(d) != "-"]
    if waiting:
        att.append(comp_callout("undecided", "화면 UI 결정 대기 %d건" % sum(
            1 for d, _ in waiting for x in ui_decisions(d).values() if x["결정"] in ("제안", "재검토 필요")),
            '<ul class="pl-links">%s</ul>' % "".join('<li>%s <span class="pl-name">%s</span> %s</li>'
                                                      % (_id_link(view, d["id"], ""), h(d["name"]), h(s)) for d, s in waiting)))
    review = []
    for d in scrs:
        # 정하지 않은 것은 무엇인지 한 문장만 싣는다 — 이유와 경위는 그 화면 정의서의 '아직 정할 것' 에 있다
        und = [_first_sentence(strip_dated(_plain(l))) for l in _sec(d, "미확정 UI") if l.strip().startswith(("- ", "* "))]
        todo = [x["ID"] for x in ui_decisions(d).values() if x.get("승인 확인") == "근거 기록 없음"]
        items = [h(u) for u in und] + (["승인 근거를 다시 확인해야 하는 결정: %s" % h(", ".join(sorted(todo)))] if todo else [])
        if items:
            review.append('<li>%s <span class="pl-name">%s</span><ul>%s</ul></li>' % (
                _id_link(view, d["id"], ""), h(d["name"]), "".join("<li>%s</li>" % i for i in items)))
    if review:
        att.append(comp_callout("undecided", "화면에서 아직 정하지 않은 것 — %d개 화면" % len(review),
                                '<ul class="pl-links">%s</ul>' % "".join(review)))
    # 승인 대장 주의는 승인 여부를 바꾸므로 여기에 문장 그대로 남긴다 (스펙 0132)
    ledger = [x for x in view["notes"] if x[0] == "승인"]
    if ledger:
        att.append(comp_callout("warn", "승인 기록을 확인할 것 %d건" % len(ledger),
                                "<ul>%s</ul>" % "".join("<li>%s</li>" % h(x[3]) for x in ledger)))
    if not view["handoff_ok"]:
        att.append(comp_callout("warn", "승인 상태를 계산하지 못했다", "<p>커밋된 승인 기록이 없어 승인·개발 인계를 판정하지 않았다.</p>"))
    regions["attention"] = "".join(att)
    maps = by("MAP")
    regions["screens"] = (("<p>화면 구조: %s</p>" % ", ".join(
        '<a href="%s">%s</a>' % (h(quote(m["page"])), h(m["name"] or m["id"])) for m in maps) if maps else "")
        + comp_table(["화면", "하는 일", "정할 UI"], [
        ['<a href="%s">%s</a> <span class="pl-name">%s</span>' % (h(quote(d["page"])), h(d["name"] or d["id"]), h(d["id"])),
         _mark(h(_first_sentence(" ".join(_plain(l) for l in _sec(d, "화면 목적") if l.strip())))), h(_open_ui(d))] for d in scrs])
    ) if scrs else ""
    # 머리에는 서비스 이름만 둔다 — 원본에서 만든 사본이라는 설명·승인 계산 방식·엔진 경고는 검증 자료에 있다 (스펙 0139)
    head = comp_header("기획 문서", "", view.get("project") or view["site"])
    return _render(view, "INDEX", regions, 0, "index", "대시보드", head=head)


# ── 흐름 그림 (업무 흐름도는 planning_flow, 상태 전이·화면 흐름은 Mermaid 원문) ──────────────────────────────────────

def _plain_label(line):
    """그림 마디의 글자 — 원문 줄에서 Markdown 표시(백틱·굵게)만 걷는다. 글자를 더하지 않는다."""
    return line.replace("`", "").replace("**", "").strip()


def _q(text):
    return '"%s"' % text.replace('"', "#quot;")


def _items(body):
    """번호 목록 [(번호, 원문 줄)]. 들여쓴 하위 줄은 앞 항목의 일부라 마디로 만들지 않는다."""
    out = []
    for line in body:
        m = STEP_RX.match(line.strip()) if line and not line.startswith((" ", "\t")) else None
        if m:
            out.append((int(m.group(1)), line.strip()))
    return out


def _step_of(n, line):
    m = STEP_REF_RX.search(line[len(str(n)) + 1:])
    return int(m.group(1)) if m else None


# 한 단계의 예외 상자가 이보다 많으면 그 단계의 예외를 단계별 그림으로 옮긴다. 글자를 줄이지 않는다 (스펙 0112 · 0130)
EXC_STEP_MAX = 4
FLOW_KINDS = ("거부", "변경 없음", "다른 경로", "대상 제외", "유지")


def flow_exceptions(exceptions, labels=None, detail=None):
    """예외 [(번호, 원문 줄, 붙는 단계 또는 None, 종류 또는 None, 조건, 결과)].

    확장 흐름 요약이 있으면 그 행의 조건·결과·종류·붙는 곳이고, 없으면 붙는 단계는 문장 속 `N단계`, 글자는 짧은 이름
    또는 원문 줄이다. 렌더러는 원문에서 조건·결과를 추측하지 않는다 (스펙 0112 §2.2)."""
    labels, detail = labels or {}, detail or {}
    out = []
    for n, line in _items(exceptions):
        d = detail.get("예외 %d" % n)
        if d and d.get("at"):
            out.append((n, line, d["at"], d["kind"] if d["kind"] in FLOW_KINDS else None, d["cond"], d["result"]))
        else:
            out.append((n, line, _step_of(n, line), None, labels.get("예외 %d" % n) or _plain_label(line), ""))
    return out


def flow_diagrams(basic, exceptions, labels=None, detail=None):
    """업무 흐름도 {figs: [(SVG, 설명)], rules: [(붙는 단계, 번호, 글자, 조건, 앵커)], loose, kinds}.

    흐름 요약의 구분이 `정책` 인 행은 노드가 아니라 붙는 단계의 규칙 목록이 된다. 나머지 기본 단계를 차례로 놓고,
    조건이 같은 연속 단계는 마름모 하나를 나눠 쓴다. 예외는 붙는 단계의 오른쪽에 놓고, 붙는 곳·종류·결과가 같으면
    한 상자에 조건을 모두 적는다. 한 단계의 예외 상자가 EXC_STEP_MAX 보다 많으면 단계별 그림으로 옮긴다.
    글자는 흐름 요약의 말이거나 원문 줄이고, 글자를 지어 더하지 않는다 (ADR 0098 · h0104 · h0106 · h0113)."""
    labels, detail = labels or {}, detail or {}
    steps = _items(basic)
    if not steps:
        return {"figs": [], "rules": [], "loose": 0, "kinds": set(), "layouts": []}
    rules, drawn = [], []
    for n, line in steps:
        d = detail.get("기본 %d" % n) or {}
        text = labels.get("기본 %d" % n) or _plain_label(line)
        if d.get("cls") == "정책":
            rules.append((d.get("at"), "기본 %d" % n, text, d.get("cond", ""), "flow-b-%d" % n))
            continue
        drawn.append({"n": n, "label": text, "cond": d.get("cond", ""), "stage": d.get("stage", ""),
                      "kind": "ext" if d.get("cls") == "외부" else "proc"})
    for i, s in enumerate(drawn):
        s["gate"] = bool(s["cond"]) and (i == 0 or drawn[i - 1]["cond"] != s["cond"])
        s["skip"] = None
        if s["gate"]:
            j = i
            while j < len(drawn) and drawn[j]["cond"] == s["cond"]:
                j += 1
            s["skip"] = drawn[j]["n"] if j < len(drawn) else None
    nums = {s["n"] for s in drawn}
    groups, loose = {}, 0
    for n, line, at, kind, c, result in flow_exceptions(exceptions, labels, detail):
        d = detail.get("예외 %d" % n) or {}
        if d.get("cls") == "정책":
            rules.append((at, "예외 %d" % n, labels.get("예외 %d" % n) or ("%s → %s" % (c, result) if result else c), "",
                          "flow-e-%d" % n))
            continue
        if at not in nums:
            loose += 1
            continue
        g = groups.setdefault((at, kind, result or "#%d" % n), {"first": n, "conds": [], "result": result, "kind": kind})
        g["conds"].append(c)
    per = {}
    for (at, _, _), g in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[1]["first"])):
        per.setdefault(at, []).append(g)
    moved = {at: sum(len(g["conds"]) for g in gs) for at, gs in per.items() if len(gs) > EXC_STEP_MAX}
    count = {}
    for at, *_ in rules:
        count[at] = count.get(at, 0) + 1
    main = planning_flow.build(drawn, {at: gs for at, gs in per.items() if at not in moved}, count, moved)
    kinds = {nd.kind for nd in main["nodes"]}
    note = "정상 흐름은 가운데 세로축으로 내려가고, 예외는 오른쪽에서 선 글자가 결과 종류다"
    if any(s["gate"] for s in drawn):
        note += ". 조건 마름모가 아니면 왼쪽으로 돌아 그 단계를 건너뛴다"
    if rules:
        note += ". '규칙 N건' 은 그림 밖 규칙 목록에 있다"
    if moved:
        note += ". 예외가 많은 단계는 아래 단계별 그림에 있다"
    if loose:
        note += ". 단계를 가리키지 않는 예외 %d건은 아래 목록에 있다" % loose
    figs = [(planning_flow.svg(main, "m", "업무 흐름도"), note + ". 노드를 누르면 상세 기능 명세의 그 줄이 펼쳐진다")]
    layouts = [main]
    for at in sorted(moved):
        s = dict(next(x for x in drawn if x["n"] == at), gate=False, skip=None, label="%d단계 · %s" % (
            at, next(x for x in drawn if x["n"] == at)["label"]), stage="")
        lay = planning_flow.build([s], {at: per[at]}, {}, {}, terminals=False)
        kinds |= {nd.kind for nd in lay["nodes"]}
        layouts.append(lay)
        figs.append((planning_flow.svg(lay, "d%d" % at, "%d단계 예외" % at), "%d단계에서 갈라지는 예외 %d건" % (at, moved[at])))
    rules.sort(key=lambda r: (r[0] or 0, r[1]))
    return {"figs": figs, "rules": rules, "loose": loose, "kinds": kinds, "layouts": layouts}


def _table_rows(body):
    rows = [[c.strip() for c in l.strip()[1:-1].split("|")] for l in body if l.strip().startswith("|")]
    return [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c) for c in r)]


def state_mermaid(body):
    """정책서 상태 전이 표(현재 상태 · 사건 · 다음 상태)를 그림으로. 표가 그 모양이 아니면 ""."""
    rows = _table_rows(body)
    if len(rows) < 2 or rows[0][:3] != ["현재 상태", "사건", "다음 상태"]:
        return ""
    ids, out = {}, ["flowchart TD"]

    def node(label):
        if label not in ids:
            ids[label] = "T%d" % len(ids)
            out.append("  %s([%s])" % (ids[label], _q(_plain_label(label))))
        return ids[label]

    for r in rows[1:]:
        if len(r) >= 3 and r[0] and r[2]:
            a, b = node(r[0]), node(r[2])
            out.append("  %s -->|%s| %s" % (a, _q(_plain_label(r[1])), b))
    return "\n".join(out) if len(out) > 1 else ""


# ── 문서 화면 ──────────────────────────────────────────────────────

def _plain(line):
    """한 줄 요약. 표 행은 칸을 ` · ` 로 잇는다 — 정규화된 `|a|b|` 그대로는 읽기 어렵다."""
    if line.startswith("|"):
        return " · ".join(c.strip() for c in line.strip("|").split("|") if c.strip())
    return re.sub(r"^([-*]|\d+\.)\s+", "", line)


def _sec(doc, name):
    return next((b for n, b in doc["sections"] if n == name), [])


def _is_none(lines):
    text = " ".join(l.strip() for l in lines if l.strip())
    return text in ("", "없음", "- 없음")


def _fails_html(doc, view, up):
    """이 문서의 형식 검사 실패 — 검토 본문에는 몇 건인지만 한 줄로 알린다. 조건 코드·경로·문구는 검증 자료에 있다 (스펙 0139)."""
    if not doc.get("fails"):
        return ""
    return comp_callout("fail", "이 문서는 형식 검사에서 고칠 것이 %d건 있다" % len(doc["fails"]),
                        "<p>작성자가 고친 뒤 다시 만든다. 내용은 그대로 읽어도 되지만 일부 연결이 빠졌을 수 있다.</p>")


def _roles(doc):
    """사용자와 권한 표의 첫 칸 — 역할 이름."""
    rows = _table_rows(_sec(doc, "사용자와 권한"))
    return [re.sub(r"[`*]", "", row[0]).strip() for row in rows[1:] if row and row[0].strip()]


# 근거 위치 → 정책서 화면의 영역 (스펙 0110 §2.2)
LIMIT_REGION = {"규칙": "rules", "예외": "exceptions", "수치": "core", "전이": "states"}
EVIDENCE_PAREN_RX = re.compile(r"\(([^()]*)\)")
Q_PART_RX = re.compile(r"^Q-\d{2,3}(?:\s*답변)?$")


def _split_evidence(value):
    """값 칸의 괄호 안 확인 항목 ID 를 근거로 떼어 낸다. 괄호 안의 다른 말은 남긴다. (글자, [Q ID])."""
    qs = []

    def keep(m):
        parts = [p.strip() for p in m.group(1).split(",")]
        rest = []
        for p in parts:
            if Q_PART_RX.match(p):
                qs.append(p.split()[0])
            else:
                rest.append(p)
        return "(%s)" % ", ".join(rest) if rest else ""
    return EVIDENCE_PAREN_RX.sub(keep, value).strip(), qs


def policy_limits(pol):
    """정책 하나의 주요 제한 [{item, text, refs, qs}].

    `주요 제한` 절이 있으면 그 행이다. 없으면 수치 기준 표의 행마다 항목이다: 항목 칸이 이름, 값 칸이 제한이고, 값 칸
    괄호 안의 확인 항목 ID 는 근거로 옮기며, 단위는 값이 숫자로 끝날 때만 붙인다. 문장을 줄이거나 합치지 않는다."""
    if pol.get("limits"):
        return [{"item": x["item"], "text": x["text"], "refs": [tuple(r) for r in x["refs"]], "qs": x["qs"]}
                for x in pol["limits"]]
    out = []
    for i, row in enumerate(_table_rows(_sec(pol, "수치 기준"))[1:], 1):
        cells = [c.replace("`", "").replace("**", "").strip() for c in row] + ["", "", ""]
        if not cells[0] and not cells[1]:
            continue
        text, qs = _split_evidence(cells[1])
        if cells[2] and re.search(r"\d$", text):
            text += cells[2]
        out.append({"item": cells[0], "text": text, "refs": [("수치", i)], "qs": qs})
    return out


def _limit_li(item, text, ev):
    return ('<li class="pl-limit"><span class="pl-limit-k">%s</span><span class="pl-limit-v">%s'
            '<details class="pl-ev"><summary>근거</summary>%s</details></span></li>' % (h(item), _mark(h(text)), " · ".join(ev)))


def comp_limit_list(view, pol, up):
    """정책 하나의 주요 제한 목록 — 항목마다 <li>, 근거는 항목 끝의 펼쳐 보기다 (스펙 0110 §2.2)."""
    page = up + quote(pol["page"])
    items = []
    for x in policy_limits(pol):
        ev = ['<a href="%s#%s">%s %d</a>' % (h(page), limit_anchor(pol, k, n), h(k), n) for k, n in x["refs"]]
        ev += [_id_link(view, q, up) for q in x["qs"]]
        items.append(_limit_li(x["item"], x["text"], ev))
    return '<ul class="pl-limits">%s</ul>' % "".join(items) if items else ""


def limit_anchor(pol, kind, n):
    """정책서 근거 위치(`규칙 2`·`수치 3`)가 화면에서 놓인 자리표. 규칙은 그 항목이다. 숫자가 없는 수치 기준 행은 같은 말을 하는
    규칙이 있으면 그 규칙, 없으면 규칙 본문의 행동 기준이다 (스펙 0139 · 0140)."""
    if pol and kind == "규칙" and n in rule_numbers(pol):
        return "rule-%d" % n
    if kind == "수치" and pol:
        row = next((x for x in policy_rows(pol) if x["n"] == n), None)
        if row and not row["numeric"]:
            hit = [m for m in row["rules"] if m in rule_numbers(pol)]
            return "rule-%d" % hit[0] if row["covered"] and hit else "r-rules"
    return "r-" + LIMIT_REGION[kind]


# 정책서의 규칙은 규칙 본문 한 자리에서 자세히 읽는다. 주요 제한·핵심 수치·행동 기준은 같은 규칙을 다시 풀어 쓰지 않고 그 규칙으로
# 잇는다. 같은 말인지는 낱말로 본다: 조건의 낱말이 한 규칙에 COVER_RATIO 이상 있고 부정어도 같이 있어야 한다. 덮는 규칙이 없으면
# 조건을 그 자리에 그대로 둔다 — 줄여서 조건을 잃지 않는다 (스펙 0140)
PARTICLES = ("으로", "에서", "에게", "까지", "부터", "와", "과", "을", "를", "이", "가", "은", "는", "의", "에", "로", "도", "만")
# 부정어는 뜻 묶음으로 본다: 조건에 한 묶음의 말이 있으면 규칙에도 그 묶음의 말이 있어야 한다(`중복 불가` ↔ `중복할 수 없다`)
NEGATIONS = (("않",), ("없", "불가", "못"), ("금지",))
COVER_RATIO = 0.75
TAIL_NUM_RX = re.compile(r"(?<![-\w.])(\d+(?:\.\d+)?)(\s*(?:까지|이상|이하|미만|초과))?(\s*\([^()]*\))?$")
FORM_UNIT_RX = re.compile(r"또는|여부|^-$")


def _stems(text):
    """조건 글의 낱말 줄기. 조사 하나를 떼고, 한 글자 낱말과 부정어(따로 본다)는 뺀다."""
    out = []
    for t in re.findall(r"[가-힣A-Za-z0-9]+", text):
        if t.startswith(tuple(w for g in NEGATIONS for w in g)):
            continue
        for p in PARTICLES:
            if len(t) > len(p) + 1 and t.endswith(p):
                t = t[:-len(p)]
                break
        if len(t) >= 2:
            out.append(t)
    return out


def cover_ratio(text, rule):
    """조건 글의 낱말 가운데 규칙 글에 있는 비율. 조건의 부정어가 규칙에 없으면 0 이다."""
    words = _stems(text)
    flat = re.sub(r"\s+", "", rule)
    if not words or any(any(w in text for w in g) and not any(w in rule for w in g) for g in NEGATIONS):
        return 0.0
    return sum(1 for w in words if w in flat) / len(words)


def _best_rule(text, rules):
    """text 와 같은 말을 하는 규칙 번호. 없으면 None."""
    best = max(((cover_ratio(text, t), n) for n, t in rules), default=(0.0, None))
    return best[1] if best[0] >= COVER_RATIO else None


def _rules_plain(pol):
    return [(n, strip_dated(_plain(line))) for n, line in _items(_sec(pol, "규칙 본문"))]


def _rules_raw(pol):
    """규칙 본문 HTML 과 항목마다 자리표(`rule-3`)를 붙인 번호. 번호 목록 하나로만 된 절일 때만 자리표를 붙인다."""
    lines = [strip_dated(l) for l in _sec(pol, "규칙 본문")]
    if _is_none(lines):
        return "", []
    raw = md_to_html([DOC_PATH_RX.sub(r"\1", l) for l in lines], heading_shift=0)
    nums = [n for n, _ in _items(lines)]
    if not nums or raw.count("<ol") != 1 or "<ul" in raw or raw.count("<li>") != len(nums):
        return raw, []
    it = iter(nums)
    return re.sub(r"<li>", lambda m: '<li id="rule-%d">' % next(it), raw), nums


def rule_numbers(pol):
    return _rules_raw(pol)[1]


def _declared_rules(pol, n):
    """주요 제한 행이 `수치 n` 과 함께 근거로 든 규칙 번호 — 작성자가 같은 제한이라고 적은 자리다."""
    out = []
    for x in pol.get("limits") or []:
        refs = [tuple(r) for r in x["refs"]]
        if ("수치", n) in refs:
            out += [m for k, m in refs if k == "규칙" and m not in out]
    return out


def _value_text(value, rules):
    """수치 기준 값 칸 → (보일 글, 조건을 옮긴 규칙 번호). 괄호 안의 확인 항목 ID 와 날짜 든 괄호는 근거·경위라 뺀다. 괄호 안 조건은
    같은 말을 하는 규칙이 있을 때만 뺀다. 괄호 밖의 글은 그대로 둔다."""
    moved = []

    def paren(m):
        keep = []
        for p in (x.strip() for x in m.group(1).split(",")):
            if not p or Q_PART_RX.match(p):
                continue
            hit = _best_rule(p, rules)
            if hit is None:
                keep.append(p)
            elif hit not in moved:
                moved.append(hit)
        return "(%s)" % ", ".join(keep) if keep else ""
    text = EVIDENCE_PAREN_RX.sub(paren, strip_dated(value.replace("`", "").replace("**", "")))
    # 괄호 밖에서 쉼표·문장으로 나뉜 구절 가운데 수가 없는 것(`중복 불가`)은 수치가 아니다 — 같은 말을 하는 규칙이 있으면 그리로 옮긴다
    parts = [p.strip() for p in re.split(r"(,|\.)\s+(?![^()]*\))", text + " ") if p.strip()]
    if len(parts) > 2:
        keep, sep = [], ""
        for p in parts:
            if p in (",", "."):
                sep = p
                continue
            hit = None if _has_number(p) else _best_rule(p, rules)
            if hit is None:
                keep.append((sep, p))
            elif hit not in moved:
                moved.append(hit)
            sep = ""
        end = "." if text.rstrip().endswith(".") else ""
        text = "".join(p if not i else "%s %s" % (s or ",", p) for i, (s, p) in enumerate(keep))
        text = text if not end or text.endswith(".") else text + end
    return re.sub(r"\s+([,.])", r"\1", text).strip().rstrip(","), moved


def _has_number(text):
    """문서 ID(`Q-22`·`REQ-001`)의 숫자를 뺀 글에 수가 있는가."""
    return bool(re.search(r"\d", LINK_RX.sub("", text)))


def _with_unit(text, unit):
    """값이 수로 끝날 때만 그 수 뒤에 단위를 붙인다(`50까지`+`자` → `50자까지`, `1`+`분 안` → `1분 안`). 단위가 `몇` 을 든
    틀이면 수를 그 자리에 넣는다(`15`+`시작 전 몇 분` → `시작 전 15분`). 양식용 표현(`보냄 또는 안 보냄`·`표시 여부`)은 붙이지 않는다."""
    unit = (unit or "").strip()
    m = TAIL_NUM_RX.search(text)
    if not unit or FORM_UNIT_RX.search(unit) or not m:
        return text
    if "몇" in unit:
        return re.sub(r"몇\s*", m.group(1), unit, count=1) if text.strip() == m.group(1) else text
    return text[:m.start()] + m.group(1) + unit + (m.group(2) or "") + (m.group(3) or "")


def policy_rows(pol):
    """수치 기준 행마다 {n, item, numeric, text, rules, covered, qs}. 숫자가 있는 행은 핵심 수치이고, 없는 행은 같은 말을 하는
    규칙이 있으면 그 규칙에서 읽는다(covered) (스펙 0140)."""
    rows = _table_rows(_sec(pol, "수치 기준"))
    if not rows or len(rows[0]) < 2:
        return []
    ci = {c.strip(): i for i, c in enumerate(rows[0])}
    vi, ui = ci.get("값", 1), ci.get("단위")
    cell = lambda r, i: r[i].strip() if i is not None and i < len(r) else ""
    rules = _rules_plain(pol)
    out = []
    for n, r in enumerate(rows[1:], 1):
        item, value = cell(r, 0), cell(r, vi)
        qs = re.findall(r"Q-\d{2,3}", value)
        marked = any(m in item + value for m in MARKS)
        # [가설]·[미결정] 이 남은 값은 옮기지 않고 원문 그대로다 — 정해지지 않은 것을 규칙으로 덮지 않는다
        text, moved = ((strip_dated(value.replace("`", "")), []) if marked else _value_text(value, rules)) \
            if _has_number(value) else ("", [])
        if _has_number(text):
            text = _with_unit(text, cell(r, ui))
            refs = _declared_rules(pol, n) + [m for m in moved if m not in _declared_rules(pol, n)]
            out.append({"n": n, "item": item, "numeric": True, "text": text, "rules": refs, "covered": False, "qs": qs})
        else:
            # 수가 없는 행 — 처리·표시·복원 여부다. [가설]·[미결정] 이 남은 행은 옮기지 않고 행동 기준에 그대로 둔다
            plain = strip_dated(_split_evidence(value)[0])
            hit = None if marked else _best_rule(item + " " + plain, rules)
            refs = ([hit] if hit else []) + [m for m in _declared_rules(pol, n) if m != hit]
            out.append({"n": n, "item": item, "numeric": False, "text": plain, "rules": refs, "covered": hit is not None,
                        "qs": qs})
    return out


# 기능 정의서 안의 근거 위치 → 이 화면의 자리 (스펙 0111 §2.3)
OWN_ANCHOR = {"기본": "r-behavior", "예외": "r-behavior", "검증": sec_anchor("입력 검증 규칙"),
              "권한": sec_anchor("사용자와 권한"), "진입": sec_anchor("진입 조건"), "결과": sec_anchor("처리 결과"),
              "입력": sec_anchor("입력 항목"), "완료": sec_anchor("완료 조건"), "출력": sec_anchor("출력 항목")}


def _key_ev(view, doc, refs, qs, up):
    ev = []
    for pid, kind, n in refs:
        if pid:
            pol = _doc_of(view, pid)
            href = (up + quote(pol["page"]) if pol else "") + "#" + limit_anchor(pol, kind, n)
            ev.append('<a href="%s">%s %s %d</a>' % (h(href), h(pid), h(kind), n))
        else:
            ev.append('<a href="#%s">%s</a>' % (OWN_ANCHOR[kind], h("%s %d" % (kind, n) if n else kind)))
    return ev + [_id_link(view, q, up) for q in qs]


def comp_key_limits(view, doc, up):
    """핵심 제한 — 기능 정의서의 `핵심 제한` 행만 싣는다. 묶음이 있으면 묶음마다 목록이다. 절이 없으면 진입 조건과
    안내뿐이고, 참조 정책의 제한은 그 정책서에서 본다 (스펙 0111 §2.3 · 0139)."""
    rows = doc.get("key_limits") or []
    if not doc.get("has_key_limits"):
        entry = _sec(doc, "진입 조건")
        head = ('<ul class="pl-limits"><li class="pl-limit"><span class="pl-limit-k">진입 조건</span><span class="pl-limit-v">%s'
                '</span></li></ul>' % _mark(_link_ids(h(" ".join(_plain(l) for l in entry if l.strip())), view, up))
                if entry and not _is_none(entry) else "")
        more = (' 참조 정책의 규칙은 정책서에서 본다: %s' % comp_inline_links(view, doc["policies"], up)) if doc["policies"] else ""
        return head + '<p class="pl-empty">이 기능의 핵심 제한을 고르지 않았다.%s</p>' % more
    groups = {}
    for x in rows:
        groups.setdefault(x["group"], []).append(_limit_li(x["item"], x["text"], _key_ev(view, doc, x["refs"], x["qs"], up)))
    if list(groups) == [""]:
        return '<ul class="pl-limits">%s</ul>' % "".join(groups[""])
    return '<ul class="pl-limit-groups">%s</ul>' % "".join(
        '<li class="pl-limit-group"><p class="pl-limit-src">%s</p><ul class="pl-limits">%s</ul></li>' % (h(g or "그 밖의 제한"), "".join(lis))
        for g, lis in groups.items())


def _fn_regions(view, doc, up):
    r = {}
    basic, exc = _sec(doc, "기본 흐름"), _sec(doc, "예외 흐름")
    roles = _roles(doc)
    lead = ('<p class="pl-lead">%s</p>' % h(doc["description"]) if doc["description"]
            else comp_empty("기능 설명이 없다"))
    r["overview"] = (lead + comp_summary([
        ("사용자", ('<a href="#%s">%s</a>' % (sec_anchor("사용자와 권한"), h(", ".join(roles)))) if roles else ""),
        ("핵심 흐름", '<a href="#r-behavior">기본 흐름 %d단계 · 예외 %d건</a>' % (len(_items(basic)), len(_items(exc)))),
        ("출시 범위", comp_badge(doc.get("scope") or "")),
        ("상태", comp_status(doc, view))])
        + _fails_html(doc, view, up))
    r["limits"] = comp_key_limits(view, doc, up)
    r["preview"] = comp_preview(view, doc, up)
    exc_items = _items(exc)
    labels, detail = doc.get("flow_labels"), doc.get("flow_detail")
    flow = flow_diagrams(basic, exc, labels, detail) if doc.get("flow_drawn") else {"figs": []}
    figs = flow["figs"]
    # 그림이 있으면 단계와 예외의 문장을 그림 아래에 다시 싣지 않는다. 문장은 상세 기능 명세의 기본 흐름·예외 흐름 한 곳에
    # 있고, 그림의 노드를 누르면 그 줄이 펼쳐진다 (스펙 0215). 그림이 없는 단순한 흐름은 단계 목록과 예외 목록이 본문이다
    beh = "" if figs else comp_steps(_items(basic), view, up, anchor="flow-b")
    if figs:
        # 긴 조건과 근거는 그림 밖의 규칙 목록과 상세 기능 명세에서 읽는다 (스펙 0108 · 0112 · 0130 · 0215)
        body = "".join(comp_flow(s, note) for s, note in figs) + planning_flow.legend(flow["kinds"])
        if flow["rules"]:
            lis = "".join('<li>%s<a href="#%s">%s</a>%s</li>' % (
                ('<span class="pl-step-ref">%d단계</span> ' % at) if at else "", a, h(text),
                (' <span class="pl-kind">%s</span>' % h(cond)) if cond else "") for at, _, text, cond, a in flow["rules"])
            body += comp_callout("muted", "흐름에 넣지 않은 규칙 %d건 — 화면 표시와 다른 업무의 변화" % len(flow["rules"]),
                                 "<ul>%s</ul>" % lis)
        beh = comp_fold("업무 흐름도", body, open_=True)
    if exc_items and not figs:
        # 예외는 붙는 단계 순으로 읽는다. 결과 종류를 글자로 보인다. 단계에 붙지 않는 예외는 끝에 둔다
        order = sorted(flow_exceptions(exc, labels, detail), key=lambda x: (x[2] is None, x[2] or 0, x[0]))
        lis = "".join('<li id="flow-e-%d">%s%s%s</li>' % (n, ('<span class="pl-step-ref">%d단계</span> ' % at) if at else "",
                                           ('<span class="pl-kind">%s</span> ' % h(kind)) if kind else "",
                                                          _mark(_link_ids(h(STEP_RX.match(l).group(2)), view, up)))
                      for n, l, at, kind, _, _ in order)
        beh += comp_callout("exception", "예외 흐름 %d건" % len(exc_items), "<ul>%s</ul>" % lis)
    r["behavior"] = beh
    spec = []
    for name in FN_SPEC:
        lines = _sec(doc, name)
        rows = _table_rows(lines)
        n = len(rows) - 1 if rows else len(_items(lines))
        label = name + (" (%d)" % n if n > 0 else "")
        body = comp_empty("없음") if _is_none(lines) else _md(lines, view, up)
        if figs and name in FLOW_ANCHORS and not _is_none(lines):
            body = _anchor_items(body, FLOW_ANCHORS[name], [i for i, _ in _items(lines)])
        spec.append(comp_fold(label, body, anchor=sec_anchor(name)))
    # 미결정 사항 절에 '없음' 과 함께 정해 둔 범위(받지 않는 값 등)를 적었으면 상세에 그대로 남긴다 — 빈 결정 영역을 만들지 않는다
    und = _sec(doc, "미결정 사항")
    # 원문은 줄이지 않고 그대로 싣는다 — '없음.' 뒤에 정해 둔 범위가 이어지는 절이 있다
    rest = [re.sub(r"^없음\.?\s*", "", l) for l in und if l.strip()]
    if not doc["marks"] and [l for l in rest if l.strip()]:
        spec.append(comp_fold("미결정 사항 원문 — 정해 둔 범위", _md(und, view, up), open_=True))
    r["spec"] = "".join(spec)
    rel = ""
    if doc["reqs"]:
        rel += "<h3>관련 요구사항</h3>" + comp_links(view, doc["reqs"], up)
    if doc["policies"]:
        rel += "<h3>참조 정책</h3>" + comp_links(view, doc["policies"], up)
    if doc["reviews"]:
        stale = {x for c, _, _, m in doc.get("handoff") or [] if c == "H7" and "바뀌었다" in m for x in re.findall(r"TR-\d{3}", m)}
        rel += "<h3>기술 검토서</h3><ul class=\"pl-links\">%s</ul>" % "".join(
            '<li>%s <span class="pl-name">%s</span> %s%s</li>' % (
                _id_link(view, t, up), h(view.get("names", {}).get(t, "")), comp_badge(v),
                ' <span class="pl-why">이 검토 뒤 기능이 바뀌어 다시 검토해야 한다</span>' if t in stale else "")
            for t, v in doc["reviews"])
    if doc["screens"]:
        rel += "<h3>화면 정의서</h3>" + comp_links(view, doc["screens"], up)
    r["related"] = rel
    # 정해야 할 것이 있을 때만 영역을 둔다. 원본 절은 펼쳐 본다 (스펙 0111 §2.3 · 0139)
    marks = comp_marks(doc["marks"], doc)
    r["undecided"] = (marks + comp_fold("미결정 사항 원문", _md(und, view, up))) if marks else ""
    return r, False


def _pol_regions(view, doc, up):
    r = {}
    names = view.get("names", {})
    who = ", ".join('%s %s' % (_id_link(view, f, up), h(names.get(f, ""))) for f in doc["referrers"])
    rules, exc = _items(_sec(doc, "규칙 본문")), _sec(doc, "예외")
    r["overview"] = comp_summary([
        ("적용 대상 기능", who, "referrers"),
        ("출시 범위", comp_badge(doc.get("scope") or ""))]) + _fails_html(doc, view, up) + comp_marks(doc["marks"], doc) \
        + comp_limit_index(view, doc, up)
    numeric, actions = policy_values(doc, view, up)
    r["core"] = numeric
    raw, _ = _rules_raw(doc)
    r["rules"] = actions + (_mark(_link_ids(_fold_tables(raw), view, up)) if raw else "")
    exc = [strip_dated(l) for l in _sec(doc, "예외")]
    r["exceptions"] = "" if _is_none(exc) else _md(exc, view, up)
    states = _sec(doc, "상태 전이")
    src = state_mermaid(states)
    r["states"] = ((comp_diagram(src, "상태 전이 표 — 상자는 상태, 화살표 글자는 사건") if src else "")
                   + ("" if _is_none(states) else _md(states, view, up)))
    r["related"] = comp_links(view, doc["referrers"], up)
    return r, bool(src)


def policy_values(doc, view, up):
    """수치 기준 → (핵심 수치 표, 행동 기준 목록). 핵심 수치는 숫자가 있는 행의 `항목 | 기준` 이고, 비교 방법·적용 대상 같은 괄호 안
    조건은 같은 말을 하는 규칙으로 잇는다. 숫자가 없는 행(처리·표시·복원 여부)은 같은 말을 하는 규칙이 있으면 싣지 않고, 없으면
    행동 기준 `항목: 값` 이다. 단위 칸의 양식용 표현(`표시 여부`)은 싣지 않는다 (스펙 0139 · 0140)."""
    lines = _sec(doc, "수치 기준")
    rows = policy_rows(doc)
    if _is_none(lines) or not rows:
        return ("" if _is_none(lines) else _md(lines, view, up)), ""
    ids = rule_numbers(doc)
    more = lambda x: (" · ".join('<a href="#rule-%d">규칙 %d</a>' % (m, m) for m in x["rules"] if m in ids)
                      or " · ".join(_id_link(view, q, up) for q in x["qs"]) or "-")
    fmt = lambda t: _mark(_link_ids(md_inline(t), view, up))
    num = [x for x in rows if x["numeric"]]
    act = [x for x in rows if not x["numeric"] and not x["covered"]]
    prose = [l for l in lines if l.strip() and not l.strip().startswith("|")]
    table = comp_table(["항목", "기준", "자세히"], [[fmt(x["item"]), fmt(x["text"]), more(x)] for x in num]) if num else ""
    acts = ("<h3>행동 기준</h3><ul>%s</ul>" % "".join("<li><b>%s</b>: %s</li>" % (fmt(x["item"]), fmt(x["text"])) for x in act)) if act else ""
    return table + (_md(prose, view, up) if prose else ""), acts


def comp_limit_index(view, pol, up):
    """정책서 머리의 주요 제한 — 규칙·수치를 근거로 든 행은 항목 이름만 그 자리로 잇는다(같은 규칙을 다시 풀어 쓰지 않는다). 근거가
    이 정책서 안에 없는 행만 글을 그대로 싣는다 (스펙 0140)."""
    links, solo = [], []
    for x in pol.get("limits") or []:
        own = [tuple(r) for r in x["refs"] if r[0] in LIMIT_REGION]
        if own:
            k, n = next(((k, n) for k, n in own if k == "규칙"), own[0])
            links.append('<a href="#%s">%s</a>' % (limit_anchor(pol, k, n), h(x["item"])))
        else:
            solo.append(_limit_li(x["item"], x["text"], [_id_link(view, q, up) for q in x["qs"]]))
    if not links and not solo:
        return ""
    return ("<h3>주요 제한</h3>" + ('<p class="pl-limit-index">%s</p>' % " · ".join(links) if links else "")
            + ('<ul class="pl-limits">%s</ul>' % "".join(solo) if solo else ""))


def _tr_regions(view, doc, up):
    """기술 검토서 — 판정과 남은 위험이 먼저, 검토 근거는 접는다 (스펙 0107 §2.2)."""
    r = {}
    risks = _sec(doc, "기술 제약과 위험")
    table = _table_rows(risks)
    grade = lambda g: sum(1 for row in table[1:] if len(row) > 1 and row[1].strip() == g)
    reflect = _sec(doc, "기획 문서에 반영할 점")
    names = view.get("names", {})
    r["overview"] = comp_summary([
        ("판정", comp_badge(doc["verdict"])),
        ("대상 기능", (_id_link(view, doc["target"], up) + " " + h(names.get(doc["target"], ""))) if doc["target"] else ""),
        ("위험", '<a href="#r-risks">%s</a>' % ("차단 %d · 주의 %d" % (grade("차단"), grade("주의")) if table else "없음")),
        ("기획 문서에 반영할 점", ('<a href="#r-decisions">있음</a>' if not _is_none(reflect[:1]) else "없음"))]) \
        + _tr_stale(view, doc) + _fails_html(doc, view, up)
    # 위험 표는 펼쳐 두고, 표 밖의 설명 글은 접는다 — 표가 긴 문단 뒤에 묻히지 않게 한다
    tlines = [l for l in risks if l.strip().startswith("|")]
    prose = [l for l in risks if not l.strip().startswith("|")]
    r["risks"] = _mark(_link_ids(md_to_html(list(tlines), heading_shift=0), view, up)) if tlines else ""
    if prose and not _is_none(prose):
        r["risks"] += comp_fold("위험 설명", _md(prose, view, up), open_=not tlines)
    # 반영할 점이 '없음' 으로 시작하면 지난 반영의 경위만 남은 것이다 — 본문에 싣지 않는다 (스펙 0139)
    r["decisions"] = "" if _is_none(reflect[:1]) else _md(reflect, view, up)
    r["rest"] = "".join(comp_fold(n, _md(_sec(doc, n), view, up), anchor=sec_anchor(n))
                        for n in TR_EVIDENCE if n not in TR_HIDDEN and n in dict(doc["sections"]) and not _is_none(_sec(doc, n)))
    r["related"] = comp_links(view, [doc["target"]] if doc["target"] else [], up)
    return r, False


def _tr_stale(view, doc):
    """검토 뒤 대상 기능이 바뀌었으면 이 판정이 지금 기능에 대한 것이 아니라고 알린다 — 과거 결과를 현재처럼 보이지 않는다 (스펙 0139)."""
    fn = next((d for d in view["docs"] if d["id"] == doc.get("target")), None)
    hit = [m for c, _, _, m in (fn or {}).get("handoff") or [] if c == "H7" and doc["id"] in m and "바뀌었다" in m]
    if not hit:
        return ""
    return comp_callout("warn", "이 검토 뒤 %s 이 바뀌었다" % doc["target"],
                        "<p>위 판정은 바뀌기 전 내용에 대한 것이다. 바뀐 기능은 다시 검토해야 한다.</p>")


# 사전 검토서의 작성 경위 — 지난 검토와 견준 열·문장, 명령. 지금 판단·전제·위험·한계는 그대로 둔다 (스펙 0140)
PROCESS_COLS = ("변화", "이전 대비", "이전 검토 대비", "지난 검토 대비")
HISTORY_RX = re.compile(r"이전 검토|지난 검토|이전에|이전 대비")
CURRENT_RX = re.compile(r"이번|지금|현재|면\s|경우")
HISTORY_LEAD_RX = re.compile(r"^(?:이전 검토|지난 검토)의\s+")
HISTORY_LABEL_RX = re.compile(r"^(\s*[-*]\s+)(?:이전 대비|이전 검토 대비|지난 검토 대비)\s*[:：]\s*")
COMMAND_RX = re.compile(r"`/[A-Za-z][\w-]*[^`]*`\s*(?:(?:으로|로)\s+(?:\S+(?:해|하여|하고)\s+)?)?")
SENTENCE_SPLIT_RX = re.compile(r"(?<=\.)\s+(?=\S)")
PRE_PARTS = {"basis": ("외부 시스템 의존", "개략 규모"), "risks": ("기술 실현성과 위험",), "scope": ("검토 대상", "기존 기능 중복")}
PRE_OWN = ("사전 검토 ID", "권고", "사람이 정할 것") + tuple(n for ns in PRE_PARTS.values() for n in ns)


def current_text(text, hidden=PROCESS_COLS, compared=False):
    """문단 하나에서 작성 경위만 걷는다. 지난 검토를 말하면서 지금 상태(이번·지금·조건)를 말하지 않는 문장, 감춘 열을 가리키는
    문장은 뺀다. 지금 상태를 함께 말하는 문장은 `이전 검토의` 머리만 걷고 둔다. 명령은 그 구절만 걷고 문장의 뜻은 둔다.
    `compared` 는 `이전 대비:` 처럼 지난 검토와 견준다고 밝힌 항목이다 — 지금 상태나 조건을 말하는 문장만 남긴다."""
    out = []
    for s in SENTENCE_SPLIT_RX.split(text):
        if any(("`%s` 열" % c) in s or ("%s 열" % c) in s for c in hidden):
            continue
        rest = HISTORY_RX.sub("", s)
        if (compared or HISTORY_RX.search(s)) and not CURRENT_RX.search(rest):
            continue
        s = COMMAND_RX.sub("", HISTORY_LEAD_RX.sub("", s)).strip()
        if s:
            out.append(s)
    return " ".join(out)


def current_lines(lines, hidden=PROCESS_COLS):
    """절의 줄 → 지금 결과만 남긴 줄. 표는 표마다 경위 열(`변화`)을 빼고, 글 줄은 current_text 로 거른다. 날짜 든 괄호는 뺀다."""
    out, block = [], []

    def flush():
        if block:
            out.extend(drop_none_cols(block, hidden) if len(block) >= 3 else block)
            block.clear()
    for l in (strip_dated(x) for x in lines):
        s = l.strip()
        if s.startswith("|"):
            block.append(l)
            continue
        flush()
        if not s or s.startswith("#"):
            out.append(l)
            continue
        compared = HISTORY_LABEL_RX.match(l)
        m = compared or re.match(r"^(\s*(?:[-*]|\d+\.)\s+)", l)
        lead, body = (m.group(1), l[m.end():]) if m else ("", l)
        t = current_text(body, hidden, bool(compared))
        if t:
            out.append(lead + t)
    flush()
    return out


def _pre_regions(view, doc, up):
    """사전 검토서 — 지금 권고와 판단 → 남은 위험 → 판단의 전제(외부 의존·규모의 근거) → 사람이 정하거나 준비할 것 → 검토 범위와
    한계 (스펙 0107 §2.2 · 0140). 지난 검토와 견준 경위와 명령은 원본에 있다. 글은 줄이지 않고 경위만 걷는다."""
    r = {}
    md = lambda lines: _md(current_lines(lines), view, up)
    # 권고·개략 규모 절의 첫 글 줄이 값(`진행`·`M`)이고 그 뒤가 까닭이다
    after = lambda b: b[next((i for i, l in enumerate(b) if l.strip()), len(b)) + 1:]
    rest_advice = [l for l in after(_sec(doc, "권고")) if l.strip()] and after(_sec(doc, "권고"))
    grade = next((_plain(l) for l in _sec(doc, "개략 규모") if l.strip()), "")
    size = [""] + after(_sec(doc, "개략 규모"))
    r["overview"] = comp_summary([("권고", comp_badge(doc["verdict"])), ("개략 규모", h(grade))]) \
        + (md(rest_advice) if rest_advice else "") + _fails_html(doc, view, up)
    parts = {"외부 시스템 의존": _sec(doc, "외부 시스템 의존"), "개략 규모": [l for l in size[1:]]}
    titles = {"개략 규모": "개략 규모 %s 의 근거" % grade if grade else "개략 규모의 근거"}
    for rid, names in PRE_PARTS.items():
        secs = [(n, parts.get(n, _sec(doc, n))) for n in names]
        secs = [(n, b) for n, b in secs if b and not _is_none(b)]
        if rid == "risks":
            # 남은 위험은 이 문서의 본론이라 긴 표도 접지 않는다
            r[rid] = "".join(_mark(_link_ids(md_to_html([DOC_PATH_RX.sub(r"\1", l) for l in current_lines(b)], heading_shift=0),
                                             view, up)) for _, b in secs)
        else:
            r[rid] = "".join("<h3>%s</h3>%s" % (h(titles.get(n, n)), md(b)) for n, b in secs)
    rest = [(n, b) for n, b in doc["sections"] if n not in PRE_OWN and n not in SKIP["PRE"] and not _is_none(b)]
    r["scope"] += "".join(comp_fold(n, md(b), anchor=sec_anchor(n)) for n, b in rest)
    decide = _sec(doc, "사람이 정할 것")
    r["decide"] = "" if _is_none(decide) else md(decide)
    return r, False


def _other_regions(view, doc, up):
    kind = doc["kind"]
    r = {}
    rows = []
    if kind == "NFR":
        rows = [("문서 상태", comp_badge(doc["state"])), ("승인 상태", comp_badge(doc["status"]))]
    elif kind == "PRE":
        rows = [("권고", comp_badge(doc["verdict"]))]
    elif kind == "TR":
        rows = [("대상 기능", _id_link(view, doc["target"], up) if doc["target"] else ""),
                ("판정", comp_badge(doc["verdict"]))]
    r["summary"] = comp_summary([("ID", h(doc["id"])), ("이름", h(doc["name"]))] + rows) + _fails_html(doc, view, up)
    core = CORE[kind]
    r["core"] = "".join("<h3>%s</h3>%s" % (h(n), _md(_sec(doc, n), view, up)) for n in core if _sec(doc, n))
    rest = [(n, b) for n, b in doc["sections"] if n not in core and n not in SKIP[kind]]
    r["rest"] = "".join(comp_fold(n, comp_empty("없음") if _is_none(b) else _md(b, view, up)) for n, b in rest)
    if kind == "NFR":
        r["rest"] += comp_marks(doc["marks"], doc)
    rel = []
    if kind == "TR" and doc["target"]:
        rel = [doc["target"]]
    elif kind == "NFR":
        rel = [i for i in LINK_RX.findall(" ".join(_sec(doc, "근거 요구"))) if i.startswith("REQ-")]
    r["related"] = comp_links(view, list(dict.fromkeys(rel)), up)
    return r, False


def _rqd_regions(view, doc, up):
    """요구사항 정의서 — 무엇을 왜 만드는가, 출시 범위의 요구, 남은 결정, 요구 사이 충돌, 정해진 값의 근거 차례다 (스펙 0139).
    답이 온 확인 항목은 요구에 반영된 결과라 근거 표로 맨 뒤에 둔다. 다음 단계에 넘기는 내용·검증 경위·출처 경위는 원본에 있다."""
    r = {}
    reqs = doc.get("req_detail", [])
    qs = doc.get("questions", [])
    # 문제·목표·사용자가 먼저다. 글은 원본 절 그대로이고 새로 요약하지 않는다 (스펙 0107 §2.2)
    r["overview"] = (('<p class="pl-lead">%s</p>' % _link_ids(h(doc["summary"]), view, up) if doc.get("summary") else "")
                     + "".join("<h3>%s</h3>%s" % (h(n), _md(drop_none_cols(_sec(doc, n)), view, up))
                               for n in ("배경과 목표", "사용자") if _sec(doc, n))
                     + comp_review_items(doc) + _fails_html(doc, view, up))
    groups = []
    for s, label in (("MVP", "첫 출시(MVP)"), ("후속", "후속 출시"), ("제외", "제외")):
        xs = [x for x in reqs if x["fields"].get("출시 범위") == s]
        if xs:
            groups.append("<h3>%s %d건</h3>" % (h(label), len(xs)) + comp_table(["ID", "요구사항", "유형", "관련 기능"], [
                ['<a href="%s">%s</a>' % (h(up + quote(x["page"])), h(x["id"])), h(x["name"]), h(x["kind"]),
                 comp_inline_links(view, doc["req_users"].get(x["id"], []), up) or "-"] for x in xs]))
    other = [x for x in reqs if x["fields"].get("출시 범위") not in ("MVP", "후속", "제외")]
    if other:
        groups.append(comp_callout("undecided", "출시 범위를 정하지 않은 요구 %d건" % len(other),
                                   comp_links(view, [x["id"] for x in other], up)))
    r["scope"] = "".join(groups)
    # 남은 결정 — 답이 없는 확인 항목과, 후속 출시 요구에만 걸려 일부러 미룬 확인 항목을 나눈다
    later = {x["id"] for x in reqs if x["fields"].get("출시 범위") in ("후속", "제외")}
    refs = lambda q: set(re.findall(r"REQ-\d{3}", q.get("관련 요구", "")))
    deferred = [q for q in qs if q.get("답변") and refs(q) and refs(q) <= later]
    decide = comp_confirm(qs, view, up)
    if deferred:
        decide += comp_callout("muted", "후속 출시로 미룬 것 %d건 — 이번 출시를 막지 않는다" % len(deferred), "<ul>%s</ul>" % "".join(
            '<li>%s %s — %s</li>' % (_id_link(view, q["ID"], up), _mark(h(q.get("질문", ""))),
                                     _mark(h(q.get("답변", "")))) for q in deferred))
    r["decide"] = decide
    r["conflicts"] = "" if _is_none(_sec(doc, "요구사항 간 충돌")) else _md(_sec(doc, "요구사항 간 충돌"), view, up)
    r["evidence"] = comp_q_evidence(doc, up) if qs else ""
    return r, False


# 확인 항목의 상태 — 결정 근거 페이지와 요구사항 본문이 같은 기준으로 센다 (스펙 0140)
Q_STATES = (("open", "답 없음"), ("later", "후속 출시로 미룸"), ("done", "요구에 반영됨"))
# 처음 열 때와, 이 페이지에 머문 채 주소의 `#q-01` 만 바뀔 때 모두 옮긴다
Q_HASH_SCRIPT = ("<script>(function(){function go(){var k=location.hash.slice(1);"
                 "if(/^q-\\d{2,3}$/.test(k)&&!document.getElementById(k))location.replace(%s+'#'+k);}"
                 "window.addEventListener('hashchange',go);go();})();</script>")


def questions_page(page):
    """요구사항 정의서 화면 경로 → 그 결정 근거(확인 항목과 답 전체) 화면 경로."""
    return page[:-len(".html")] + "__questions.html"


def q_states(doc):
    """확인 항목 ID → 상태. 답이 없으면 답 없음, 답이 있고 관련 요구가 모두 후속·제외 출시면 후속 출시로 미룸, 나머지는 요구에
    반영됨이다. 답이 있다고 모두 완료로 보지 않는다 (스펙 0140)."""
    later = {x["id"] for x in doc.get("req_detail", []) if x["fields"].get("출시 범위") in ("후속", "제외")}
    out = {}
    for q in doc.get("questions", []):
        refs = set(re.findall(r"REQ-\d{3}", q.get("관련 요구", "")))
        out[q["ID"]] = "open" if not q.get("답변") else "later" if refs and refs <= later else "done"
    return out


def comp_q_evidence(doc, up):
    """요구사항 본문의 결정 근거 — 상태별 건수와 근거 페이지 링크. 예전 주소(`#q-01`)로 들어오면 근거 페이지의 그 행으로 옮긴다
    (스펙 0140)."""
    states = list(q_states(doc).values())
    href = up + quote(questions_page(doc["page"]))
    counts = " · ".join("%s %d건" % (label, states.count(s)) for s, label in Q_STATES)
    return ('<p>확인 항목 %d건 — %s. 질문과 답의 원문은 결정 근거에서 Q 번호·질문·답변·요구사항으로 찾는다.</p>'
            '<p class="pl-more"><a href="%s">결정 근거 보기</a></p>' % (len(states), counts, h(href))
            + Q_HASH_SCRIPT % json.dumps(href))


Q_FILTER_SCRIPT = """<script>(function(){
var q=document.getElementById('qe-q'),r=document.getElementById('qe-req'),s=document.getElementById('qe-state'),
n=document.getElementById('qe-count'),rows=[].slice.call(document.querySelectorAll('#qe-list tbody tr'));
function run(){var t=q.value.trim().toLowerCase(),c=0;rows.forEach(function(x){
var ok=(!t||x.getAttribute('data-text').indexOf(t)>=0)&&(!r.value||(' '+x.getAttribute('data-reqs')+' ').indexOf(' '+r.value+' ')>=0)
&&(!s.value||x.getAttribute('data-state')===s.value);x.hidden=!ok;if(ok)c++;});n.textContent=c+'건';}
[q,r,s].forEach(function(e){e.addEventListener('input',run);});
function reveal(){var k=location.hash.slice(1);if(/^q-\\d{2,3}$/.test(k)&&document.getElementById(k)){q.value='';r.value='';s.value='';run();}}
window.addEventListener('hashchange',reveal);reveal();run();})();</script>"""


# 좁은 화면에서는 칸이 한두 글자 폭으로 눌리지 않도록 행마다 칸 이름을 붙여 위아래로 쌓는다
Q_LIST_STYLE = """<style>
#qe-list td:first-child,#qe-list td:last-child{white-space:nowrap}
#qe-list td[data-label="출처"]{min-width:9.5em}
@media (max-width:640px){#qe-list thead{display:none}
#qe-list,#qe-list tbody,#qe-list tr,#qe-list td{display:block;width:auto}
#qe-list tr{padding:var(--pl-s2) 0;border-bottom:1px solid var(--line)}
#qe-list tr[hidden]{display:none}
#qe-list td{border:0;padding:2px 0;white-space:normal}
#qe-list td::before{content:attr(data-label);display:block;font-size:var(--pl-tiny);color:var(--pl-muted)}}
</style>"""


def rqd_questions_page(view, doc):
    """결정 근거 — 요구사항 정의서의 확인 항목과 답 전체. 행과 글은 원본 표 그대로이고(출처 포함) 상태 칸만 더한다. 행마다
    `q-01` 자리표가 있어 본문의 Q 링크가 그 행으로 온다. 관련 요구 칸의 링크로 그 요구사항의 결과로 돌아간다 (스펙 0140)."""
    up = "../"
    st = q_states(doc)
    rows = _table_rows(_sec(doc, "확인 필요 항목"))
    head = [c.strip() for c in rows[0]] if rows else []
    ri = {c: i for i, c in enumerate(head)}.get("관련 요구")
    label = dict(Q_STATES)
    trs, reqs = [], []
    for row in rows[1:]:
        cells = [c.strip() for c in row]
        qid = cells[0] if cells else ""
        if not Q_RX.fullmatch(qid):
            continue
        rq = re.findall(r"REQ-\d{3}", cells[ri]) if ri is not None and ri < len(cells) else []
        reqs += rq
        trs.append('<tr id="%s" data-state="%s" data-reqs="%s" data-text="%s">%s<td data-label="상태">%s</td></tr>' % (
            h(qid.lower()), st.get(qid, "done"), h(" ".join(rq)), h(" ".join(cells).lower()),
            "".join('<td data-label="%s">%s</td>' % (h(head[i]) if i < len(head) else "", _mark(_link_ids(md_inline(c), view, up)))
                    for i, c in enumerate(cells)),
            comp_badge(label[st.get(qid, "done")])))
    back = up + quote(doc["page"])
    states = list(st.values())
    reg = {"summary": comp_summary([("요구사항 정의서", '<a href="%s">%s %s</a>' % (h(back), h(doc["id"]), h(doc["name"])))]
                                   + [(lab, "%d건" % states.count(s)) for s, lab in Q_STATES])
           + '<p>답 없음과 후속 출시로 미룬 것은 <a href="%s#r-decide">요구사항 정의서의 남은 결정</a>에도 있다. '
             '관련 요구 칸의 링크는 그 요구사항으로 돌아간다.</p>' % h(back)}
    opts = "".join('<option value="%s">%s</option>' % (h(x), h(x)) for x in sorted(set(reqs)))
    reg["list"] = ('<p class="pl-filters"><input type="search" id="qe-q" placeholder="Q 번호·질문·답변 검색" aria-label="확인 항목 검색"> '
                   '<select id="qe-req" aria-label="요구사항"><option value="">모든 요구사항</option>%s</select> '
                   '<select id="qe-state" aria-label="상태"><option value="">모든 상태</option>%s</select> '
                   '<span id="qe-count" aria-live="polite"></span></p>' % (opts, "".join(
                       '<option value="%s">%s</option>' % (s, lab) for s, lab in Q_STATES))
                   + Q_LIST_STYLE
                   + '<div class="scroll"><table class="grid" id="qe-list"><thead><tr>%s<th>상태</th></tr></thead><tbody>%s</tbody>'
                     '</table></div>' % ("".join("<th>%s</th>" % h(c) for c in head), "".join(trs))
                   + Q_FILTER_SCRIPT)
    head_html = comp_header("결정 근거", doc["id"], "%s — 확인 항목과 답" % doc["name"])
    return _render(view, "RQE", reg, 1, doc["page"], "%s 결정 근거" % doc["id"], False, head_html)


UI_CLASS_ORDER = ("사용 흐름", "업무 규칙", "구성·표현")
UI_SECTIONS = ("수행 기능", "구성 요소", "입력 항목", "동작", "화면 상태", "화면 이동", "작은 화면", "UX 적용", "오류 처리")
# 승인 확인 → 화면 글자. 문서의 결정 상태(`확정`)와 따로 보인다 (스펙 0131)
UI_CHANGE_RX = re.compile(r"^(UI-\d{2})\s*변경\s*:")
VISUAL_SCOPE = "시각 디자인(색·글꼴·아이콘·장식·애니메이션)은 이 화면 정의서가 정하지 않는다. 화면 구조와 동작만 정한다"


def comp_scr_task(doc):
    """이 화면의 사용자 작업 — 들어오는 곳부터 완료 뒤까지를 원문 표에서 모아 한 표로 보인다. 새 글을 짓지 않는다 (스펙 0114)."""
    rows = lambda n: _wf_table(doc, n)
    states = rows("화면 상태")
    by_kind = lambda *ks: [s for s in states if s.get("종류") in ks]
    entry = list(dict.fromkeys(r.get("진입", "") for r in rows("수행 기능") if r.get("진입")))
    passed = [r.get("항목", "") + "(" + r.get("초기값", "") + ")" for r in rows("입력 항목") if "받음" in r.get("초기값", "")]
    order = [_plain(l) for l in _sec(doc, "정보 순서") if STEP_RX.match(l.strip())]
    inputs = ["%s%s" % (r.get("항목", ""), "" if r.get("필수", "필수") == "필수" else "(선택)") for r in rows("입력 항목")]
    cell = lambda xs: h(" · ".join(dict.fromkeys(x for x in xs if x))) if any(xs) else '<span class="pl-empty">정하지 않았다</span>'
    return comp_summary([
        ("들어오는 곳", cell(entry + passed)),
        ("먼저 보는 것", cell([STEP_RX.match(o).group(2) if STEP_RX.match(o) else o for o in order[:3]])),
        ("입력·선택", cell(inputs)),
        ("결과", cell([s.get("보이는 것", "") for s in by_kind("성공")])),
        ("조건이 맞지 않으면", cell([s.get("상태", "") for s in by_kind("거부")])),
        ("실패·중단 뒤", cell(["%s: %s" % (s.get("상태", ""), s.get("할 수 있는 동작", "")) for s in by_kind("실패", "결과 모름")])),
        ("완료 뒤", cell([s.get("다음 상태", "") for s in by_kind("성공")]))])


def ui_rows(doc):
    """결정마다 그 결정을 출처로 가리키는 행 {ID: [(절, 행 이름)]} — 한 번 결정하면 이 행들에 함께 적용된다."""
    out = {}
    for name in UI_SECTIONS:
        rows = _table_rows(_sec(doc, name))
        if len(rows) < 2 or "출처" not in rows[0]:
            continue
        k = rows[0].index("출처")
        for r in rows[1:]:
            for did in UI_REF_RX.findall(r[k] if k < len(r) else ""):
                out.setdefault(did, []).append((name, r[0]))
    return out


def _chosen(x, view, up):
    """선택한 동작 칸 — 정한 결정은 고른 동작과 조건이다. 적지 않았으면 그 사실과 문서에 적용한 권장안을 함께 보인다."""
    if x["결정"] in ("제안", "재검토 필요"):
        return '<span class="pl-empty">아직 정하지 않았다</span>'
    if x.get("선택한 동작", "").strip():
        return _mark(_link_ids(h(x["선택한 동작"]), view, up))
    return ('<span class="pl-empty">선택한 동작을 적지 않았다.</span> 문서에 적용한 권장안: '
            + _mark(_link_ids(h(x["권장안"]), view, up)))


def _case_rows(doc, did):
    """오류 처리 표에서 결정 did 를 출처로 든 행."""
    return [r for r in _wf_table(doc, "오류 처리") if did in UI_REF_RX.findall(r.get("출처", ""))]


def detail_page(page):
    """화면 정의서 상세 자료의 경로 — 같은 디렉토리에 `-detail` 을 붙인다."""
    return page[:-5] + "-detail.html" if page.endswith(".html") else page + "-detail.html"


def comp_change_proposal(view, doc, up, x, target, used):
    """확정 결정을 바꾸는 제안 — 지금 기준과 변경안을 나란히 보이고, 승인되면 바꿀 행과 사례를 함께 싣는다 (스펙 0131).
    변경안은 확정처럼 보이지 않는다. 지금 기준의 승인 근거를 변경안의 근거로 쓰지 않는다."""
    tid = target["ID"]
    # 근거는 원본의 근거 칸이다. 결정 기록(대화) 번호는 경위라 싣지 않는다 (스펙 0139)
    cmp_rows = [["동작", _chosen(target, view, up), _mark(_link_ids(h(x["권장안"]), view, up))],
                ["결정 상태", _status_chip(target, ui_decisions(doc)), _status_chip(x, ui_decisions(doc))],
                ["근거", _link_ids(h(target["근거"]), view, up),
                 "없음 — 사용자가 정해야 한다. %s 의 승인을 이 변경안의 근거로 쓰지 않는다" % h(tid)]]
    body = comp_table(["", "지금 기준 (%s)" % h(tid), "변경 제안 (%s)" % h(x["ID"])], cmp_rows)
    redo = list(used.get(tid, []))
    lay = scr_layout(doc) or {}
    for n, note in (lay.get("notes") or {}).items():
        if tid in UI_REF_RX.findall(" ".join(v for _, v in note.get("basis", []))):
            redo.append(("설명", "%s %s" % (n, note.get("name", ""))))
    for r in lay.get("links") or []:
        if tid in UI_REF_RX.findall(r.get("근거", "")) and "제안" not in r.get("근거", ""):
            redo.append(("연관 동작", r.get("발생 조건", "")))
    if redo:
        body += '<p class="pl-ui-rows">승인되면 %s 대신 %s 를 가리키도록 바꿀 행: %s. %s 는 `제외` 로 바꾼다</p>' % (
            h(tid), h(x["ID"]), h(" · ".join("%s %s" % r for r in redo)), h(tid))
    cases = _case_rows(doc, x["ID"])
    if cases:
        cols = ["이전 오류", "사용자 변경", "재검증 시점·범위", "필드 표시", "상단 안내", "다음 행동"]
        body += "<h4>변경안의 사례 %d건</h4>" % len(cases) + comp_table(cols, [[_mark(h(r.get(c, ""))) for c in cols] for r in cases])
    return comp_callout("undecided", "변경 제안 %s — 확정한 %s 를 바꾼다. 정하기 전까지 %s 가 기준이다" % (x["ID"], tid, tid),
                        '<p id="%s"><b>%s</b> %s</p>%s' % (h(x["ID"].lower()), h(x["ID"]), h(ui_topic(x)), body))


def comp_ui_decisions(view, doc, up):
    """아직 정할 것 — 변경 제안의 비교, 분류마다 질문·권장안·영향받는 행, 권장안이 없는 미확정 UI 차례다. 없으면 빈 글자다.
    확정한 결정의 동작은 화면 설명과 사용 흐름에 이미 반영돼 본문에서 다시 나열하지 않는다. 적용 중인 결정 목록과 승인 질문·선택지·답
    전문, 대체된 결정은 상세 자료에 있다 (스펙 0114 · 0131 · 0132 · 0133).
    결정은 대화에서 받아 원본에 적고 다시 생성한다. 화면에서 결정 상태를 바꾸는 단추는 없다."""
    dec, used = ui_decisions(doc), ui_rows(doc)
    open_ = [x for x in dec.values() if x["결정"] in ("제안", "재검토 필요")]
    out = []
    for x in open_:
        m = UI_CHANGE_RX.match(x["질문"])
        if m and m.group(1) in dec:
            out.append(comp_change_proposal(view, doc, up, x, dec[m.group(1)], used))
    plain = [x for x in open_ if not (UI_CHANGE_RX.match(x["질문"]) and UI_CHANGE_RX.match(x["질문"]).group(1) in dec)]
    for cls in UI_CLASS_ORDER:
        xs = [x for x in plain if x["분류"] == cls]
        if not xs:
            continue
        lead = {"구성·표현": "화면설계서와 함께 보고 묶어서 정할 수 있다",
                "사용 흐름": "사용자 동작과 결과가 바뀐다. 하나씩 정한다",
                "업무 규칙": "기능·정책의 결정이다. 요구사항 정의서의 확인 항목으로 정한다"}[cls]
        items = "".join(
            '<li id="%s"><p><b>%s</b> %s%s</p><p class="pl-ui-rec">권장안: %s</p>%s</li>'
            % (h(x["ID"].lower()), h(x["ID"]), h(ui_topic(x)),
               ' <span class="pl-ui-st pl-ui-st--open">재검토 필요</span>' if x["결정"] == "재검토 필요" else "",
               _mark(_link_ids(h(x["권장안"]), view, up)),
               ('<p class="pl-ui-rows">영향받는 행: %s</p>' % h(" · ".join("%s %s" % r for r in used.get(x["ID"], []))))
               if used.get(x["ID"]) else "")
            for x in xs)
        out.append(comp_callout("undecided" if cls != "구성·표현" else "info", "정할 것 — %s %d건: %s" % (cls, len(xs), lead),
                                '<ul class="pl-ui-list">%s</ul>' % items))
    und = _sec(doc, "미확정 UI")
    if und and not _is_none(und):
        # 언제 답을 받았고 다시 물었는지(날짜가 든 괄호)는 결정의 경위라 싣지 않는다 (스펙 0139)
        out.append(comp_callout("undecided", "아직 정하지 않은 것 — 정할 단계가 적혀 있다", _md([strip_dated(l) for l in und], view, up)))
    # 확정했지만 승인 근거를 다시 찾을 수 없는 결정 — 사람이 확인할 일이라 이력에만 두지 않는다 (스펙 0132 · 0133)
    hist = up + quote(detail_page(doc["page"]))
    todo = sorted((x for x in dec.values() if x["결정"] in ("확정", "보류") and x.get("승인 확인") and x["승인 확인"] != "확인됨"),
                  key=lambda x: x["ID"])
    if todo:
        out.append(comp_callout("warn", "승인 근거를 찾을 수 없는 결정 %d건 — 결정 기록에 승인 질문과 답을 남기거나 다시 확인받는다" % len(todo),
                                '<ul class="pl-links">%s</ul>' % "".join(
                                    '<li><a href="%s#%s">%s</a> %s</li>' % (h(hist), h(x["ID"].lower()), h(x["ID"]), h(ui_topic(x)))
                                    for x in todo)))
    return "".join(out)


LO_LEGEND = ("흰색·회색·검은색의 저해상도 와이어프레임이다. 색·글꼴 같은 시각 디자인은 정하지 않았다. "
             "번호나 오른쪽 항목을 고르면 그 요소의 자세한 설명이 같은 패널에서 열린다. "
             "빗금 친 점선 단추·칸은 쓸 수 없는 것이고 ◌ 는 처리 중이다. 글과 값은 예시다.")


def _change_chips(row):
    return "".join('<span class="lo-chg">%s</span>' % h(c) for c in state_changes(row.get("화면 변화", "")))


def comp_viewer(lay, doc, ctx):
    """기본 화면 — 기기를 골라 기본 와이어프레임 하나와 그 설명 패널을 본다 (스펙 0132 · 0133).
    다른 상태는 여기서 탭으로 늘어놓지 않는다. 사용 흐름의 단계와 '문제가 생겼을 때' 의 경우마다 그 자리에서 펼쳐 본다.
    스크립트가 없으면 두 기기가 차례로 보인다."""
    devs = [d for d in DEVICES if any(v["state"] == "기본" and v["device"] == d for v in lay["variants"])]
    if not devs:
        return ""
    panes = "".join('<div class="lo-vpane" data-state="기본" data-device="%s"><p class="lo-vtitle"><b>기본 화면</b> · %s</p>%s</div>'
                    % (h(d), h(d), render_review(lay, "기본", ctx, doc["id"], device=d)) for d in devs)
    dev = "".join('<button type="button" data-device="%s" aria-pressed="%s">%s</button>' % (h(d), "true" if d == devs[0] else "false", h(d))
                  for d in devs)
    return ('<div class="lo-viewer" data-lo-viewer><div class="lo-vbar"><div class="lo-vdev" role="group" aria-label="기기">%s</div></div>'
            '<div class="lo-vpanes">%s</div></div>' % (dev, panes))


# 정상 흐름의 상태 종류 — 사용 흐름의 단계 안에서 보인다. 나머지 종류는 '문제가 생겼을 때' 로 간다 (스펙 0133)
FLOW_KINDS_OK = ("진입", "정상", "불러오는 중", "처리 중", "성공")
REF_RX = re.compile(r"\s*\((%s(?:\s*,\s*%s)*)\)" % (NOTE_ID, NOTE_ID))
MOVE_ID_RX = re.compile(r"(?<![A-Za-z0-9-])(MV-\d{2})(?!\d)")
STEP_KEYS = ("결과", "상태", "이동")


def scr_steps(doc):
    """`## 사용 흐름` → [{n, text, 결과: [...], 상태: [...], 이동: [...]}]. 단계 문장과 그 아래 `- 결과:`·`- 상태:`·`- 이동:` 이다.
    절이 없으면 `## 동작` 표의 행을 단계로 쓴다 — 예전 문서도 같은 자리에 흐름이 보인다."""
    out = []
    for line in _sec(doc, "사용 흐름"):
        m = STEP_RX.match(line.strip()) if not line.startswith((" ", "\t")) else None
        d = re.match(r"^\s+[-*]\s+([^:：]+)[:：]\s*(.+)$", line)
        if m:
            out.append({"n": m.group(1), "text": m.group(2).strip(), "결과": [], "상태": [], "이동": []})
        elif d and out and d.group(1).strip() in STEP_KEYS:
            k, v = d.group(1).strip(), d.group(2).strip()
            out[-1][k] += [x.strip() for x in v.split(",") if x.strip()] if k in ("상태", "이동") else [v]
    if out:
        return out, True
    return [{"n": str(i), "text": r.get("동작", ""), "결과": [r["결과"]] if r.get("결과") else [], "상태": [], "이동": []}
            for i, r in enumerate(_wf_table(doc, "동작"), 1)], False


def _refs(text):
    """글 속 `(3)`·`(3-1, 4)` 의 설명 번호."""
    return [n.strip() for m in REF_RX.finditer(text) for n in m.group(1).split(",")]


def _ref_html(text, view, up):
    """글 속 설명 번호를 와이어프레임의 그 요소를 고르는 단추로 바꾼다."""
    def sub(m):
        return " " + "".join('<button type="button" class="pl-cref" data-n="%s" title="와이어프레임에서 %s번 보기">%s</button>'
                             % (h(n.strip()), h(n.strip()), h(n.strip())) for n in m.group(1).split(","))
    return REF_RX.sub(sub, _mark(_link_ids(h(text), view, up)))


def _note_moves(lay, nums):
    """설명 번호들의 `- 이동:` 이 가리키는 이동 ID — 요소를 누르면 어디로 가는지는 화면 이동 표 한 곳에서 읽는다."""
    out = []
    for n in nums:
        for k, v in (lay or {}).get("notes", {}).get(n, {}).get("items", []):
            if k == "이동":
                out += MOVE_ID_RX.findall(v)
    return out


def _move_owner(lay, mv_id):
    """이동 ID 를 `- 이동:` 으로 가리키는 요소의 이름 — 문제 상태의 단추처럼 단계 문장에 없는 행동을 이름으로 밝힌다."""
    for n in sorted((lay or {}).get("notes", {}), key=note_key):
        x = lay["notes"][n]
        if any(k == "이동" and mv_id in MOVE_ID_RX.findall(v) for k, v in x.get("items", [])):
            return x.get("name") or ""
    return ""


def _move_html(view, up, mv, lead="", lay=None):
    """이동 한 줄 — 누르는 것이나 조건, 목적지, 넘기는 값, 입력 유지. 화면 이동 표의 한 행을 그 행동 자리에 붙인다."""
    dest = mv.get("이동할 화면", "").strip()
    name = view.get("names", {}).get(dest, "")
    where = ('%s(%s)' % (h(name), _link_ids(h(dest), view, up))) if name else _link_ids(_mark(h(dest)), view, up)
    act = mv.get("동작", "")
    cond = re.search(r"\(([^()]*)\)\s*$", act)
    # 조건이 있으면 조건을 먼저 — '이럴 때 → 여기로' 차례로 읽힌다. 조건이 없으면 누르는 요소의 이름을 앞에 둔다
    head = _mark(h(cond.group(1))) if cond else h(_move_owner(lay, mv.get("이동 ID", "").strip())) if lay and not lead else ""
    parts = ([lead] if lead else []) + (['<span class="pl-uf-cond">%s</span>' % head] if head else []) + ['<b>→ %s</b>' % where]
    for key, label in (("넘기는 값", "넘기는 값"), ("입력값", "입력")):
        v = mv.get(key, "").strip()
        if v and v not in ("해당 없음",):
            parts.append('<span><span class="pl-mk">%s</span> %s</span>' % (label, _mark(h(v))))
    return '<li class="pl-uf-move">%s</li>' % " ".join(parts)


def _state_fig(lay, doc, ctx, state):
    """상태 하나의 그림 — 접어 두고 펼치면 그 자리에서 본다. 기본과 같은 요소의 설명은 짧게 줄인다."""
    vs = [v for v in lay["variants"] if v["state"] == state] if lay else []
    if not vs:
        return ""
    devs = [d for d in DEVICES if any(v["device"] == d for v in vs)]
    part = all(v.get("part") for v in vs)
    return ('<details class="pl-uf-fig"><summary>그림 보기 — %s%s</summary>%s</details>'
            % (h("·".join(devs)), " · 달라지는 부분만" if part else "",
               "".join(render_review(lay, state, ctx, doc["id"], device=d, compact=True) for d in devs)))


def _state_moves(lay, state):
    """그린 상태에서 새로 나오는 요소의 이동 ID — 그 상태에서 누를 수 있는 단추가 어디로 가는가.
    기본 화면에도 있는 요소(돌아가기 같은)의 이동은 그 요소를 쓰는 단계에서 한 번만 보인다."""
    vs = (lay or {}).get("variants", [])
    base = {n for v in vs if v["state"] == "기본" for n, _ in node_notes(v)}
    nums = sorted({n for v in vs if v["state"] == state for n, _ in node_notes(v)} - base, key=note_key)
    return _note_moves(lay, nums)


def _scr_flow_parts(view, doc, up):
    """사용 흐름과 그에 붙는 상태·이동을 한 번에 모은다 — 본문의 흐름·문제 영역이 같은 계산을 쓴다."""
    lay = scr_layout(doc)
    rows = {s.get("상태"): s for s in _wf_table(doc, "화면 상태")}
    moves = {m.get("이동 ID", "").strip(): m for m in _wf_table(doc, "화면 이동") if m.get("이동 ID", "").strip() not in ("", "-")}
    steps, authored = scr_steps(doc)
    return lay, rows, moves, steps, authored


def comp_scr_steps(view, doc, up, lay, ctx, rows, moves, steps, used_moves):
    """사용 흐름 — 단계마다 사용자가 하는 일, 결과, 그 단계의 정상 상태(그림은 펼쳐 본다), 누르면 가는 곳 (스펙 0133)."""
    items = []
    # 단계가 직접 가리키는 요소의 이동은 그 단계에서만 보인다 — 상태 그림에 같은 단추가 있어도 거기서 다시 붙이지 않는다
    direct = {m for st in steps for m in st["이동"] + _note_moves(lay, _refs(st["text"]) + [n for r in st["결과"] for n in _refs(r)])}
    used_moves.update(direct)
    for st in steps:
        nums = _refs(st["text"]) + [n for r in st["결과"] for n in _refs(r)]
        mv_ids = list(dict.fromkeys(st["이동"] + _note_moves(lay, nums)))
        body = "".join('<p class="pl-uf-r">%s</p>' % _ref_html(r, view, up) for r in st["결과"])
        oks = [rows[n] for n in st["상태"] if rows.get(n) and rows[n].get("종류") in FLOW_KINDS_OK]
        # 그림이 있거나 배치가 바뀌는 상태는 따로, 같은 배치에서 글자만 바뀌는 상태가 여럿이면 한 표로 비교한다
        many = [r for r in oks if not _drawn(lay, r)] if len([r for r in oks if not _drawn(lay, r)]) >= 3 else []
        for row in oks:
            if row in many:
                continue
            name = row["상태"]
            mv_ids += [m for m in _state_moves(lay, name) if m not in mv_ids and m not in direct]
            body += ('<div class="pl-uf-st"><p><b>%s</b> — %s. %s</p>%s</div>'
                     % (h(name), _mark(h(row.get("언제", "").rstrip("."))), _mark(h(row.get("보이는 것", ""))),
                        _state_fig(lay, doc, ctx, name)))
        if many:
            body += ('<p class="pl-uf-r">같은 배치에서 보이는 글자만 다른 경우 %d개</p>' % len(many)) + comp_table(
                ["경우", "언제", "보이는 것"], [["<b>%s</b>" % h(r["상태"]), _mark(h(r.get("언제", ""))), _mark(h(r.get("보이는 것", "")))]
                                           for r in many])
        mv = [m for m in mv_ids if m in moves]
        used_moves.update(mv)
        if mv:
            body += '<ul class="pl-uf-moves">%s</ul>' % "".join(_move_html(view, up, moves[m], lay=lay) for m in mv)
        probs = [n for n in st["상태"] if rows.get(n) and rows[n].get("종류") not in FLOW_KINDS_OK]
        if probs:
            body += '<p class="pl-uf-p">여기서 생길 수 있는 문제: %s</p>' % " · ".join(
                '<a href="#st-%s">%s</a>' % (h(state_anchor(n)), h(n)) for n in probs)
        items.append('<li class="pl-uf-step" id="step-%s"><p class="pl-uf-t">%s</p>%s</li>' % (h(st["n"]), _ref_html(st["text"], view, up), body))
    return '<ol class="pl-uf-steps">%s</ol>' % "".join(items) if items else ""


def state_anchor(name):
    return re.sub(r"\s+", "-", name.strip())


DRAW_CHANGES = {"영역", "조작", "확인"}


def _case_html(view, doc, up, lay, ctx, row, moves, used_moves, origin=""):
    """문제 하나 — 발생 조건 → 보이는 변화 → 사용자가 할 일 → 이후 결과 차례다. 배치·조작이 바뀌면 그림을 그 자리에서 펼친다."""
    name = row.get("상태", "")
    mv = [m for m in _state_moves(lay, name) if m in moves and m not in used_moves]
    used_moves.update(mv)
    back = (' <a class="pl-uf-back" href="#step-%s">흐름 %s단계로</a>' % (h(origin), h(origin))) if origin else ""
    return ('<div class="pl-uf-case" id="st-%s"><h4>%s <span class="pl-uf-kind">%s</span>%s</h4><dl class="pl-uf-dl">'
            '<div><dt>언제</dt><dd>%s</dd></div><div><dt>보이는 변화</dt><dd>%s</dd></div>'
            '<div><dt>할 일</dt><dd>%s</dd></div><div><dt>이후</dt><dd>%s</dd></div></dl>%s%s</div>'
            % (h(state_anchor(name)), h(name), h(row.get("종류", "")), back, _mark(h(row.get("언제", ""))),
               _mark(h(row.get("보이는 것", ""))), _mark(h(row.get("할 수 있는 동작", ""))), _mark(h(row.get("다음 상태", ""))),
               ('<ul class="pl-uf-moves">%s</ul>' % "".join(_move_html(view, up, moves[m], lay=lay) for m in mv)) if mv else "",
               _state_fig(lay, doc, ctx, name)))


def _drawn(lay, row):
    """배치·조작·확인이 바뀌거나 그림이 있는 상태 — 글자 표로 줄이지 않고 따로 보인다."""
    name = row.get("상태", "")
    has_fig = any(v["state"] == name for v in (lay or {}).get("variants", []))
    return has_fig or bool(set(state_changes(row.get("화면 변화", ""))) & DRAW_CHANGES)


def comp_scr_problems(view, doc, up, lay, ctx, rows, moves, steps, used_moves):
    """문제가 생겼을 때 — 사용 흐름의 단계별로 묶는다. 문구만 바뀌는 경우는 한 표로 비교하고, 배치·조작이 바뀌는 경우는
    따로 그림과 함께 보인다. 오류를 고칠 때의 유지·해제·다시 확인 기준은 짧은 비교표로 둔다 (스펙 0133)."""
    seen, out = set(), []

    def group(names, origin):
        rs = [rows[n] for n in names if n in rows and rows[n].get("종류") not in FLOW_KINDS_OK and n not in seen]
        seen.update(r["상태"] for r in rs)
        small = [r for r in rs if not _drawn(lay, r)]
        small = small if len(small) >= 2 else []     # 한 건이면 비교할 것이 없어 다른 경우와 같은 모양으로 보인다
        big = [r for r in rs if r not in small]
        html = "".join(_case_html(view, doc, up, lay, ctx, r, moves, used_moves, origin) for r in big)
        if small:
            html += ('<p class="pl-lead">같은 배치에서 안내 문구만 바뀌는 경우 %d개</p>' % len(small)) + comp_table(
                ["경우", "언제", "보이는 변화", "할 일", "이후"],
                [['<span id="st-%s"><b>%s</b></span>' % (h(state_anchor(r["상태"])), h(r["상태"])), _mark(h(r.get("언제", ""))),
                  _mark(h(r.get("보이는 것", ""))), _mark(h(r.get("할 수 있는 동작", ""))), _mark(h(r.get("다음 상태", "")))] for r in small])
        return html
    for st in steps:
        html = group(st["상태"], st["n"])
        if html:
            label = REF_RX.sub("", st["text"]).strip()
            out.append('<h3>%s단계 — %s</h3>%s' % (h(st["n"]), h(label), html))
    rest = [n for n, r in rows.items() if r.get("종류") not in FLOW_KINDS_OK and n not in seen]
    html = group(rest, "")
    if html:
        out.append("<h3>그 밖의 경우</h3>" + html)
    crit = [l.strip()[2:] for l in _sec(doc, "오류 처리") if re.match(r"^[-*]\s+[^:：]+[:：]", l.strip())]
    if crit:
        page = up + quote(detail_page(doc["page"]))
        cases = _wf_table(doc, "오류 처리")
        out.append("<h3>오류를 고칠 때 — 남는 오류, 사라지는 오류, 다시 확인할 오류</h3>" + comp_table(
            ["경우", "처리"], [[h(c.split(":", 1)[0].strip()), _ui_links(_mark(_link_ids(h(c.split(":", 1)[1].strip()), view, up)),
                                                                     ui_decisions(doc), page)] for c in crit])
            + ('<p class="pl-more"><a href="%s#r-spec-errors">값을 바꾼 사례 %d건 — 이전 오류, 바꾼 값, 다시 보는 시점, 표시</a></p>'
               % (h(page), len(cases)) if cases else ""))
    return "".join(out)


def _doc_notes(view, doc):
    """이 문서의 판정 주의 행."""
    return [n for n in view.get("notes", []) if len(n) > 1 and n[1] == doc["id"]]


def _scr_regions(view, doc, up):
    """화면 정의서 — 하는 일, 기본 화면과 사용 흐름, 문제가 생겼을 때, 아직 정할 것, 상세 자료 차례다 (스펙 0133).
    위에서 아래로 읽으면 화면의 목적과 쓰는 법이 이해되게 한다. 이동·상태는 그것이 생기는 단계에 붙이고 따로 표로 다시 싣지 않는다.
    상세 표·결정 이력·컴포넌트 설명 전체·검증 정보는 같은 원본으로 만든 상세 자료 페이지에 있다.
    `## 화면 배치` 가 없으면 예전 구성 요소 시뮬레이션을 그린다."""
    r = {}
    dec = ui_decisions(doc)
    roles = list(dict.fromkeys(x.get("역할", "") for x in _wf_table(doc, "수행 기능") if x.get("역할")))
    names = view.get("names", {})
    entries = _entries(view, doc)
    r["purpose"] = comp_summary([
        ("누가", h(", ".join(roles))),
        ("무엇을", _mark(_link_ids(h(" ".join(_plain(l) for l in _sec(doc, "화면 목적") if l.strip())), view, up))),
        ("들어오는 곳", ('<ul class="pl-uf-entries">%s</ul>' % "".join("<li>%s</li>" % _mark(_link_ids(h(x), view, up)) for x in entries))
         if entries else ""),
        ("관련 기능", ", ".join("%s %s" % (_id_link(view, f, up), h(names.get(f, ""))) for f in doc["scr_features"]))]) \
        + _fails_html(doc, view, up)
    lay, rows, moves, steps, authored = _scr_flow_parts(view, doc, up)
    ctx = _layout_ctx(doc)
    used_moves = set()
    if lay and lay["variants"]:
        fig = '<p class="lo-legend">%s</p>' % h(LO_LEGEND) + comp_viewer(lay, doc, ctx)
    else:
        fig = comp_empty("화면 배치(`## 화면 배치`)가 없어 구성 요소 목록으로 그렸다") + comp_wireframe(view, doc, up)
    flow = comp_scr_steps(view, doc, up, lay, ctx, rows, moves, steps, used_moves)
    # 그렸는데 어느 단계에도 붙지 않은 정상 상태 — 본문에서 사라지지 않게 흐름 끝에 모은다
    cited = {n for st in steps for n in st["상태"]}
    extra = [rows[s] for s in dict.fromkeys(v["state"] for v in (lay or {}).get("variants", []))
             if s != "기본" and s not in cited and s in rows and rows[s].get("종류") in FLOW_KINDS_OK]
    if extra:
        flow += "<h3>그 밖의 상태</h3>" + "".join(
            '<div class="pl-uf-st"><p><b>%s</b> — %s. %s</p>%s</div>'
            % (h(r["상태"]), _mark(h(r.get("언제", "").rstrip("."))), _mark(h(r.get("보이는 것", ""))), _state_fig(lay, doc, ctx, r["상태"]))
            for r in extra)
    probs = comp_scr_problems(view, doc, up, lay, ctx, rows, moves, steps, used_moves)
    rest = [m for k, m in moves.items() if k not in used_moves and m.get("이동할 화면", "").strip() != doc["id"]]
    rest += [m for m in _wf_table(doc, "화면 이동") if m.get("이동 ID", "").strip() in ("", "-")]
    diff = ("<h3>PC와 모바일에서 다른 점</h3><ul>%s</ul>" % "".join("<li>%s</li>" % _mark(h(x)) for x in lay["diff"])) \
        if lay and lay["diff"] else ""
    r["flow"] = (fig + ("<h3>사용 흐름</h3>" if flow else "") + flow + diff
                 + (("<h3>그 밖의 이동</h3><ul class=\"pl-uf-moves\">%s</ul>" % "".join(
                     _move_html(view, up, m, _mark(h(m.get("동작", "")))) for m in rest)) if rest else ""))
    r["problems"] = probs
    r["open"] = comp_ui_decisions(view, doc, up) + (_scr_proposals(lay, doc, ctx, dec) if lay else "")
    detail = up + quote(detail_page(doc["page"]))
    notes = _doc_notes(view, doc)
    current = [x for x in dec.values() if x["결정"] in ("확정", "보류")]
    rep = ui_replaced(dec)
    r["more"] = ('<ul class="pl-links">'
                 '<li><a href="%s#r-notes">컴포넌트 설명 전체</a> — 번호마다 값·확인과 오류·동작과 이동을 한 번에 펼친 목록</li>'
                 '<li><a href="%s#r-spec">상세 명세</a> — 구성 요소, 입력 항목, 동작, 화면 상태, 오류 처리 사례, 화면 이동, 작은 화면, '
                 'UX 적용, 예시 데이터의 원본 표</li>'
                 '<li><a href="%s#r-links">연관 동작 전체</a> · <a href="%s#r-current">적용 중인 화면 결정 %d건</a> · '
                 '<a href="%s#r-sim">구성 요소 상태 시뮬레이션</a></li></ul>'
                 % (h(detail), h(detail), h(detail), h(detail), len(current), h(detail)))
    if not authored:
        r["flow"] = comp_callout("info", "사용 흐름(`## 사용 흐름`)이 없어 동작 표의 행을 단계로 보였다", "") + r["flow"]
    return r, False


def _scr_proposals(lay, doc, ctx, dec):
    """제안 시안 — UI 결정 제안마다 검토할 수 있는 와이어프레임. 확정 화면과 섞이지 않게 제안 표시를 단다."""
    out = []
    for state, did in proposal_states(lay).items():
        x = dec.get(did, {})
        out.append('<div class="lo-proposal" id="%s-sketch"><h3><span class="pl-ui-st pl-ui-st--open">UI 제안</span> %s %s</h3>'
                   '<p class="pl-lead">%s</p>%s</div>'
                   % (h(did.lower()), h(did), h(ui_topic(x)), _mark(h(x.get("권장안", ""))),
                      render_review(lay, state, ctx, doc["id"])))
    return "".join(out)


def _entries(view, doc):
    """이 화면으로 들어오는 곳 — 수행 기능의 진입과, 이 화면으로 가는 다른 화면의 이동."""
    out = [r.get("진입", "") for r in _wf_table(doc, "수행 기능") if r.get("진입")]
    for d in view["docs"]:
        if d["kind"] == "SCR" and d["id"] != doc["id"]:
            # 화면마다 한 줄로 묶는다 — 조건 괄호는 그 이동을 설명하는 화면에 있어 여기서는 행동 이름만 든다 (스펙 0133)
            acts = [re.sub(r"\([^()]*\)\s*$", "", m.get("동작", "")).strip() for m in _wf_table(d, "화면 이동")
                    if m.get("이동할 화면", "").strip() == doc["id"]]
            if acts:
                out.append("%s에서: %s" % (d["name"] or d["id"], " · ".join(dict.fromkeys(acts))))
    return list(dict.fromkeys(x for x in out if x))


def scr_detail_page(view, doc):
    """화면 정의서 상세 자료 — 검토 본문에서 뺀 컴포넌트 설명 전체·상세 표·연관 동작 전체·적용 중인 결정(결론만)을 같은 원본에서
    만든다 (스펙 0132 · 0133 · 0139). 따로 손으로 관리하는 사본이 아니다."""
    up = "../"
    r = {}
    dec = ui_decisions(doc)
    page = up + quote(doc["page"])
    if dec:
        # 적용 중인 결정은 결론만이다. 질문·대안·대화 기록·승인 경위(결정 이력)는 원본에 있고 검토 본문에 싣지 않는다 (스펙 0139).
        # 본문의 `UI-01` 링크가 닿도록 결정 ID 의 자리표는 여기 둔다 — 지금 적용하지 않는 결정은 무엇으로 바뀌었는지만 한 줄로 남긴다
        current = [x for x in dec.values() if x["결정"] in ("확정", "보류")]
        gone = sorted((x for x in dec.values() if x not in current and x["결정"] not in ("제안", "재검토 필요")), key=lambda x: x["ID"])
        pending = sorted((x for x in dec.values() if x["결정"] in ("제안", "재검토 필요")), key=lambda x: x["ID"])
        r["current"] = (comp_table(["결정", "주제", "결론", "상태"], [
            ['<span id="%s">%s</span>' % (h(x["ID"].lower()), h(x["ID"])), h(ui_topic(x)), _chosen(x, view, up),
             _status_chip(x, dec) + (' <span class="pl-ui-st pl-ui-st--open">승인 근거 확인 필요</span>'
                                     if x.get("승인 확인") and x["승인 확인"] != "확인됨" else "")]
            for x in sorted(current, key=lambda x: x["ID"])]) if current else "") + (
            '<p class="pl-more">지금 적용하지 않는 결정: %s</p>' % " · ".join(
                '<span id="%s">%s</span> — %s' % (h(x["ID"].lower()), h(x["ID"]), h(ui_status(x, dec))) for x in gone)
            if gone else "") + (
            # 아직 정하지 않은 결정은 본문의 '아직 정할 것' 에서 비교해 본다 — 본문의 `UI-10` 링크가 닿을 자리표만 둔다
            '<p class="pl-more">아직 정하지 않은 결정: %s — <a href="%s#r-open">검토 본문의 아직 정할 것</a>에서 본다</p>' % (
                " · ".join('<span id="%s">%s</span> %s' % (h(x["ID"].lower()), h(x["ID"]), h(ui_topic(x))) for x in pending),
                h(page)) if pending else "")
    sec = lambda n: "" if _is_none(_sec(doc, n)) else _ui_links(_md([strip_dated(l) for l in _sec(doc, n)] if n == "미확정 UI"
                                                                     else _sec(doc, n), view, up), dec)
    parts = [("사용자 작업 요약", comp_scr_task(doc))]
    for n in ("정보 순서", "수행 기능", "사용 흐름", "구성 요소", "입력 항목", "동작", "화면 상태", "오류 처리", "해당 없는 상태", "화면 이동",
              "작은 화면", "UX 적용", "예시 데이터", "미확정 UI"):
        if sec(n):
            parts.append((n, sec(n)))
    reqs = view.get("size_reqs") or []
    if reqs:
        parts.insert(1, ("프로젝트의 화면 폭 요구", "<ul>%s</ul>" % "".join(
            "<li>%s 요구 항목 %d — %s</li>" % (_id_link(view, nid, up), n, _mark(h(text))) for nid, n, text in reqs)))
    anchor = {"오류 처리": ' id="r-spec-errors"'}
    r["spec"] = "".join("<h3%s>%s</h3>%s" % (anchor.get(title, ""), h(title), body) for title, body in parts)
    lay = scr_layout(doc)
    r["notes"] = (render_notes(lay, _layout_ctx(doc)) if lay else "") or comp_empty("컴포넌트 설명(`### 설명`)이 없다")
    r["links"] = (render_links(lay) if lay else "") or comp_empty("연관 동작이 없다")
    r["sim"] = comp_wireframe(view, doc, up) if lay and lay["variants"] else ""
    head = comp_header("화면 정의서 상세 자료", doc["id"], "%s 상세 자료" % (doc["name"] or doc["id"])) + (
        '<p class="lead"><a href="%s">검토 본문으로 돌아가기</a> · %s.</p>' % (h(page), h(VISUAL_SCOPE)))
    title = "%s 상세 자료 · %s" % (doc["name"], doc["id"])
    out = _render(view, "SCRD", r, 1, doc["page"], title, False, head)
    return out.replace('<div class="pl-doc">', '<div class="pl-doc pl-doc--wide">', 1)


MAP_GROUP_SECTIONS = ("작업별 이동", "조건에 따른 이동")


def map_groups(lines):
    """`### 묶음 이름` 과 `- 이동: MV-01, MV-02` → [(이름, [이동 ID])]. 화면 구조의 작업별·조건별 그림이 이 묶음을 쓴다 (스펙 0135)."""
    out = []
    for line in lines:
        s = line.strip()
        m = re.match(r"^###\s+(.+)$", s)
        if m:
            out.append((m.group(1).strip(), []))
            continue
        d = re.match(r"^[-*]\s+이동\s*[:：]\s*(.*)$", s)
        if d and out:
            out[-1][1].extend(re.findall(r"(?<![A-Za-z0-9-])MV-\d{2}(?!\d)", d.group(1)))
    return out


STATE_LINE_RX = re.compile(r"^[-*]\s+(도착|시작)\s*상태\s*[:：]\s*(MV-\d{2})\s+(.+?)\s*\(([^()]+)\)\s*$")


def map_states(lines):
    """`- 도착 상태: MV-04 권한 없음 안내 (관리자가 아닌 사용자)` → {(이동 ID, '도착'): (보이는 이름, 화면 상태 이름)}.
    같은 화면으로 가도 사용자에게 보이는 상태가 다르면 그 상태를 그림에 적는다. 상태 이름은 그 화면 정의서의 `## 화면 상태` 에
    있어야 한다 (스펙 0136)."""
    out = {}
    for line in lines:
        m = STATE_LINE_RX.match(line.strip())
        if m:
            out[(m.group(2), m.group(1))] = (m.group(3).strip(), m.group(4).strip())
    return out


AUTO_LINE_RX = re.compile(r"^[-*]\s+자동\s*이동\s*[:：]\s*(.+?)\s*$")
# 정상 화면과 구분해야 하는 상태 종류 — 이 상태에서는 그 화면의 정상 내용 대신 안내만 보인다 (스펙 0137)
DISTINCT_KINDS = ("권한 없음",)


def plain_screen(x):
    """화면 칸의 이름 — `정의 전: 로그인 화면` 은 `로그인 화면` 이다. 자동 이동의 `SCR-001 → 로그인 화면` 과 맞춰 본다."""
    x = x.strip()
    return x.split(":", 1)[1].strip() if x.startswith("정의 전:") else x


def map_auto(lines):
    """`- 자동 이동: MV-01, SCR-001 → 로그인 화면 (근거)` → [{ids, pairs, basis, line}]. 사용자가 누르지 않고 조건이나 처리 결과로
    정해지는 이동을 근거와 함께 밝힌다. 이동 ID 가 없는 화면 정의서의 이동은 `시작 화면 → 도착 화면` 으로 가리킨다 (스펙 0137)."""
    out = []
    for line in lines:
        m = AUTO_LINE_RX.match(line.strip())
        if not m:
            continue
        body, basis = m.group(1), ""
        b = re.search(r"\(([^()]*)\)\s*$", body)
        if b:
            basis, body = b.group(1).strip(), body[:b.start()].strip()
        ids, pairs = [], []
        for item in [x.strip() for x in body.split(",") if x.strip()]:
            pm = re.match(r"^(\S+)\s*(?:→|->)\s*(.+)$", item)
            if pm:
                pairs.append((pm.group(1).strip(), plain_screen(pm.group(2))))
            else:
                ids.append(item)
        out.append({"ids": ids, "pairs": pairs, "basis": basis, "line": line.strip()})
    return out


def scr_move_triggers(doc):
    """화면 정의서의 `### 설명` 에서 이동 ID 를 `- 이동:` 으로 가리키는 요소 → {이동 ID: (요소 번호, 요소 이름, 그 요소를 그린 상태)}.
    이 연결이 사용자 조작의 근거다. 연결이 없다는 것은 자동 이동의 근거가 아니다 (스펙 0137)."""
    lay = scr_layout(doc)
    out = {}
    for n in sorted((lay or {}).get("notes", {}), key=note_key):
        x = lay["notes"][n]
        for k, v in x.get("items", []):
            if k != "이동":
                continue
            for mv in MOVE_ID_RX.findall(v):
                if mv not in out:
                    states = {vv["state"] for vv in lay["variants"] if any(nn == n for nn, _ in node_notes(vv))}
                    out[mv] = (n, x.get("name") or "", states)
    return out


def screen_label(dest, view):
    """화면 구조의 화면 이름 — 이름을 쓰고 ID 는 쓰지 않는다. 정의 전 화면은 '정의 예정' 을 붙인다."""
    dest = dest.strip()
    if dest.startswith("정의 전:"):
        return "%s (정의 예정)" % dest.split(":", 1)[1].strip()
    return view.get("names", {}).get(dest) or dest


def _role_list(cell):
    return [r.strip() for r in re.split(r"[,，]", cell) if r.strip()]


def _batchim(word):
    """마지막 글자에 받침이 있는가 — '화면으로'·'화면 정의서로' 처럼 조사를 고른다. ㄹ 받침은 '로' 를 쓴다."""
    c = word.strip()[-1:] or "가"
    code = ord(c) - 0xAC00
    return 0 <= code < 11172 and code % 28 not in (0, 8)


class _MapView:
    """화면 구조 페이지의 그림 재료 — 화면(역할·메뉴·주요 작업), 이동(누르는 것·조건·넘기는 값·입력 유지·근거).
    누르는 요소의 이름과 입력 유지는 시작 화면의 화면 정의서에서 읽기만 한다. 원본에 없는 이동을 만들지 않는다 (스펙 0135)."""

    def __init__(self, view, doc, up):
        self.view, self.up = view, up
        self.menus = _wf_table(doc, "메뉴 구조")
        self.flows = _wf_table(doc, "화면 흐름")
        scr = [d for d in view["docs"] if d["kind"] == "SCR"]
        side, self.loose = {}, []
        for d in scr:
            trig = scr_move_triggers(d)
            for m in _wf_table(d, "화면 이동"):
                i = m.get("이동 ID", "").strip()
                if i not in ("", "-"):
                    side[i] = {"trigger": trig[i][1] if i in trig else "", "keep": m.get("입력값", "").strip()}
                elif i == "-" and m.get("이동할 화면", "").strip():
                    # 화면 정의서에만 있는 이동(로그인 화면으로 보내기처럼) — 이동 ID 칸이 `-` 라 화면 흐름 표에는 없다
                    self.loose.append({"이동 ID": "", "시작 화면": d["id"], "작업": m.get("동작", ""), "조건": "",
                                       "다음 화면": m.get("이동할 화면", "").strip(), "넘기는 값": m.get("넘기는 값", ""),
                                       "출처": "%s 화면 이동, %s" % (d["id"], m.get("출처", "")), "keep": m.get("입력값", "").strip(),
                                       "trigger": ""})
        self.moves = {}
        for k, fl in enumerate(self.flows, 1):
            i = fl.get("이동 ID", "").strip() or "#%d" % k
            self.moves[i] = dict(fl, **side.get(i, {"trigger": "", "keep": ""}))
        names = [x.strip() for m in self.menus for x in m.get("화면", "").split(",") if x.strip()]
        names += [fl.get(c, "").strip() for fl in self.flows + self.loose for c in ("시작 화면", "다음 화면")]
        self.screens = [x for x in dict.fromkeys(names) if x and x not in ("없음", "-")]
        self.key = {x: "mp-s%d" % n for n, x in enumerate(self.screens, 1)}
        self.paths = [ch["nodes"] for _, ids in map_groups(_sec(doc, "작업별 이동"))
                      for ch in _mp_chains([self.moves[i] for i in ids if i in self.moves])]
        self.states = {}
        for s in MAP_GROUP_SECTIONS:
            self.states.update(map_states(_sec(doc, s)))
        self.state_rows = {d["id"]: {x.get("상태", ""): x for x in _wf_table(d, "화면 상태")} for d in scr}
        # 자동 이동은 판정기가 근거를 확인한 선언만이다 — 근거가 없거나 틀린 선언은 그리지 않고 '이동 방식 확인 필요' 로 남는다.
        # 판정 결과가 없으면(판정 없이 그리는 경우) 어느 이동도 자동으로 보지 않는다 (스펙 0138)
        valid = view.get("map_auto", {}).get(doc["id"], {})
        self.auto_ids = set(valid.get("ids", []))
        self.auto_pairs = {tuple(x) for x in valid.get("pairs", [])}

    def name(self, x):
        x = x.strip()
        return x.split(":", 1)[1].strip() if x.startswith("정의 전:") else (self.view.get("names", {}).get(x) or x)

    def node(self, x, tag="", menu="", state=None):
        """화면 마디 — 이름이 먼저고 ID 는 작게 붙는다. 정의 전 화면은 점선 테두리와 '정의 예정' 이다. 누르면 화면 상세가 열린다.
        state 가 있으면 그 화면의 특정 상태다: 상태 이름이 먼저 보이고 아래에 어느 화면의 상태인지 적는다 (스펙 0136)."""
        x = x.strip()
        todo = x.startswith("정의 전:")
        sub = '<span class="mp-badge">정의 예정</span>' if todo else '<span class="mp-id">%s</span>' % h(x)
        if state:
            return ('<button type="button" class="mp-node mp-state" data-mp="%s" aria-pressed="false">%s<b>%s</b>'
                    '<span class="mp-id">%s의 상태 · %s</span></button>'
                    % (self.key.get(x, ""), ('<span class="mp-tag">%s</span>' % h(tag)) if tag else "", h(state[0]),
                       h(self.name(x)), h(x)))
        return ('<button type="button" class="mp-node%s" data-mp="%s" aria-pressed="false">%s%s<b>%s</b>%s</button>'
                % (" mp-todo" if todo else "", self.key.get(x, ""), ('<span class="mp-tag">%s</span>' % h(tag)) if tag else "",
                   ('<span class="mp-menu">메뉴 %s</span>' % h(menu)) if menu else "", h(self.name(x)), sub))

    def state(self, mv, end):
        """이동의 시작·도착 상태 표시 — 원본 `- 도착 상태:`·`- 시작 상태:` 에 적은 것만이다. 없으면 None."""
        return self.states.get((mv.get("이동 ID", ""), end))

    def state_text(self, mv, end):
        """상세에 적는 상태 — 어느 화면의 어떤 상태인지와 그 상태에서 보이는 것."""
        st = self.state(mv, end)
        if not st:
            return ""
        x = mv.get("다음 화면" if end == "도착" else "시작 화면", "").strip()
        row = self.state_rows.get(x, {}).get(st[1], {})
        kind = row.get("종류", "")
        return "%s의 %s 상태(%s)%s" % (self.name(x), kind or st[0], st[1],
                                     (". 보이는 것: " + row["보이는 것"]) if row.get("보이는 것") else "")

    def menu_of(self, x):
        return next((m.get("메뉴", "") for m in self.menus if x in [s.strip() for s in m.get("화면", "").split(",")]
                     and not _is_none([m.get("메뉴", "")])), "")

    def action(self, mv):
        return mv.get("trigger") or mv.get("작업", "")

    def mode(self, mv):
        """이동 방식 — press(화면 정의서의 요소를 눌러 간다), auto(화면 구조에 근거와 함께 자동 이동으로 적었다), unknown(둘 다 없다).
        누르는 요소가 없다고 자동으로 보지 않는다 (스펙 0137)."""
        if mv.get("trigger"):
            return "press"
        pair = (mv.get("시작 화면", "").strip(), plain_screen(mv.get("다음 화면", "")))
        if (mv.get("이동 ID") and mv["이동 ID"] in self.auto_ids) or (not mv.get("이동 ID") and pair in self.auto_pairs):
            return "auto"
        return "unknown"

    def returns(self, mv):
        """되돌아가는 이동 — 작업별 이동의 한 줄에서 도착 화면이 시작 화면보다 앞에 있다. 작업 순서를 거슬러 가는 이동이다."""
        a, b = mv.get("시작 화면", "").strip(), mv.get("다음 화면", "").strip()
        return any(a in ns and b in ns[:ns.index(a)] for ns in self.paths)

    def move_detail(self, ids):
        """이동 상세 — 화살표를 누르면 같은 자리에 열린다. 원본 칸을 줄이지 않고 그대로 보인다."""
        out = []
        for i in ids:
            mv = self.moves.get(i) or i
            if not isinstance(mv, dict):
                continue
            rows = [("하는 일", _mark(h(mv.get("작업", "")))), ("누르는 것", h(mv.get("trigger", ""))),
                    ("조건", _mark(h(mv.get("조건", "")))), ("시작 상태", _mark(h(self.state_text(mv, "시작")))),
                    ("도착 상태", _mark(h(self.state_text(mv, "도착")))), ("넘기는 값", _mark(h(mv.get("넘기는 값", "")))),
                    ("입력", _mark(h(mv.get("keep", "")))), ("근거", _link_ids(_mark(h(mv.get("출처", ""))), self.view, self.up))]
            rows = [(k, v) for k, v in rows if v and not _is_none([re.sub(r"<[^>]+>", "", v)]) and v != "해당 없음"]
            out.append('<div class="mp-dmove"><h4><span class="mp-id">%s</span> %s → %s</h4><dl>%s</dl></div>'
                       % (h(mv.get("이동 ID", "")), h(self.name(mv.get("시작 화면", ""))), h(self.name(mv.get("다음 화면", ""))),
                          "".join("<div><dt>%s</dt><dd>%s</dd></div>" % (k, v) for k, v in rows)))
        return "".join(out)

    def screen_detail(self, x):
        rows = [m for m in self.menus if x in [s.strip() for s in m.get("화면", "").split(",")]]
        ins = [m for m in list(self.moves.values()) + self.loose if m.get("다음 화면", "").strip() == x
               and m.get("시작 화면", "").strip() != x]
        outs = [m for m in list(self.moves.values()) + self.loose if m.get("시작 화면", "").strip() == x
                and m.get("다음 화면", "").strip() != x]
        same = [m for m in self.moves.values() if m.get("시작 화면", "").strip() == x == m.get("다음 화면", "").strip()]
        li = lambda m, other: "<li>%s<b>%s</b>%s — %s%s</li>" % (
            ('<span class="mp-id">%s</span> ' % h(m.get("이동 ID", ""))) if m.get("이동 ID") else "", h(self.name(other)),
            "".join(" (이 화면의 %s %s)" % (h(self.state(m, e)[0]), "상태에서" if e == "시작" else "상태로")
                    for c, e in (("시작 화면", "시작"), ("다음 화면", "도착")) if self.state(m, e) and m.get(c, "").strip() == x),
            _mark(h(self.action(m))), (" · " + _mark(h(_first_sentence(m.get("조건", ""))))) if not _is_none([m.get("조건", "")]) else "")
        href = _href(self.view, x, self.up)
        parts = ['<h4>%s %s</h4>' % (h(self.name(x)), '<span class="mp-badge">정의 예정</span>' if x.startswith("정의 전:")
                                      else '<span class="mp-id">%s</span>' % h(x))]
        if rows:
            parts.append("<dl>%s</dl>" % "".join("<div><dt>%s</dt><dd>%s</dd></div>" % (
                h(r.get("역할", "")), "메뉴 %s · %s" % (h(r.get("메뉴", "")), _mark(h(r.get("주요 작업", ""))))) for r in rows))
        if ins:
            parts.append('<p class="mp-dh">들어오는 곳</p><ul>%s</ul>' % "".join(li(m, m.get("시작 화면", "")) for m in ins))
        if outs:
            parts.append('<p class="mp-dh">나가는 곳</p><ul>%s</ul>' % "".join(li(m, m.get("다음 화면", "")) for m in outs))
        if same:
            parts.append('<p class="mp-dh">화면 안의 동작</p><ul>%s</ul>' % "".join(
                "<li>%s</li>" % _mark(h(m.get("작업", ""))) for m in same))
        parts.append(('<p><a href="%s">화면 정의서 열기</a></p>' % h(href)) if href else
                     '<p class="mp-dh">아직 화면 정의서가 없다. 동작은 정하지 않았다.</p>')
        return "".join(parts)

    def templates(self):
        return "".join('<template id="%s">%s</template>' % (self.key[x], self.screen_detail(x)) for x in self.screens)


MAP_LEGEND = ("<span><i class=\"mp-k mp-k--node\"></i>화면</span><span><i class=\"mp-k mp-k--todo\"></i>정의 예정 화면</span>"
              "<span><i class=\"mp-k mp-k--go\"></i>이동</span><span><i class=\"mp-k mp-k--cond\"></i>조건에 따라 갈리는 이동</span>"
              "<span>‘버튼’ 누름: 사용자가 눌러야 이동한다</span><span>자동 이동: 근거에 따라 누르지 않고 정해진다</span>"
              "<span>이동 방식 확인 필요: 누르는 요소도 자동 이동 근거도 아직 없다</span>"
              "<span><i class=\"mp-k mp-k--state\"></i>화면의 특정 상태(같은 화면이라도 보이는 것이 다르다)</span>"
              "<span>상자나 화살표를 누르면 아래에 자세한 내용이 열린다</span>")


def _mp_chains(mv_list):
    """작업 하나의 이동을 진행 순서대로 잇는다. 같은 두 화면 사이 이동은 한 화살표로 묶고, 이미 지난 화면으로 돌아오면
    새 마디로 그려 되돌아가는 긴 선을 긋지 않는다. 앞 이동의 도착이 다음 이동의 시작이 아니면 새 줄로 시작한다."""
    chains = []
    for mv in mv_list:
        a, b = mv.get("시작 화면", "").strip(), mv.get("다음 화면", "").strip()
        if chains and chains[-1]["edges"] and chains[-1]["nodes"][-2:] == [a, b]:
            chains[-1]["edges"][-1].append(mv)
        elif chains and chains[-1]["nodes"][-1] == a:
            chains[-1]["nodes"].append(b)
            chains[-1]["edges"].append([mv])
        else:
            chains.append({"nodes": [a, b], "edges": [[mv]]})
    return chains


def _map_regions(view, doc, up):
    """화면 구조 — 그림 셋과 상세 자료다 (스펙 0134 · 0135). ① 전체 화면 구성은 역할별 영역에 메뉴와 화면 상자를 담아 소속을
    배치로 보이고 화살표를 쓰지 않는다. ② 주요 작업별 이동은 작업마다 왼쪽에서 오른쪽으로 화면을 잇고 화살표에 누르는 것을 쓴다.
    ③ 조건에 따라 달라지는 이동은 같은 행동이 조건마다 어디로 가는지를 점선 화살표로 보인다. 상자·화살표를 누르면 넘기는 값·입력
    유지·근거가 같은 자리에 열린다. 긴 설명과 이동 전체 표는 상세 자료에 접어 둔다. 이 페이지의 모양과 동작은 이 페이지 안에만 둔다."""
    r = {}
    mp = _MapView(view, doc, up)
    groups = list(dict.fromkeys(m.get("역할", "") for m in mp.menus))
    everyone = max((_role_list(g) for g in groups), key=len, default=[])
    lanes = []
    for g in groups:
        rs = _role_list(g)
        # 더 넓은 역할 묶음의 일부만 쓰는 메뉴면 못 쓰는 역할을 밝힌다 — 관리자 메뉴는 '직원에게는 보이지 않는다'
        missing = [x for x in everyone if x not in rs] if set(rs) < set(everyone) else []
        boxes = "".join('<li class="mp-mbox"><span class="mp-mname">%s</span><div class="mp-cards">%s</div></li>' % (
            h(m.get("메뉴", "")) if not _is_none([m.get("메뉴", "")]) else "메뉴 없음",
            "".join('<div class="mp-card">%s%s</div>' % (
                mp.node(x), ('<a class="mp-open" href="%s" aria-label="%s 화면 정의서 열기">열기</a>'
                             % (h(_href(view, x.strip(), up)), h(mp.name(x)))) if _href(view, x.strip(), up) else "")
                for x in m.get("화면", "").split(",") if x.strip()))
            for m in mp.menus if m.get("역할") == g)
        lanes.append('<section class="mp-lane%s"><h3>%s</h3>%s<ul class="mp-mboxes">%s</ul></section>' % (
            " mp-lane--only" if missing else "", h(g),
            ('<p class="mp-sub">%s에게는 보이지 않는다</p>' % h(", ".join(missing))) if missing else "", boxes))
    sec = lambda body: '<div class="mp-sec">%s<div class="mp-detail" hidden aria-live="polite"></div></div>' % body
    r["structure"] = '<div class="mp">%s<p class="mp-legend">%s</p>%s%s</div>' % (
        MAP_STYLE, MAP_LEGEND, sec('<div class="mp-lanes">%s</div>' % "".join(lanes)), mp.templates())
    tmpl = []

    def edge(mvs, key, cond=False):
        ids = [m.get("이동 ID", "") for m in mvs]
        tmpl.append('<template id="%s">%s</template>' % (key, mp.move_detail(ids) if all(ids) else "".join(
            '<div class="mp-dmove"><h4>%s → %s</h4><dl><div><dt>하는 일</dt><dd>%s</dd></div>%s%s<div><dt>근거</dt><dd>%s</dd></div></dl></div>'
            % (h(mp.name(m["시작 화면"])), h(mp.name(m["다음 화면"])), _mark(h(m["작업"])),
               ('<div><dt>넘기는 값</dt><dd>%s</dd></div>' % _mark(h(m["넘기는 값"]))) if not _is_none([m["넘기는 값"]]) else "",
               ('<div><dt>입력</dt><dd>%s</dd></div>' % _mark(h(m["keep"]))) if m["keep"] not in ("", "해당 없음") else "",
               _link_ids(_mark(h(m["출처"])), view, up)) for m in mvs)))
        # 이동 방식에 따라 글자를 나눈다 (스펙 0136 · 0137). 누르는 요소가 있으면 '‘버튼’ 누름' 이 주된 글자이고 조건은 작게 붙인다.
        # 자동 이동은 화면 구조에 근거와 함께 적은 것만이고, 둘 다 없으면 버튼이나 자동을 지어내지 않고 '이동 방식 확인 필요' 다
        when = lambda m: _first_sentence(m.get("조건", "")).rstrip(".") if not _is_none([m.get("조건", "")]) else ""
        press = lambda m: "‘%s’ 누름" % m["trigger"] if m.get("trigger") else ""
        modes = list(dict.fromkeys(mp.mode(m) for m in mvs))
        tail = {"auto": "자동 이동", "unknown": "이동 방식 확인 필요"}
        if cond:
            m = mvs[0]
            main = press(m) or when(m) or mp.action(m)
            sub = when(m) if press(m) else tail[mp.mode(m)]
        else:
            main = "<br>".join(_mark(h(w)) for w in dict.fromkeys(press(m) or mp.action(m) for m in mvs))
            sub = " · ".join(tail[x] for x in modes if x in tail)
        label = '<span class="mp-act">%s</span>%s' % (main if not cond else _mark(h(main)),
                                                      ('<span class="mp-when">%s</span>' % _mark(h(sub))) if sub else "")
        return ('<button type="button" class="mp-edge%s%s" data-mp="%s" aria-pressed="false">%s'
                '<span class="mp-arrow" aria-hidden="true"></span></button>'
                % (" mp-edge--cond" if cond else "", " mp-edge--unknown" if "unknown" in modes else "", key, label))
    flows = []
    for t, (title, ids) in enumerate(map_groups(_sec(doc, "작업별 이동")), 1):
        mvs = [mp.moves[i] for i in ids if i in mp.moves]
        rows = []
        for c, ch in enumerate(_mp_chains(mvs)):
            cells, last = [], len(ch["nodes"]) - 1
            for n, x in enumerate(ch["nodes"]):
                tag = "시작" if n == 0 and c == 0 else "도착" if n == last else ""
                cells.append(mp.node(x, tag, mp.menu_of(x) if n == 0 else ""))
                if n < last:
                    cells.append(edge(ch["edges"][n], "mp-t%d-%d-%d" % (t, c, n)))
            rows.append('<div class="mp-chain">%s</div>' % "".join(cells))
        flows.append('<section class="mp-flow"><h3>%s</h3>%s</section>' % (h(title), "".join(rows)))
    r["tasks"] = ('<div class="mp">%s</div>' % sec('<div class="mp-flows">%s</div>' % "".join(flows))) if flows else ""
    conds = []
    # 화면 정의서에만 있는 이동(이동 ID 없이 정의 전 화면으로 보내기)은 도착 화면마다 한 묶음이다 — 로그인 화면으로 보내는 경우처럼
    extra = []
    for dest in dict.fromkeys(m["다음 화면"] for m in mp.loose):
        nm = mp.name(dest)
        extra.append(("%s%s 보내는 경우" % (nm, "으로" if _batchim(nm) else "로"), [m for m in mp.loose if m["다음 화면"] == dest]))
    authored = [(title, [mp.moves[i] for i in ids if i in mp.moves]) for title, ids in map_groups(_sec(doc, "조건에 따른 이동"))]
    for t, (title, mvs) in enumerate(extra + authored, 1):
        # 끝점은 화면과 그 화면의 상태 표시로 가른다 — 같은 화면으로 가도 보이는 상태가 다르면 다른 상자다
        src = lambda m: (m.get("시작 화면", "").strip(), mp.state(m, "시작"))
        dst = lambda m: (m.get("다음 화면", "").strip(), mp.state(m, "도착"))
        froms = list(dict.fromkeys(src(m) for m in mvs))
        dests = list(dict.fromkeys(dst(m) for m in mvs))
        if len(dests) == 1 and len(froms) > 1:
            # 여러 화면이 한 화면으로 보낸다 — 도착 화면을 한 번만 그린다
            ins = "".join('<li>%s%s</li>' % (mp.node(src(m)[0], state=src(m)[1]), edge([m], "mp-c%d-%d" % (t, k), cond=True))
                          for k, m in enumerate(mvs))
            fans = '<div class="mp-fan mp-fan--in"><ul class="mp-ins">%s</ul><div class="mp-to">%s</div></div>' % (
                ins, mp.node(dests[0][0], "되돌아감" if all(mp.returns(m) for m in mvs) else "", state=dests[0][1]))
        else:
            fans = ""
            for f, a in enumerate(froms):
                own = [m for m in mvs if src(m) == a]
                acts = list(dict.fromkeys(mp.action(m) for m in own))
                # 한 화면에서 조건마다 갈린다 — 같은 도착 상자는 한 번만 그리고 그리로 가는 조건을 위아래로 쌓는다
                outs = "".join('<li><div class="mp-edges">%s</div>%s</li>' % (
                    "".join(edge([m], "mp-c%d-%d-%d" % (t, f, k), cond=True) for k, m in enumerate(own) if dst(m) == d),
                    mp.node(d[0], "되돌아감" if all(mp.returns(m) for m in own if dst(m) == d) else "", state=d[1]))
                    for d in dict.fromkeys(dst(m) for m in own))
                # 누를 요소가 없는 이동만 시작 상자 아래에 공통 행동을 적는다 — 누르는 요소는 화살표에 있다
                how = acts[0] if len(acts) == 1 and not any(m.get("trigger") for m in own) else ""
                fans += '<div class="mp-fan"><div class="mp-from">%s%s</div><ul class="mp-outs">%s</ul></div>' % (
                    mp.node(a[0], state=a[1]), ('<p class="mp-how">%s</p>' % _mark(h(how))) if how else "", outs)
        conds.append('<section class="mp-flow"><h3>%s</h3>%s</section>' % (h(title), fans))
    r["conditions"] = ('<div class="mp">%s</div>' % sec('<div class="mp-flows">%s</div>' % "".join(conds))) if conds else ""
    if r["tasks"]:
        r["tasks"] += "".join(x for x in tmpl if x.startswith('<template id="mp-t'))
    if r["conditions"]:
        r["conditions"] += "".join(x for x in tmpl if x.startswith('<template id="mp-c'))
    # 상세 자료 — 그림을 읽는 데 꼭 필요하지 않은 긴 설명과 원본 표. 지우지 않고 접어 둔다
    prose = [l for l in _sec(doc, "메뉴 구조") if not l.strip().startswith("|")]
    key = lambda i, fl: fl.get("이동 ID", "").strip() or str(i)
    extra_cols = [c for c in ("조건", "넘기는 값") if mp.flows and c in mp.flows[0]]
    cell = lambda fl, c: _mark(h(fl.get(c, ""))) if fl.get(c, "") not in ("없음", "") else '<span class="pl-empty">없음</span>'
    table = comp_table(
        ["이동 ID" if mp.flows and "이동 ID" in mp.flows[0] else "번호", "시작 화면", "작업"] + extra_cols[:1] + ["다음 화면"]
        + extra_cols[1:] + ["출처"],
        [[h(key(i, fl)), _link_ids(h(fl.get("시작 화면", "")), view, up), _mark(h(fl.get("작업", "")))]
         + [cell(fl, c) for c in extra_cols[:1]] + [_link_ids(h(fl.get("다음 화면", "")), view, up)]
         + [cell(fl, c) for c in extra_cols[1:]] + [_link_ids(_mark(h(fl.get("출처", ""))), view, up)]
         for i, fl in enumerate(mp.flows, 1)]) if mp.flows else ""
    fold = lambda title, body: ('<details class="pl-fold"><summary>%s</summary>%s</details>' % (h(title), body)) if body else ""
    r["more"] = (fold("메뉴를 보이는 방식", _md(prose, view, up) if not _is_none(prose) else "")
                 + fold("화면 이동 전체 표 (%d개)" % len(mp.flows), table)
                 + "".join(fold(n, _md(_sec(doc, n), view, up)) for n in ("나누는 기준", "공통 요소")
                           if _sec(doc, n) and not _is_none(_sec(doc, n)))
                 + fold("문서 정보", comp_summary([("ID", h(doc["id"])), ("문서 상태", comp_badge(doc["state"])),
                                                ("원본", "<code>%s</code>" % h(doc["rel"])), ("범위", h(VISUAL_SCOPE))]))
                 + _fails_html(doc, view, up) + MAP_SCRIPT)
    return r, False


# 화면 구조 페이지만의 모양과 동작 — 공통 자산(planning.css·planning.js)에 두지 않아 다른 페이지의 모양이 바뀌지 않는다 (스펙 0135)
MAP_STYLE = """<style>
.mp-legend { display: flex; flex-wrap: wrap; gap: 4px var(--pl-s3); margin: 0 0 var(--pl-s3); color: var(--pl-muted); font-size: var(--pl-small); }
.mp-legend span { display: inline-flex; align-items: center; gap: 6px; }
.mp-k { display: inline-block; width: 22px; height: 14px; }
.mp-k--node { border: 1.5px solid var(--line); border-radius: 4px; }
.mp-k--todo { border: 1.5px dashed var(--pl-muted); border-radius: 4px; }
.mp-k--go { height: 0; border-top: 2px solid var(--pl-info); }
.mp-k--cond { height: 0; border-top: 2px dashed var(--pl-warn); }
.mp-lanes { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: var(--pl-s3); align-items: start; }
.mp-lane { border: 1px solid var(--line); border-radius: var(--pl-radius); padding: var(--pl-s2) var(--pl-s3) var(--pl-s3); }
.mp-lane--only { background: var(--pl-muted-bg); }
.mp-lane h3 { margin: 0; }
.mp-sub { margin: 2px 0 0; color: var(--pl-muted); font-size: var(--pl-small); }
.mp-mboxes { list-style: none; margin: var(--pl-s2) 0 0; padding: 0; display: grid; gap: var(--pl-s2); }
.mp-mname { display: block; color: var(--pl-muted); font-size: var(--pl-small); margin: 0 0 4px; }
.mp-cards { display: flex; flex-wrap: wrap; gap: var(--pl-s2); }
.mp-card { display: flex; align-items: stretch; }
.mp-node { display: inline-flex; flex-direction: column; align-items: flex-start; gap: 2px; min-width: 9em; max-width: 15em;
  padding: 6px 10px; border: 1.5px solid var(--line); border-radius: 8px; background: transparent; color: inherit;
  font: inherit; text-align: left; cursor: pointer; }
.mp-node b { font-weight: 700; }
.mp-node.mp-todo { border-style: dashed; color: var(--pl-muted); }
.mp-node[aria-pressed="true"], .mp-edge[aria-pressed="true"] { outline: 2px solid var(--pl-info); outline-offset: 2px; }
.mp-node:focus-visible, .mp-edge:focus-visible, .mp-open:focus-visible { outline: 2px solid var(--pl-info); outline-offset: 2px; }
.mp-id, .mp-menu { color: var(--pl-muted); font-size: var(--pl-tiny); }
.mp-badge { color: var(--pl-undecided); background: var(--pl-undecided-bg); border-radius: 999px; padding: 0 8px; font-size: var(--pl-tiny); }
.mp-tag { color: var(--pl-info); font-size: var(--pl-tiny); font-weight: 700; }
.mp-open { align-self: center; margin-left: 6px; font-size: var(--pl-small); }
.mp-flows { display: grid; gap: var(--pl-s3); }
.mp-flow { border-top: 1px solid var(--line); padding-top: var(--pl-s2); }
.mp-flow h3 { margin: 0 0 var(--pl-s2); }
.mp-chain { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 0; margin: 0 0 var(--pl-s2); }
.mp-edge { display: inline-flex; flex-direction: column; align-items: center; min-width: 7em; max-width: 13em; margin: 0 6px;
  padding: 2px 4px; border: 0; background: transparent; color: var(--pl-info); font: inherit; font-size: var(--pl-small);
  cursor: pointer; text-align: center; }
.mp-arrow { display: block; position: relative; width: 100%; height: 0; margin-top: 4px; border-top: 2px solid currentColor; }
.mp-arrow::after { content: ""; position: absolute; right: -2px; top: -7px; border: 6px solid transparent; border-left: 9px solid currentColor;
  border-right: 0; }
.mp-edge--cond { color: var(--pl-warn); }
.mp-when { display: block; color: var(--pl-muted); font-size: var(--pl-tiny); }
.mp-act + .mp-when { margin-top: 1px; }
.mp-edge--unknown .mp-arrow { border-top-style: dotted; }
.mp-edge--unknown .mp-when { color: var(--pl-undecided); font-weight: 700; }
.mp-node.mp-state { border-color: var(--pl-fail); border-style: double; border-width: 3px; }
.mp-k--state { border: 3px double var(--pl-fail); border-radius: 4px; }
.mp-edge--cond .mp-arrow { border-top-style: dashed; }
.mp-fan { display: grid; grid-template-columns: minmax(10em, 15em) minmax(0, 1fr); gap: var(--pl-s2) var(--pl-s3); align-items: start;
  margin: 0 0 var(--pl-s2); }
.mp-how { margin: 4px 0 0; color: var(--pl-muted); font-size: var(--pl-small); max-width: 15em; }
.mp-outs { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
.mp-outs li { display: flex; align-items: center; flex-wrap: wrap; }
.mp-outs .mp-edge, .mp-ins .mp-edge { min-width: 12em; max-width: 20em; }
.mp-edges { display: flex; flex-direction: column; gap: 2px; }
.mp-fan--in { grid-template-columns: minmax(0, auto) minmax(10em, 15em); align-items: center; justify-content: start; }
.mp-ins { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
.mp-ins li { display: grid; grid-template-columns: minmax(10em, 15em) minmax(12em, 1fr); align-items: center; }
.mp-ins .mp-edge { max-width: none; width: 100%; box-sizing: border-box; }
.mp-detail { margin: var(--pl-s3) 0 0; padding: var(--pl-s2) var(--pl-s3); border: 1px solid var(--pl-info); border-radius: var(--pl-radius);
  background: var(--pl-info-bg); }
.mp-detail h4 { margin: 0 0 4px; }
.mp-detail dl { display: grid; grid-template-columns: 6em minmax(0, 1fr); gap: 2px var(--pl-s2); margin: 0 0 var(--pl-s2); }
.mp-detail dl > div { display: contents; }
.mp-detail dt, .mp-dh { color: var(--pl-muted); font-size: var(--pl-small); }
.mp-detail dd { margin: 0; }
.mp-detail ul { margin: 0 0 var(--pl-s2); padding-left: 1.1em; }
.mp-dh { margin: var(--pl-s2) 0 2px; }
@media (max-width: 720px) {
  .mp-chain { flex-direction: column; align-items: flex-start; }
  .mp-chain .mp-edge { margin: 4px 0 4px var(--pl-s3); align-items: flex-start; }
  .mp-chain .mp-arrow { width: 0; height: 18px; border-top: 0; border-left: 2px solid currentColor; }
  .mp-chain .mp-arrow::after { right: auto; left: -7px; top: auto; bottom: -2px; border: 6px solid transparent; border-top: 9px solid currentColor;
    border-bottom: 0; }
  .mp-fan { grid-template-columns: minmax(0, 1fr); }
}
</style>"""
# 상자·화살표를 누르면 그 그림 아래에 상세를 연다. 다시 누르면 닫는다. 스크립트가 없어도 그림과 상세 자료의 전체 표는 보인다
MAP_SCRIPT = """<script>
(function () {
  'use strict';
  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('.mp [data-mp]');
    if (!b) return;
    var sec = b.closest('.mp-sec'), box = sec && sec.querySelector('.mp-detail'), t = document.getElementById(b.getAttribute('data-mp'));
    if (!box || !t) return;
    var on = b.getAttribute('aria-pressed') === 'true';
    [].forEach.call(sec.querySelectorAll('[data-mp][aria-pressed="true"]'), function (x) { x.setAttribute('aria-pressed', 'false'); });
    if (on) { box.hidden = true; box.innerHTML = ''; return; }
    b.setAttribute('aria-pressed', 'true');
    box.innerHTML = t.innerHTML;
    box.hidden = false;
  });
})();
</script>"""


def doc_page(view, doc):
    up = "../"
    kind = doc["kind"]
    if kind == "SCR":
        regions, diagrams = _scr_regions(view, doc, up)
    elif kind == "MAP":
        regions, diagrams = _map_regions(view, doc, up)
    elif kind == "FN":
        regions, diagrams = _fn_regions(view, doc, up)
    elif kind == "POL":
        regions, diagrams = _pol_regions(view, doc, up)
    elif kind == "RQD":
        regions, diagrams = _rqd_regions(view, doc, up)
    elif kind == "TR":
        regions, diagrams = _tr_regions(view, doc, up)
    elif kind == "PRE":
        regions, diagrams = _pre_regions(view, doc, up)
    else:
        regions, diagrams = _other_regions(view, doc, up)
    badges = [comp_badge(doc["status"])] if kind in NORMATIVE_KINDS else (
        [comp_badge(doc["verdict"])] if doc.get("verdict") else [])
    # 원본 경로는 작성자의 정보라 검토 페이지 머리에 싣지 않는다. 화면 구조는 이번 범위 밖이다 (스펙 0139)
    head = comp_header(dict(KINDS)[kind], doc["id"] or doc["file"], doc["name"], doc["rel"] if kind == "MAP" else None, badges)
    title = "%s · %s" % (doc["name"], doc["id"]) if doc["name"] and doc["id"] else (doc["id"] or doc["file"])
    out = _render(view, kind, regions, 1, doc["page"], title, diagrams, head)
    # 화면 정의서는 와이어프레임 옆에 설명 패널을 두려고 본문 폭을 넓힌다 (스펙 0124)
    return out.replace('<div class="pl-doc">', '<div class="pl-doc pl-doc--wide">', 1) if kind == "SCR" else out


def documents_page(view):
    """문서 목록 — 문서 현황(문서 검증·승인·개발 인계·구현 검증)과 종류별 전체 문서. 첫 화면에서 옮긴 문서 관리 정보다 (스펙 0133)."""
    docs = view["docs"]
    by = lambda k: [d for d in docs if d["kind"] == k]
    norm = [d for d in docs if d["kind"] in NORMATIVE_KINDS]
    approved = sum(1 for d in norm if d["status"] == APPROVED)
    fns = by("FN")
    first = [d for d in fns if d.get("scope") not in ("후속", "제외")]
    later = len(fns) - len(first)
    handoff_pass = sum(1 for d in first if handoff_cell(d, view) == PASS)
    regions = {}
    # 네 상태는 서로 다른 것이다: 문서 형식, 사람의 승인, 개발 인계, 구현 (스펙 0106 §2.3)
    status = comp_summary([
        ("승인", "%d / %d 문서" % (approved, len(norm)) if norm else ""),
        ("개발로 넘길 수 있는 기능", (("첫 출시 기능 %d / %d" % (handoff_pass, len(first)) if view["handoff_ok"] else "판정하지 않았다")
                              + (" · 후속 출시 %d건은 대상 아님" % later if later else "")) if fns else "")])
    reqs = sum(len(d["reqs"]) for d in by("RQD"))
    counts = comp_stats([("요구사항", reqs), ("기능 정의서", len(fns)), ("정책서", len(by("POL"))),
                         ("비기능 요구서", len(by("NFR"))), ("검토서", len(by("PRE")) + len(by("TR")))])
    states = {}
    for d in norm:
        states[d["status"] or "-"] = states.get(d["status"] or "-", 0) + 1
    approval = comp_table(["계산 상태", "문서 수"],
                          [[comp_badge(k), str(v)] for k, v in sorted(states.items())]) if states else ""
    # 문서 수·승인 수는 보조 정보라 아래에 둔다 (스펙 0109 §2.2)
    regions["status"] = status + counts + approval
    browse = []
    for kind, label in KINDS:
        ds = by(kind)
        cols = _index_columns(kind)
        trs = ['<tr data-row="%s" data-search="%s"><td><a href="%s">%s</a></td><td>%s</td>%s</tr>'
               % (h(d["id"]), _search_attr(d), h(quote(d["page"])), h(d["id"] or d["file"]), h(d["name"]),
                  "".join("<td>%s</td>" % c for c in _index_cells(kind, d, view))) for d in ds]
        browse.append('<h3>%s (%d)</h3><div class="scroll"><table class="grid" id="list-%s"><thead><tr>%s</tr></thead>'
                      '<tbody>%s</tbody></table></div>'
                      % (label, len(ds), kind.lower(), "".join("<th>%s</th>" % c for c in cols),
                         "".join(trs) or '<tr><td colspan="%d">%s</td></tr>' % (len(cols), EMPTY)))
    regions["browse"] = '<p class="pl-count">검색 결과 <span id="dd-count"></span></p>' + "".join(browse)
    head = comp_header("기획 문서", "", "문서 목록") + '<p class="lead"><a href="index.html">첫 화면으로</a></p>'
    return _render(view, "DOCS", regions, 0, "documents", "문서 목록", head=head)


def checks_page(view):
    """검증 자료 — 판정 실패·주의의 조건 코드와 파일 경로, 생성 정보. 검토 본문에서 뺀 운영·검증 정보다 (스펙 0132)."""
    meta = view["meta"]
    r = {"summary": comp_summary([("실패", h("%d건" % len(view["fails"]))), ("주의", h("%d건" % len(view["notes"]))),
                                  ("개발 인계 판정", h("실행" if view["handoff_ok"] else "미실행: %s" % view["handoff_why"]))]) + _engine_note(view),
         "fails": comp_table(["조건", "ID", "파일", "내용"], _issue_rows(view["fails"], "", view)) if view["fails"] else comp_empty("실패가 없다"),
         "handoff": (lambda rows: comp_table(["조건", "ID", "파일", "내용"], [
             [h("%s %s" % (c, H_WORDS.get(c, ""))), _id_link(view, d["id"], ""), h(r), h(m)] for d, (c, _, r, m) in rows])
             if rows else comp_empty("막힌 개발 인계 조건이 없다"))(
             [(d, x) for d in view["docs"] if d["kind"] == "FN" for x in d.get("handoff") or []]),
         "notes": comp_table(["조건", "ID", "파일", "내용"], _issue_rows(view["notes"], "", view)) if view["notes"] else comp_empty("주의가 없다"),
         "gen": '<p><span data-volatile>기준 %s · 생성 %s · 엔진 %s</span></p>' % (
             h(meta.get("head") or "커밋 없음"), h(meta.get("generatedAt")), h(meta.get("engine") or meta.get("harnessVersion")))}
    head = comp_header("기획 문서", "", "검증 자료") + '<p class="lead">판정기와 생성기의 결과다. 승인은 HEAD 커밋의 승인 대장만 센다.</p>'
    return _render(view, "CHECKS", r, 0, "checks", "검증 자료", head=head)


def req_page(view, doc, req):
    """요구사항 하나의 상세 화면 (스펙 0101 §2.3)."""
    up = "../"
    f = req["fields"]
    r = {}
    r["summary"] = comp_summary([("요구사항 ID", h(req["id"])), ("명칭", h(req["name"])), ("유형", h(req["kind"])),
                                 ("출시 범위", comp_badge(f.get("출시 범위", ""))), ("근거", h(f.get("근거", ""))),
                                 ("정의서", _id_link(view, doc["id"], up))])
    r["content"] = "".join("<h3>%s</h3><p>%s</p>" % (h(k), _mark(_link_ids(h(v), view, up)))
                           for k, v in f.items() if k not in ("근거", "출시 범위", "수용 기준") and v)
    r["criteria"] = ('<ol class="pl-criteria">%s</ol>' % "".join(
        "<li>%s</li>" % _mark(_link_ids(h(c), view, up)) for c in req["criteria"])) if req["criteria"] else ""
    r["related"] = comp_links(view, doc["req_users"].get(req["id"], []), up)
    mine = [q for q in doc.get("questions", []) if req["id"] in re.findall(r"REQ-\d{3}", q.get("관련 요구", ""))]
    # 답을 언제 어느 대화에서 받았는지(출처)는 경위라 싣지 않는다 — 원본 표에 있다 (스펙 0139)
    r["questions"] = comp_fold("확인 항목 %d건" % len(mine), comp_table(["ID", "질문", "답변"], [
        [_id_link(view, q["ID"], up), _mark(h(q.get("질문", ""))),
         _mark(_link_ids(h(q.get("답변", "")), view, up)) or comp_badge("미결정")]
        for q in mine])) if mine else ""
    marks = [l for l in req["lines"] if MARKS[1] in l or MARKS[0] in l]
    und = comp_confirm(mine, view, up)
    if marks:
        und += comp_callout("undecided", "남은 [가설]·[미결정] %d건" % len(marks),
                            "<ul>%s</ul>" % "".join("<li>%s</li>" % _mark(h(_plain(l.strip()))) for l in marks))
    r["undecided"] = und
    head = comp_header("요구사항", req["id"], req["name"], None, [comp_badge(f.get("출시 범위", ""))])
    return _render(view, "REQ", r, 1, req["page"], req["id"], False, head)


def page_path(kind_dir, inner):
    """화면 파일 경로. ID 가 아니라 원본 경로(종류 디렉토리 기준, 확장자 제외)로 짓는다. D2 FAIL 인 문서도 겹치지 않게
    하려는 것이다 (ADR 0087 결정 2). 하위 디렉토리는 `__` 로 펴서 화면 깊이를 하나로 둔다."""
    return "%s/%s.html" % (kind_dir, inner.replace("/", "__"))
