"""기획 문서 HTML — 대시보드와 문서 유형별 고정 템플릿 (스펙 0089·0100·0101 · ADR 0087·0098·0099).

판정기 모듈을 import 하지 않는다. `plan_docs_check` 가 판정기의 계산(계산 상태·남은 표시·참조 기능·근거 요구·
검토 대상·인계 실패)을 담아 만든 화면용 dict 만 받는다. 여기서 상태·참조·인계를 다시 계산하면 판정기와 화면이
다른 답을 낼 수 있다. 흐름 그림은 원문 줄의 글자로만 만든다 (ADR 0098).

화면 규격은 두 곳에만 있다: 유형별 영역 순서(TEMPLATES)와 공통 컴포넌트 함수(comp_*). 문서 내용에 따라 영역이
생기거나 빠지지 않는다 — 내용이 없으면 '정보 없음' 이다 (ADR 0099). 특정 업무 영역의 낱말을 조건으로 쓰지 않는다.
"""

import re
from urllib.parse import quote as _quote

from core.devdocs.planning_layout import LAYOUT_SECTION, NOTE_ID, node_notes, note_key, parse_layout
from core.devdocs import planning_flow
from core.devdocs.render import h, md_to_html, shell_page


def quote(path):
    """화면 경로 — 한 권 안의 자리(`index.html#FN-001`)를 가리키는 `#` 는 그대로 둔다 (스펙 0226)."""
    return _quote(path, safe="/#")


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
    # 첫 화면은 메뉴와 같은 읽는 순서다. 승인 상태와 정할 것은 문서 목록과 검증 자료에 있다 (스펙 0219)
    "INDEX": (("purpose", "서비스 개요"), ("screens", "화면"), ("features", "기능"), ("rules", "규칙")),
    # 문서 목록은 작성자가 보는 화면이다: 승인 현황 → 지금 정하거나 재검토할 것 → 전체 문서 (스펙 0219)
    "DOCS": (("status", "승인 현황"), ("attention", "지금 정하거나 재검토할 것"), ("scope", "기능과 화면"),
             ("browse", "전체 문서")),
    # 목적 → 대표 화면·흐름 → 핵심 제한 → 지금 정할 것 → 상세·전체 규칙 → 근거와 문서 정보 순이다 (스펙 0107 §2.2 · 0111 §2.3)
    # 기능은 목적 → 주요 동작 → 제한 → 정할 것 → 상세 조건 → 관련 문서 차례다. 참조 정책의 규칙은 정책서에서 읽는다 (스펙 0139)
    # 사람이 위에서 아래로 한 번 읽는 화면이다: 하는 일 → 진행 → 정해진 규칙 → 화면 → 남은 결정 → 자세히 보기(접힘).
    # 근거 링크·문서 상태·완료 조건처럼 추적과 판정에 쓰는 것은 원본 Markdown 에 있고 여기 싣지 않는다 (스펙 0216 · ADR h0182)
    "FN": (("overview", "한눈에 보기"), ("behavior", "어떻게 진행되나"), ("limits", "정해진 규칙"), ("preview", "화면"),
           ("undecided", "아직 정하지 않은 것"), ("more", "자세히 보기")),
    # 요구사항은 무엇을 왜 → 출시 범위의 요구 → 남은 결정 → 요구 사이 충돌 → 정해진 값의 근거(확인 항목과 답) 차례다.
    # 다음 단계에 넘기는 내용·검증 경위·출처 경위는 원본에 있다 (스펙 0139)
    # 확인 항목과 답 전체는 본문이 아니라 결정 근거 페이지(RQE)다. 본문에는 결과·남은 결정과 그리로 가는 링크만 둔다 (스펙 0140)
    # 결정 근거(확인 항목과 답)는 읽는 화면에서 잇지 않는다. 사람은 답이 반영된 요구를 읽는다 (스펙 0218 · ADR h0182)
    "RQD": (("overview", "한눈에 보기"), ("scope", "출시 범위와 요구사항"), ("decide", "남은 결정"),
            ("conflicts", "요구사항 간 충돌")),
    "RQE": (("summary", "확인 항목 현황"), ("list", "확인 항목과 답")),
    # 요구 하나는 무엇을 → 어떻게 되면 된 것인가(수용 기준) → 어느 기능이 맡나 → 남은 결정 차례다. ID·출시 범위는 머리에 있고
    # 근거와 확인 질문·답변은 원본에 있다 (스펙 0218)
    "REQ": (("content", "요구사항 내용"), ("criteria", "수용 기준"), ("related", "관련 기능"), ("undecided", "미결정")),
    # 기능 화면과 같은 차례다: 어디에 적용되나 → 정해진 규칙(주요 제한) → 상태가 바뀌는 흐름 → 남은 결정 → 자세히 보기(접힘).
    # 규칙 전문·수치 기준·예외·상태 전이 표는 주요 제한이 줄여 보인 내용이라 접어 싣는다 (스펙 0217 · ADR h0182)
    "POL": (("overview", "한눈에 보기"), ("limits", "정해진 규칙"), ("states", "상태가 바뀌는 흐름"),
            ("undecided", "아직 정하지 않은 것"), ("more", "자세히 보기")),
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


FOLD_ROWS = 10     # 이보다 행이 많은 표는 접어 둔다
LINK_RX = re.compile(r"(?<![A-Za-z0-9-])((?:FN|POL|NFR|RQD|PRE|TR|REQ|SCR)-\d{3}|Q-\d{2,3})(?!\d)")
STEP_RX = re.compile(r"^(\d+)\.\s+(.*)$")
STEP_REF_RX = re.compile(r"(\d+)\s*단계")


# ── 링크 ───────────────────────────────────────────────────────────

def _href(view, did, up):
    """문서·요구사항·확인 항목 ID → 화면 상대 경로. 없는 ID 면 None — 끊긴 링크를 만들지 않는다."""
    page = view["pages"].get(did)
    if page:
        return up + quote(page)
    # 요구는 한 권의 요구사항 표에 자리가 있어 위에서 끝난다. 확인 항목은 한 권에 싣지 않아 링크가 없다 (스펙 0226)
    return None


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


def ui_decisions(doc):
    """화면 정의서의 UI 결정 {ID: 행}."""
    return {x["ID"]: x for x in doc.get("ui_decisions") or []}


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


# 내용이 없으면 영역째 빼는 영역 — 빈 제목을 읽고 지나가지 않게 한다 (스펙 0133)
SKIP_EMPTY = {"SCR": ("problems", "open"), "MAP": ("tasks", "conditions"), "FN": ("preview", "undecided", "more"),
              "POL": ("states", "undecided", "more"), "RQD": ("decide", "conflicts"), "TR": ("decisions", "rest"),
              "INDEX": ("screens", "features", "rules"), "DOCS": ("attention", "scope"), "SCRD": ("current", "links", "sim"), "REQ": ("undecided",),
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


def _nav_link(up, d, current, here=False):
    # 메뉴에는 사람이 읽는 이름만 둔다. ID 는 검색 값으로만 남는다 (스펙 0219)
    return ('<a href="%s%s" data-row data-search="%s"%s>%s</a>'
            % (up, h(quote(d["page"])), _search_attr(d), ' aria-current="page"' if here or d["page"] == current else "",
               h(d["name"] or d["id"] or d["file"])))


# 왼쪽 메뉴에 싣는 문서 — 한 권에 싣지 않는 검토와 판정의 기록이다. 기획 내용은 처음(한 권)에 있다 (스펙 0226 · ADR h0183)
NAV_RECORDS = ("NFR", "PRE", "TR")


def _nav(view, up, current):
    out = ['<button type="button" class="pl-menu" aria-expanded="false" aria-controls="pl-nav-body">메뉴</button>',
           '<div id="pl-nav-body" class="pl-nav-body">',
           '<input type="search" id="dd-q" class="pl-search" placeholder="이름 검색" aria-label="문서 검색">',
           '<a href="%sindex.html">처음 (기획서)</a>' % up]
    of = lambda kinds: [d for k in kinds for d in view["docs"] if d["kind"] == k]
    records = of(NAV_RECORDS)
    here = current in ("documents", "checks") or any(d["page"] == current for d in records)
    out.append('<details class="pl-group"%s><summary>검토 기록 <span class="pl-n">%d</span></summary>'
               % (" open" if here else "", len(records)))
    out += [_nav_link(up, d, current) for d in records]
    out.append('<a href="%sdocuments.html"%s>전체 문서 목록</a>' % (up, ' aria-current="page"' if current == "documents" else ""))
    out.append("</details></div>")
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


def _fn_item(view, d, up=""):
    return '<li><a href="%s%s">%s</a></li>' % (up, h(quote(d["page"])), h(d["name"]))


def _first_sentence(text):
    """첫 문장 — 마침표로 끝나는 첫 문장을 통째로 돌려준다. 글자 수로 자르지 않는다."""
    head, sep, _ = text.partition(". ")
    return head + "." if sep else text


def _issue_rows(rows, up, view):
    return [[h(c), _id_link(view, i, up) if i else "-", h(r), h(m)] for c, i, r, m in rows]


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


def comp_status(doc, view):
    """현재 상태 — 승인 배지와 막는 까닭. 첫 출시가 아닌 기능은 인계 대상이 아니라고 적는다 (스펙 0139)."""
    if doc.get("scope") in ("후속", "제외"):
        return comp_badge(doc["status"]) + ' <span class="pl-why">첫 출시 대상이 아니다</span>'
    why = status_reasons(doc)
    if not why:
        return comp_badge(doc["status"]) + (' <span class="pl-why">개발로 넘길 수 있다</span>' if doc.get("handoff") == [] else "")
    return comp_badge(doc["status"]) + ' <span class="pl-why">%s</span>' % h(" · ".join(why))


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


def comp_review_items(d):
    """원문 검토 사항 — 판정기가 찾은 원문의 어긋남. 화면은 어느 쪽이 맞는지 정하지 않는다 (스펙 0111 §2.2)."""
    items = d.get("review_items") or []
    if not items:
        return ""
    return comp_callout("muted", "원문 검토 사항 %d건" % len(items),
                        "<ul>%s</ul>" % "".join("<li>%s: 문단은 '%s' 라고 하지만 %s의 표에는 %d행이 있다. 맞는 쪽을 요청자가 정한다.</li>"
                                                 % (h(x["section"]), h(x["said"]), h(x["where"]),
                                                    x["rows"]) for x in items))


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


def _open_ui(d):
    """화면의 정할 UI 수 — `사용 흐름 2 · 구성·표현 3`. 없으면 "-"."""
    counts = {}
    for x in ui_decisions(d).values():
        if x["결정"] in ("제안", "재검토 필요"):
            counts[x["분류"]] = counts.get(x["분류"], 0) + 1
    return " · ".join("%s %d" % (c, counts[c]) for c in UI_CLASS_ORDER if c in counts) or "-"


def comp_attention(view):
    """지금 정하거나 재검토할 것 — 형식 실패, 재검토, 남은 결정, 화면 UI 결정 대기, 승인 기록 주의. 작성자가 보는 문서 목록에
    싣는다. 읽는 첫 화면에는 싣지 않는다 (스펙 0219)."""
    docs = view["docs"]
    by = lambda k: [d for d in docs if d["kind"] == k]
    norm = [d for d in docs if d["kind"] in NORMATIVE_KINDS]
    scrs = by("SCR")
    att = [comp_review_items(d) for d in by("RQD")]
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
    return "".join(att)


# ── 흐름 그림 (업무 흐름도는 planning_flow, 상태 전이·화면 흐름은 Mermaid 원문) ──────────────────────────────────────

def _plain_label(line):
    """그림 마디의 글자 — 원문 줄에서 Markdown 표시(백틱·굵게)만 걷는다. 글자를 더하지 않는다."""
    return line.replace("`", "").replace("**", "").strip()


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
    figs = [(planning_flow.svg(main, "m", "업무 흐름도"), note + ". 노드를 누르면 자세히 보기의 그 줄이 펼쳐진다")]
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


def state_transitions(body):
    """정책서 상태 전이 표(현재 상태 · 사건 · 다음 상태) → [(현재 상태, [(사건, 다음 상태)])]. 현재 상태가 처음 나온 차례로 묶는다.
    표가 그 모양이 아니면 빈 목록이다."""
    rows = _table_rows(body)
    if len(rows) < 2 or rows[0][:3] != ["현재 상태", "사건", "다음 상태"]:
        return []
    groups = {}
    for r in rows[1:]:
        if len(r) >= 3 and r[0] and r[2]:
            groups.setdefault(_plain_label(r[0]), []).append((_plain_label(r[1]), _plain_label(r[2])))
    return list(groups.items())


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


UI_CLASS_ORDER = ("사용 흐름", "업무 규칙", "구성·표현")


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


def doc_page(view, doc):
    up = "../"
    kind = doc["kind"]
    # 한 권에 실리는 문서(요구사항·기능·정책·화면 구조·화면 정의서)의 화면은 만들지 않는다 (스펙 0226)
    if kind == "TR":
        regions, diagrams = _tr_regions(view, doc, up)
    elif kind == "PRE":
        regions, diagrams = _pre_regions(view, doc, up)
    else:
        regions, diagrams = _other_regions(view, doc, up)
    badges = [comp_badge(doc["status"])] if kind in NORMATIVE_KINDS else (
        [comp_badge(doc["verdict"])] if doc.get("verdict") else [])
    # 원본 경로는 작성자의 정보라 검토 페이지 머리에 싣지 않는다. 화면 구조는 이번 범위 밖이다 (스펙 0139)
    head = comp_header(dict(KINDS)[kind], doc["id"] or doc["file"], doc["name"], None, badges)
    title = "%s · %s" % (doc["name"], doc["id"]) if doc["name"] and doc["id"] else (doc["id"] or doc["file"])
    return _render(view, kind, regions, 1, doc["page"], title, diagrams, head)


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
    regions["attention"] = comp_attention(view)
    # 기능마다 화면이 있는지와 승인 상태 — 첫 화면에서 옮긴 표다 (스펙 0219)
    regions["scope"] = _scope_rows(view, first) + (
        "<h3>다음 출시로 미룬 기능</h3><ul class=\"pl-links\">%s</ul>" % "".join(_fn_item(view, d) for d in fns if d not in first)
        if later else "")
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


def page_path(kind_dir, inner):
    """화면 파일 경로. ID 가 아니라 원본 경로(종류 디렉토리 기준, 확장자 제외)로 짓는다. D2 FAIL 인 문서도 겹치지 않게
    하려는 것이다 (ADR 0087 결정 2). 하위 디렉토리는 `__` 로 펴서 화면 깊이를 하나로 둔다."""
    return "%s/%s.html" % (kind_dir, inner.replace("/", "__"))
