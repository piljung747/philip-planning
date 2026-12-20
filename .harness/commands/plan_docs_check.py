"""`harness plan-docs-check` — 기획 문서(기능 정의서·정책서·검토서·승인 대장)를 판정한다 (스펙 0088·0090 · ADR 0086·0088).

사용법: plan-docs-check [<대상>] [--handoff[=FN-001,FN-002]] [--fingerprint=<ID>] [--impact=<ID>] [--render] [--book-archive] [--edition=<사유>] [--json=<파일>]
  (기본)          문서 검증 — 형태만 본다. [가설]·[미결정]·승인되지 않은 문서는 FAIL 이 아니다 (D1~D12)
  --handoff       인계 검증 — 문서 검증 위에 대상 기능과 참조 정책의 승인·미결정·가설, 기술 검토서와 비기능 요구서를 본다 (H1~H8).
                  기능 ID 를 주지 않으면 폐기가 아닌 기능 전부가 대상이다
  --fingerprint   그 문서의 승인 지문(SHA-256 64자)을 출력한다 — 사람이 승인 대장에 옮겨 적는다
  --impact        정책 ID·요구사항 ID 를 참조하는 기능과 각 기능의 계산 상태를 출력한다
  --render        문서 검증을 하고 사람이 읽는 HTML 을 _workspace/planning-docs/ 에 만든다 (스펙 0089 · ADR 0087).
                  문서 검증이 FAIL 이어도 HTML 은 만들고 exit 1 이다. 인계 판정 실패는 화면에만 싣는다
  --book-archive  판(승인 대장이나 판 기록을 바꾼 커밋)마다 기획서 한 권을 docs/planning-book/ 에 보관한다. 이미 있는 판은 다시 만들지 않는다
                  (스펙 0225 · ADR h0183 결정 5). 보관 파일을 커밋하는 것은 사람이다
  --edition=사유  승인 없이 판을 올린다. docs/planning/editions.md 에 날짜와 사유를 한 줄 더한다. 커밋하면 새 판이다
                  (스펙 0232). 다시 승인해야 하는 문서가 있거나 마지막 판 뒤에 바뀐 것이 없으면 exit 1 이다

종료 코드: 0 통과 / 1 FAIL / 2 미실행 (docs/planning/ 없음, 인계 검증에서 git HEAD 를 못 읽음, 렌더 셸 자산 없음)

승인은 **HEAD 커밋의 승인 대장만** 센다 (ADR 0086 결정 6). AI 는 커밋하지 않으므로(ADR 0004)
세션 안에서 대장을 고쳐도 사람이 검토해 커밋하기 전에는 승인이 되지 않는다. 작업 트리의 대장이
HEAD 와 다르면 주의로 알린다. 문서 상태 절에는 `승인` 을 쓸 수 없다 (D4) — 상태 글자로 승인을
만드는 우회를 막는다. 승인과 재검토 필요는 판정기가 계산한다.

절 목록·순서·규범 절은 이 파일의 상수가 SSOT 다. 양식 원본(.claude/skills/plan-docs-check/templates/)의
`##` 제목과 같은지는 회귀 테스트가 대조한다 — 판정이 실행 중에 양식 원본을 읽지 않게 하려는 것이다.
"""

import copy
import datetime
import hashlib
import io
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
import unicodedata
from pathlib import Path

from commands.link_dev import NEW_SYSTEM, declared_new_system
from core import gate_ledger
from core.devdocs import render_book, render_planning
from core.devdocs.planning_layout import (BTN_RX, FIELDS, ITEM_PROPOSAL_RX, LAYOUT_SECTION, PROPOSAL_RX, STATE_CHANGES,
                                          dialog_order_issues, group_of, link_ids, node_notes, note_counts, note_key, note_targets,
                                          parse_layout, primary_actions, state_changes, tags, used_notes, _walk)
from core.devdocs.model import git_rev
from core.errors import EXIT_ENVIRONMENT, EXIT_FAILURE, EXIT_OK
from core.resources import engine_info, harness_version

NAME = "plan-docs-check"
HELP = "기획 문서 판정 — 문서 검증(D1~D12)·--handoff 인계 검증(H1~H8)·--fingerprint·--impact·--render HTML (ADR 0086·0087·0088·0090·0092·0093·0094)"

PLAN_DIR = "docs/planning"
APPROVALS = "approvals.md"
EDITIONS = "editions.md"        # 판 기록 — 승인 없이 올린 판의 날짜와 사유 (스펙 0232)
EDITIONS_HEAD = ("# 판 기록\n\n승인 대장을 바꾸지 않고 올린 판을 적는다. `plan-docs-check --edition=\"사유\"` 가 행을 더하고, "
                 "그 행을 커밋하면 그 커밋이 새 판이다.\n\n| 날짜 | 사유 |\n|---|---|\n")

FEATURE_SECTIONS = ["기능 ID", "기능명", "기능 설명", "업무 영역", "상태", "근거 요구", "사용자와 권한", "진입 조건", "기본 흐름", "예외 흐름",
                    "흐름 요약", "핵심 제한", "화면", "입력 항목", "입력 검증 규칙", "처리 결과", "출력 항목", "완료 조건", "참조 정책 ID", "미결정 사항"]
POLICY_SECTIONS = ["정책 ID", "정책명", "상태", "규칙 본문", "수치 기준", "상태 전이", "예외", "주요 제한"]
# 규범 절 — 승인 지문과 [가설]·[미결정] 탐색의 범위다 (스펙 0088 §2.4). 바꾸면 모든 승인이 재검토로 간다.
FEATURE_NORMATIVE = ["근거 요구", "사용자와 권한", "진입 조건", "기본 흐름", "예외 흐름", "입력 항목", "입력 검증 규칙",
                     "처리 결과", "출력 항목", "완료 조건", "참조 정책 ID", "미결정 사항"]
POLICY_NORMATIVE = ["규칙 본문", "수치 기준", "상태 전이", "예외"]
# 비기능 요구서 — 시스템에 하나, 승인 대상이고 모든 인계가 기다린다 (스펙 0092 · ADR 0090)
NFR_SECTIONS = ["비기능 ID", "이름", "상태", "근거 요구", "요구 항목", "미결정 사항"]
NFR_NORMATIVE = ["근거 요구", "요구 항목", "미결정 사항"]
NFR_TABLE = ["항목", "분류", "목표값", "확인 방법"]
# 요구사항 정의서 — 요청마다 하나, 승인 대상이 아닌 근거 문서다 (스펙 0098 · ADR 0092)
RQD_SECTIONS = ["정의서 ID", "출처", "서비스 요약", "배경과 목표", "사용자", "기능 요구사항", "비기능 요구사항", "확인 필요 항목",
                "요구사항 간 충돌", "다음 단계에 전달할 내용", "검증 결과"]
REQ_SECTIONS = ("기능 요구사항", "비기능 요구사항")     # 요구사항 소절(`### REQ-001 <이름>`)이 사는 절
# 검증 결과 (스펙 0096 · ADR 0094) — requirements-analyst 의 자체 검증을 남기는 마지막 필수 절이다.
# 검증 지문은 이 절과 `## 메모` 를 뺀 본문의 지문이고, 승인 지문이 아니다
VERIFY_SECTION = "검증 결과"
# 서비스 요약은 표현 계층이라 검증 지문에 들지 않는다 — 요약을 더해도 검증 결과가 낡지 않는다 (스펙 0111 §2.2)
RQD_VERIFY = [s for s in RQD_SECTIONS if s not in (VERIFY_SECTION, "서비스 요약")]
VERIFY_ROWS = ["검증 결과", "검증 대상", "요구사항 수", "누락 항목", "충돌 항목", "미결정 정책", "수용 기준 문제",
               "자동 수정 사항", "사용자 확인 사항", "인계 가능 여부"]
VERIFY_VERDICTS = ("통과", "조건부", "차단")
FINDINGS_HEAD = "### 발견 목록"
FINDING_TABLE = ["번호", "종류", "위치", "관련 요구", "내용", "근거", "판정 방식", "처리"]
FINDING_KINDS = ("누락", "충돌", "출시 범위", "정책 출처", "수용 기준", "비기능", "최신성")
FINDING_ACTIONS = ("자동 수정", "사용자 확인", "해소")
# 처리 뒤에 그 발견이 올린·쓴 확인 항목을 붙일 수 있다 — `사용자 확인 (Q-04, Q-05)` (ADR 0095 결정 3)
FINDING_ACTION_RX = re.compile(r"^(%s)(?: \((Q-\d{2,3}(?:, Q-\d{2,3})*)\))?$" % "|".join(FINDING_ACTIONS))
FINDING_METHOD_RX = re.compile(r"^(기계|의미\((높음|중간|낮음)\))$")
FINDING_ID_RX = re.compile(r"^V-\d{2,3}$")
VERIFY_TARGET_RX = re.compile(r"^(RQD-\d{3}) \(지문 ([0-9a-f]{12})\)$")
VERIFY_COUNT_RX = re.compile(r"^기능 (\d+) / 비기능 (\d+)$")
Q_TABLE = ["ID", "질문", "관련 요구", "답변", "출처"]
# 요구사항 소절의 필드 (스펙 0095 · ADR 0093)
SCOPES = ("MVP", "후속", "제외")
SCOPE_TBD_RX = re.compile(r"^\[미결정:\s*Q-\d{2,3}\]$")
BASIS_RX = re.compile(r"^(원문 \S.*|답변 Q-\d{2,3}|도출 REQ-\d{3}|제안)$")
UNDECIDED_REF_RX = re.compile(r"\[미결정:\s*(Q-\d{2,3})\]")
# 수용 기준에 들면 판정할 수 없을 수 있는 낱말 — 주의로만 보인다. planning-docs.md `### 모호어` 와 같아야 한다
VAGUE_WORDS = ("빠르게", "신속하게", "편리하게", "적절히", "적절한", "원활하게", "쉽게", "충분히", "가능한 한", "최대한",
               "효율적으로", "직관적")
MEMO = "메모"
# 검토서 (스펙 0090 · ADR 0088). 승인 대상이 아니라 규범 절이 없다 — 지문도 [가설]·[미결정] 탐색도 하지 않는다.
PRE_SECTIONS = ["사전 검토 ID", "검토 대상", "기존 기능 중복", "기술 실현성과 위험", "외부 시스템 의존", "개략 규모",
                "권고", "사람이 정할 것"]
TR_SECTIONS = ["기술 검토 ID", "대상 기능 ID", "검토 대상 지문", "검토한 저장소", "영향 범위", "기술 제약과 위험",
               "기획 문서에 반영할 점", "판정"]
# 기술 검토서의 표 절 — 머리 행이 이 칸 그대로여야 한다 (D7)
TR_TABLES = {"검토 대상 지문": ["ID", "지문"], "검토한 저장소": ["이름", "커밋"],
             "영향 범위": ["저장소", "위치", "바뀌는 것"], "기술 제약과 위험": ["항목", "등급", "근거 위치", "제안"]}
# 신규 시스템 선언이 있을 때만 `없음` 을 쓸 수 있는 기술 검토서의 절 (스펙 0091 · ADR 0089)
NO_REPO_SECTIONS = ("검토한 저장소", "영향 범위")
# 머리표 칸 — 절·제목과 대조한다 (ADR 0086 결정 8)
FEATURE_HEADER = ["ID", "상태", "근거 요구", "참조 정책 ID"]
POLICY_HEADER = ["ID", "상태", "정책명"]
NFR_HEADER = ["ID", "상태"]
RQD_HEADER = ["ID"]
PRE_HEADER = ["ID", "개략 규모", "권고"]
TR_HEADER = ["ID", "대상 기능 ID", "판정"]
APPROVAL_HEADER = ["ID", "승인 지문", "승인자", "승인일"]
# 닫힌 값 칸 — 절의 첫 줄이 값이고, 근거는 다음 줄부터다 (D4)
SCALES = ("S", "M", "L")
ADVICE = ("진행", "조건부 진행", "보류")
VERDICTS = ("통과", "차단")
GRADES = ("차단", "주의")
BLOCK = "차단"

WRITTEN_STATES = ("초안", "검토 중", "폐기")
APPROVED, REREVIEW = "승인", "재검토 필요"
HYPOTHESIS, UNDECIDED = "[가설]", "[미결정]"
# 결정 책임이 개발 설계·운영 준비인 미결정 — 표시로 세지만 인계를 막지 않는다 (스펙 0106 · ADR h0103)
DESIGN_TBD, OPS_TBD = "[미결정: 설계]", "[미결정: 운영]"
TBD_TAG_RX = re.compile(r"\[미결정:\s*([^\]]*)\]")
TBD_TAGS = {"설계": DESIGN_TBD, "운영": OPS_TBD}

ID_RX = re.compile(r"^(FN|POL|REQ|NFR)-\d{3}$")
# 검토서 ID 는 다른 문서가 참조하지 않으므로 넓은 토큰 탐색(ID_LIKE_RX)에 넣지 않는다 — `pre-sale` 같은 낱말을 오판한다
REVIEW_ID_RX = re.compile(r"^(PRE|TR)-\d{3}$")
# 요구사항 정의서 ID 도 같은 이유로 따로 둔다. ID_RX 에 넣으면 승인 대장이 RQD 행을 승인으로 받는다 (ADR 0092 결정 2)
RQD_ID_RX = re.compile(r"^RQD-\d{3}$")
REQ_HEAD_RX = re.compile(r"^### (REQ-\d{3}) \S")
REQ_HEAD_LIKE = re.compile(r"(?i)^###\s*REQ")
Q_ID_RX = re.compile(r"^Q-\d{2,3}$")
# 기능 정의서·정책서·비기능 요구서가 가리키는 확인 항목 — `REQ-002` 안의 `Q-002` 는 아니다 (ADR 0095)
Q_REF_RX = re.compile(r"(?<![A-Za-z0-9-])Q-\d{2,3}(?!\d)")
# 확인 항목 번호 없이 요청자의 답을 근거로 적은 표기 — 답이 요구사항 정의서에 되적히지 않았다는 신호다
ANSWER_MARK_RX = re.compile(r"\(요청자\s*(?:답|확인|결정)[^)]*\)")
# ID 처럼 보이는 토큰은 넓게 잡는다: 대소문자, 하이픈 변형(U+2010~2015·U+2212·전각 등), 앞에 붙은 글자를
# 가리지 않는다. 좁게 잡으면 `pol-001`·`POL‑001` 이 참조로 안 읽혀 인계 검증을 빠져나간다(스펙 0088 §2.6).
# 잡힌 토큰이 ID_RX 와 정확히 같지 않으면 D2 다.
HYPHENS = "-\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"
ID_LIKE_RX = re.compile(r"(?i)(FN|POL|REQ)[ \t]*[%s][ \t]*[0-9A-Za-z]+" % HYPHENS)
FP_RX = re.compile(r"^[0-9a-f]{64}$")
DATE_RX = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FENCE = re.compile(r"^\s*(```|~~~)")
SEP_ROW = re.compile(r"^\|[\s|:-]*\|?$")

KIND_DIR = {"FN": "features", "POL": "policies", "NFR": "nonfunctional", "RQD": "requirements",
            "PRE": "reviews", "TR": "reviews", "SCR": "screens", "MAP": "screens", "GLS": "glossary"}
# 선택 절 — 없어도 D1 이 아니고 주의다. 규범 절이 아니라 승인 지문에 들지 않는다 (스펙 0101 · ADR 0099)
OPTIONAL_SECTIONS = {"FN": ("기능 설명", "업무 영역", "흐름 요약", "핵심 제한", "화면"), "POL": ("주요 제한",),
                     "RQD": ("서비스 요약",), "SCR": ("정보 순서", "수행 기능", "사용 흐름", "화면 배치", "해당 없는 상태", "작은 화면",
                                                    "UX 적용", "UI 결정", "오류 처리", "결정 기록"),
                     "MAP": ("작업별 이동", "조건에 따른 이동", "공통 입력 규칙")}
# 없어도 주의를 내지 않는 선택 절 — 필요할 때만 쓰고, 필요 여부는 판정기가 따로 본다 (스펙 0114)
QUIET_OPTIONAL = {"화면", "정보 순서", "수행 기능", "화면 배치", "해당 없는 상태", "작은 화면", "UX 적용", "UI 결정", "오류 처리",
                  "결정 기록", "공통 입력 규칙"}
# 선택 절이 없을 때의 주의 — 없어도 FAIL 이 아니다. 흐름 요약은 그림을 그릴 때만 알린다 (스펙 0108)
OPTIONAL_NOTES = {"사용 흐름": "사용자가 하는 일의 차례와 그 단계에서 생기는 상태가 문서에 없다. 사용자가 하는 일을 단계마다 한 문장으로 쓰고 "
                               "`- 상태:` 로 그 단계에서 생기는 상태를 든다(스펙 0133)",
                  "기능 설명": "기획서 한 권의 사용자 흐름 장에 이 기능의 설명이 비어 보인다. 업무 규칙 없이 한두 문장으로 쓴다",
                  "작업별 이동": "주요 작업이 어느 화면을 거치는지가 문서에 없다. 주요 작업마다 `### 작업 이름` 과 `- 이동: MV-01, MV-02` 를 "
                               "진행 순서대로 쓴다(스펙 0135)",
                  "조건에 따른 이동": "로그인·권한·취소처럼 조건에 따라 갈리는 이동이 문서에 없다. 조건 묶음마다 `### 경우` 와 `- 이동:` 을 "
                                  "쓴다(스펙 0135)",
                  "업무 영역": "문서 목록의 업무별 묶음이 사용자와 권한의 첫 역할로 정해진다. 이 기능이 속한 업무를 짧은 이름 하나로 쓴다",
                  "주요 제한": "화면의 주요 제한이 수치 기준 표의 행을 그대로 싣는다. 제한마다 `| 항목 | 제한 | 근거 |` 한 행으로 짧게 쓴다",
                  "핵심 제한": "화면의 핵심 제한이 비고 참조 정책의 규칙은 전체 규칙에서만 보인다. 이 기능에 바로 걸리는 제한을 "
                               "`| 항목 | 제한 | 근거 |` 로 고른다",
                  "서비스 요약": "대시보드의 서비스 목적이 배경과 목표의 문단을 그대로 싣는다. 누가 무엇을 하는 서비스이고 무엇을 "
                               "해결하는지 한두 문장으로 쓴다",
                  "흐름 요약": "흐름 그림 상자에 원문 문장 전체가 들어간다. 단계마다 짧은 행동명을 `| 번호 | 짧은 이름 |` 표로 쓴다"}
# 흐름 요약 — 흐름 그림 상자의 짧은 이름. 승인 지문 밖이고, 판정기가 단계 대응과 숫자를 원문과 대조한다 (스펙 0108 · ADR h0104)
FLOW_SUMMARY_HEADER = ["번호", "짧은 이름"]
# 확장 표 — 기본 단계의 실행 조건, 예외의 조건·결과·결과 종류·붙는 곳 (스펙 0112 · ADR h0106)
FLOW_SUMMARY_FULL = ["번호", "짧은 이름", "조건", "결과", "종류", "붙는 곳"]
# 업무 흐름도 표 — 단계를 노드로 그릴지(구분)와 묶을 업무 단계를 더한다 (스펙 0130 · ADR h0113)
FLOW_SUMMARY_STD = FLOW_SUMMARY_FULL + ["구분", "업무 단계"]
FLOW_CLASSES = ("처리", "외부", "정책")
FLOW_MAIN_MAX = 15
FLOW_KINDS = ("거부", "변경 없음", "대상 제외", "다른 경로", "유지")
FLOW_AT_RX = re.compile(r"^기본\s*(\d+)$")
FLOW_REF_RX = re.compile(r"^(기본|예외)\s*(\d+)$")
FLOW_STEP_RX = re.compile(r"^(\d+)\.\s+(.*)$")
FLOW_LABEL_MAX = 24
AREA_MAX = 20
# 주요 제한 — 정책 하나의 제한을 의미 단위의 짧은 행으로 쓴 표현 계층. 승인 지문 밖이고 원본 위치를 근거로 가리킨다 (스펙 0110)
LIMITS_HEADER = ["항목", "제한", "근거"]
LIMIT_REF_RX = re.compile(r"^(규칙|예외|수치|전이)\s*(\d+)$")
LIMIT_SOURCES = {"규칙": "규칙 본문", "예외": "예외", "수치": "수치 기준", "전이": "상태 전이"}
LIMIT_TEXT_MAX = 60
PRESENTATION = "표현"     # 표현 계층 절이 없다는 주의의 조건 — 검증 결과(D11)가 세지 않는다
STYLE = "문장"            # 문장 규칙(planning-docs.md `## 문장`) 주의의 조건 — 요구 내용이 아니라 D11 이 세지 않는다 (스펙 0113)
# 기계로 찾을 수 있는 번역투·AI 관용 패턴. 외부 스킬 humanize-korean 에서 기획 문서에 맞는 것만 옮겼다 (스펙 0113)
STYLE_ENDINGS = r"(?:고|며|지만|면서|아서|어서|여서|해서)"
STYLE_COMMA_RX = re.compile(r"([가-힣]*%s), " % STYLE_ENDINGS)
STYLE_NOUNS = {"비고", "참고", "광고", "재고", "최고", "보고서"}     # 연결어미처럼 끝나는 명사
STYLE_RULES = (("이중 조사", re.compile(r"(?<!앞)(?:에서의|에로의|으로의|에의|으로부터의)")),
               ("번역투", re.compile(r"가지고 있|되어지|에 의해|에 대해|에 있어")),
               ("결산어", re.compile(r"결론적으로|이를 통해|요약하면|정리하자면")),
               ("분열문", re.compile(r"(?:핵심은|관건은|중요한 것은|필요한 것은) ")),
               ("`~다는 것이다` 종결", re.compile(r"다는 (?:것|뜻)이다")))
STYLE_QUOTE_RX = re.compile(r"`[^`]*`|\"[^\"]*\"|“[^”]*”|'[^'\n]*'|‘[^’]*’")
# 핵심 제한 — 기능 하나에 바로 걸리는 제한을 참조 정책과 그 기능의 절에서 골라 쓴 표현 계층 (스펙 0111 §2.1)
KEY_LIMITS_HEADERS = (["항목", "제한", "근거"], ["묶음", "항목", "제한", "근거"])
KEY_REF_RX = re.compile(r"^(?:(POL-\d{3})\s+(규칙|예외|수치|전이)\s*(\d+)|(기본|예외|검증|입력|완료)\s*(\d+)|(권한|진입|결과|출력))$")
KEY_LIMITS_MAX = 12     # 넘으면 주의 — 첫 화면에서 읽히는 양은 8개 안팎이다
# 대상 없는 지시어 — 요약만 떼어 읽으면 무엇을 가리키는지 알 수 없다 (스펙 0111 §2.2)
DANGLING_RX = re.compile(r"(?:^|[^가-힣])(?:(?:위|아래|앞|다음)(?:의|에서|에)?\s*(?:[한두세네]\s*|다섯\s*|\d+\s*)?"
                         r"(?:가지\s*)?(?:문제|기준|표|목록|내용|항목|사항)|앞서)")
COUNT_WORDS = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10}
COUNT_RX = re.compile(r"(?:^|[^가-힣])(한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|\d+)\s*(?:가지\s*)?(문제|가지|목표|사용자|원칙)")     # 업무 영역 이름의 최대 글자 수 — 메뉴 묶음 제목이다 (스펙 0109)
# 화면 정의서 — 화면 구조의 SSOT 이고 업무 규칙은 출처로만 가리킨다. 승인·인계 대상이 아니다 (스펙 0102 · ADR h0100)
SCR_SECTIONS = ["화면 ID", "화면명", "상태", "화면 목적", "정보 순서", "수행 기능", "사용 흐름", "화면 배치", "구성 요소", "입력 항목", "동작", "화면 상태",
                "오류 처리", "해당 없는 상태", "화면 이동", "작은 화면", "UX 적용", "예시 데이터", "미확정 UI", "UI 결정", "결정 기록"]
SCR_HEADER = ["ID", "상태", "관련 기능 ID", "관련 정책 ID"]
# 표마다 받는 머리 행 — 앞의 것이 예전 모양, 뒤의 것이 스펙 0114 의 확장 모양이다. 둘 다 읽는다
SCR_TABLES = {"구성 요소": (["요소", "종류", "설명", "출처"],),
              "입력 항목": (["항목", "입력 방식", "설명", "출처"], ["항목", "입력 방식", "필수", "초기값", "설명", "출처"]),
              "동작": (["동작", "결과", "출처"], ["동작", "할 수 있을 때", "결과", "출처"]),
              "화면 상태": (["상태", "언제", "보이는 것", "출처"],
                        ["상태", "종류", "언제", "보이는 것", "할 수 있는 동작", "다음 상태", "출처"],
                        ["상태", "종류", "화면 변화", "언제", "보이는 것", "할 수 있는 동작", "다음 상태", "출처"]),
              "화면 이동": (["동작", "이동할 화면", "출처"], ["동작", "이동할 화면", "넘기는 값", "입력값", "출처"],
                        ["이동 ID", "동작", "이동할 화면", "넘기는 값", "입력값", "출처"]),
              "수행 기능": (["기능", "역할", "진입", "수행 위치", "출처"],),
              "작은 화면": (["요소", "작은 화면에서", "출처"],),
              "UX 적용": (["관점", "이 화면에서", "출처"],),
              # 오류가 난 뒤 값을 바꿀 때 무엇을 다시 보고 무엇을 지우는지 — 해제 조건의 사례다 (스펙 0131)
              "오류 처리": (["이전 오류", "사용자 변경", "재검증 시점·범위", "필드 표시", "상단 안내", "다음 행동", "출처"],)}
# 화면 UX 공통 기준의 관점 — 규칙 본문은 planning-screens.md 이고, 화면은 관점마다 적용 방식과 예외만 쓴다 (스펙 0114 · ADR h0111)
UX_AREAS = ("이동", "입력", "요청", "빈 상태", "큰 변경", "접근성", "한국어 입력", "작은 화면")
SCR_REQUIRED = ("필수", "선택")
SCR_STATE_KINDS = ("진입", "불러오는 중", "정상", "데이터 없음", "거부", "처리 중", "성공", "실패", "결과 모름", "권한 없음", "기타")
# 화면마다 적용 여부를 따져야 하는 상태 — 표에도 `해당 없는 상태` 에도 없으면 주의다 (스펙 0114 §2.2)
SCR_STD_STATES = ("진입", "불러오는 중", "정상", "데이터 없음", "거부", "처리 중", "성공", "실패", "권한 없음")
SCR_WRITTEN_STATES = WRITTEN_STATES[:2] + ("확정",) + WRITTEN_STATES[2:]
UI_DECISION_HEADER = ["ID", "분류", "질문", "권장안", "결정", "근거"]
# 선택한 동작과 승인 기록을 더한 표 — 문서의 결정 상태와 승인 근거를 나눠 적는다 (스펙 0131). 예전 표도 읽는다
UI_DECISION_FULL = ["ID", "분류", "질문", "권장안", "결정", "선택한 동작", "근거", "승인 기록"]
# 결정 기록 — 사용자에게 무엇을 보이고 무엇을 받았는지. 승인 기록 칸이 이 행을 가리킨다 (스펙 0131)
UI_RECORD_HEADER = ["기록", "일시", "결정", "제시한 질문과 선택지", "고른 답", "적용 범위", "출처"]
UI_RECORD_RX = re.compile(r"^DR-\d{2}$")
UI_DATE_RX = re.compile(r"\d{4}-\d{2}-\d{2}")
# 확정한 결정을 바꾸는 제안 — 새 ID 로 쓰고 질문을 `UI-17 변경:` 으로 시작한다. 원래 결정은 그대로 둔다
UI_CHANGE_RX = re.compile(r"^(UI-\d{2})\s*변경\s*:")
NO_ERROR_RX = re.compile(r"오류가 없다|보일 오류가 없|정하지 않았다")
UI_CLASSES = ("구성·표현", "사용 흐름", "업무 규칙")
UI_STATES = ("제안", "확정", "보류", "제외", "재검토 필요")
UI_ID_RX = re.compile(r"^UI-\d{2}$")
UI_BASIS_RX = re.compile(r"요청자 대화 \d{4}-\d{2}-\d{2}")
UNDEFINED_SCREEN = "정의 전:"
SIZE_REQ_RX = re.compile(r"\d+\s*px")       # 비기능 요구서의 화면 폭 요구 — 값은 프로젝트마다 요구에서 읽는다
SCR_KINDS = ("영역", "제목", "안내", "입력", "선택", "버튼", "표", "시간표", "목록", "탭")
SCR_INPUTS = ("글자", "숫자", "날짜", "시각", "선택", "확인란", "여러 줄 글자")
SCR_ID_RX = re.compile(r"^SCR-\d{3}$")
# 화면 구조 — 메뉴 구조와 화면 흐름을 한 장에 둔다. 화면 정의서와 같은 디렉토리에 살고 제목의 ID 로 가른다 (스펙 0123 · ADR h0112)
MAP_ID_RX = re.compile(r"^MAP-\d{3}$")
# 용어 정의서 — 그 서비스에서만 통하는 업무 용어와 뜻이다. 승인 대상이 아니고 한 권 기획서의 용어 장이 된다 (스펙 0224 · ADR h0183)
GLS_ID_RX = re.compile(r"^GLS-\d{3}$")
GLS_SECTIONS = ["용어 정의서 ID", "이름", "상태", "용어"]
GLS_HEADER = ["ID", "상태"]
GLS_TABLE = ["용어", "뜻"]
GLS_TERMS = "용어"
MAP_SECTIONS = ["화면 구조 ID", "이름", "상태", "메뉴 구조", "화면 흐름", "작업별 이동", "조건에 따른 이동", "나누는 기준", "공통 요소",
                "공통 입력 규칙"]
# 화면 구조 문서의 선택 절 — 입력과 버튼에 두루 걸리는 규칙을 `- 항목 이름: 규칙` 으로 한 번 적는다. 이 절이 정한 항목은 화면 정의서의
# 설명에 되풀이하지 않고 다른 것만 적는다 (스펙 0229)
COMMON_RULES_SEC = "공통 입력 규칙"
COMMON_RULE_RX = re.compile(r"\s*[-*]\s+([^:：]{1,8})[:：]\s*\S")
MAP_HEADER = ["ID", "상태"]
# 화면 구조 문서 머리표의 선택 칸 — 서비스가 대상으로 삼는 기기다. 없으면 첫 값이다 (스펙 0214 · ADR h0181)
MAP_DEVICE_KEY = "대상 기기"
MAP_DEVICES = ("PC와 모바일", "모바일")
MAP_TABLES = {"메뉴 구조": (["역할", "메뉴", "화면", "주요 작업"],),
              "화면 흐름": (["시작 화면", "작업", "다음 화면", "출처"], ["시작 화면", "작업", "조건", "다음 화면", "넘기는 값", "출처"],
                        ["이동 ID", "시작 화면", "작업", "조건", "다음 화면", "넘기는 값", "출처"])}
# 이동 ID — 화면 구조의 화면 흐름 한 행이다. 화면 정의서의 화면 이동이 같은 ID 로 그 행을 가리켜 조건이 다른 이동을 가른다 (스펙 0126)
MOVE_ID_RX = re.compile(r"^MV-\d{2}$")
# 값 앞의 `제안 UI-14:`(화면 정의서) · `제안 SCR-002 UI-14:`(화면 구조) — 정하지 않은 결정에서 온 값이다
VALUE_PROPOSAL_RX = re.compile(r"^제안\s+(?:(SCR-\d{3})\s+)?(UI-\d{2})\s*[:：]\s*(.*)$")
UI_CITE_RX = re.compile(r"(?:(SCR-\d{3})\s+)?(?<![A-Za-z0-9-])(UI-\d{2})(?!\d)")
OPEN_UI = ("제안", "재검토 필요")
# 배치나 행동이 달라져 와이어프레임(전체나 부분)으로 보여야 하는 화면 변화 (스펙 0125)
DRAW_CHANGES = {"영역", "조작", "확인"}
UI_PROPOSAL = "[UI 제안]"
SECTIONS = {"FN": FEATURE_SECTIONS, "POL": POLICY_SECTIONS, "NFR": NFR_SECTIONS, "RQD": RQD_SECTIONS,
            "PRE": PRE_SECTIONS, "TR": TR_SECTIONS, "SCR": SCR_SECTIONS, "MAP": MAP_SECTIONS, "GLS": GLS_SECTIONS}
NORMATIVE = {"FN": FEATURE_NORMATIVE, "POL": POLICY_NORMATIVE, "NFR": NFR_NORMATIVE}
HEADERS = {"MAP": MAP_HEADER, "GLS": GLS_HEADER, "FN": FEATURE_HEADER, "POL": POLICY_HEADER, "NFR": NFR_HEADER, "RQD": RQD_HEADER,
           "PRE": PRE_HEADER, "TR": TR_HEADER, "SCR": SCR_HEADER}
REVIEW_KINDS = ("PRE", "TR")
UNKNOWN_REVIEW = "RV"    # reviews/ 에서 제목 ID 가 PRE-·TR- 가 아닌 문서 — D2 만 보고하고 나머지 판정은 하지 않는다
# 렌더 출력 — 커밋하지 않는 사본이다. `_workspace/` 는 모든 설치본의 .gitignore 에 있다 (ADR 0087 결정 2)
RENDER_DIR = "_workspace/planning-docs"
ENGINE = Path(__file__).resolve().parents[1]
# 화면 셸 자산 — dev-docs 스킬의 파일 중 기획 설치본에도 가는 것 (ADR 0087 결정 3·ADR 0098, deploy.PLANNING_FILE)
SHELL_ASSETS = ("docs.css", "docs.js", "mermaid.min.js")
# 기획 포털 자산 — plan-docs-check 스킬이 가진다 (스펙 0100 · ADR 0098)
PORTAL_ASSETS = ("planning.css", "planning.js")
# 기획서 한 권이 파일 안에 담는 스타일과 스크립트 — 출력 폴더로 복사하지 않는다 (스펙 0221 · ADR h0183 결정 5)
BOOK_ASSETS = ("book.css", "book.js")
# 한 권이 첫 화면이다 (스펙 0226 · ADR h0183 결정 2)
BOOK_FILE = "index.html"
# 한 권을 Figma 로 옮길 묶음의 폴더 — 출력 폴더 아래다 (스펙 0227 · ADR h0184)
FIGMA_DIR = "figma"
# 기획서의 결과물 — 프로젝트 설정의 절에 적는다. 절이나 줄이 없으면 HTML 이다 (스펙 0228 · ADR h0184 결정 1)
OUTPUT_SECTION = "기획서 결과물"
OUTPUT_KINDS = {"html": "HTML", "figma": "Figma"}
OUTPUT_KEY, OUTPUT_FILE_KEY = "결과물", "Figma 파일"
# 한 권에 실리는 문서 종류 — 문서별 화면을 만들지 않고, 그 문서를 가리키는 링크는 한 권 안의 그 문서 ID 자리로 간다
BOOK_KINDS = ("RQD", "FN", "POL", "SCR", "MAP")
DOCUMENTS_FILE = "documents.html"
# 판마다 만든 한 권을 보관하는 자리 — 대상 저장소가 가지고 사람이 커밋한다 (스펙 0225 · ADR h0183 결정 5)
BOOK_ARCHIVE_DIR = "docs/planning-book"
BOOK_ARCHIVE_INDEX = "index.html"
EDITION_DRAFT, EDITION_WORKING = "초안", "작업 중"
# 화면을 만드는 문서 종류 — 여섯 유형 모두다 (스펙 0100 §2.1)
RENDER_KINDS = ("RQD", "FN", "POL", "NFR", "PRE", "TR", "SCR", "MAP")


def register(sub, common):
    p = sub.add_parser(NAME, help=HELP, parents=[copy.deepcopy(common)], conflict_handler="resolve")
    p.add_argument("target", nargs="?", default=".", help="기획 저장소 루트")
    p.add_argument("--handoff", nargs="?", const="", default=None, metavar="FN-001,…",
                   help="인계 검증 — 대상 기능 ID (쉼표). 생략하면 폐기가 아닌 기능 전부")
    p.add_argument("--fingerprint", metavar="ID", default="", help="그 문서의 승인 지문을 출력한다")
    p.add_argument("--impact", metavar="ID", default="", help="정책·요구사항 ID 를 참조하는 기능을 출력한다")
    p.add_argument("--render", action="store_true", help="문서 검증을 하고 HTML 을 %s/ 에 만든다" % RENDER_DIR)
    p.add_argument("--figma", action="store_true",
                   help="--render 와 함께 쓴다. 한 권을 Figma 로 옮길 묶음을 %s/%s/ 에 만든다" % (RENDER_DIR, FIGMA_DIR))
    p.add_argument("--book-archive", action="store_true", dest="book_archive",
                   help="판마다 기획서 한 권을 %s/ 에 보관한다" % BOOK_ARCHIVE_DIR)
    p.add_argument("--edition", metavar="사유", default=None,
                   help="승인 없이 판을 올린다 — %s/%s 에 날짜와 사유를 한 줄 더한다. 커밋하면 새 판이다" % (PLAN_DIR, EDITIONS))
    p.add_argument("--json", metavar="파일", default="", dest="json_out", help="판정 결과 JSON 출력 경로")
    return p


# ── 파싱 ────────────────────────────────────────────────────────────────

def _norm_text(text):
    """CRLF·CR → LF, 앞머리 BOM 제거, NFC. 작업 트리(autocrlf·BOM)와 HEAD 를 같은 모양으로 비교하려는 것이다."""
    return unicodedata.normalize("NFC", text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n"))


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _ws(s):
    return re.sub(r"\s+", " ", s).strip()


def parse_doc(text):
    """(제목 줄, 머리표 {칸: 값} 또는 None, 절 [(이름, [본문 줄])]). 코드 블록 안의 `#` 은 제목이 아니다."""
    lines = _norm_text(text).split("\n")
    title, header_rows, sections = None, [], []
    cur, fence = None, False
    for line in lines:
        if FENCE.match(line):
            fence = not fence
        if not fence and line.startswith("# ") and title is None and cur is None:
            title = line[2:].strip()
            continue
        if not fence and line.startswith("## "):
            cur = (line[3:].strip(), [])
            sections.append(cur)
            continue
        if cur is None:
            if title is not None and line.strip().startswith("|"):
                header_rows.append(line)
            continue
        cur[1].append(line)
    header = None
    if header_rows:
        header = {}
        for row in header_rows[1:]:
            if SEP_ROW.match(row.strip()):
                continue
            c = _cells(row)
            if len(c) >= 2:
                header[c[0]] = c[1]
    return title, header, sections


def _norm_lines(body):
    """지문 정규화 (ADR 0086 결정 6 의 3·4): 앞뒤 공백 제거·연속 공백 한 칸·빈 줄 제거·표 구분 행 제거·표 셀 재결합."""
    out = []
    for line in body:
        s = _ws(line)
        if not s:
            continue
        if s.startswith("|"):
            if SEP_ROW.match(s):
                continue
            s = "|" + "|".join(_cells(s)) + "|"
        out.append(s)
    return out


def fingerprint(sections, normative):
    """규범 절을 정해진 순서로 꺼내 정규화한 뒤의 SHA-256 (ADR 0086 결정 6). 경로·파일명은 넣지 않는다."""
    by = {}
    for name, body in sections:
        by.setdefault(name, body)
    parts = []
    for name in normative:
        parts.append("\n".join(["## " + name] + _norm_lines(by.get(name, []))))
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _body_text(body):
    return "\n".join(_norm_lines(body))


def _is_none(body):
    return _body_text(body) in ("없음", "- 없음")


def id_tokens(text, prefix=None):
    """ID 처럼 보이는 토큰 [(원문, 정규형)]. 정규형은 접두어 대문자·ASCII 하이픈이고, 형식 판정은 하지 않는다."""
    out = []
    for m in ID_LIKE_RX.finditer(text):
        pre = m.group(1).upper()
        if prefix and pre != prefix:
            continue
        rest = re.split(r"[ \t]*[%s][ \t]*" % HYPHENS, m.group(0), maxsplit=1)[1]
        out.append((m.group(0), "%s-%s" % (pre, rest)))
    return out


def _ids_in(text, prefix):
    """참조로 읽는 ID 의 정규형. 표기가 틀린 토큰도 참조로 세고, 표기 자체는 D2 가 잡는다."""
    return [canon for _, canon in id_tokens(text, prefix)]


def _bad_tokens(text, prefix=None):
    """정확한 형식이 아닌 ID 토큰의 원문 — D2 로 보고한다."""
    return [raw for raw, _ in id_tokens(text, prefix) if not ID_RX.match(raw)]


def flow_steps(d):
    """기본·예외 흐름의 번호 항목 {("기본"|"예외", 번호): 원문 줄}. 들여쓴 하위 줄은 항목이 아니다."""
    out = {}
    for kind, sec in (("기본", "기본 흐름"), ("예외", "예외 흐름")):
        for line in d.by.get(sec, []):
            m = FLOW_STEP_RX.match(line) if line and not line.startswith((" ", "\t")) else None
            if m:
                out[(kind, int(m.group(1)))] = m.group(2)
    return out


def scr_decisions(judge, d):
    """화면에 넘기는 UI 결정 — 행마다 승인 확인(`확인됨`·`근거 기록 없음`·`미결정`)을 판정기의 계산으로 붙인다 (스펙 0131)."""
    records = judge.ui_records(d) or {}
    out = []
    for x in judge.ui_decisions(d) or []:
        y = {k: v for k, v in x.items() if not k.startswith("_")}
        y["승인 확인"] = judge.ui_approval(x, records)
        out.append(y)
    return out


def flow_drawn(d):
    """흐름 그림을 그리는가 — 단순한 흐름(기본 3단계 이하, 단계를 가리키는 예외 없음)은 그림이 없다 (스펙 0108 §2.2)."""
    steps = flow_steps(d)
    basic = [k for k in steps if k[0] == "기본"]
    return len(basic) >= 4 or any(k[0] == "예외" and re.search(r"\d+\s*단계", steps[k]) for k in steps)


def flow_summary_rows(d):
    """흐름 요약 (머리 행, [{ref, label, cond, result, kind, at}]). 표가 아니면 (None, [])."""
    rows = [r for r in _rows(d.by.get("흐름 요약", [])) if not all(re.fullmatch(r":?-+:?", c) for c in r)]
    if not rows or rows[0] not in (FLOW_SUMMARY_HEADER, FLOW_SUMMARY_FULL, FLOW_SUMMARY_STD):
        return (rows[0] if rows else None), []
    out = []
    for row in rows[1:]:
        row = row + [""] * (len(FLOW_SUMMARY_STD) - len(row))
        out.append(dict(zip(("ref", "label", "cond", "result", "kind", "at", "cls", "stage"), [c.strip() for c in row])))
    return rows[0], out


def flow_labels(d):
    """흐름 요약의 짧은 이름 {"기본 1": 이름}. 절이 없거나 표가 아니면 빈 dict 다."""
    out = {}
    for row in flow_summary_rows(d)[1]:
        m = FLOW_REF_RX.match(row["ref"])
        if m and row["label"]:
            out["%s %d" % (m.group(1), int(m.group(2)))] = row["label"]
    return out


def flow_detail(d):
    """확장 표의 행 {"기본 1"|"예외 2": {cond, result, kind, at, cls, stage}}. 확장 표가 아니면 빈 dict 다 (스펙 0112 · 0130).
    cls 는 `처리`(빈 칸)·`외부`·`정책` 이고, stage 는 묶을 업무 단계 이름이다."""
    head, rows = flow_summary_rows(d)
    if head not in (FLOW_SUMMARY_FULL, FLOW_SUMMARY_STD):
        return {}
    out = {}
    for row in rows:
        m = FLOW_REF_RX.match(row["ref"])
        at = FLOW_AT_RX.match(row["at"])
        if m:
            out["%s %d" % (m.group(1), int(m.group(2)))] = {"cond": row["cond"], "result": row["result"],
                                                            "kind": row["kind"], "at": int(at.group(1)) if at else None,
                                                            "cls": row["cls"] or "처리", "stage": row["stage"]}
    return out


def policy_sources(d):
    """정책의 원본 위치 {("규칙"|"예외"|"수치"|"전이", 번호): 원문 줄}. 수치·전이는 표의 데이터 행 순서다."""
    out = {}
    for kind in ("규칙", "예외"):
        for line in d.by.get(LIMIT_SOURCES[kind], []):
            m = FLOW_STEP_RX.match(line) if line and not line.startswith((" ", "\t")) else None
            if m:
                out[(kind, int(m.group(1)))] = m.group(2)
    for kind in ("수치", "전이"):
        rows = [r for r in _rows(d.by.get(LIMIT_SOURCES[kind], [])) if not all(re.fullmatch(r":?-+:?", c) for c in r)]
        for i, r in enumerate(rows[1:], 1):
            out[(kind, i)] = " ".join(r)
    return out


def screen_none(d):
    """기능 정의서 `## 화면` 의 `없음: 이유` 의 이유. 없으면 ""."""
    for line in _norm_lines(d.by.get("화면", [])):
        m = re.match(r"^없음\s*[:：]\s*(.+)$", line.strip())
        if m:
            return m.group(1).strip()
    return ""


def fn_sources(d):
    """기능 정의서의 원본 위치 {(종류, 번호): 원문}. 권한·진입·결과는 번호가 0 이고 절 전체다."""
    out = {}
    for kind, sec in (("기본", "기본 흐름"), ("예외", "예외 흐름")):
        for line in d.by.get(sec, []):
            m = FLOW_STEP_RX.match(line) if line and not line.startswith((" ", "\t")) else None
            if m:
                out[(kind, int(m.group(1)))] = m.group(2)
    for kind, sec in (("검증", "입력 검증 규칙"), ("입력", "입력 항목")):
        rows = [r for r in _rows(d.by.get(sec, [])) if not all(re.fullmatch(r":?-+:?", c) for c in r)]
        for i, r in enumerate(rows[1:], 1):
            out[(kind, i)] = " ".join(r)
    done = [l.strip()[2:] for l in _norm_lines(d.by.get("완료 조건", [])) if l.strip().startswith(("- ", "* "))]
    for i, line in enumerate(done, 1):
        out[("완료", i)] = line
    for kind, sec in (("권한", "사용자와 권한"), ("진입", "진입 조건"), ("결과", "처리 결과"), ("출력", "출력 항목")):
        body = _norm_lines(d.by.get(sec, []))
        if body and not _is_none(body):
            out[(kind, 0)] = " ".join(body)
    return out


def key_limit_rows(d):
    """핵심 제한 행 [{group, item, text, refs: [(정책 ID|"", 종류, 번호)], qs, bad}]. 표 머리가 다르면 None."""
    if "핵심 제한" not in d.by:
        return []
    rows = [r for r in _rows(d.by["핵심 제한"]) if not all(re.fullmatch(r":?-+:?", c) for c in r)]
    if not rows or rows[0] not in KEY_LIMITS_HEADERS:
        return None
    grouped = len(rows[0]) == 4
    out = []
    for r in rows[1:]:
        r = r + [""] * (len(rows[0]) - len(r))
        group, item, text, ev = (r[0], r[1], r[2], r[3]) if grouped else ("", r[0], r[1], r[2])
        refs, qs, bad = [], [], []
        for tok in [x.strip() for x in re.split(r"[,·]", ev) if x.strip()]:
            m = KEY_REF_RX.match(tok)
            if m and m.group(1):
                refs.append((m.group(1), m.group(2), int(m.group(3))))
            elif m and m.group(4):
                refs.append(("", m.group(4), int(m.group(5))))
            elif m:
                refs.append(("", m.group(6), 0))
            elif re.fullmatch(r"Q-\d{2,3}", tok):
                qs.append(tok)
            else:
                bad.append(tok)
        out.append({"group": group.replace("**", "").strip(), "item": item.replace("**", "").strip(),
                    "text": text.strip(), "refs": refs, "qs": qs, "bad": bad})
    return out


def _blocks(lines):
    """절 본문의 덩어리 [("p"|"table"|"list", [줄])]. 빈 줄과 종류가 바뀌는 곳에서 나눈다."""
    out = []
    for line in list(lines) + [""]:
        s = line.strip()
        kind = None if not s else "table" if s.startswith("|") else "list" if s.startswith(("- ", "* ")) or FLOW_STEP_RX.match(s) else "p"
        if kind is None:
            out.append(None)
            continue
        if out and out[-1] and out[-1][0] == kind:
            out[-1][1].append(line)
        else:
            out.append((kind, [line]))
    return [b for b in out if b]


def style_hits(d):
    """문장 규칙 패턴 [(이름, [찾은 글자])]. 메모·요구사항 정의서의 확인 항목 표·따옴표와 백틱 안은 보지 않는다."""
    lines = [l for name, body in d.sections if name not in (MEMO, "확인 필요 항목") for l in body]
    text = STYLE_QUOTE_RX.sub(" ", "\n".join(lines))
    out = []
    commas = [m.group(1) for m in STYLE_COMMA_RX.finditer(text) if m.group(1) not in STYLE_NOUNS]
    if commas:
        out.append(("연결어미 뒤 쉼표", commas))
    for name, rx in STYLE_RULES:
        found = [m.group(0).strip() for m in rx.finditer(text)]
        if found:
            out.append((name, found))
    return out


def count_mismatches(d):
    """문단이 말한 개수와 바로 앞·뒤 표의 데이터 행 수가 다른 곳 [{section, said, where, rows}].
    `위` 가 붙으면 앞 표, 아니면 뒤 표와 비긴다. 판정기 주의와 화면의 원문 검토 사항이 함께 쓴다."""
    out = []
    for sec in ("배경과 목표", "사용자"):
        blocks = _blocks(d.by.get(sec, []))
        for i, (kind, lines) in enumerate(blocks):
            if kind != "p":
                continue
            text = " ".join(l.strip() for l in lines)
            for m in COUNT_RX.finditer(text):
                said = int(m.group(1)) if m.group(1).isdigit() else COUNT_WORDS[m.group(1)]
                before = text[max(0, m.start() - 4):m.start() + 1]
                j = i - 1 if "위" in before else i + 1
                if not (0 <= j < len(blocks)) or blocks[j][0] != "table":
                    continue
                rows = [r for r in _rows(blocks[j][1]) if not all(re.fullmatch(r":?-+:?", c) for c in r)]
                if len(rows) - 1 != said:
                    out.append({"section": sec, "said": m.group(0).strip(), "where": "앞" if j < i else "뒤",
                                "rows": len(rows) - 1})
    return out


def limit_rows(d):
    """주요 제한 행 [{item, text, refs, qs, bad}]. 표 머리가 다르면 None, 절이 없으면 []."""
    if "주요 제한" not in d.by:
        return []
    rows = [r for r in _rows(d.by["주요 제한"]) if not all(re.fullmatch(r":?-+:?", c) for c in r)]
    if not rows or rows[0] != LIMITS_HEADER:
        return None
    out = []
    for r in rows[1:]:
        r = r + [""] * (3 - len(r))
        refs, qs, bad = [], [], []
        for tok in [x.strip() for x in re.split(r"[,·]", r[2]) if x.strip()]:
            m = LIMIT_REF_RX.match(tok)
            if m:
                refs.append((m.group(1), int(m.group(2))))
            elif re.fullmatch(r"Q-\d{2,3}", tok):
                qs.append(tok)
            else:
                bad.append(tok)
        out.append({"item": r[0].replace("**", "").strip(), "text": r[1].strip(), "refs": refs, "qs": qs, "bad": bad})
    return out


def _rows(lines):
    """본문 줄의 표 행 [칸 목록] — Doc.table 과 같은 읽기(빈 마지막 칸을 지킨다)."""
    return [[c.strip() for c in l[1:-1].split("|")] if l.endswith("|") else _cells(l)
            for l in _norm_lines(lines) if l.startswith("|")]


def _req_mentions(text):
    """본문이 언급한 요구사항 ID. `REQ-001~REQ-009` 같은 범위 표기는 펼친다."""
    out = []
    for a, b in re.findall(r"REQ-(\d{3})\s*[~～]\s*REQ-(\d{3})", text):
        out += ["REQ-%03d" % n for n in range(int(a), int(b) + 1)]
    return out + re.findall(r"REQ-\d{3}", text)


def _basis_text(lines):
    """근거 요구 값. 목록 표시(`- `)를 걷어 머리표 한 칸과 같은 모양으로 비교한다 (H4 와 같은 읽기)."""
    return _ws(" ".join(l[2:] if l.startswith("- ") else l for l in lines))


def parse_approvals(text):
    """승인 대장의 첫 표 — (행 [(줄 번호, 칸)], 형식 결함 [문구]). 표 밖 문단은 판정하지 않는다."""
    lines = _norm_text(text).split("\n")
    rows, defects, in_table, seen_header, fence = [], [], False, False, False
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if FENCE.match(line):
            fence = not fence
            in_table = False
            continue
        if fence:
            continue   # 코드 블록 안의 예시 표는 대장이 아니다
        if s.startswith("|"):
            if not in_table and seen_header:
                break   # 첫 표가 끝난 뒤의 다른 표는 대장이 아니다
            in_table = True
            if not seen_header:
                seen_header = True
                if _cells(s) != APPROVAL_HEADER:
                    defects.append("%d행: 머리 행이 `| %s |` 가 아니다" % (i, " | ".join(APPROVAL_HEADER)))
                continue
            if SEP_ROW.match(s):
                continue
            rows.append((i, _cells(s)))
        elif in_table:
            in_table = False
    return rows, defects


def approval_row_defects(rows):
    """행 하나하나의 형식 결함 (ADR 0086 결정 6) — [(줄, ID 또는 "", 문구)]."""
    out, seen = [], {}
    for i, c in rows:
        if len(c) != 4:
            out.append((i, c[0] if c else "", "칸이 %d개다 — ID·승인 지문·승인자·승인일 네 칸이다" % len(c)))
            continue
        rid, fp, who, day = c
        if not ID_RX.match(rid):
            out.append((i, rid, "ID 형식이 아니다 (FN-001·POL-001·REQ-001)"))
        if not FP_RX.match(fp):
            out.append((i, rid, "승인 지문이 소문자 16진수 64자가 아니다"))
        if not who:
            out.append((i, rid, "승인자가 비었다"))
        if not DATE_RX.match(day):
            out.append((i, rid, "승인일이 YYYY-MM-DD 가 아니다"))
        if rid in seen:
            out.append((i, rid, "같은 ID 의 행이 %d행에도 있다 — 한 ID 에 행은 하나다" % seen[rid]))
        seen.setdefault(rid, i)
    return out


# ── 문서 묶음 ────────────────────────────────────────────────────────────

class Doc:
    def __init__(self, path, rel, kind):
        self.path, self.rel, self.kind = path, rel, kind     # kind: FN | POL
        self.title, self.header, self.sections = parse_doc(path.read_text(encoding="utf-8-sig"))
        self.id = (self.title or "").split(" ", 1)[0]
        self.name = (self.title or "").split(" ", 1)[1].strip() if " " in (self.title or "") else ""
        self.by = {}
        for name, body in self.sections:
            self.by.setdefault(name, body)

    @property
    def expected(self):
        return SECTIONS.get(self.kind, [])

    @property
    def normative(self):
        return NORMATIVE.get(self.kind, [])

    def value(self, sec):
        return _ws(" ".join(_norm_lines(self.by.get(sec, []))))

    def first(self, sec):
        """닫힌 값 칸의 값 — 절의 첫 줄(목록 표시 제외). 근거는 다음 줄부터 쓴다."""
        lines = _norm_lines(self.by.get(sec, []))
        return lines[0][2:].strip() if lines and lines[0].startswith("- ") else (lines[0] if lines else "")

    def table(self, sec):
        """절 안의 표 [칸 목록] — 첫 행이 머리 행이다. 표 밖 줄은 버린다.

        정규화된 행(`|a|b||`)의 양끝 `|` 를 하나씩만 걷는다. strip("|") 은 빈 마지막 칸의 `|` 까지 걷어
        칸이 하나 준다 — 답이 빈 확인 항목 행이 그렇다 (스펙 0098)."""
        return [[c.strip() for c in l[1:-1].split("|")] if l.endswith("|") else _cells(l)
                for l in _norm_lines(self.by.get(sec, [])) if l.startswith("|")]

    def target(self):
        """기술 검토서의 대상 기능 ID (정규형). 토큰이 하나가 아니면 ""."""
        toks = id_tokens(_body_text(self.by.get("대상 기능 ID", [])))
        return toks[0][1] if len(toks) == 1 else ""

    def reviewed_fps(self):
        """기술 검토서의 검토 대상 지문 {ID: 지문}. 같은 ID 가 두 번이면 앞의 행이다."""
        rows = self.table("검토 대상 지문")
        out = {}
        for c in rows[1:]:
            if len(c) == 2:
                out.setdefault(c[0], c[1])
        return out

    @property
    def state(self):
        return self.value("상태")

    @property
    def fp(self):
        return fingerprint(self.sections, self.normative)

    def unresolved_marks(self):
        """규범 절에 남은 표시 [(절, 표시, 줄)]. 한 줄에 두 표시가 있으면 두 항목이다. `## 메모` 는 세지 않는다.

        인계 판정(H3·H6)·지문 경고·렌더의 개수가 모두 이 목록을 본다 (ADR 0087 결정 5)."""
        out = []
        for sec in self.normative:
            for line in _norm_lines(self.by.get(sec, [])):
                out += [(sec, m, line) for m in (HYPOTHESIS, UNDECIDED) if m in line]
                out += [(sec, TBD_TAGS[m.group(1).strip()], line) for m in TBD_TAG_RX.finditer(line)
                        if m.group(1).strip() in TBD_TAGS]
        return out

    def unknown_tbd_tags(self):
        """규범 절의 `[미결정: …]` 중 분류가 설계·운영·확인 항목 번호 밖인 것 [(절, 표시)]."""
        return [(sec, m.group(0)) for sec in self.normative for line in _norm_lines(self.by.get(sec, []))
                for m in TBD_TAG_RX.finditer(line)
                if m.group(1).strip() not in TBD_TAGS and not re.fullmatch(r"Q-\d{2,3}", m.group(1).strip())]

    def unresolved_kinds(self, order=(HYPOTHESIS, UNDECIDED)):
        """남은 표시의 종류를 보고 문구의 순서대로."""
        have = {m for _, m, _ in self.unresolved_marks()}
        return [m for m in order if m in have]

    def policy_refs(self):
        body = self.by.get("참조 정책 ID", [])
        return [] if _is_none(body) else _ids_in(_body_text(body), "POL")

    def req_refs(self):
        return _ids_in(_body_text(self.by.get("근거 요구", [])), "REQ")

    def screen_refs(self, key):
        """화면 정의서 머리표의 관련 기능·정책 ID. `없음` 이면 빈 목록이다."""
        v = (self.header or {}).get(key, "")
        return [] if v.strip() in ("", "없음", "-") else re.findall(r"(?:FN|POL)-\d{3}", v)


def load_docs(plan):
    docs = []
    for sub in dict.fromkeys(KIND_DIR.values()):
        d = plan / sub
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*.md")):
            if f.name.lower() == "readme.md":
                continue
            kind = next((k for k, v in KIND_DIR.items() if v == sub), "")
            doc = Doc(f, f.relative_to(plan.parent.parent).as_posix(), kind)
            if sub == KIND_DIR["TR"]:
                # 한 디렉토리에 두 종류가 산다 — 종류는 제목의 ID 접두어가 정한다
                doc.kind = next((k for k in REVIEW_KINDS if doc.id.startswith(k + "-")), UNKNOWN_REVIEW)
            elif sub == KIND_DIR["SCR"] and doc.id.startswith("MAP-"):
                doc.kind = "MAP"
            docs.append(doc)
    return docs


# ── git ─────────────────────────────────────────────────────────────────

def head_approvals(root):
    """HEAD 커밋의 승인 대장 본문. (본문 또는 "" , 판정 가능 여부, 사유).

    git 이 없거나 HEAD 가 없으면 판정할 수 없다 — 인계 검증은 미실행이다 (ADR 0011).
    HEAD 에 대장 파일이 없는 것은 "승인된 문서가 없다" 이고 판정 가능하다.
    """
    def g(*a):
        try:
            return subprocess.run(["git"] + list(a), cwd=str(root), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
        except OSError:
            return None
    r = g("rev-parse", "--verify", "-q", "HEAD")
    if r is None:
        return "", False, "git 이 없다"
    if r.returncode != 0:
        return "", False, "git HEAD 가 없다 (저장소가 아니거나 커밋이 없다)"
    r = g("show", "HEAD:./%s/%s" % (PLAN_DIR, APPROVALS))
    if r is None or r.returncode != 0:
        return "", True, "HEAD 에 승인 대장이 없다"
    return r.stdout.lstrip("\ufeff"), True, ""


def head_case_variants(root):
    """HEAD 트리에서 `docs/planning/` 아래 이름이 대소문자만 다른 승인 대장 경로.

    git 경로는 대소문자를 가린다. Windows 에서 `Approvals.md` 로 커밋하면 정확한 경로로는 대장이 없어
    승인이 조용히 0건이 된다. 그래서 따로 찾아 D5 로 알린다.
    """
    try:
        r = subprocess.run(["git", "ls-tree", "-r", "--name-only", "HEAD", "--", PLAN_DIR + "/"], cwd=str(root),
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return []
    want = "%s/%s" % (PLAN_DIR, APPROVALS)
    if r.returncode != 0:
        return []
    return [n for n in r.stdout.splitlines() if n.lower() == want.lower() and n != want]


# ── 판정 ────────────────────────────────────────────────────────────────

class Judge:
    def __init__(self, root):
        self.root = root
        self.plan = root / PLAN_DIR
        self.docs = load_docs(self.plan)
        self.by_id = {}
        for d in self.docs:
            self.by_id.setdefault(d.id, d)
        self.fails, self.notes = [], []     # (조건, ID, 경로, 문구)
        self.map_auto_valid = {}     # 화면 구조 ID → 근거가 유효한 자동 이동 {ids, pairs}. 생성기가 같은 결과를 쓴다 (스펙 0138)
        self.new_system = declared_new_system(root)
        wt = self.plan / APPROVALS
        self.wt_text = wt.read_text(encoding="utf-8-sig") if wt.is_file() else None
        self.head_text, self.head_ok, self.head_why = head_approvals(root)
        self.approved = {}                   # ID → 승인 지문 (HEAD 의 형식 맞는 행만)
        if self.head_ok and self.head_text:
            rows, hdr = parse_approvals(self.head_text)
            bad = {i for i, _, _ in approval_row_defects(rows)}
            for msg in hdr:
                self.note("승인", "", "HEAD:%s/%s" % (PLAN_DIR, APPROVALS), msg + " — HEAD 의 대장을 승인으로 세지 않는다")
            if not hdr:
                for i, c in rows:
                    if i in bad:
                        self.note("승인", c[0] if c else "", "HEAD:%s/%s" % (PLAN_DIR, APPROVALS),
                                  "%d행은 형식이 틀려 승인으로 세지 않는다" % i)
                        continue
                    self.approved.setdefault(c[0], c[1])
        self.case_variants = head_case_variants(root) if self.head_ok else []
        if self.head_ok and _norm_text(self.wt_text or "") != _norm_text(self.head_text or ""):
            self.note("승인", "", "%s/%s" % (PLAN_DIR, APPROVALS),
                      "커밋되지 않은 승인 대장 변경이 있다 — HEAD 의 대장만 승인으로 센다 (사람이 검토해 커밋해야 승인이다)")

    def fail(self, cond, did, rel, msg):
        self.fails.append((cond, did, rel, msg))

    def note(self, cond, did, rel, msg):
        self.notes.append((cond, did, rel, msg))

    def status(self, d):
        """계산 상태 (스펙 0088 §2.4) — 초안·검토 중·폐기·승인·재검토 필요."""
        st = d.state
        if st == "폐기":
            return st
        rec = self.approved.get(d.id)
        if rec is None:
            return st
        if st == "검토 중" and rec == d.fp:
            return APPROVED
        return REREVIEW

    # 문서 검증 D1~D12
    def check_docs(self):
        seen = {}
        self.req_index = self._req_index()
        self.q_index = self._q_index()
        for d in self.docs:
            id_rx = (REVIEW_ID_RX if d.kind in REVIEW_KINDS else RQD_ID_RX if d.kind == "RQD"
                     else SCR_ID_RX if d.kind == "SCR" else MAP_ID_RX if d.kind == "MAP"
                     else GLS_ID_RX if d.kind == "GLS" else ID_RX)
            # D2 — ID 형식·위치·중복
            if not d.title:
                self.fail("D2", "", d.rel, "제목 줄(`# {ID} {이름}`)이 없다")
            elif d.kind == UNKNOWN_REVIEW:
                self.fail("D2", d.id, d.rel, "제목의 ID 형식이 틀렸다 — reviews 디렉토리는 PRE-001·TR-001 형식이다")
            elif not id_rx.match(d.id) or not d.id.startswith(d.kind + "-"):
                self.fail("D2", d.id, d.rel, "제목의 ID 형식이 틀렸다 — %s 디렉토리는 %s-001 형식이다"
                          % (KIND_DIR[d.kind], d.kind))
            if d.id and d.id in seen:
                self.fail("D2", d.id, d.rel, "같은 ID 가 %s 에도 있다" % seen[d.id])
            if d.id:
                seen.setdefault(d.id, d.rel)
            if d.kind == UNKNOWN_REVIEW:
                continue
            sec_id = d.value(d.expected[0])
            if sec_id and not id_rx.match(sec_id):
                self.fail("D2", d.id, d.rel, "`## %s` 절의 ID 형식이 틀렸다: %s" % (d.expected[0], sec_id))
            # D1 — 절 존재·순서·빈 절
            names = [n for n, _ in d.sections]
            core = names[:-1] if names and names[-1] == MEMO else names
            optional = OPTIONAL_SECTIONS.get(d.kind, ())
            want = [n for n in d.expected if n in names or n not in optional]
            for n in optional:
                if n not in names and n not in QUIET_OPTIONAL and (n != "흐름 요약" or flow_drawn(d)):
                    # 요구사항 정의서의 표현 계층이 없는 것은 요구 내용의 검증(D11)과 상관이 없다 (스펙 0111 §2.2)
                    self.note(PRESENTATION if d.kind == "RQD" else "양식", d.id, d.rel,
                              "`## %s` 절이 없다 — %s" % (n, OPTIONAL_NOTES[n]))
            if core != want:
                missing = [n for n in want if n not in names]
                extra = [n for n in core if n not in d.expected]
                why = []
                if missing:
                    why.append("없는 절: " + ", ".join(missing))
                if extra:
                    why.append("양식에 없는 절: " + ", ".join(extra))
                if not why:
                    why.append("절 순서가 양식과 다르다")
                self.fail("D1", d.id, d.rel, " · ".join(why))
            for n in d.expected:
                if n in d.by and not _norm_lines(d.by[n]):
                    self.fail("D1", d.id, d.rel, "`## %s` 절이 비었다 — 해당이 없으면 `없음` 을 쓴다" % n)
            for sec, tag in d.unknown_tbd_tags():
                self.fail("D1", d.id, d.rel, "`## %s` 의 %s 는 알 수 없는 미결정 분류다 — `[미결정]`(출시 전 결정)·"
                          "`[미결정: 설계]`·`[미결정: 운영]` 중 하나를 쓴다" % (sec, tag))
            # D4 — 상태 값
            if "상태" in d.by and d.state not in (SCR_WRITTEN_STATES if d.kind in ("SCR", "MAP") else WRITTEN_STATES):
                extra = " (승인은 문서에 쓰지 않는다 — 승인 대장으로 판정기가 계산한다)" if d.state == APPROVED else ""
                self.fail("D4", d.id, d.rel, "상태가 `%s` 다 — 초안·검토 중·폐기 중 하나다%s" % (d.state, extra))
            # D2·D3 — 참조 ID
            if d.kind == "FN":
                ref_text = _body_text(d.by.get("참조 정책 ID", []))
                for raw, canon in id_tokens(ref_text):
                    if not ID_RX.match(raw) or not canon.startswith("POL-"):
                        self.fail("D2", d.id, d.rel, "참조 정책 ID 의 형식이 틀렸다: %s" % raw)
                for raw in _bad_tokens(_body_text(d.by.get("근거 요구", [])), "REQ"):
                    self.fail("D2", d.id, d.rel, "근거 요구의 요구사항 ID 형식이 틀렸다: %s" % raw)
            for k in ("ID", "참조 정책 ID", "근거 요구", "대상 기능 ID"):
                for raw in _bad_tokens((d.header or {}).get(k, "")):
                    self.fail("D2", d.id, d.rel, "머리표 `%s` 칸의 ID 형식이 틀렸다: %s" % (k, raw))
            for p in d.policy_refs() if d.kind == "FN" else []:
                if ID_RX.match(p) and p not in self.by_id:
                    self.fail("D3", d.id, d.rel, "참조한 정책 %s 의 정책서가 없다" % p)
            # 본문이 따르는 정책이 참조 목록에 없으면 그 정책이 바뀌어도 기술 검토가 낡지 않는다(H7) — 스펙 0099
            if d.kind == "FN" and "참조 정책 ID" in d.by:
                listed = set(d.policy_refs())
                body = _body_text([l for n, b in d.sections if n != "참조 정책 ID" for l in b])
                for p in dict.fromkeys(_ids_in(body, "POL")):
                    if ID_RX.match(p) and p not in listed:
                        self.fail("D3", d.id, d.rel, "본문이 가리킨 정책 %s 가 참조 정책 ID 에 없다" % p)
            for r in dict.fromkeys(d.req_refs()) if d.kind == "FN" else []:
                if ID_RX.match(r) and r not in self.req_index:
                    self.fail("D3", d.id, d.rel, "근거 요구 %s 가 어느 요구사항 정의서에도 없다" % r)
            if d.kind in ("FN", "POL", "NFR") and self.q_index:
                for q in dict.fromkeys(Q_REF_RX.findall(_body_text([l for _, b in d.sections for l in b]))):
                    if q not in self.q_index:
                        self.fail("D3", d.id, d.rel, "가리킨 확인 항목 %s 가 어느 요구사항 정의서에도 없다" % q)
            if d.kind == "PRE":
                self._check_pre(d)
            elif d.kind == "TR":
                self._check_tr(d)
            elif d.kind == "NFR":
                self._check_nfr(d)
            elif d.kind == "RQD":
                self._check_rqd(d)
            elif d.kind == "SCR":
                self._check_scr(d)
            elif d.kind == "MAP":
                self._check_map(d)
            elif d.kind == "GLS":
                self._check_gls(d)
            if d.kind == "FN":
                self._check_flow_summary(d)
                self._check_area(d)
            if d.kind == "POL":
                self._check_limits(d)
            if d.kind == "FN":
                self._check_key_limits(d)
            if d.kind == "RQD":
                self._check_service_summary(d)
                self._check_counts(d)
            self._check_style(d)
            # D6 — 머리표 ↔ 절·제목
            self._check_header(d)
        self._check_review_targets()
        live = self.nfr_docs()
        if len(live) > 1:
            for d in live[1:]:
                self.fail("D8", d.id, d.rel, "폐기가 아닌 비기능 요구서가 %s 에도 있다 — 기획 저장소에 하나다" % live[0].rel)
        self._req_notes()
        self._check_screen_coverage()
        self._check_approvals()
        self._check_verifications()

    @staticmethod
    def req_heads(d):
        """요구사항 정의서의 요구사항 소절 [(REQ ID 또는 None, 제목 줄)]. 코드 블록 안의 `###` 은 소절이 아니다."""
        out = []
        for sec in REQ_SECTIONS:
            fence = False
            for line in d.by.get(sec, []):
                if FENCE.match(line):
                    fence = not fence
                    continue
                if not fence and REQ_HEAD_LIKE.match(line):
                    m = REQ_HEAD_RX.match(line.rstrip())
                    out.append((m.group(1) if m else None, line.strip()))
        return out

    @staticmethod
    def req_blocks(d):
        """요구사항 소절 [(REQ ID 또는 None, 절 이름, 본문 줄)]. 본문은 다음 `###`·`##` 앞까지다."""
        out = []
        for sec in REQ_SECTIONS:
            fence, cur = False, None
            for line in d.by.get(sec, []):
                if FENCE.match(line):
                    fence = not fence
                if not fence and line.startswith("###"):
                    cur = None
                    if REQ_HEAD_LIKE.match(line):
                        m = REQ_HEAD_RX.match(line.rstrip())
                        cur = (m.group(1) if m else None, sec, [])
                        out.append(cur)
                    continue
                if cur is not None:
                    cur[2].append(line)
        return out

    @staticmethod
    def req_field(lines, key):
        """소절 본문의 `- <key>:` 줄 값. 없으면 None."""
        for l in lines:
            s = l.strip()
            if s.startswith("- %s:" % key):
                return s[len(key) + 3:].strip()
        return None

    @staticmethod
    def req_criteria(lines):
        """`- 수용 기준:` 아래 번호 목록 항목. 같은 줄 값이 `없음` 이면 ["없음"]. 줄이 없으면 None."""
        out, on = None, False
        for l in lines:
            s = l.strip()
            if s.startswith("- 수용 기준:"):
                rest = s[len("- 수용 기준:"):].strip()
                out, on = ([rest] if rest else []), not rest
                continue
            if on:
                if re.match(r"^\d+\.\s", s):
                    out.append(s)
                elif s.startswith("- "):
                    on = False
        return out

    def _req_index(self):
        """요구사항 ID → 그것을 둔 정의서 경로 (먼저 나온 것). 근거 요구 실존(D3)과 중복(D9)이 함께 쓴다.
        출시 범위도 함께 모은다 — 범위 정합(D10)과 인계(H4)가 쓴다."""
        idx, self.req_scope = {}, {}
        for d in self.docs:
            if d.kind == "RQD":
                for rid, _, lines in self.req_blocks(d):
                    if rid:
                        idx.setdefault(rid, d.rel)
                        self.req_scope.setdefault(rid, self.req_field(lines, "출시 범위") or "")
        return idx

    def _q_index(self):
        """확인 항목 ID → 그것을 둔 정의서 경로. 정의서가 없으면 비어 있고, 그때는 확인 항목 참조를 보지 않는다."""
        idx = {}
        for d in self.docs:
            rows = d.table("확인 필요 항목") if d.kind == "RQD" else []
            if rows and rows[0] == Q_TABLE:
                for c in rows[1:]:
                    if c and Q_ID_RX.match(c[0]):
                        idx.setdefault(c[0], d.rel)
        return idx

    def _check_req_fields(self, d):
        """요구사항 소절의 필드(D9)와 문서 안의 정합(D10) — 근거·출시 범위·분류·수용 기준 (ADR 0093)."""
        answers = {c[0]: c[3] for c in d.table("확인 필요 항목")[1:] if len(c) == len(Q_TABLE)}
        for rid, sec, lines in self.req_blocks(d):
            if rid is None:
                continue
            basis = self.req_field(lines, "근거")
            parts = [p.strip() for p in re.split(r"[,·]", basis or "") if p.strip()]
            if basis is None or not parts or any(not BASIS_RX.match(p) for p in parts):
                self.fail("D9", d.id, d.rel, "%s 의 `- 근거:` 가 없거나 값이 원문 <번호>·답변 Q-01·도출 REQ-001·제안 밖이다: %s"
                          % (rid, basis or "(없다)"))
            scope = self.req_field(lines, "출시 범위")
            if scope is None or not (scope in SCOPES or SCOPE_TBD_RX.match(scope)):
                self.fail("D9", d.id, d.rel, "%s 의 `- 출시 범위:` 가 없거나 값이 MVP·후속·제외·[미결정: Q-01] 밖이다: %s"
                          % (rid, scope or "(없다)"))
            if sec == REQ_SECTIONS[1] and not self.req_field(lines, "분류"):
                self.fail("D9", d.id, d.rel, "비기능 요구사항 %s 에 `- 분류:` 가 없다" % rid)
            crit = self.req_criteria(lines)
            if crit is None or not crit or (crit == ["없음"] and scope != "제외"):
                self.fail("D9", d.id, d.rel, "%s 의 `- 수용 기준:` 에 번호 목록이 없다 (출시 범위가 제외면 `없음`)" % rid)
            # D10 — MVP 가 후속·제외를 기대고 있으면 첫 출시를 판정할 수 없다
            if scope == "MVP":
                body = "\n".join(l for l in lines if not l.strip().startswith("- 근거:"))
                for other in sorted(set(_req_mentions(body)) - {rid}):
                    osc = self.req_scope.get(other, "")
                    if osc in ("후속", "제외"):
                        self.fail("D10", d.id, d.rel, "MVP 요구사항 %s 가 출시 범위가 %s 인 %s 를 언급한다 — 첫 출시의 수용 기준에서 뺀다"
                                  % (rid, osc, other))
                if parts and all(p == "제안" for p in parts):
                    self.fail("D10", d.id, d.rel, "%s 는 근거가 제안뿐인데 출시 범위가 MVP 다 — 요청자 확인(답변 Q-xx) 없이 확정하지 않는다" % rid)
        # D10 — 답이 온 질문을 본문이 아직 미결정으로 부른다. 표 형식이 틀리면 답을 읽을 수 없어 보지 않는다(D9 가 잡는다)
        qrows = d.table("확인 필요 항목")
        if not qrows or qrows[0] != Q_TABLE:
            return
        for sec, body in d.sections:
            if sec == "확인 필요 항목":
                continue
            for q in sorted(set(UNDECIDED_REF_RX.findall("\n".join(body)))):
                if q not in answers:
                    self.fail("D10", d.id, d.rel, "`## %s` 의 [미결정: %s] 가 가리키는 확인 항목이 없다" % (sec, q))
                elif answers[q].strip() and not answers[q].strip().startswith("보류:"):
                    self.fail("D10", d.id, d.rel, "`## %s` 가 답이 온 %s 를 아직 [미결정] 으로 적는다 — 답으로 본문을 고친다"
                              % (sec, q))

    def _check_rqd_shape(self, d):
        """요구사항 정의서 — 요구사항 소절 제목, 저장소 안의 요구사항 ID 중복, 확인 항목 표 (D9)."""
        mine = set()
        for rid, line in self.req_heads(d):
            if rid is None:
                self.fail("D9", d.id, d.rel, "요구사항 소절 제목이 `### REQ-001 <이름>` 형식이 아니다: %s" % line)
                continue
            if rid in mine or self.req_index.get(rid) != d.rel:
                self.fail("D9", d.id, d.rel, "요구사항 %s 가 %s 에도 있다 — 요구사항 ID 는 저장소에서 하나다"
                          % (rid, d.rel if rid in mine else self.req_index.get(rid)))
            mine.add(rid)
        sec = "확인 필요 항목"
        if sec not in d.by or not _norm_lines(d.by[sec]) or _is_none(d.by[sec]):
            return
        rows = d.table(sec)
        if not rows or rows[0] != Q_TABLE:
            self.fail("D9", d.id, d.rel, "`## %s` 절의 표 머리 행이 `| %s |` 가 아니다" % (sec, " | ".join(Q_TABLE)))
            return
        seen = set()
        for c in rows[1:]:
            if len(c) != len(Q_TABLE):
                self.fail("D9", d.id, d.rel, "`## %s` 절의 행 칸이 %d개다 — %d개다" % (sec, len(c), len(Q_TABLE)))
                continue
            if not Q_ID_RX.match(c[0]):
                self.fail("D9", d.id, d.rel, "확인 항목 ID 형식이 틀렸다 — Q-01 형식이다: %s" % c[0])
            elif c[0] in seen:
                self.fail("D9", d.id, d.rel, "확인 항목 %s 가 둘 이상이다" % c[0])
            seen.add(c[0])

    def _check_rqd(self, d):
        self._check_rqd_shape(d)
        self._check_req_fields(d)

    @staticmethod
    def verify_fp(d):
        """요구사항 정의서의 검증 지문 — `## 검증 결과`·`## 메모` 를 뺀 본문. 승인 지문이 아니다 (ADR 0094 결정 3)."""
        return fingerprint(d.sections, RQD_VERIFY)

    @staticmethod
    def verify_parts(d):
        """(요약 표 행, 발견 목록 표 행 또는 None, 발견 목록이 `없음` 인가). 발견 목록 소절이 없으면 행이 None 이다."""
        body = d.by.get(VERIFY_SECTION, [])
        cut = next((i for i, l in enumerate(body) if l.strip() == FINDINGS_HEAD), None)
        head, tail = (body, None) if cut is None else (body[:cut], body[cut + 1:])
        return _rows(head), (None if tail is None else _rows(tail)), (tail is not None and _is_none(tail))

    @classmethod
    def verify_summary(cls, d):
        """요약 표 {항목: 내용}. 머리 행이나 항목 목록이 양식과 다르면 None."""
        rows, _, _ = cls.verify_parts(d)
        if not rows or rows[0] != ["항목", "내용"] or [c[0] for c in rows[1:]] != VERIFY_ROWS \
                or any(len(c) != 2 for c in rows[1:]):
            return None
        return {c[0]: c[1] for c in rows[1:]}

    def _check_verifications(self):
        """D11 — 검증 결과가 지금 문서를 본 것인지, 판정기 자신의 결과와 모순되지 않는지 (ADR 0094 결정 4).

        다른 판정이 다 끝난 뒤에 돈다 — 이 정의서에 난 FAIL·주의를 보고 검증 결과의 값과 대조한다."""
        for d in self.docs:
            if d.kind != "RQD" or VERIFY_SECTION not in d.by:
                continue
            s = self.verify_summary(d)
            if s is None:
                self.fail("D11", d.id, d.rel, "`## 검증 결과` 의 첫 표가 `| 항목 | 내용 |` 과 %s 행이 아니다" % "·".join(VERIFY_ROWS))
                continue
            verdict = s["검증 결과"]
            if verdict not in VERIFY_VERDICTS:
                self.fail("D11", d.id, d.rel, "검증 결과가 `%s` 다 — 통과·조건부·차단 중 하나다" % verdict)
            m = VERIFY_TARGET_RX.match(s["검증 대상"])
            if not m or m.group(1) != d.id:
                self.fail("D11", d.id, d.rel, "검증 대상이 `%s (지문 <앞 12자>)` 형식이 아니다: %s" % (d.id, s["검증 대상"]))
            elif not self.verify_fp(d).startswith(m.group(2)):
                self.fail("D11", d.id, d.rel, "검증한 뒤에 정의서가 바뀌었다 (적힌 %s, 지금 %s) — 다시 검증한다"
                          % (m.group(2), self.verify_fp(d)[:12]))
            c = VERIFY_COUNT_RX.match(s["요구사항 수"])
            blocks = [(rid, sec) for rid, sec, _ in self.req_blocks(d) if rid]
            have = (sum(1 for _, sec in blocks if sec == REQ_SECTIONS[0]), sum(1 for _, sec in blocks if sec == REQ_SECTIONS[1]))
            if not c:
                self.fail("D11", d.id, d.rel, "요구사항 수가 `기능 <수> / 비기능 <수>` 형식이 아니다: %s" % s["요구사항 수"])
            elif (int(c.group(1)), int(c.group(2))) != have:
                self.fail("D11", d.id, d.rel, "요구사항 수가 %s 인데 지금 정의서는 기능 %d / 비기능 %d 다 — 검증 결과가 낡았다"
                          % (s["요구사항 수"], have[0], have[1]))
            _, finds, none = self.verify_parts(d)
            asks = 0
            if finds is None:
                self.fail("D11", d.id, d.rel, "`## 검증 결과` 에 `%s` 소절이 없다 — 발견이 없으면 `없음` 을 쓴다" % FINDINGS_HEAD)
            elif not none:
                if not finds or finds[0] != FINDING_TABLE:
                    self.fail("D11", d.id, d.rel, "발견 목록의 표 머리 행이 `| %s |` 가 아니다" % " | ".join(FINDING_TABLE))
                else:
                    seen = set()
                    for row in finds[1:]:
                        if len(row) != len(FINDING_TABLE):
                            self.fail("D11", d.id, d.rel, "발견 목록의 행 칸이 %d개다 — %d개다" % (len(row), len(FINDING_TABLE)))
                            continue
                        bad = [what for what, ok in (
                            ("번호", FINDING_ID_RX.match(row[0]) and row[0] not in seen), ("종류", row[1] in FINDING_KINDS),
                            ("판정 방식", FINDING_METHOD_RX.match(row[6])), ("처리", FINDING_ACTION_RX.match(row[7]))) if not ok]
                        if bad:
                            self.fail("D11", d.id, d.rel, "발견 %s 의 %s 값이 틀렸다" % (row[0], "·".join(bad)))
                        seen.add(row[0])
                        act = FINDING_ACTION_RX.match(row[7])
                        asks += bool(act) and act.group(1) == "사용자 확인"
                        qs = set(re.findall(r"Q-\d{2,3}", (act and act.group(2)) or "")) - set(self.open_questions(d, every=True))
                        if qs:
                            self.fail("D11", d.id, d.rel, "발견 %s 의 처리가 가리킨 확인 항목 %s 가 이 정의서에 없다"
                                      % (row[0], ", ".join(sorted(qs))))
            # 검증 결과가 판정기 결과보다 좋게 적히지 않는다 — 검증하지 못한 것을 통과로 보고하지 않는다
            others = [f for f in self.fails if f[2] == d.rel and f[0] != "D11"]
            mine = [n for n in self.notes if n[2] == d.rel and n[0] not in (PRESENTATION, STYLE)]
            if others and verdict != "차단":
                self.fail("D11", d.id, d.rel, "판정기가 이 정의서에 FAIL %d건(%s)을 냈는데 검증 결과가 `%s` 다 — `차단` 이다"
                          % (len(others), "·".join(sorted({f[0] for f in others})), verdict))
            elif verdict == "통과" and (mine or asks):
                self.fail("D11", d.id, d.rel, "주의 %d건·사용자 확인 발견 %d건이 있는데 검증 결과가 `통과` 다 — `조건부` 다"
                          % (len(mine), asks))

    def rqd_verdict(self, rid):
        """요구사항 ID 가 든 정의서의 검증 결과 값 또는 ""."""
        rel = (getattr(self, "req_index", None) or self._req_index()).get(rid)
        d = next((x for x in self.docs if x.rel == rel), None)
        s = self.verify_summary(d) if d is not None else None
        return s["검증 결과"] if s else ""

    @staticmethod
    def open_questions(d, every=False):
        """답변 칸이 빈 확인 항목 ID. `보류:` 로 채운 것은 답이 있는 것으로 센다. every 면 답과 상관없이 전부다."""
        rows = d.table("확인 필요 항목")
        if not rows or rows[0] != Q_TABLE:
            return []
        return [c[0] for c in rows[1:] if len(c) == len(Q_TABLE) and (every or not c[3].strip())]

    def _req_notes(self):
        """쓰이지 않은 요구사항과 답 없는 확인 항목 — 작성 중에는 정상이라 주의로만 보인다 (ADR 0092 결정 4)."""
        used = {r for d in self.docs if d.kind in ("FN", "NFR") for r in d.req_refs()}
        for d in self.docs if self.q_index else []:
            if d.kind not in ("FN", "POL", "NFR"):
                continue
            lines = [n for n, l in enumerate(d.path.read_text(encoding="utf-8-sig").splitlines(), 1)
                     if any(not Q_REF_RX.search(m.group(0)) for m in ANSWER_MARK_RX.finditer(l))]
            if lines:
                self.note("요구", d.id, d.rel, "확인 항목 번호 없이 요청자의 답을 근거로 적은 줄 %d건 — 요구사항 정의서의 "
                          "확인 항목으로 되적고 `Q-01 답변` 으로 가리킨다: 줄 %s" % (len(lines), ", ".join(map(str, lines))))
        for d in self.docs:
            if d.kind != "RQD":
                continue
            unused = [rid for rid, _ in self.req_heads(d) if rid and rid not in used]
            if unused:
                self.note("요구", d.id, d.rel, "기능 정의서·비기능 요구서의 근거 요구에 쓰이지 않은 요구사항 %d건: %s"
                          % (len(unused), ", ".join(unused)))
            open_q = self.open_questions(d)
            if open_q:
                self.note("요구", d.id, d.rel, "답이 없는 확인 항목 %d건: %s" % (len(open_q), ", ".join(open_q)))
            # 판정할 수 없을 수 있는 것 — 글자로 찾지만 문맥에 달려 FAIL 로 두지 않는다 (ADR 0093 결정 5)
            rows = d.table("확인 필요 항목")
            unsourced = [c[0] for c in rows[1:] if rows and rows[0] == Q_TABLE and len(c) == len(Q_TABLE)
                         and c[3].strip() and not c[4].strip()]
            if unsourced:
                self.note("요구", d.id, d.rel, "답이 있는데 출처가 빈 확인 항목 %d건 — 확정 근거가 부족하다: %s"
                          % (len(unsourced), ", ".join(unsourced)))
            vague, numberless = [], []
            for rid, sec, lines in self.req_blocks(d):
                crit = " ".join(self.req_criteria(lines) or [])
                if rid and any(w in crit for w in VAGUE_WORDS):
                    vague.append(rid)
                # 목록 번호·ID 안의 숫자는 목표값이 아니다
                bare = re.sub(r"\[미결정:[^\]]*\]|REQ-\d{3}|Q-\d{2,3}|(^|\s)\d+\.\s", " ", crit)
                if rid and sec == REQ_SECTIONS[1] and crit and not re.search(r"\d", bare):
                    numberless.append(rid)
            if vague:
                self.note("요구", d.id, d.rel, "수용 기준에 모호어가 든 요구사항 %d건 — 판정할 수 있는 값으로 쓴다: %s"
                          % (len(vague), ", ".join(vague)))
            if numberless:
                self.note("요구", d.id, d.rel, "수용 기준에 수치가 없는 비기능 요구사항 %d건: %s"
                          % (len(numberless), ", ".join(numberless)))

    def _check_nfr(self, d):
        """비기능 요구서 — 요구 항목 표의 머리 행과 칸 수 (D8). `없음` 이면 표가 없다."""
        sec = "요구 항목"
        if sec not in d.by or not _norm_lines(d.by[sec]) or _is_none(d.by[sec]):
            return
        rows = d.table(sec)
        if not rows or rows[0] != NFR_TABLE:
            self.fail("D8", d.id, d.rel, "`## %s` 절의 표 머리 행이 `| %s |` 가 아니다" % (sec, " | ".join(NFR_TABLE)))
            return
        for c in rows[1:]:
            if len(c) != len(NFR_TABLE):
                self.fail("D8", d.id, d.rel, "`## %s` 절의 행 칸이 %d개다 — %d개다" % (sec, len(c), len(NFR_TABLE)))

    def nfr_docs(self):
        """폐기가 아닌 비기능 요구서 — 둘 이상이면 D8, 인계(H8)·기술 검토 지문(H7)은 첫 문서를 본다."""
        return [d for d in self.docs if d.kind == "NFR" and d.state != "폐기"]

    def _check_pre(self, d):
        """사전 검토서 — 닫힌 값 칸 (D4)."""
        if "개략 규모" in d.by and d.first("개략 규모") not in SCALES:
            self.fail("D4", d.id, d.rel, "개략 규모가 `%s` 다 — S·M·L 중 하나를 절의 첫 줄에 쓴다" % d.first("개략 규모"))
        if "권고" in d.by and d.first("권고") not in ADVICE:
            self.fail("D4", d.id, d.rel, "권고가 `%s` 다 — 진행·조건부 진행·보류 중 하나를 절의 첫 줄에 쓴다" % d.first("권고"))

    def _check_tr(self, d):
        """기술 검토서 — 대상 기능 ID (D2·D3), 닫힌 값 칸 (D4), 표와 판정의 정합 (D7)."""
        if "대상 기능 ID" in d.by:
            # 절은 ID 한 줄 그대로다. 토큰 탐색은 앞 경계가 없어(`SFN-001` → FN-001) 형식 판정에 쓰지 않는다
            lines = _norm_lines(d.by["대상 기능 ID"])
            if len(lines) != 1 or not ID_RX.match(d.first("대상 기능 ID")) or not d.first("대상 기능 ID").startswith("FN-"):
                self.fail("D2", d.id, d.rel, "대상 기능 ID 는 FN-001 형식의 기능 ID 하나다: %s"
                          % (d.value("대상 기능 ID") or "(비었다)"))
            elif getattr(self.by_id.get(d.target()), "kind", "") != "FN":
                self.fail("D3", d.id, d.rel, "대상 기능 %s 의 기능 정의서가 없다" % d.target())
        if "판정" in d.by and d.first("판정") not in VERDICTS:
            self.fail("D4", d.id, d.rel, "판정이 `%s` 다 — 통과·차단 중 하나를 절의 첫 줄에 쓴다" % d.first("판정"))
        blocks = 0
        for sec, cols in TR_TABLES.items():
            if sec not in d.by or not _norm_lines(d.by[sec]):
                continue
            if sec == "기술 제약과 위험" and _is_none(d.by[sec]):
                continue
            if sec in NO_REPO_SECTIONS and _is_none(d.by[sec]):
                # 코드 근거 없는 검토는 명시적 선언이 있을 때만이다 — 등록을 잊은 기존 시스템과 가른다 (ADR 0089)
                if not self.new_system:
                    self.fail("D7", d.id, d.rel, "`## %s` 가 `없음` 인데 신규 시스템 선언(`%s`)이 없다 — "
                              "개발 저장소를 /link-dev 로 등록해 코드로 검토하거나, 신규 시스템이면 선언한다"
                              % (sec, NEW_SYSTEM))
                continue
            if sec == "검토한 저장소" and self.new_system and len(d.table(sec)) > 1:
                self.fail("D7", d.id, d.rel, "신규 시스템으로 선언됐는데 `## 검토한 저장소` 에 저장소 행이 있다 — "
                          "개발 저장소가 생겼으면 /link-dev 로 등록한다(선언이 지워진다)")
            rows = d.table(sec)
            if not rows or rows[0] != cols:
                self.fail("D7", d.id, d.rel, "`## %s` 절의 표 머리 행이 `| %s |` 가 아니다" % (sec, " | ".join(cols)))
                continue
            seen_ids = set()
            for c in rows[1:]:
                if sec == "검토 대상 지문" and c and c[0] in seen_ids:
                    # 행이 둘이면 H7 이 어느 지문을 볼지가 행 순서에 달린다
                    self.fail("D7", d.id, d.rel, "검토 대상 지문에 %s 의 행이 둘 이상이다" % c[0])
                seen_ids.add(c[0] if c else "")
                if len(c) != len(cols):
                    self.fail("D7", d.id, d.rel, "`## %s` 절의 행 칸이 %d개다 — %d개다" % (sec, len(c), len(cols)))
                    continue
                if sec == "검토 대상 지문":
                    if not ID_RX.match(c[0]) or c[0].startswith("REQ-"):
                        self.fail("D7", d.id, d.rel, "검토 대상 지문의 ID 가 기능·정책 ID 가 아니다: %s" % c[0])
                    if not FP_RX.match(c[1]):
                        self.fail("D7", d.id, d.rel, "검토 대상 지문 %s 의 지문이 소문자 16진수 64자가 아니다" % c[0])
                elif sec == "기술 제약과 위험":
                    if c[1] not in GRADES:
                        self.fail("D4", d.id, d.rel, "위험 `%s` 의 등급이 `%s` 다 — 차단·주의 중 하나다" % (c[0], c[1]))
                    blocks += c[1] == BLOCK
        if blocks and d.first("판정") == "통과":
            self.fail("D7", d.id, d.rel, "기술 제약과 위험에 `차단` 행이 %d개인데 판정이 `통과` 다" % blocks)

    def _check_review_targets(self):
        """한 기능에 기술 검토서는 하나다 (D7). 다시 검토하면 같은 파일을 고친다."""
        first = {}
        for d in self.docs:
            if d.kind == "TR" and d.target():
                if d.target() in first:
                    self.fail("D7", d.id, d.rel, "기능 %s 의 기술 검토서가 %s 에도 있다 — 한 기능에 하나다"
                              % (d.target(), first[d.target()]))
                first.setdefault(d.target(), d.rel)

    def screens_of(self, fid):
        """기능을 관련 기능으로 가리키는 화면 정의서 (스펙 0102). 렌더의 기능 화면·대시보드가 쓴다."""
        return [d for d in self.docs if d.kind == "SCR" and fid in d.screen_refs("관련 기능 ID")]

    def _check_limits(self, d):
        """D1 — 주요 제한의 표 머리, 근거 위치의 실존, 수치·예외의 빠짐, 제한 칸의 ID·숫자·표기 (스펙 0110 §2.1)."""
        if "주요 제한" not in d.by:
            return
        rows = limit_rows(d)
        if rows is None:
            self.fail("D1", d.id, d.rel, "`## 주요 제한` 의 표 머리 행이 `| 항목 | 제한 | 근거 |` 이 아니다")
            return
        src = policy_sources(d)
        qs = self._q_index() if not hasattr(self, "_qs") else self._qs
        self._qs = qs
        cited = set()
        for row in rows:
            name = row["item"] or "(빈 항목)"
            if not row["item"] or not row["text"]:
                self.fail("D1", d.id, d.rel, "`## 주요 제한` 의 %s 행에 항목이나 제한이 비었다" % name)
                continue
            if row["bad"]:
                self.fail("D1", d.id, d.rel, "`## 주요 제한` 의 %s 근거 `%s` 를 읽을 수 없다 — `규칙 N`·`예외 N`·`수치 N`·`전이 N`·`Q-01` 을 쉼표로 쓴다"
                          % (name, ", ".join(row["bad"])))
            if not row["refs"]:
                self.fail("D1", d.id, d.rel, "`## 주요 제한` 의 %s 근거에 원본 위치(규칙·예외·수치·전이)가 없다" % name)
                continue
            lines = []
            for ref in row["refs"]:
                if ref not in src:
                    self.fail("D1", d.id, d.rel, "`## 주요 제한` 의 %s 근거 `%s %d` 가 가리키는 원본 줄이 없다" % ((name,) + ref))
                    continue
                cited.add(ref)
                lines.append(src[ref])
            for q in row["qs"]:
                if qs and q not in qs:
                    self.fail("D1", d.id, d.rel, "`## 주요 제한` 의 %s 근거 %s 가 확인 항목에 없다" % (name, q))
            if re.search(r"(?:FN|POL|REQ|NFR|SCR|RQD|TR|PRE)-\d{3}|Q-\d{2,3}", row["text"]):
                self.fail("D1", d.id, d.rel, "`## 주요 제한` 의 %s 제한 칸에 문서·확인 항목 ID 가 있다 — 근거 칸에 쓴다" % name)
            strip = lambda s: re.sub(r"(?:FN|POL|REQ|NFR|SCR|RQD|TR|PRE|Q)-\d+", " ", s)
            have = set(re.findall(r"\d+(?:\.\d+)?", strip(" ".join(lines))))
            extra = [n for n in dict.fromkeys(re.findall(r"\d+(?:\.\d+)?", strip(row["text"]))) if n not in have]
            if extra:
                self.fail("D1", d.id, d.rel, "`## 주요 제한` 의 %s 에 가리킨 원본 줄에 없는 숫자 %s 가 있다" % (name, ", ".join(extra)))
            for mark in (HYPOTHESIS, UNDECIDED):
                if any(mark in l for l in lines) and mark not in row["text"]:
                    self.fail("D1", d.id, d.rel, "`## 주요 제한` 의 %s 가 가리킨 원본 줄에 %s 이 있는데 제한 칸에 없다" % (name, mark))
            if len(row["text"]) > LIMIT_TEXT_MAX:
                self.note("양식", d.id, d.rel, "`## 주요 제한` 의 %s 제한이 %d자다 — 제한 하나만 담으면 %d자 안으로 줄어든다"
                          % (name, len(row["text"]), LIMIT_TEXT_MAX))
        missing = ["%s %d" % k for k in src if k[0] in ("수치", "예외") and k not in cited]
        if missing:
            self.fail("D1", d.id, d.rel, "`## 주요 제한` 이 가리키지 않은 수치 기준·예외가 있다: %s — 필요한 제한이 빠진다"
                      % ", ".join(missing))
        loose = ["%s %d" % k for k in src if k[0] == "규칙" and k not in cited]
        if loose:
            self.note("양식", d.id, d.rel, "`## 주요 제한` 이 가리키지 않은 규칙 본문 항목: %s — 제한이 아니면 그대로 둔다"
                      % ", ".join(loose))

    def _check_limit_text(self, d, sec, name, text, lines):
        """제한 칸의 ID·숫자·표기를 가리킨 원본 줄과 대조한다 — 주요 제한·핵심 제한이 함께 쓴다."""
        if re.search(r"(?:FN|POL|REQ|NFR|SCR|RQD|TR|PRE)-\d{3}|Q-\d{2,3}", text):
            self.fail("D1", d.id, d.rel, "`## %s` 의 %s 제한 칸에 문서·확인 항목 ID 가 있다 — 근거 칸에 쓴다" % (sec, name))
        strip = lambda s: re.sub(r"(?:FN|POL|REQ|NFR|SCR|RQD|TR|PRE|Q)-\d+", " ", s)
        have = set(re.findall(r"\d+(?:\.\d+)?", strip(" ".join(lines))))
        extra = [n for n in dict.fromkeys(re.findall(r"\d+(?:\.\d+)?", strip(text))) if n not in have]
        if extra:
            self.fail("D1", d.id, d.rel, "`## %s` 의 %s 에 가리킨 원본 줄에 없는 숫자 %s 가 있다" % (sec, name, ", ".join(extra)))
        for mark in (HYPOTHESIS, UNDECIDED):
            if any(mark in l for l in lines) and mark not in text:
                self.fail("D1", d.id, d.rel, "`## %s` 의 %s 가 가리킨 원본 줄에 %s 이 있는데 제한 칸에 없다" % (sec, name, mark))
        if len(text) > LIMIT_TEXT_MAX:
            self.note("양식", d.id, d.rel, "`## %s` 의 %s 제한이 %d자다 — 제한 하나만 담으면 %d자 안으로 줄어든다"
                      % (sec, name, len(text), LIMIT_TEXT_MAX))

    def _check_key_limits(self, d):
        """D1 — 핵심 제한의 표 머리, 근거 위치의 실존과 참조 정책, 제한 칸의 ID·숫자·표기 (스펙 0111 §2.1)."""
        sec = "핵심 제한"
        if sec not in d.by:
            return
        rows = key_limit_rows(d)
        if rows is None:
            self.fail("D1", d.id, d.rel, "`## 핵심 제한` 의 표 머리 행이 `| 항목 | 제한 | 근거 |` 나 `| 묶음 | 항목 | 제한 | 근거 |` 가 아니다")
            return
        own = fn_sources(d)
        refs_ok = set(d.policy_refs())
        texts = {}
        for row in rows:
            name = row["item"] or "(빈 항목)"
            if not row["item"] or not row["text"]:
                self.fail("D1", d.id, d.rel, "`## 핵심 제한` 의 %s 행에 항목이나 제한이 비었다" % name)
                continue
            if row["bad"]:
                self.fail("D1", d.id, d.rel, "`## 핵심 제한` 의 %s 근거 `%s` 를 읽을 수 없다 — `POL-001 규칙 2`·`기본 3`·`예외 1`·"
                          "`검증 2`·`권한`·`진입`·`결과`·`Q-01` 을 쉼표로 쓴다" % (name, ", ".join(row["bad"])))
            if not row["refs"]:
                self.fail("D1", d.id, d.rel, "`## 핵심 제한` 의 %s 근거에 원본 위치가 없다" % name)
                continue
            lines = []
            for doc_id, kind, n in row["refs"]:
                label = ("%s %s %d" % (doc_id, kind, n)) if doc_id else ("%s %d" % (kind, n) if n else kind)
                if doc_id:
                    pol = self.by_id.get(doc_id)
                    if doc_id not in refs_ok:
                        self.fail("D1", d.id, d.rel, "`## 핵심 제한` 의 %s 근거 %s 가 참조 정책 ID 에 없다" % (name, doc_id))
                        continue
                    src = policy_sources(pol) if pol and pol.kind == "POL" else {}
                    line = src.get((kind, n))
                else:
                    line = own.get((kind, n))
                if line is None:
                    self.fail("D1", d.id, d.rel, "`## 핵심 제한` 의 %s 근거 `%s` 가 가리키는 원본 줄이 없다" % (name, label))
                    continue
                lines.append(line)
            for q in row["qs"]:
                if self.q_index and q not in self.q_index:
                    self.fail("D1", d.id, d.rel, "`## 핵심 제한` 의 %s 근거 %s 가 확인 항목에 없다" % (name, q))
            self._check_limit_text(d, sec, name, row["text"], lines)
            texts.setdefault(row["text"], []).append(name)
        if len(rows) > KEY_LIMITS_MAX:
            self.note("양식", d.id, d.rel, "`## 핵심 제한` 이 %d행이다 — 이 기능에 바로 걸리는 제한만 남기고 나머지는 전체 규칙에서 "
                      "본다. 필수 조건이 많으면 묶음으로 나눈다" % len(rows))
        for text, names in texts.items():
            if len(names) > 1:
                self.note("양식", d.id, d.rel, "`## 핵심 제한` 의 %s 가 같은 제한이다 — 한 행으로 합치고 근거를 함께 쓴다"
                          % ", ".join(names))

    def _check_service_summary(self, d):
        """D1 — 서비스 요약은 그것만 읽어도 통하는 문단이다: 표·목록·대상 없는 지시어·원문에 없는 숫자 (스펙 0111 §2.2)."""
        body = _norm_lines(d.by.get("서비스 요약", []))
        if "서비스 요약" not in d.by or not body:
            return
        if any(l.lstrip().startswith(("|", "- ", "* ")) or FLOW_STEP_RX.match(l.lstrip()) for l in body):
            self.fail("D1", d.id, d.rel, "`## 서비스 요약` 에 표나 목록이 있다 — 한두 문장의 문단으로 쓴다")
        text = " ".join(body)
        for m in DANGLING_RX.finditer(text):
            self.fail("D1", d.id, d.rel, "`## 서비스 요약` 의 `%s` 가 가리키는 대상이 요약 안에 없다 — 가리키는 내용을 직접 쓴다"
                      % m.group(0).strip())
        rest = " ".join(l for n, b in d.sections if n not in ("서비스 요약", MEMO) for l in b)
        rest = re.sub(r"(?:FN|POL|REQ|NFR|SCR|RQD|TR|PRE|Q)-\d+", " ", rest)
        have = set(re.findall(r"\d+(?:\.\d+)?", rest))
        extra = [n for n in dict.fromkeys(re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?:REQ|Q)-\d+", " ", text)))
                 if n not in have]
        if extra:
            self.fail("D1", d.id, d.rel, "`## 서비스 요약` 에 정의서의 다른 절에 없는 숫자 %s 가 있다" % ", ".join(extra))

    def _check_style(self, d):
        """주의 — 문장 규칙 패턴의 수. 따옴표·백틱 안과 확인 항목 표는 세지 않는다 (스펙 0113)."""
        hits = style_hits(d)
        if hits:
            self.note(STYLE, d.id, d.rel, "문장 규칙(planning-docs.md `## 문장`): %s — 뜻·서법을 바꾸지 않고 고친다"
                      % " · ".join("%s %d곳(%s)" % (name, len(xs), "·".join(dict.fromkeys(xs[:3]))) for name, xs in hits))

    def _check_counts(self, d):
        """주의 — 문단이 말한 개수와 바로 붙은 표의 행 수가 다르다. 어느 쪽이 맞는지 정하지 않는다 (스펙 0111 §2.2)."""
        for x in count_mismatches(d):
            self.note("원문", d.id, d.rel, "`## %s` 의 '%s' 와 %s 표의 행 %d개가 다르다 — 원문 검토 사항이다. 요약에서 한쪽으로 "
                      "정하지 않는다" % (x["section"], x["said"], x["where"], x["rows"]))

    def _check_area(self, d):
        """D1 — 업무 영역은 표·목록이 아닌 한 줄이고 AREA_MAX 자 이하다 (스펙 0109 §2.1)."""
        if "업무 영역" not in d.by:
            return
        lines = _norm_lines(d.by["업무 영역"])
        if len(lines) != 1 or lines[0].startswith(("|", "-", "*")) or len(lines[0]) > AREA_MAX:
            self.fail("D1", d.id, d.rel, "`## 업무 영역` 은 %d자 이하의 이름 한 줄이다(예: 예약, 회의실 관리)" % AREA_MAX)

    def _check_flow_summary(self, d):
        """D1 — 흐름 요약 표의 머리, 가리킨 단계의 실존, 빠진 단계, 칸의 숫자, 확장 표의 조건·결과·종류·붙는 곳
        (스펙 0108 §2.1 · 0112 §2.1)."""
        if "흐름 요약" not in d.by:
            return
        head, rows = flow_summary_rows(d)
        if head not in (FLOW_SUMMARY_HEADER, FLOW_SUMMARY_FULL, FLOW_SUMMARY_STD):
            self.fail("D1", d.id, d.rel, "`## 흐름 요약` 의 표 머리 행이 `| 번호 | 짧은 이름 |` 이나 "
                      "`| 번호 | 짧은 이름 | 조건 | 결과 | 종류 | 붙는 곳 |` 이나 그 뒤에 `구분 | 업무 단계 |` 를 더한 것이 아니다")
            return
        full = head in (FLOW_SUMMARY_FULL, FLOW_SUMMARY_STD)
        steps = flow_steps(d)
        seen = set()
        strip = lambda s: re.sub(r"(?:FN|POL|REQ|NFR|SCR|RQD|TR|PRE|Q)-\d+", " ", s)
        for row in rows:
            ref = row["ref"]
            m = FLOW_REF_RX.match(ref)
            key = (m.group(1), int(m.group(2))) if m else None
            if key not in steps:
                self.fail("D1", d.id, d.rel, "`## 흐름 요약` 의 `%s` 가 가리키는 흐름 단계가 없다 — `기본 1`·`예외 2` 처럼 쓴다" % ref)
                continue
            seen.add(key)
            cells = {"짧은 이름": row["label"], "조건": row["cond"], "결과": row["result"]}
            if key[0] == "기본" or not full:
                if not row["label"]:
                    self.fail("D1", d.id, d.rel, "`## 흐름 요약` 의 %s 짧은 이름이 비었다" % ref)
                    continue
                if full and (row["result"] or row["kind"] or (row["at"] and row["cls"] != "정책")):
                    self.fail("D1", d.id, d.rel, "`## 흐름 요약` 의 %s 는 기본 단계라 결과·종류·붙는 곳을 비운다 — 조건만 쓴다. "
                              "붙는 곳은 구분이 `정책` 일 때만 쓴다" % ref)
            else:
                empty = [n for n, v in (("조건", row["cond"]), ("결과", row["result"]), ("종류", row["kind"]),
                                        ("붙는 곳", row["at"])) if not v]
                if empty:
                    self.fail("D1", d.id, d.rel, "`## 흐름 요약` 의 %s 에 %s 칸이 비었다" % (ref, "·".join(empty)))
                if row["kind"] and row["kind"] not in FLOW_KINDS:
                    self.fail("D1", d.id, d.rel, "`## 흐름 요약` 의 %s 종류 `%s` 는 %s 중 하나가 아니다"
                              % (ref, row["kind"], "·".join(FLOW_KINDS)))
                at = FLOW_AT_RX.match(row["at"])
                if row["at"] and (not at or ("기본", int(at.group(1))) not in steps):
                    self.fail("D1", d.id, d.rel, "`## 흐름 요약` 의 %s 붙는 곳 `%s` 가 기본 흐름의 단계가 아니다 — `기본 3` 처럼 쓴다"
                              % (ref, row["at"]))
                said = re.match(r"\s*(\d+)\s*단계에서", steps[key])
                if at and said and int(said.group(1)) != int(at.group(1)):
                    self.note("양식", d.id, d.rel, "`## 흐름 요약` 의 %s 는 원문이 %s단계에서 생긴다고 하는데 붙는 곳이 %s 다 — "
                              "실제로 적용되는 단계인지 확인한다" % (ref, said.group(1), row["at"]))
            for name, value in cells.items():
                if len(value) > FLOW_LABEL_MAX:
                    self.note("양식", d.id, d.rel, "`## 흐름 요약` 의 %s %s 이 %d자다 — %d자 안으로 줄이면 그림이 읽기 쉽다"
                              % (ref, name, len(value), FLOW_LABEL_MAX))
            have = set(re.findall(r"\d+(?:\.\d+)?", strip(steps[key])))
            extra = [n for n in dict.fromkeys(re.findall(r"\d+(?:\.\d+)?", strip(" ".join(cells.values()))))
                     if n not in have]
            if extra:
                self.fail("D1", d.id, d.rel, "`## 흐름 요약` 의 %s 에 원문 줄에 없는 숫자 %s 가 있다" % (ref, ", ".join(extra)))
        if head == FLOW_SUMMARY_STD:
            self._check_flow_classes(d, rows, steps)
        missing = ["%s %d" % k for k in steps if k not in seen]
        if missing:
            self.fail("D1", d.id, d.rel, "`## 흐름 요약` 에 빠진 단계가 있다: %s — 그림의 상자가 원문과 짧은 이름으로 섞인다"
                      % ", ".join(missing))
        if not full and any(k[0] == "예외" and re.search(r"\d+\s*단계", steps[k]) for k in steps):
            self.note("양식", d.id, d.rel, "`## 흐름 요약` 이 짧은 이름만 있다 — 예외의 조건·결과·종류·붙는 곳을 "
                      "`| 번호 | 짧은 이름 | 조건 | 결과 | 종류 | 붙는 곳 |` 로 쓰면 그림이 조건과 결과를 보인다")

    def _check_flow_classes(self, d, rows, steps):
        """D1 — 업무 흐름도 표의 구분·업무 단계 (스펙 0130 §2.1). 정책 행은 노드로 그리지 않고 붙는 단계의 규칙 목록에
        싣는다. 업무 단계는 그리는 기본 단계에만 쓰고, 쓰면 모두 쓰며, 한 번 끝난 단계 이름은 다시 나오지 않는다."""
        say = lambda msg: self.fail("D1", d.id, d.rel, "`## 흐름 요약` " + msg)
        drawn, stages = [], []
        for row in rows:
            m = FLOW_REF_RX.match(row["ref"])
            if not m or (m.group(1), int(m.group(2))) not in steps:
                continue
            ref, cls = row["ref"], row["cls"] or "처리"
            if cls not in FLOW_CLASSES:
                say("의 %s 구분 `%s` 는 %s 중 하나가 아니다(비우면 처리)" % (ref, row["cls"], "·".join(FLOW_CLASSES)))
                continue
            if m.group(1) == "기본" and cls == "정책" and not row["at"]:
                say("의 %s 는 구분이 `정책` 이라 노드로 그리지 않는다 — 규칙이 딸린 단계를 붙는 곳에 `기본 2` 처럼 쓴다" % ref)
            if row["stage"] and (m.group(1) != "기본" or cls == "정책"):
                say("의 %s 에 업무 단계를 썼다 — 업무 단계는 노드로 그리는 기본 단계에만 쓴다" % ref)
            if m.group(1) == "기본" and cls != "정책":
                drawn.append((int(m.group(2)), row))
        by_n = dict(drawn)
        for row in rows:
            at = FLOW_AT_RX.match(row["at"])
            attaches = row["cls"] == "정책" or row["ref"].startswith("예외")
            if attaches and at and int(at.group(1)) not in by_n and ("기본", int(at.group(1))) in steps:
                say("의 %s 붙는 곳 `%s` 는 구분이 `정책` 인 단계다 — 노드로 그리는 단계에 붙인다" % (row["ref"], row["at"]))
        named = [r["stage"] for _, r in drawn if r["stage"]]
        if named and len(named) != len(drawn):
            say("의 업무 단계가 일부 기본 단계에만 있다 — 노드로 그리는 기본 단계마다 쓴다")
        for name in named:
            if not stages or stages[-1] != name:
                if name in stages:
                    say("의 업무 단계 `%s` 가 떨어져 다시 나온다 — 한 업무 단계의 기본 단계는 이어진다" % name)
                stages.append(name)
        gates = len({r["cond"] for _, r in drawn if r["cond"]})
        main = len(drawn) + gates + 2
        if main > FLOW_MAIN_MAX:
            self.note("양식", d.id, d.rel, "`## 흐름 요약` 의 정상 흐름 노드가 %d개다(시작·종료·조건 포함) — %d개 안으로 "
                      "화면 표시·다른 업무의 규칙을 `정책` 으로 빼거나 업무 단계로 나눠 읽게 한다" % (main, FLOW_MAIN_MAX))

    def _q_answers(self):
        """확인 항목 ID → 답변. 답이 없으면 "" 다."""
        if not hasattr(self, "_q_ans"):
            self._q_ans = {}
            for d in self.docs:
                rows = d.table("확인 필요 항목") if d.kind == "RQD" else []
                if rows and rows[0] == Q_TABLE:
                    for c in rows[1:]:
                        if len(c) == len(Q_TABLE) and Q_ID_RX.match(c[0]):
                            self._q_ans.setdefault(c[0], c[3].strip())
        return self._q_ans

    def common_rules(self):
        """화면 구조 문서의 `## 공통 입력 규칙` 이 정한 항목 이름들. 절이 없거나 문서가 폐기면 빈 집합이다 (스펙 0229)."""
        if getattr(self, "_common_rules", None) is None:
            self._common_rules = {m.group(1).strip() for d in self.docs if d.kind == "MAP" and d.state != "폐기"
                                  for l in d.by.get(COMMON_RULES_SEC, []) for m in [COMMON_RULE_RX.match(l)] if m}
        return self._common_rules

    def mobile_only(self):
        """화면 구조 문서가 대상 기기를 `모바일` 로 선언했는가. 선언이 없거나 문서가 폐기면 PC 와 모바일이다 (스펙 0214)."""
        return any(d.kind == "MAP" and d.state != "폐기" and _ws((d.header or {}).get(MAP_DEVICE_KEY, "")) == MAP_DEVICES[1]
                   for d in self.docs)

    def size_requirements(self):
        """비기능 요구서의 화면 폭 요구 [(문서 ID, 행 번호, 행 글자)]. 값을 공통 규칙에 고정하지 않고 요구에서 읽는다."""
        out = []
        for d in self.docs:
            if d.kind == "NFR":
                for i, row in enumerate((d.table("요구 항목") or [])[1:], 1):
                    if SIZE_REQ_RX.search(" ".join(row)):
                        out.append((d.id, i, " ".join(row)))
        return out

    @staticmethod
    def ui_decisions(d):
        """화면 정의서의 UI 결정 (행 목록 또는 None=머리 행이 틀림). 절이 없으면 []."""
        if "UI 결정" not in d.by or _is_none(d.by["UI 결정"]):
            return []
        rows = d.table("UI 결정")
        if not rows or rows[0] not in (UI_DECISION_HEADER, UI_DECISION_FULL):
            return None
        head = rows[0]
        out = [dict(zip(head, c + [""] * (len(head) - len(c)))) for c in rows[1:]]
        for x in out:
            x.setdefault("선택한 동작", "")
            x.setdefault("승인 기록", "")
            x["_full"] = head == UI_DECISION_FULL
        return out

    @staticmethod
    def ui_records(d):
        """화면 정의서의 결정 기록 {기록 ID: 행} (None=머리 행이 틀림). 절이 없으면 {}."""
        if "결정 기록" not in d.by or _is_none(d.by["결정 기록"]):
            return {}
        rows = d.table("결정 기록")
        if not rows or rows[0] != UI_RECORD_HEADER:
            return None
        return {c[0].strip(): dict(zip(UI_RECORD_HEADER, c + [""] * (len(UI_RECORD_HEADER) - len(c)))) for c in rows[1:]}

    @staticmethod
    def ui_approval(x, records):
        """결정 하나의 승인 확인 — 문서의 결정 상태와 별개다 (스펙 0131).
        `확인됨`(근거의 사용자 대화 날짜마다 그 결정을 가리키는 결정 기록이 있다. 대화 없이 답이 있는 확인 항목만 들었어도
        확인됨이다)·`근거 기록 없음`(기록이 없는 대화 날짜가 남았다)·`미결정`(제안·재검토 필요). 날짜 하나의 기록으로
        다른 날 정한 부분까지 확인했다고 보지 않는다."""
        if x["결정"] in OPEN_UI:
            return "미결정"
        days = set(UI_DATE_RX.findall(x["근거"]))
        covered = set()
        for r in [r.strip() for r in x.get("승인 기록", "").split(",") if r.strip()]:
            rec = (records or {}).get(r)
            if rec and x["ID"] in [i.strip() for i in rec["결정"].split(",")]:
                covered |= set(UI_DATE_RX.findall(rec["일시"]))
        if days:
            return "확인됨" if days <= covered else "근거 기록 없음"
        return "확인됨" if Q_REF_RX.findall(x["근거"]) else "근거 기록 없음"

    def _check_scr_steps(self, d, lay, rows):
        """사용 흐름 — 단계가 가리키는 설명 번호·상태·이동 ID 가 있어야 하고(D12), 문제가 되는 상태는 어느 단계에 붙는 것이 좋다.
        본문은 이 절을 따라 이동·상태를 그 단계 자리에 붙인다 (스펙 0133)."""
        steps, authored = render_planning.scr_steps({"sections": d.sections})
        if not authored:
            return
        names = {r.get("상태") for r in rows}
        moves = {r.get("이동 ID", "").strip() for r in [dict(zip(d.table("화면 이동")[0], x)) for x in (d.table("화면 이동") or [])[1:]]}
        cited = set()
        for st in steps:
            where = "`## 사용 흐름` %s단계" % st["n"]
            nums = render_planning._refs(st["text"]) + [n for r in st["결과"] for n in render_planning._refs(r)]
            gone = [n for n in nums if n not in lay["notes"]]
            if gone:
                self.fail("D12", d.id, d.rel, "%s 이 가리키는 번호 %s 가 `### 설명` 에 없다" % (where, ", ".join(gone)))
            for s in st["상태"]:
                cited.add(s)
                if s not in names:
                    self.fail("D12", d.id, d.rel, "%s 의 상태 `%s` 가 `## 화면 상태` 표에 없다" % (where, s))
            for m in st["이동"]:
                if m not in moves:
                    self.fail("D12", d.id, d.rel, "%s 의 이동 `%s` 가 `## 화면 이동` 표에 없다" % (where, m))
        drawn = {v["state"] for v in lay["variants"]}
        loose = [r.get("상태") for r in rows if r.get("상태") not in cited and r.get("상태") != "기본"
                 and (r.get("종류") not in render_planning.FLOW_KINDS_OK or r.get("상태") in drawn)]
        if loose:
            self.note("화면", d.id, d.rel, "`## 사용 흐름` 의 어느 단계에도 붙지 않은 문제 상태나 그린 상태 %s — 본문의 '그 밖의 경우'·"
                      "'그 밖의 상태' 로 간다. 생기는 단계의 `- 상태:` 에 든다(스펙 0133)" % ", ".join(loose))

    def _check_scr(self, d):
        """화면 정의서 — 참조·표 머리·허용값·출처·미결정 전파·이동·상태 종류·UI 결정·확정 조건
        (스펙 0102 §2.2 · 0114 §2.2 · ADR h0100 · h0111 D12)."""
        feats, pols = d.screen_refs("관련 기능 ID"), d.screen_refs("관련 정책 ID")
        for i in feats + pols:
            t = self.by_id.get(i)
            if t is None or t.kind != i.split("-")[0]:
                self.fail("D12", d.id, d.rel, "관련 문서 %s 가 없다" % i)
            elif t.kind == "FN" and t.state == "폐기":
                self.fail("D12", d.id, d.rel, "관련 기능 %s 가 폐기되었다" % i)
        allowed = set(feats + pols)
        decisions = self.ui_decisions(d)
        if decisions is None:
            self.fail("D12", d.id, d.rel, "`## UI 결정` 표의 머리 행이 %s 가 아니다" % " | ".join(UI_DECISION_HEADER))
            decisions = []
        dec = {}
        for x in decisions:
            did = x["ID"]
            if not UI_ID_RX.match(did):
                self.fail("D12", d.id, d.rel, "UI 결정 ID `%s` 는 `UI-01` 형식이 아니다" % did)
                continue
            if did in dec:
                self.fail("D12", d.id, d.rel, "UI 결정 %s 가 둘 이상이다 — 같은 결정은 한 행이다" % did)
            dec[did] = x
            if x["분류"] not in UI_CLASSES:
                self.fail("D12", d.id, d.rel, "UI 결정 %s 의 분류 `%s` 는 %s 중 하나가 아니다" % (did, x["분류"], "·".join(UI_CLASSES)))
            if x["결정"] not in UI_STATES:
                self.fail("D12", d.id, d.rel, "UI 결정 %s 의 결정 `%s` 는 %s 중 하나가 아니다" % (did, x["결정"], "·".join(UI_STATES)))
            basis = x["근거"].strip()
            qs = Q_REF_RX.findall(basis)
            for q in qs:
                if not self._q_answers().get(q):
                    self.fail("D12", d.id, d.rel, "UI 결정 %s 의 근거 %s 가 없거나 답이 없는 확인 항목이다" % (did, q))
            if x["결정"] in ("확정", "보류", "제외") and not (qs or UI_BASIS_RX.search(basis)):
                self.fail("D12", d.id, d.rel, "UI 결정 %s 가 `%s` 인데 근거가 없다 — 사용자의 말을 받은 `요청자 대화 날짜` 나 확인 항목을 쓴다"
                          % (did, x["결정"]))
            if x["분류"] == "업무 규칙" and x["결정"] == "확정" and not qs:
                self.fail("D12", d.id, d.rel, "UI 결정 %s 는 업무 규칙이라 확인 항목(Q-01) 답으로만 확정한다 — UI 결정만으로 정책을 바꾸지 않는다"
                          % did)
        self._check_ui_approvals(d, dec)
        cited, kinds, legacy = set(), set(), 0
        loose_core = []      # 확정을 막는 행 — 동작·이동·상태에 남은 미분류 제안·미결정
        for sec, alts in SCR_TABLES.items():
            rows = d.table(sec)
            if _is_none(d.by.get(sec, [])) or not rows:
                continue
            if rows[0] not in alts:
                self.fail("D12", d.id, d.rel, "`## %s` 표의 머리 행이 %s 가 아니다"
                          % (sec, " 또는 ".join(" | ".join(c) for c in alts)))
                continue
            cols = rows[0]
            for c in rows[1:]:
                row = dict(zip(cols, c))
                label = c[0] if c else "?"
                if sec == "구성 요소" and row.get("종류") not in SCR_KINDS:
                    self.fail("D12", d.id, d.rel, "`## %s` 의 %s 종류 `%s` 는 허용값(%s)이 아니다"
                              % (sec, label, row.get("종류"), "·".join(SCR_KINDS)))
                if sec == "입력 항목" and row.get("입력 방식") not in SCR_INPUTS:
                    self.fail("D12", d.id, d.rel, "`## %s` 의 %s 입력 방식 `%s` 는 허용값(%s)이 아니다"
                              % (sec, label, row.get("입력 방식"), "·".join(SCR_INPUTS)))
                if sec == "입력 항목" and "필수" in row and row["필수"] not in SCR_REQUIRED:
                    self.fail("D12", d.id, d.rel, "`## %s` 의 %s 필수 칸 `%s` 는 필수·선택 중 하나가 아니다" % (sec, label, row["필수"]))
                if sec == "화면 상태" and "종류" in row:
                    if row["종류"] not in SCR_STATE_KINDS:
                        self.fail("D12", d.id, d.rel, "`## %s` 의 %s 종류 `%s` 는 허용값(%s)이 아니다"
                                  % (sec, label, row["종류"], "·".join(SCR_STATE_KINDS)))
                    kinds.add(row["종류"])
                if sec == "화면 상태" and "화면 변화" in row:
                    bad = [c for c in state_changes(row["화면 변화"]) if c not in STATE_CHANGES]
                    if bad or not row["화면 변화"].strip():
                        self.fail("D12", d.id, d.rel, "`## 화면 상태` 의 %s 화면 변화 `%s` 는 %s 를 `·` 로 이은 것이 아니다"
                                  % (label, row["화면 변화"], "·".join(STATE_CHANGES)))
                if sec == "UX 적용" and row.get("관점") not in UX_AREAS:
                    self.fail("D12", d.id, d.rel, "`## UX 적용` 의 관점 `%s` 는 %s 중 하나가 아니다" % (row.get("관점"), "·".join(UX_AREAS)))
                if sec == "수행 기능" and row.get("기능") not in feats:
                    self.fail("D12", d.id, d.rel, "`## 수행 기능` 의 %s 가 관련 기능 ID 에 없다" % row.get("기능"))
                if sec == "화면 이동":
                    for msg in self._open_value_issues(d.id, row, ("넘기는 값", "입력값")):
                        self.fail("D12", d.id, d.rel, "`## 화면 이동` 의 %s — %s" % (label, msg))
                    target = row.get("이동할 화면", "")
                    if SCR_ID_RX.match(target) and target not in self.by_id:
                        self.fail("D12", d.id, d.rel, "`## %s` 의 %s 가 없는 화면 %s 로 간다" % (sec, label, target))
                    elif target.startswith(UNDEFINED_SCREEN):
                        self.note("화면", d.id, d.rel, "`## %s` 의 %s 가 아직 정의하지 않은 화면(%s)으로 간다"
                                  % (sec, label, target[len(UNDEFINED_SCREEN):].strip()))
                    elif not SCR_ID_RX.match(target) and not target.startswith(UI_PROPOSAL):
                        self.fail("D12", d.id, d.rel, "`## %s` 의 %s 이동할 화면은 SCR ID 나 `%s …`·`%s …` 다"
                                  % (sec, label, UI_PROPOSAL, UNDEFINED_SCREEN))
                src = row.get("출처", "")
                # 첫 칸(이름)은 대조하지 않는다 — 예전부터 이름 칸 밖의 글자만 출처와 비교했다
                text = " ".join(v for k, v in list(row.items())[1:] if k != "출처")
                legacy += src.strip() == UI_PROPOSAL or UI_PROPOSAL in text
                if sec in ("동작", "화면 이동", "화면 상태") and (src.strip() == UI_PROPOSAL or UNDECIDED in text):
                    loose_core.append("%s %s" % (sec, label))
                for msg in self._scr_source(src, allowed, text, dec, cited):
                    self.fail("D12", d.id, d.rel, "`## %s` 의 %s — %s" % (sec, label, msg))
        na = {}
        for line in _norm_lines(d.by.get("해당 없는 상태", [])):
            m = re.match(r"^[-*]\s*([^:：]+)[:：]\s*(.+)$", line.strip())
            if not m or m.group(1).strip() not in SCR_STATE_KINDS:
                self.fail("D12", d.id, d.rel, "`## 해당 없는 상태` 의 `%s` 는 `- 상태 종류: 이유` 가 아니다" % line.strip())
                continue
            na[m.group(1).strip()] = m.group(2).strip()
        states = d.table("화면 상태")
        if states and states[0] in SCR_TABLES["화면 상태"][1:]:
            missing = [k for k in SCR_STD_STATES if k not in kinds and k not in na]
            if missing:
                self.note("화면", d.id, d.rel, "화면 상태에 %s 이 없다 — 적용되면 행을 쓰고, 아니면 `## 해당 없는 상태` 에 이유를 쓴다"
                          % "·".join(missing))
        elif states:
            self.note("화면", d.id, d.rel, "`## 화면 상태` 가 예전 모양이다 — 종류·할 수 있는 동작·다음 상태를 쓰면 빠진 상태를 찾는다(스펙 0114)")
        if states and "화면 변화" not in states[0]:
            self.note("화면", d.id, d.rel, "`## 화면 상태` 에 `화면 변화` 칸이 없다 — 문구·영역·조작·확인·이동 중 무엇이 바뀌는지 써야 "
                      "그릴 상태를 고른다(스펙 0125)")
        for x in dec.values():
            if x["ID"] not in cited and x["결정"] != "제외":
                self.note("화면", d.id, d.rel, "UI 결정 %s 를 가리키는 행이 없다 — 결정이 적용되는 행의 출처에 쓴다" % x["ID"])
        if legacy:
            self.note("화면", d.id, d.rel, "분류하지 않은 `%s` 이 %d곳이다 — `## UI 결정` 에 묶고 출처에 `UI-01` 을 쓴다" % (UI_PROPOSAL, legacy))
        missing_feats = [f for f in feats if f not in {r.get("기능") for r in [dict(zip(SCR_TABLES["수행 기능"][0], c))
                                                                            for c in (d.table("수행 기능") or [])[1:]]}]
        if "수행 기능" in d.by and missing_feats:
            self.note("화면", d.id, d.rel, "`## 수행 기능` 에 관련 기능 %s 가 없다" % ", ".join(missing_feats))
        elif "수행 기능" not in d.by:
            self.note("화면", d.id, d.rel, "`## 수행 기능` 이 없다 — 관련 기능마다 역할·진입·수행 위치를 쓴다(스펙 0114)")
        self._check_ux(d)
        self._check_layout(d)
        if self.size_requirements() and "작은 화면" not in d.by:
            self.note("화면", d.id, d.rel, "비기능 요구서에 화면 폭 요구(%s 요구 항목 %d)가 있는데 `## 작은 화면` 이 없다"
                      % self.size_requirements()[0][:2])
        if d.state == "확정":
            open_core = [x["ID"] for x in dec.values() if x["분류"] in ("사용 흐름", "업무 규칙") and x["결정"] in ("제안", "재검토 필요")]
            if open_core or loose_core:
                self.fail("D12", d.id, d.rel, "화면이 `확정` 인데 정하지 않은 핵심 동작이 있다: %s — 결정한 뒤 확정한다"
                          % ", ".join(open_core + loose_core[:5]))

    def _check_layout(self, d):
        """D12 — `## 화면 배치` 의 문법·변형·검토 번호. 없으면 주의 (스펙 0123 §2.2)."""
        if LAYOUT_SECTION not in d.by:
            self.note("화면", d.id, d.rel, "`## 화면 배치` 가 없다 — 화면 구성을 저해상도 와이어프레임으로 검토할 수 없다(스펙 0123)")
            return
        lay = parse_layout(d.by[LAYOUT_SECTION])
        for msg in lay["errors"]:
            self.fail("D12", d.id, d.rel, "`## 화면 배치` — %s" % msg)
        have = {(v["state"], v["device"]) for v in lay["variants"]}
        if self.mobile_only():
            if ("기본", "모바일") not in have:
                self.fail("D12", d.id, d.rel, "`## 화면 배치` 에 `### 기본 · 모바일` 이 없다 — 화면 구조 문서의 대상 기기가 `모바일` 이다")
        elif ("기본", "PC") not in have:
            self.fail("D12", d.id, d.rel, "`## 화면 배치` 에 `### 기본 · PC` 가 없다 — 정상 상태의 PC 화면이 먼저다")
        if not self.mobile_only() and self.size_requirements() and ("기본", "모바일") not in have:
            self.note("화면", d.id, d.rel, "화면 폭 요구가 있는데 `### 기본 · 모바일` 이 없다 — PC 를 줄인 것으로 모바일을 대신하지 않는다")
        rows = [dict(zip(d.table("화면 상태")[0], r)) for r in (d.table("화면 상태") or [])[1:]]
        states = {r.get("상태") for r in rows}
        dec = {x["ID"]: x for x in (self.ui_decisions(d) or [])}
        # 그린 상태를 고르면 상태 표의 언제·보이는 것·할 수 있는 동작이 그 화면의 적용 조건으로 보인다 (스펙 0132)
        thin_states = []
        for state in sorted({v["state"] for v in lay["variants"]} - {"기본"}):
            row = next((r for r in rows if r.get("상태") == state), None)
            if row is not None and [c for c in ("언제", "보이는 것", "할 수 있는 동작") if c in row and not row[c].strip()]:
                thin_states.append(state)
        self._check_scr_steps(d, lay, rows)
        if thin_states:
            self.note("설명", d.id, d.rel, "그린 상태 %s 의 `## 화면 상태` 행에 언제·보이는 것·할 수 있는 동작 중 빈 칸이 있다 — "
                      "상태를 고르면 이 행이 그 화면의 적용 조건으로 보인다(스펙 0132)" % ", ".join(thin_states))
        for state in sorted({v["state"] for v in lay["variants"]} - {"기본"} - states):
            m = PROPOSAL_RX.match(state)
            if m and dec.get(m.group(1), {}).get("결정") in ("제안", "재검토 필요"):
                continue
            if m:
                self.fail("D12", d.id, d.rel, "`## 화면 배치` 의 `%s` 는 `## UI 결정` 에서 제안·재검토 필요인 결정의 시안이어야 한다" % state)
                continue
            self.fail("D12", d.id, d.rel, "`## 화면 배치` 의 `%s` 가 `## 화면 상태` 표에 없는 상태다" % state)
        drawn = {v["state"] for v in lay["variants"]}
        for r in rows:
            need = set(state_changes(r.get("화면 변화", ""))) & DRAW_CHANGES
            if need and r.get("상태") not in drawn:
                self.note("화면", d.id, d.rel, "`%s` 는 %s 이 바뀌는데 와이어프레임이 없다 — 전체나 `· 부분` 변형으로 그린다(스펙 0125)"
                          % (r.get("상태"), "·".join(sorted(need))))
        by_state = {}
        for v in lay["variants"]:
            for area, act in dialog_order_issues(v):
                self.note("화면", d.id, d.rel, "`### %s · %s` 의 `%s` 에서 실행 버튼 `%s` 이 판단할 정보(표·목록·카드)보다 먼저 나온다"
                          % (v["state"], v["device"], area, act))
            if not v.get("part"):
                by_state.setdefault(v["state"], {})[v["device"]] = primary_actions(v)
        for state, devs in by_state.items():
            if len(devs) == 2 and devs["PC"] != devs["모바일"]:
                self.note("화면", d.id, d.rel, "`%s` 의 주된 행동이 PC(%s)와 모바일(%s)에서 다르다 — 같은 작업을 두 기기에서 끝낼 수 있는지 본다"
                          % (state, "·".join(sorted(devs["PC"])) or "없음", "·".join(sorted(devs["모바일"])) or "없음"))
        self._check_layout_proposals(d, lay, dec)
        bare = [n for n, x in lay["notes"].items() if not x["items"] and not x["basis"]]
        if bare:
            self.note("화면", d.id, d.rel, "`### 설명` %s번이 항목 없이 문장 하나다 — `- 동작:`·`- 전달값:` 처럼 뜻 하나씩 나눈다(스펙 0125)"
                      % ",".join(sorted(bare, key=note_key)))
        # 한 변형 안에서 번호 하나는 요소 하나를 가리킨다 — 번호와 설명이 1:1 이어야 검토할 수 있다 (스펙 0124)
        for v in lay["variants"]:
            for n, k in note_counts(v).items():
                if k > 1:
                    self.fail("D12", d.id, d.rel, "`### %s · %s` 의 검토 번호 (%s) 가 요소 %d개를 가리킨다 — 요소마다 번호를 따로 단다"
                              % (v["state"], v["device"], n, k))
        used = used_notes(lay)
        for n in used:
            if n not in lay["notes"]:
                self.fail("D12", d.id, d.rel, "`## 화면 배치` 의 검토 번호 (%s) 의 설명이 `### 설명` 에 없다" % n)
        for n in sorted(set(lay["notes"]) - set(used), key=note_key):
            self.note("화면", d.id, d.rel, "`### 설명` 의 %s번을 화면에서 가리키지 않는다" % n)
        self._check_components(d, lay)

    VAGUE_RX = re.compile(r"^(?:업무 규칙을? (?:확인|검증)한다|규칙대로 (?:처리|확인)한다|적절히 .*|오류를 (?:안내|표시)한다|"
                          r"정책을? 따른다|[A-Z]{2,4}-\d{3}(?: [가-힣 ]+\d*)? 참고)\.?$")
    SOURCE_ONLY_RX = re.compile(r"^(?:(?:[A-Z]{2,4}-\d{3}|UI-\d{2}|Q-\d{2,3})[^,]*?(?:,\s*|$))+$")
    CONTROLS = FIELDS + ("확인란", "버튼", "주버튼", "링크")
    LINK_ID_RX = re.compile(r"^\d{1,2}(?:-\d{1,2})?$")
    # 원인이 여럿인 연관 동작은 그중 하나로 일어나는지 모두 갖춰야 일어나는지를 말한다 (스펙 0129)
    ANY_ALL_RX = re.compile(r"중 하나|하나라도|모두")
    # 확인을 뒤로 미루는 말과, 그것이 처음 입력의 일이라고 밝히는 말 (스펙 0132)
    DEFER_RX = re.compile(r"누를 때|바꾼 순간에는 오류를 보이지 않는다|바로 보이지 않는다")
    FIRST_RX = re.compile(r"처음 입력|오류가 보이지 않을 때|오류가 없을 때")
    AFTER_RX = re.compile(r"거부된 뒤|오류가 보일 때|오류가 난 뒤|오류가 있을 때")
    ITEM_MOVE_RX = re.compile(r"^(MV-\d{2})(?!\d)")
    # 처리하는 동안 쓸 수 없다는 제한 — 처리 중 상태의 그림은 그 요소를 쓸 수 없게 그려야 한다
    BUSY_RX = re.compile(r"(?:처리하는|처리 중|하는 중|하는 동안)[^.]*?(?:쓸|바꿀|누를|고칠) 수 없")

    @staticmethod
    def _restates(sentence, text):
        """입력 항목 표 설명의 한 문장이 하위 설명에서 같은 규칙으로 다시 나오는가 — 같은 문장, 같은 수치, 낱말 대부분이 같다."""
        s = sentence.strip().rstrip(".").strip()
        if len(s) < 6:
            return False
        if s in text:
            return True
        nums = re.findall(r"\d+", s)
        if nums and all(re.search(r"(?<!\d)%s(?!\d)" % n, text) for n in nums):
            return True
        words = re.findall(r"[가-힣A-Za-z0-9]{2,}", s)
        seen = set(re.findall(r"[가-힣A-Za-z0-9]{2,}", text))
        return len(words) >= 4 and sum(w in seen for w in words) / len(words) >= 0.75

    def _check_components(self, d, lay):
        """컴포넌트 설명의 단위와 완결성 (스펙 0127). 연결 오류·표 모순은 D12, 빠진 설명은 `설명` 주의, 포괄 표현은 `검토` 주의다.
        제안이 남아 있는 것과 설명이 빠진 것은 다른 것이라 섞지 않는다."""
        notes = lay["notes"]
        dec = {x["ID"]: x for x in (self.ui_decisions(d) or [])}
        inputs = {dict(zip(d.table("입력 항목")[0], r)).get("항목", "").strip(): dict(zip(d.table("입력 항목")[0], r))
                  for r in (d.table("입력 항목") or [[]])[1:]} if d.table("입력 항목") else {}
        kind_of = {"입력": ("글자", "숫자"), "여러 줄": ("여러 줄 글자",), "선택": ("선택",), "날짜": ("날짜",), "시각": ("시각",)}
        # 하위 번호는 그룹 번호의 설명이 있어야 하고, 같은 변형에 둘 다 있으면 그룹 대상 안에 있어야 한다
        for n in notes:
            if "-" in n and group_of(n) not in notes:
                self.fail("D12", d.id, d.rel, "`### 설명` %s번의 그룹 %s번 설명이 없다" % (n, group_of(n)))
        uncovered, thin, release = {}, {}, {}
        for v in lay["variants"]:
            where = "`### %s · %s`" % (v["state"], v["device"])
            pairs = node_notes(v)
            by = {}
            for n, node in pairs:
                by.setdefault(n, []).append(node)
            for n, ns in by.items():
                g = group_of(n)
                if "-" in n and g in by:
                    inside = {id(x) for gn in by[g] for x in [gn] + list(_walk(gn["children"]))}
                    if not all(id(x) in inside for x in ns):
                        self.fail("D12", d.id, d.rel, "%s 의 하위 번호 %s 의 대상이 그룹 %s 의 대상 밖에 있다" % (where, n, g))
            if PROPOSAL_RX.match(v["state"]):
                continue
            # 독립한 입력·행동 요소마다 설명이 이어져 있는가. 같은 종류·글자의 요소가 번호를 가지면(반복 행·카드) 대표로 본다
            noted = {(node["kind"], node["text"]) for n, node in pairs if node["kind"] in self.CONTROLS}
            noted |= {("칸 버튼", b.group(1)) for _, node in pairs for b in BTN_RX.finditer(node["text"]) if b.group(3)}
            for node in _walk(v["nodes"]):
                if node["kind"] in self.CONTROLS and not node["note"] and (node["kind"], node["text"]) not in noted:
                    uncovered.setdefault(node["text"].partition("=")[0].strip().rstrip("*"), where)
                for b in BTN_RX.finditer(node["text"]) if node["kind"] in ("행", "항목") else []:
                    if not b.group(3) and ("칸 버튼", b.group(1)) not in noted:
                        uncovered.setdefault(b.group(1), where)
            # 입력 요소: 입력 항목 표와 방식·필수가 같은가(D12), 검증·오류를 설명했는가(주의)
            for n, node in pairs:
                x = notes.get(n)
                if node["kind"] in FIELDS:
                    name = node["text"].partition("=")[0].strip()
                    label = name.rstrip("*").strip()
                    row = inputs.get(label)
                    if not row:
                        thin.setdefault(n, "입력 요소 `%s` 가 `## 입력 항목` 표에 없다" % label)
                    else:
                        if (row.get("필수") == "필수") != name.endswith("*"):
                            self.fail("D12", d.id, d.rel, "%s 의 `%s` 필수 표시가 `## 입력 항목` 표(%s)와 다르다" % (where, label, row.get("필수")))
                        if row.get("입력 방식") not in kind_of.get(node["kind"], (row.get("입력 방식"),)):
                            self.fail("D12", d.id, d.rel, "%s 의 `%s` 는 `%s` 로 그렸는데 `## 입력 항목` 표는 `%s` 다"
                                      % (where, label, node["kind"], row.get("입력 방식")))
                    keys = {k for k, _ in (x or {}).get("items", [])}
                    lack = [k for k in ("검증", "오류") if k not in keys]
                    # 오류를 보이는 입력은 그 오류가 언제 사라지는지도 쓴다. 값이 바뀐 것과 조건이 풀린 것은 다르다 (스펙 0131)
                    errs = [v for k, v in (x or {}).get("items", []) if k == "오류"]
                    if (x and errs and not all(NO_ERROR_RX.search(v) for v in errs) and "해제" not in keys
                            and "해제" not in self.common_rules()):
                        release.setdefault(n, label)
                    if x and lack and node.get("flag") != "비활성":
                        thin.setdefault(n, "%s번 `%s` 설명에 %s 이 없다" % (n, label, "·".join(lack)))
                elif node["kind"] in ("버튼", "주버튼", "링크") and x and node.get("flag") != "처리 중":
                    if not {k for k, _ in x["items"]} & {"동작", "이동", "결과"}:
                        thin.setdefault(n, "%s번 `%s` 설명에 동작·이동·결과가 없다" % (n, node["text"]))
        if uncovered:
            self.note("설명", d.id, d.rel, "설명이 이어지지 않은 입력·행동 요소 %d개: %s — 그룹 번호 아래 하위 번호(`(3-1)`)로 잇는다(스펙 0127)"
                      % (len(uncovered), ", ".join("%s(%s)" % (k, w) for k, w in list(uncovered.items())[:6])))
        for msg in thin.values():
            self.note("설명", d.id, d.rel, msg + "(스펙 0127)")
        if release:
            self.note("설명", d.id, d.rel, "오류를 보이는 입력 %d개에 오류가 사라지는 조건(`- 해제:`)이 없다: %s — 값이 바뀐 것과 조건이 풀린 것을 "
                      "나눠 쓰고, 서버가 확인하는 오류는 다시 확인할 때까지 남는지 쓴다(스펙 0131)"
                      % (len(release), ", ".join("%s번 %s" % kv for kv in release.items())))
        # 포괄 표현이나 출처 ID 만으로 규칙을 대신한 항목은 의미 판단이라 검토 항목이다
        for n, x in notes.items():
            for k, val in x["items"]:
                core = ITEM_PROPOSAL_RX.match(val).group(2) if ITEM_PROPOSAL_RX.match(val) else val
                if self.VAGUE_RX.match(core.strip()) or self.SOURCE_ONLY_RX.match(core.strip()):
                    self.note("검토", d.id, d.rel, "`### 설명` %s번 `%s` 가 `%s` 뿐이다 — 알려진 조건과 값을 문장으로 쓴다" % (n, k, core.strip()))
        # 연관 동작: 번호가 있고 근거가 있는가. 근거의 제안은 정하지 않은 결정이어야 한다
        for r in lay.get("links", []):
            cause = link_ids(r["원인"])
            ids = cause + link_ids(r["영향"])
            bad = [i for i in ids if not self.LINK_ID_RX.match(i) or i not in notes]
            if bad:
                self.fail("D12", d.id, d.rel, "`### 연관 동작` 의 `%s` 행이 설명에 없는 번호 %s 를 가리킨다" % (r["발생 조건"], ", ".join(bad)))
            # 원인이 여럿이면 `중 하나`·`모두` 를 쓴다. 조건 문장이 여러 요소를 말하는데 원인이 하나면 원인을 빠뜨렸을 수 있다
            if len(cause) > 1 and not self.ANY_ALL_RX.search(r["발생 조건"]):
                self.fail("D12", d.id, d.rel, "`### 연관 동작` 의 `%s` 행은 원인이 %s 로 여럿인데 그중 하나로 일어나는지 모두 갖춰야 "
                          "일어나는지 말하지 않는다 — `중 하나를 바꾼다`·`모두 채운다` 로 쓴다(스펙 0129)" % (r["발생 조건"], ", ".join(cause)))
            elif len(cause) == 1 and self.ANY_ALL_RX.search(r["발생 조건"]):
                self.note("검토", d.id, d.rel, "`### 연관 동작` 의 `%s` 행은 조건이 여러 요소를 말하는데 원인이 %s 하나다 — 실제로 "
                          "변화를 일으키는 번호를 모두 원인에 쓴다(스펙 0129)" % (r["발생 조건"], cause[0]))
            # 확인을 미루는 행이 오류 뒤 다시 보는 입력(해제가 있는 입력)에 걸리면 처음 입력의 일인지 밝힌다 (스펙 0132)
            hit = [i for i in link_ids(r["영향"]) if any(k == "해제" for k, _ in notes.get(i, {}).get("items", []))]
            when = r["발생 조건"]
            if hit and self.DEFER_RX.search(r["값 처리"] + " " + r["보이는 변화"]) \
                    and not self.FIRST_RX.search(when) and not self.AFTER_RX.search(when):
                self.note("검토", d.id, d.rel, "`### 연관 동작` 의 `%s` 행은 확인을 미루는데 %s번은 오류가 보이면 바로 다시 보는 입력이다 — "
                          "발생 조건에 `오류가 보이지 않을 때` 처럼 처음 입력의 일임을 쓰고, 오류가 보일 때의 행을 따로 둔다(스펙 0132)"
                          % (r["발생 조건"], "·".join(hit)))
            basis = r["근거"].strip()
            if not basis or basis in ("-", "없음"):
                self.fail("D12", d.id, d.rel, "`### 연관 동작` 의 `%s` 행에 근거가 없다 — 출처나 `제안 UI-01` 이나 `[미결정]` 을 쓴다" % r["발생 조건"])
            for m in re.finditer(r"제안\s+(UI-\d{2})", basis):
                if dec.get(m.group(1), {}).get("결정") not in OPEN_UI:
                    self.fail("D12", d.id, d.rel, "`### 연관 동작` 의 `%s` 행 근거 `제안 %s` 가 제안·재검토 필요 결정이 아니다"
                              % (r["발생 조건"], m.group(1)))
        vague = [n for n, x in notes.items() if any(k == "해제" for k, _ in x.get("items", []))
                 and any(k == "검증" and self.DEFER_RX.search(v) and not self.FIRST_RX.search(v) for k, v in x.get("items", []))]
        if vague:
            self.note("검토", d.id, d.rel, "`### 설명` %s번의 검증이 처음 입력의 시점인지 밝히지 않았다 — 해제가 있는 입력은 `처음 입력에서는` 으로 "
                      "검증 시점을 쓰고 오류 뒤에 다시 보는 때는 해제에 둔다(스펙 0132)" % ", ".join(sorted(vague, key=note_key)))
        self._check_component_tables(d, lay, inputs, dec)

    def _check_component_tables(self, d, lay, inputs, dec):
        """컴포넌트 설명과 표의 대조 (스펙 0129). 값이 다른 것은 D12, 같은 규칙을 두 번 쓴 것과 이동 ID 를 빠뜨린 것은 `검토` 주의다."""
        notes = lay["notes"]
        # 입력 항목 표의 설명과 그 입력의 하위 설명이 같은 규칙을 되풀이하는가 — 패널은 둘을 한 자리에 보인다
        field_note = {}
        for v in lay["variants"]:
            for n, node in node_notes(v):
                if node["kind"] in FIELDS:
                    field_note.setdefault(node["text"].partition("=")[0].strip().rstrip("*").strip(), n)
        for label, row in inputs.items():
            x = notes.get(field_note.get(label))
            if not x:
                continue
            text = " ".join(v for _, v in x["items"])
            dup = [s.strip() for s in re.split(r"\.\s+", row.get("설명", "")) if self._restates(s, text)]
            if dup:
                self.note("검토", d.id, d.rel, "`## 입력 항목` 의 `%s` 설명이 %s번 설명과 같은 규칙을 되풀이한다(%s) — 패널은 둘을 함께 "
                          "보이므로 규칙은 하위 설명에 한 번 쓰고 표에는 항목의 뜻을 쓴다(스펙 0129)" % (label, field_note[label], " / ".join(dup)))
        # 설명의 이동은 이동 ID 로 `## 화면 이동` 의 행을 가리키고, 전달값이 그 행의 넘기는 값과 같다
        rows = d.table("화면 이동") or []
        moves = {}
        if rows and "이동 ID" in rows[0]:
            for r in rows[1:]:
                row = dict(zip(rows[0], r))
                moves[row.get("이동 ID", "").strip()] = row
        norm = lambda s: re.sub(r"\s+", " ", s).strip().rstrip(".")
        for n, x in sorted(notes.items(), key=lambda kv: note_key(kv[0])):
            cur = None
            for k, val in x["items"]:
                if k == "이동":
                    m = self.ITEM_MOVE_RX.match(val.strip())
                    cur = m.group(1) if m else None
                    if cur and cur not in moves:
                        self.fail("D12", d.id, d.rel, "`### 설명` %s번의 이동 %s 이 `## 화면 이동` 에 없다" % (n, cur))
                    elif not m and moves and any(x["name"] and x["name"] in mv.get("동작", "") for mv in moves.values()):
                        self.note("검토", d.id, d.rel, "`### 설명` %s번 `%s` 의 이동에 이동 ID 가 없다 — `- 이동: MV-14 예약 현황` 처럼 "
                                  "`## 화면 이동` 의 행을 가리키면 판정기가 전달값을 대조한다(스펙 0129)" % (n, x["name"]))
                elif k == "전달값" and cur in moves:
                    want = moves[cur].get("넘기는 값", "")
                    if norm(val) != norm(want):
                        self.fail("D12", d.id, d.rel, "`### 설명` %s번의 %s 전달값 `%s` 이 `## 화면 이동` 의 넘기는 값 `%s` 과 다르다(스펙 0129)"
                                  % (n, cur, val, want))
        # 처리하는 동안 쓸 수 없다고 설명한 요소는 처리 중 상태의 그림에서도 쓸 수 없게 그린다
        st = d.table("화면 상태") or []
        busy = {dict(zip(st[0], r)).get("상태", "") for r in st[1:] if dict(zip(st[0], r)).get("종류") == "처리 중"} if st else set()
        for v in lay["variants"]:
            if v["state"] not in busy:
                continue
            for n, node in node_notes(v):
                x = notes.get(n)
                if x and node["kind"] in self.CONTROLS and not node.get("flag") and any(
                        k in ("제한", "처리 중") and self.BUSY_RX.search(val) for k, val in x["items"]):
                    self.fail("D12", d.id, d.rel, "`### %s · %s` 의 %s번 `%s` 은 설명이 처리하는 동안 쓸 수 없다고 하는데 그림은 쓸 수 있게 "
                              "그렸다 — `(비활성)` 을 단다(스펙 0129)" % (v["state"], v["device"], n, node["text"].partition("=")[0].strip()))
        # 동작 표가 정하지 않은 결정을 출처로 들면 그 행에 제안임을 쓴다 — 미확정 동작을 확정처럼 적지 않는다
        act = d.table("동작") or []
        for r in act[1:]:
            row = dict(zip(act[0], r))
            body = " ".join(v for k, v in row.items() if k != "출처")
            for m in re.finditer(r"(?<![A-Z-])(UI-\d{2})(?!\d)", row.get("출처", "")):
                if dec.get(m.group(1), {}).get("결정") in OPEN_UI and "제안" not in body:
                    self.fail("D12", d.id, d.rel, "`## 동작` 의 `%s` 행은 출처 %s 가 정하지 않은 결정인데 확정처럼 적혀 있다 — 그 결정에서 "
                              "온 부분에 `제안 %s` 를 쓴다(스펙 0129)" % (row.get("동작", ""), m.group(1), m.group(1)))

    def terms(self, d):
        """용어 정의서의 (용어, 뜻) — 머리 행이 맞는 표의 행만이다."""
        rows = d.table(GLS_TERMS)
        return [(c[0], c[1]) for c in rows[1:] if len(c) >= 2] if rows and rows[0] == GLS_TABLE else []

    def _check_gls(self, d):
        """용어 정의서 — 용어 표의 머리 행, 빈 칸, 겹친 용어를 막고, 어느 문서에도 쓰이지 않은 용어는 주의로 알린다 (스펙 0224)."""
        rows = d.table(GLS_TERMS)
        if not rows:
            return      # 빈 절은 D1 이 알린다
        if rows[0] != GLS_TABLE:
            self.fail("D12", d.id, d.rel, "`## %s` 표의 머리 행이 %s 가 아니다" % (GLS_TERMS, " | ".join(GLS_TABLE)))
            return
        seen = set()
        body = None
        for term, meaning in self.terms(d):
            if not term or not meaning:
                self.fail("D12", d.id, d.rel, "`## %s` 의 행에 용어나 뜻이 비었다: %s" % (GLS_TERMS, term or meaning or "(빈 행)"))
                continue
            if term in seen:
                self.fail("D12", d.id, d.rel, "`## %s` 에 용어 `%s` 가 두 번 나온다" % (GLS_TERMS, term))
                continue
            seen.add(term)
            if body is None:
                body = "\n".join(l for o in self.docs if o.kind != "GLS" for _, b in o.sections for l in b)
            if d.state != "폐기" and term not in body:
                self.note("용어", d.id, d.rel, "용어 `%s` 가 다른 기획 문서의 본문에 쓰이지 않는다" % term)

    def _check_map(self, d):
        """화면 구조 — 메뉴 구조·화면 흐름의 표 머리와 화면 ID 실존. 정의 전 화면은 주의 (스펙 0123 §2.1)."""
        device = (d.header or {}).get(MAP_DEVICE_KEY)
        if device is not None and _ws(device) not in MAP_DEVICES:
            self.fail("D12", d.id, d.rel, "머리표 `%s` 의 값(%s)이 %s 중 하나가 아니다"
                      % (MAP_DEVICE_KEY, _ws(device), "·".join("`%s`" % v for v in MAP_DEVICES)))
        for sec, alts in MAP_TABLES.items():
            rows = d.table(sec)
            if not rows or _is_none(d.by.get(sec, [])):
                continue
            if rows[0] not in alts:
                self.fail("D12", d.id, d.rel, "`## %s` 표의 머리 행이 %s 가 아니다" % (sec, " 또는 ".join(" | ".join(c) for c in alts)))
                continue
            cols = rows[0]
            for c in rows[1:]:
                row = dict(zip(cols, c))
                cells = [row.get("화면", "")] if sec == "메뉴 구조" else [row.get("시작 화면", ""), row.get("다음 화면", "")]
                for cell in cells:
                    for part in [p.strip() for p in cell.split(",") if p.strip()]:
                        if SCR_ID_RX.match(part):
                            if self.by_id.get(part) is None:
                                self.fail("D12", d.id, d.rel, "`## %s` 의 %s 가 없는 화면이다" % (sec, part))
                        elif part.startswith(UNDEFINED_SCREEN):
                            self.note("화면", d.id, d.rel, "`## %s` 에 아직 정의하지 않은 화면(%s)이 있다"
                                      % (sec, part[len(UNDEFINED_SCREEN):].strip()))
                        elif part not in ("없음", "-"):
                            self.fail("D12", d.id, d.rel, "`## %s` 의 `%s` 는 SCR ID 나 `%s …` 가 아니다" % (sec, part, UNDEFINED_SCREEN))
        self._check_moves(d)
        self._check_map_groups(d)

    def _check_map_groups(self, d):
        """작업별 이동·조건에 따른 이동 — 묶음이 가리키는 이동 ID 가 화면 흐름에 있어야 하고(D12), 화면 사이 이동은 어느 묶음에
        드는 것이 좋다. 묶음은 작업과 조건마다 거치는 화면을 적는 자리다 (스펙 0135)."""
        rows = d.table("화면 흐름") or []
        if not rows or "이동 ID" not in rows[0]:
            return
        flows = [dict(zip(rows[0], c)) for c in rows[1:]]
        known = {f.get("이동 ID", "").strip() for f in flows}
        used = set()
        for sec in render_planning.MAP_GROUP_SECTIONS:
            for title, ids in render_planning.map_groups(d.by.get(sec, [])):
                used.update(ids)
                gone = [i for i in ids if i not in known]
                if gone:
                    self.fail("D12", d.id, d.rel, "`## %s` `%s` 의 이동 %s 가 `## 화면 흐름` 에 없다" % (sec, title, ", ".join(gone)))
                if not ids:
                    self.fail("D12", d.id, d.rel, "`## %s` `%s` 에 `- 이동:` 이 없다" % (sec, title))
        # 상태 표시 — 그 이동의 시작·도착 화면 정의서의 `## 화면 상태` 에 있는 상태만 쓴다. 없는 상태를 지어 그리지 않는다 (스펙 0136)
        by_id = {f.get("이동 ID", "").strip(): f for f in flows}
        for sec in render_planning.MAP_GROUP_SECTIONS:
            for (mv, end), (label, state) in render_planning.map_states(d.by.get(sec, [])).items():
                where = "`## %s` 의 `- %s 상태: %s`" % (sec, end, mv)
                if mv not in by_id:
                    self.fail("D12", d.id, d.rel, "%s 이 `## 화면 흐름` 에 없는 이동이다" % where)
                    continue
                x = by_id[mv].get("다음 화면" if end == "도착" else "시작 화면", "").strip()
                t = self.by_id.get(x)
                rows = (t.table("화면 상태") or []) if t else []
                names = {dict(zip(rows[0], c)).get("상태") for c in rows[1:]} if rows else set()
                if state not in names:
                    self.fail("D12", d.id, d.rel, "%s 의 상태 `%s` 가 %s 의 `## 화면 상태` 에 없다" % (where, state, x))
        self._check_map_modes(d, flows)
        self._check_map_state_needs(d, flows, used)
        if not any(d.by.get(s) for s in render_planning.MAP_GROUP_SECTIONS):
            return
        loose = [f.get("이동 ID", "").strip() for f in flows if f.get("이동 ID", "").strip() not in used
                 and f.get("시작 화면", "").strip() != f.get("다음 화면", "").strip()]
        if loose:
            self.note("화면", d.id, d.rel, "화면 사이 이동 %s 가 작업별 이동·조건에 따른 이동의 어느 묶음에도 없다 — 화면 구조 그림에 "
                      "보이지 않고 상세 연결 정보에만 남는다(스펙 0135)" % ", ".join(loose))

    def _scr_facts(self):
        """화면 정의서마다 이동을 가리키는 요소, ID 없는 이동, 화면 상태 — 화면 구조 검사가 읽기만 한다 (스펙 0137)."""
        facts = {}
        for t in self.docs:
            if t.kind != "SCR":
                continue
            moves = t.table("화면 이동") or []
            states = t.table("화면 상태") or []
            facts[t.id] = {
                "trig": render_planning.scr_move_triggers({"sections": t.sections}),
                "loose": [dict(zip(moves[0], c)) for c in moves[1:] if "이동 ID" in moves[0]
                          and dict(zip(moves[0], c)).get("이동 ID", "").strip() == "-"] if moves else [],
                "states": {dict(zip(states[0], c)).get("상태", ""): dict(zip(states[0], c)) for c in states[1:]} if states else {}}
        return facts

    def _check_map_modes(self, d, flows):
        """이동 방식 — 사용자 조작(화면 정의서의 요소가 그 이동을 가리킨다), 자동 이동(화면 구조에 근거와 함께 적었다), 확인 필요(둘 다 없다).
        누르는 요소가 없다는 것만으로 자동으로 보지 않는다. 두 근거가 부딪히거나 자동 이동의 근거·대상이 틀리면 D12 다 (스펙 0137)."""
        facts = self._scr_facts()
        by_id = {f.get("이동 ID", "").strip(): f for f in flows}
        trig = lambda f: facts.get(f.get("시작 화면", "").strip(), {}).get("trig", {}).get(f.get("이동 ID", "").strip())
        loose = [(sid, render_planning.plain_screen(r.get("이동할 화면", "")), r) for sid, x in facts.items() for r in x["loose"]]
        auto_ids, auto_pairs = set(), set()
        for sec in render_planning.MAP_GROUP_SECTIONS:
            for a in render_planning.map_auto(d.by.get(sec, [])):
                where = "`## %s` 의 `%s`" % (sec, a["line"])
                ok, bad, unchecked = self._map_basis(d, a["basis"])
                for ref, why in bad:
                    self.fail("D12", d.id, d.rel, "%s 의 자동 이동 근거%s: %s — 확인할 수 있는 출처(`FN-001 예외 흐름 2`·`Q-01`·"
                              "`SCR-001 UI-01`·이 문서의 절 이름)를 쓴다(스펙 0138)" % (where, (" `%s`" % ref) if ref else "", why))
                if unchecked:
                    self.note("화면", d.id, d.rel, "확인 필요: %s 의 근거 %s 는 판정기가 확인할 수 있는 참조가 아니다%s(스펙 0138)"
                              % (where, ", ".join("`%s`" % u for u in unchecked),
                                 "" if ok else " — 확인한 근거가 없어 자동 이동으로 그리지 않는다"))
                valid = ok and not bad
                for i in a["ids"]:
                    if i not in by_id:
                        self.fail("D12", d.id, d.rel, "%s 의 `%s` 가 `## 화면 흐름` 의 이동 ID 가 아니다" % (where, i))
                    elif trig(by_id[i]):
                        n, name, _ = trig(by_id[i])
                        self.fail("D12", d.id, d.rel, "%s 의 %s 는 %s 의 %s `%s` 를 눌러 가는 이동이다 — 사용자 조작과 자동 이동 근거가 "
                                  "부딪힌다. 둘 중 맞는 쪽만 남긴다" % (where, i, by_id[i].get("시작 화면", "").strip(), n, name))
                for pair in a["pairs"]:
                    if not any(pair == (s, dst) for s, dst, _ in loose):
                        self.fail("D12", d.id, d.rel, "%s 의 `%s → %s` 는 화면 정의서에 이동 ID 가 `-` 인 그 이동이 없다" % (where, *pair))
                # 근거가 유효한 선언만 자동 이동이다 — 생성기는 이 결과만 쓴다. 무효한 선언의 이동은 확인 필요로 남는다
                if valid:
                    auto_ids.update(a["ids"])
                    auto_pairs.update(a["pairs"])
        self.map_auto_valid[d.id] = {"ids": auto_ids, "pairs": auto_pairs}
        unknown = [f.get("이동 ID", "").strip() for f in flows if f.get("시작 화면", "").strip() != f.get("다음 화면", "").strip()
                   and f.get("이동 ID", "").strip() not in ("", "-") and not trig(f) and f.get("이동 ID", "").strip() not in auto_ids]
        unknown += ["%s → %s" % (s, dst) for s, dst, _ in loose if (s, dst) not in auto_pairs]
        if unknown:
            self.note("화면", d.id, d.rel, "확인 필요: 이동 %s 의 방식을 정할 근거가 없다 — 화면 구조 그림에 '이동 방식 확인 필요' 로 보인다. "
                      "누르는 요소가 정해지면 그 화면 정의서 `### 설명` 의 `- 이동:` 으로, 자동이면 근거와 함께 `- 자동 이동:` 으로 적는다"
                      "(스펙 0137)" % ", ".join(unknown))

    # 근거 부재·미확정을 뜻하는 값 — 근거로 세지 않는다
    NO_BASIS = {"없음", "해당 없음", "미정", "확인 필요", "tbd", "-", "–", "—", "n/a", "na", "?", "미결정", "[미결정]"}

    def _map_basis(self, d, basis):
        """자동 이동 근거 → (확인한 참조, [(참조, 틀린 까닭)], 확인할 수 없는 글). 참조마다 따로 본다 — 유효한 참조 하나가 틀린 참조를
        덮지 않는다. 확인하는 것은 참조가 있는지(문서·절·항목 번호·확인 항목의 답·UI 결정·이 문서의 절)까지다. 그 내용이 자동 이동을
        정하는지는 사람이 읽는다 (스펙 0138)."""
        parts = [x.strip() for x in (basis or "").split(",") if x.strip()]
        if not parts:
            return [], [("", "근거가 없다. 끝에 `(근거)` 로 출처를 쓴다")], []
        ok, bad, unchecked = [], [], []
        for part in parts:
            if part.lower() in self.NO_BASIS:
                bad.append((part, "근거가 없거나 정하지 않았다는 값이다"))
            elif Q_ID_RX.match(part):
                (ok.append(part) if self._q_answers().get(part) else bad.append((part, "없거나 답이 없는 확인 항목이다")))
            elif re.match(r"^SCR-\d{3}\s+UI-\d{2}$", part):
                sid, uid = part.split()
                t = self.by_id.get(sid)
                ids = {x.get("ID") for x in (self.ui_decisions(t) or [])} if t and t.kind == "SCR" else set()
                (ok.append(part) if uid in ids else bad.append((part, "그 화면 정의서의 `## UI 결정` 에 없다" if t else "화면 정의서가 없다")))
            elif re.match(r"^[A-Z]{2,4}-\d{3}$", part):
                (ok.append(part) if self.by_id.get(part) else bad.append((part, "없는 문서다")))
            elif re.match(r"^[A-Z]{2,4}-\d{3}\s", part):
                m = re.match(r"^([A-Z]{2,4}-\d{3})\s+(.+?)(?:\s+(\d+))?$", part)
                t = self.by_id.get(m.group(1))
                if t is None:
                    bad.append((part, "없는 문서다"))
                elif m.group(2) not in t.by or _is_none(t.by[m.group(2)]):
                    bad.append((part, "%s 에 `## %s` 절이 없거나 비었다" % (m.group(1), m.group(2))))
                elif m.group(3) and not [l for l in _norm_lines(t.by[m.group(2)]) if re.match(r"^%s\.\s" % m.group(3), l)]:
                    bad.append((part, "`## %s` 에 %s번 항목이 없다" % (m.group(2), m.group(3))))
                else:
                    ok.append(part)
            elif re.search(r"[A-Z]{2,4}-\d", part):
                bad.append((part, "참조 형식이 틀렸다"))
            elif part in d.by:
                (ok.append(part) if not _is_none(d.by[part]) else bad.append((part, "이 문서에서 내용이 없는 절이다")))
            else:
                unchecked.append(part)
        return ok, bad, unchecked

    def _check_map_state_needs(self, d, flows, used):
        """구분해야 할 상태를 빠뜨렸는가 — 적어 둔 상태가 있는지와 따로 본다 (스펙 0137). 기준은 화면 정의서의 구조다.
        ① 출발: 이동을 가리키는 요소가 그 화면의 기본 화면에 없고 정상 화면과 구분하는 종류(권한 없음)의 상태 그림에만 있으면, 그 이동은
        그 상태에서 나간다 — `- 시작 상태:` 가 없거나 다른 상태를 가리키면 D12. 적은 시작 상태의 그림에 그 요소가 없어도 D12.
        ② 도착: 같은 시작 화면·같은 작업·같은 도착 화면의 이동이 조건만 달리 둘 이상이고, 도착 화면에 그 화면에 머무는(화면 변화가 이동이
        아닌) 구분 종류의 상태가 있으면, 그 묶음의 어느 이동도 `- 도착 상태:` 를 적지 않은 것은 D12.
        그림의 묶음에 들지 않은 이동은 상태를 적을 자리가 없어 실패 대신 확인 필요로 알린다 — 예전 문서를 막지 않는다."""
        report = lambda ids, msg: (self.fail("D12", d.id, d.rel, msg) if any(i in used for i in ids)
                                   else self.note("화면", d.id, d.rel, "확인 필요: " + msg))
        facts = self._scr_facts()
        states = {}
        for sec in render_planning.MAP_GROUP_SECTIONS:
            states.update(render_planning.map_states(d.by.get(sec, [])))
        kinds = render_planning.DISTINCT_KINDS
        for f in flows:
            mv, a = f.get("이동 ID", "").strip(), f.get("시작 화면", "").strip()
            hit = facts.get(a, {}).get("trig", {}).get(mv)
            if not hit:
                continue
            n, name, drawn = hit
            st = facts[a]["states"]
            only = sorted(s for s in drawn if s != "기본")
            need = bool(only) and "기본" not in drawn and all(st.get(s, {}).get("종류") in kinds for s in only)
            got = states.get((mv, "시작"))
            if need and not got:
                report([mv], "%s 의 누르는 요소 %s `%s` 는 %s 의 %s 상태에만 있다 — 그 이동의 묶음에 "
                          "`- 시작 상태: %s <보이는 이름> (%s)` 를 적는다(스펙 0137)"
                       % (mv, n, name, a, "·".join("%s(%s)" % (s, st[s].get("종류")) for s in only), mv, only[0]))
            elif got and drawn and got[1] in st and got[1] not in drawn and any(v for v in drawn):
                self.fail("D12", d.id, d.rel, "%s 의 `- 시작 상태:` `%s` 의 그림에는 누르는 요소 %s `%s` 가 없다 — 그 요소가 있는 상태는 %s 다"
                          % (mv, got[1], n, name, "·".join(sorted(drawn))))
        groups = {}
        for f in flows:
            key = (f.get("시작 화면", "").strip(), f.get("작업", "").strip(), f.get("다음 화면", "").strip())
            if key[0] != key[2] and f.get("이동 ID", "").strip() not in ("", "-"):
                groups.setdefault(key, []).append(f)
        for (a, act, b), fs in groups.items():
            stay = [s for s, r in facts.get(b, {}).get("states", {}).items()
                    if r.get("종류") in kinds and "이동" not in state_changes(r.get("화면 변화", ""))]
            if len({f.get("조건", "").strip() for f in fs}) < 2 or not stay:
                continue
            ids = [f.get("이동 ID", "").strip() for f in fs]
            # 정상 상태를 적었다고 통과시키지 않는다 — 그 화면에 머무는 구분 종류의 상태로 도착하는 이동이 하나는 있어야 한다
            if not any(states.get((i, "도착"), ("", ""))[1] in stay for i in ids):
                normal = ["%s(%s)" % (i, states[(i, "도착")][1]) for i in ids if (i, "도착") in states]
                where = [("`## %s` `### %s`" % (s, title)) for s in render_planning.MAP_GROUP_SECTIONS
                         for title, gids in render_planning.map_groups(d.by.get(s, [])) if set(ids) & set(gids)]
                report(ids, ("%s 에 적은 도착 상태는 정상 상태 %s 뿐이다. " % (" · ".join(where) or "묶음", ", ".join(normal)) if normal else "")
                       + "%s 는 %s 에서 같은 작업으로 %s 에 가고 조건만 다르다. %s 에는 그 화면에 머무는 %s 상태(%s)가 있다 — "
                          "그 상태로 도착하는 이동에 `- 도착 상태: <이동 ID> <보이는 이름> (상태 이름)` 을 %s 에 적는다(스펙 0137 · 0138)"
                       % ("·".join(ids), a, b, b, "·".join(kinds), "·".join(stay),
                          " · ".join("`## %s` `### %s`" % (s, title) for s in render_planning.MAP_GROUP_SECTIONS
                                     for title, gids in render_planning.map_groups(d.by.get(s, [])) if set(ids) & set(gids))
                          or "`## 조건에 따른 이동` 의 그 이동 묶음"))

    def _check_moves(self, d):
        """D12 — 화면 구조의 화면 흐름과 화면 정의서의 화면 이동이 같은 화면 사이 이동을 말하는가.
        둘 다 넘기는 값을 적었으면 값도 같아야 한다 (스펙 0125)."""
        rows = d.table("화면 흐름")
        if not rows or _is_none(d.by.get("화면 흐름", [])):
            return
        for c in rows[1:]:
            r = dict(zip(rows[0], c))
            for msg in self._open_value_issues(None, r, ("넘기는 값",)):
                self.fail("D12", d.id, d.rel, "`## 화면 흐름` 의 %s — %s" % (c[0], msg))
        if "이동 ID" in rows[0]:
            self._check_move_ids(d, rows)
            return
        norm = lambda v: frozenset(p.strip() for p in re.split(r"[·,]|와 |과 ", v or "") if p.strip() and p.strip() not in ("없음", "-"))
        cols = rows[0]
        mine = {}
        for c in rows[1:]:
            r = dict(zip(cols, c))
            a, b = r.get("시작 화면", "").strip(), r.get("다음 화면", "").strip()
            if SCR_ID_RX.match(a) and SCR_ID_RX.match(b) and a != b and a in self.by_id:
                mine.setdefault((a, b), set()).add(norm(r["넘기는 값"]) if "넘기는 값" in r else None)
        theirs = {}
        for s in (x for x in self.docs if x.kind == "SCR"):
            mv = s.table("화면 이동")
            if not mv or _is_none(s.by.get("화면 이동", [])):
                continue
            for c in mv[1:]:
                r = dict(zip(mv[0], c))
                b = r.get("이동할 화면", "").strip()
                if SCR_ID_RX.match(b) and b != s.id:
                    theirs.setdefault((s.id, b), set()).add(norm(r["넘기는 값"]) if "넘기는 값" in r else None)
        for a, b in sorted(set(mine) - set(theirs)):
            self.fail("D12", d.id, d.rel, "`## 화면 흐름` 의 %s → %s 가 %s 의 `## 화면 이동` 에 없다" % (a, b, a))
        for a, b in sorted(set(theirs) - set(mine)):
            if a in self.by_id:
                self.fail("D12", d.id, d.rel, "%s 의 `## 화면 이동` 이 %s 로 가는데 `## 화면 흐름` 에 없다" % (a, b))
        for key in sorted(set(mine) & set(theirs)):
            x, y = mine[key] - {None}, theirs[key] - {None}
            if x and y and x != y:
                self.fail("D12", d.id, d.rel, "%s → %s 의 넘기는 값이 화면 흐름(%s)과 화면 정의서(%s)에서 다르다"
                          % (key[0], key[1], " / ".join("·".join(sorted(v)) or "없음" for v in x),
                             " / ".join("·".join(sorted(v)) or "없음" for v in y)))

    def _decision(self, scr, uid):
        """화면 정의서 scr 의 UI 결정 uid 의 결정 상태. 없으면 None."""
        doc = self.by_id.get(scr)
        if doc is None or getattr(doc, "kind", "") != "SCR":
            return None
        return {x["ID"]: x["결정"] for x in (self.ui_decisions(doc) or [])}.get(uid)

    def _open_value_issues(self, scr, row, cols):
        """이동 행의 제안 표시 결함. 값 앞 `제안 UI-14:` 는 정하지 않은 결정이어야 하고, 출처가 정하지 않은 결정을
        가리키면 행 어딘가에 그 제안 표시가 있어야 한다 — 미확정 동작을 확정 이동처럼 적지 않는다 (스펙 0126)."""
        out, marked = [], set()
        for col in cols:
            m = VALUE_PROPOSAL_RX.match(row.get(col, "").strip())
            if not m:
                continue
            key = (m.group(1) or scr, m.group(2))
            marked.add(key)
            if key[0] is None:
                out.append("%s 의 `제안 %s` 는 화면 ID 를 함께 쓴다(`제안 SCR-001 %s:`)" % (col, key[1], key[1]))
            elif self._decision(*key) not in OPEN_UI:
                out.append("%s 가 `제안 %s` 인데 %s 의 그 결정이 제안·재검토 필요가 아니다" % (col, key[1], key[0]))
        if row.get("이동할 화면", "").startswith(UI_PROPOSAL) or not any(c in row for c in cols):
            return out      # 값 칸이 없는 예전 표는 출처의 결정 ID 가 곧 제안 표시다 (스펙 0114)
        for k, v in row.items():
            if k != "출처":
                marked |= {(m.group(1) or scr, m.group(2)) for m in re.finditer(r"제안\s+(?:(SCR-\d{3})\s+)?(UI-\d{2})", v)}
        for m in UI_CITE_RX.finditer(row.get("출처", "")):
            key = (m.group(1) or scr, m.group(2))
            if key[0] and self._decision(*key) in OPEN_UI and key not in marked:
                out.append("출처 %s 는 정하지 않은 결정인데 이동이 확정처럼 적혀 있다 — 그 결정에서 온 값 앞에 `제안 %s:` 를 쓴다"
                           % (" ".join(x for x in key if x), key[1]))
        return out

    def _check_ui_approvals(self, d, dec):
        """D12 — 결정 기록과 승인 기록 칸, 확정 결정을 바꾸는 제안의 연결 (스펙 0131).
        기록이 가리키는 결정·날짜가 맞는지는 기계로 본다. 기록의 질문과 지금 문서의 뜻이 같은지, 승인 범위가 충분한지는
        사람이 본다. 그래서 `확정` 이라는 글자나 실패 0건으로 승인을 갈음하지 않고, 근거 기록이 없는 결정을 따로 알린다."""
        records = self.ui_records(d)
        if records is None:
            self.fail("D12", d.id, d.rel, "`## 결정 기록` 표의 머리 행이 %s 가 아니다" % " | ".join(UI_RECORD_HEADER))
            records = {}
        for rid, r in records.items():
            if not UI_RECORD_RX.match(rid):
                self.fail("D12", d.id, d.rel, "결정 기록 ID `%s` 는 `DR-01` 형식이다" % rid)
            if not UI_DATE_RX.search(r["일시"]):
                self.fail("D12", d.id, d.rel, "결정 기록 %s 의 일시에 날짜(`2026-11-25`)가 없다" % rid)
            for did in [i.strip() for i in r["결정"].split(",") if i.strip()]:
                if did not in dec:
                    self.fail("D12", d.id, d.rel, "결정 기록 %s 가 가리키는 %s 가 `## UI 결정` 에 없다" % (rid, did))
            for col in ("제시한 질문과 선택지", "고른 답", "적용 범위", "출처"):
                if not r[col].strip():
                    self.fail("D12", d.id, d.rel, "결정 기록 %s 의 `%s` 칸이 비었다 — 무엇을 보였고 무엇을 받았는지 다시 찾을 수 있게 쓴다"
                              % (rid, col))
        unverified, unchosen = [], []
        for did, x in dec.items():
            for rid in [r.strip() for r in x.get("승인 기록", "").split(",") if r.strip()]:
                if rid not in records:
                    self.fail("D12", d.id, d.rel, "UI 결정 %s 의 승인 기록 %s 가 `## 결정 기록` 에 없다" % (did, rid))
                elif did not in [i.strip() for i in records[rid]["결정"].split(",")]:
                    self.fail("D12", d.id, d.rel, "UI 결정 %s 의 승인 기록 %s 는 이 결정을 가리키지 않는다" % (did, rid))
                elif not set(UI_DATE_RX.findall(records[rid]["일시"])) & set(UI_DATE_RX.findall(x["근거"])):
                    self.fail("D12", d.id, d.rel, "UI 결정 %s 의 근거 날짜와 승인 기록 %s 의 일시가 다르다 — 다른 날의 답을 근거로 다시 쓰지 않는다"
                              % (did, rid))
            if x["결정"] in ("확정", "보류", "제외") and self.ui_approval(x, records) != "확인됨":
                unverified.append(did)
            if x.get("_full") and x["결정"] in ("확정", "보류", "제외") and not x.get("선택한 동작", "").strip():
                unchosen.append(did)
            m = UI_CHANGE_RX.match(x["질문"])
            if not m:
                continue
            target = dec.get(m.group(1))
            if not target:
                self.fail("D12", d.id, d.rel, "UI 결정 %s 가 바꾸려는 %s 가 `## UI 결정` 에 없다" % (did, m.group(1)))
            elif x["결정"] in OPEN_UI and target["결정"] != "확정":
                self.fail("D12", d.id, d.rel, "UI 결정 %s 는 %s 를 바꾸는 제안인데 %s 가 확정이 아니다 — 정하지 않은 결정은 그 행의 권장안을 고친다"
                          % (did, m.group(1), m.group(1)))
            elif x["결정"] == "확정" and target["결정"] == "확정":
                self.fail("D12", d.id, d.rel, "%s 와 그것을 바꾸는 %s 가 모두 확정이다 — 바꾸는 결정을 확정하면 원래 결정은 `제외` 로 바꾼다"
                          % (m.group(1), did))
            elif x["결정"] == "확정" and target["결정"] != "제외":
                self.fail("D12", d.id, d.rel, "%s 를 대신하는 %s 가 확정인데 %s 가 `%s` 다 — 대체된 결정은 `제외` 로 두고 화면은 `%s로 대체됨` 으로 보인다(스펙 0132)"
                          % (m.group(1), did, m.group(1), target["결정"], did))
            elif x["결정"] in OPEN_UI:
                self.note("검토", d.id, d.rel, "확정한 %s 에 변경 제안 %s 가 있다 — 사용자가 정하기 전까지 %s 가 기준이고, 변경안을 확정처럼 쓰지 않는다"
                          % (m.group(1), did, m.group(1)))
        if unverified:
            self.note("검토", d.id, d.rel, "정한 결정 %d건의 승인 근거를 다시 찾을 수 없다: %s — 문서 상태는 정했지만 근거 확인은 미완료다. "
                      "`## 결정 기록` 에 보인 질문·선택지와 고른 답을 쓰고 `승인 기록` 칸에 그 기록을 가리킨다(스펙 0131)"
                      % (len(unverified), ", ".join(unverified)))
        if unchosen:
            self.note("설명", d.id, d.rel, "정한 결정 %d건에 `선택한 동작` 이 비었다: %s — 권장안대로라고 쓰지 않고 고른 동작과 조건을 풀어 쓴다(스펙 0131)"
                      % (len(unchosen), ", ".join(unchosen)))

    def _check_layout_proposals(self, d, lay, dec):
        """D12 — 제안 표시와 조작 가능 여부가 설명과 맞는가 (스펙 0126).
        `(제안 UI-13)` 은 정하지 않은 결정이어야 하고, 정하지 않은 결정을 근거로 든 설명의 대상은 그 제안 표시 안에 있어야 한다.
        쓸 수 없게 그린 대상의 설명에는 `제한` 항목이 있어야 한다. 시안 변형(`제안 UI-01`)은 화면 전체가 제안이라 따로 표시하지 않는다."""
        open_ = {k for k, x in dec.items() if x.get("결정") in OPEN_UI}
        st = d.table("화면 상태") or []
        busy = {dict(zip(st[0], r)).get("상태", "") for r in st[1:] if dict(zip(st[0], r)).get("종류") == "처리 중"} if st else set()
        for v in lay["variants"]:
            where = "`### %s · %s`" % (v["state"], v["device"])
            sketch = PROPOSAL_RX.match(v["state"])
            # 처리 중 상태에서 쓸 수 없게 그린 것은 공통 입력 규칙이 `제한` 을 정했으면 설명에 되풀이하지 않는다 (스펙 0229)
            by_rule = v["state"] in busy and "제한" in self.common_rules()
            for node, _ in tags(v):
                for tag in node.get("tag") or []:
                    if tag not in open_:
                        self.fail("D12", d.id, d.rel, "%s 의 `(제안 %s)` 가 `## UI 결정` 의 제안·재검토 필요 결정이 아니다" % (where, tag))
            for n, targets in note_targets(v).items():
                x = lay["notes"].get(n)
                if not x:
                    continue
                cited = {m.group(2) for k, val in x["basis"] for m in UI_CITE_RX.finditer(val) if not m.group(1)} & open_
                for node, here in targets:
                    missing = sorted(cited - here - ({sketch.group(1)} if sketch else set()))
                    if missing and not sketch:
                        self.fail("D12", d.id, d.rel, "%s 의 %s번 대상이 정하지 않은 결정 %s 를 따르는데 그 자리에 `(제안 %s)` 표시가 없다"
                                  % (where, n, "·".join(missing), missing[0]))
                    disabled = node.get("flag") == "비활성" or (node["kind"] in ("행", "항목") and any(
                        b.group(2) == "비활성" and b.group(3) == n for b in BTN_RX.finditer(node["text"])))
                    if disabled and not by_rule and not any(k == "제한" for k, _ in x["items"]):
                        self.fail("D12", d.id, d.rel, "%s 의 %s번을 쓸 수 없게 그렸는데 설명에 `- 제한:` 이 없다" % (where, n))
        for n, x in lay["notes"].items():
            for k, val in x["items"]:
                m = ITEM_PROPOSAL_RX.match(val)
                if m and m.group(1) not in open_:
                    self.fail("D12", d.id, d.rel, "`### 설명` %s번 `%s` 가 `제안 %s` 인데 그 결정이 제안·재검토 필요가 아니다" % (n, k, m.group(1)))
        # 의미 판단이 필요한 것은 검토 항목으로만 낸다: 제안이 확정 결정을 언급하면 바꾸는지 사람이 본다
        for k in sorted(open_):
            refs = sorted({m.group(2) for m in UI_CITE_RX.finditer(dec[k].get("권장안", "")) if not m.group(1)}
                          - open_ - {k})
            fixed = [r for r in refs if dec.get(r, {}).get("결정") == "확정"]
            if fixed:
                self.note("검토", d.id, d.rel, "제안 %s 의 권장안이 확정 결정 %s 를 언급한다 — 확정 내용을 바꾸는지 사람이 확인한다"
                          % (k, "·".join(fixed)))

    def _check_move_ids(self, d, rows):
        """D12 — 이동 ID 로 화면 흐름 한 행과 화면 정의서 화면 이동 한 행을 맞춘다 (스펙 0126).
        같은 화면 사이 이동이라도 조건이 다르면 ID 가 다르다. 한 행에 ID 를 하나만 쓴다 — 합치면 조건별 값의 차이가 사라진다."""
        norm = lambda v: frozenset(p.strip() for p in re.split(r"[·,]|와 |과 ", v or "") if p.strip() and p.strip() not in ("없음", "-"))

        def value(text, scr):
            m = VALUE_PROPOSAL_RX.match((text or "").strip())
            if m:
                return (m.group(1) or scr, m.group(2)), norm(m.group(3))
            return None, norm(text)
        flows, seen_pair = {}, {}
        for c in rows[1:]:
            r = dict(zip(rows[0], c))
            mid = r.get("이동 ID", "").strip()
            if not MOVE_ID_RX.match(mid):
                self.fail("D12", d.id, d.rel, "`## 화면 흐름` 의 이동 ID `%s` 는 `MV-01` 모양이 아니다" % mid)
                continue
            if mid in flows:
                self.fail("D12", d.id, d.rel, "`## 화면 흐름` 의 이동 ID %s 가 두 번 나온다" % mid)
            flows[mid] = r
            pair = (r.get("시작 화면", "").strip(), r.get("다음 화면", "").strip(), r.get("조건", "").strip())
            if pair in seen_pair:
                self.fail("D12", d.id, d.rel, "`## 화면 흐름` 의 %s 와 %s 가 같은 화면 사이 이동인데 조건으로 구별되지 않는다"
                          % (seen_pair[pair], mid))
            seen_pair[pair] = mid
        used = {}
        for s in (x for x in self.docs if x.kind == "SCR"):
            mv = s.table("화면 이동")
            if not mv or _is_none(s.by.get("화면 이동", [])) or "이동 ID" not in mv[0]:
                continue
            for c in mv[1:]:
                r = dict(zip(mv[0], c))
                ids = [p.strip() for p in r.get("이동 ID", "").split(",") if p.strip() and p.strip() != "-"]
                target = r.get("이동할 화면", "").strip()
                label = "%s 의 `%s`" % (s.id, r.get("동작", ""))
                if not ids:
                    if SCR_ID_RX.match(target) and target != s.id:
                        self.fail("D12", d.id, d.rel, "%s 는 화면 사이 이동인데 이동 ID 가 없다" % label)
                    continue
                if len(ids) > 1:
                    self.fail("D12", d.id, d.rel, "%s 가 이동 %s 를 한 행에 합쳤다 — 조건이 다른 이동은 행을 나눈다" % (label, "·".join(ids)))
                for mid in ids:
                    f = flows.get(mid)
                    if f is None:
                        self.fail("D12", d.id, d.rel, "%s 의 이동 ID %s 가 `## 화면 흐름` 에 없다" % (label, mid))
                        continue
                    used.setdefault(mid, []).append(s.id)
                    a, b = f.get("시작 화면", "").strip(), f.get("다음 화면", "").strip()
                    if b != target or s.id not in (a, b):
                        self.fail("D12", d.id, d.rel, "%s 의 %s 는 화면 흐름에서 %s → %s 인데 이 행은 %s → %s 다"
                                  % (label, mid, a, b, s.id, target))
                        continue
                    mine, theirs = value(f.get("넘기는 값"), None), value(r.get("넘기는 값"), s.id)
                    if mine[1] != theirs[1]:
                        self.fail("D12", d.id, d.rel, "%s 의 넘기는 값이 화면 흐름(%s)과 화면 정의서(%s)에서 다르다"
                                  % (mid, "·".join(sorted(mine[1])) or "없음", "·".join(sorted(theirs[1])) or "없음"))
                    elif mine[0] != theirs[0]:
                        self.fail("D12", d.id, d.rel, "%s 의 넘기는 값 결정 상태가 화면 흐름(%s)과 화면 정의서(%s)에서 다르다"
                                  % (mid, " ".join(mine[0]) if mine[0] else "확정", " ".join(theirs[0]) if theirs[0] else "확정"))
        for mid, f in flows.items():
            a, b = f.get("시작 화면", "").strip(), f.get("다음 화면", "").strip()
            src = self.by_id.get(a)
            if SCR_ID_RX.match(a) and SCR_ID_RX.match(b) and a != b and src is not None and a not in used.get(mid, []):
                mv = src.table("화면 이동") or [[]]
                if "이동 ID" in mv[0]:
                    self.fail("D12", d.id, d.rel, "`## 화면 흐름` 의 %s(%s → %s)를 %s 의 `## 화면 이동` 이 가리키지 않는다" % (mid, a, b, a))

    def _check_ux(self, d):
        """주의 — 화면 UX 공통 기준의 적용. 관점마다 적용 방식이나 `해당 없음: 이유` 를 쓴다. 사용성은 사람이 본다 (스펙 0114)."""
        if "UX 적용" not in d.by:
            self.note("화면", d.id, d.rel, "`## UX 적용` 이 없다 — planning-screens.md `## UX 공통 기준` 의 관점마다 이 화면의 적용 방식이나 해당 없음을 쓴다")
            return
        have = {r[0] for r in (d.table("UX 적용") or [])[1:] if r}
        need = ["이동", "접근성"]
        inputs = [r for r in (d.table("입력 항목") or [])[1:] if len(r) > 1]
        if inputs:
            need.append("입력")
        if any(r[1] in ("글자", "여러 줄 글자") for r in inputs):
            need.append("한국어 입력")
        kinds = {dict(zip(d.table("화면 상태")[0], r)).get("종류") for r in (d.table("화면 상태") or [])[1:]}
        if kinds & {"처리 중", "결과 모름", "실패"}:
            need.append("요청")
        if "데이터 없음" in kinds:
            need.append("빈 상태")
        missing = [a for a in need if a not in have]
        if missing:
            self.note("화면", d.id, d.rel, "`## UX 적용` 에 이 화면에 걸리는 관점 %s 가 없다" % "·".join(missing))

    def _scr_source(self, src, allowed, text, dec=None, cited=None):
        """출처 칸 하나의 결함 문구. `[UI 제안]` 이거나 원본 위치·`UI-01`·확인 항목·비기능 요구 위치를 쉼표로 나눈 것이다."""
        dec = dec if dec is not None else {}
        cited = cited if cited is not None else set()
        src = src.strip()
        if not src:
            return ["출처 칸이 비었다 — 원본 위치나 `%s` 를 쓴다" % UI_PROPOSAL]
        if src == UI_PROPOSAL:
            return []
        out, lines_cited = [], []
        for part in [p.strip() for p in src.split(",") if p.strip()]:
            if UI_ID_RX.match(part):
                if part not in dec:
                    out.append("출처 %s 가 이 화면의 `## UI 결정` 에 없다" % part)
                else:
                    cited.add(part)
                    if dec[part]["결정"] == "제외":
                        out.append("제외된 UI 결정 %s 를 따르는 행이 남았다 — 행을 지우거나 결정을 바꾼다" % part)
                continue
            if Q_ID_RX.match(part):
                if not self._q_answers().get(part):
                    out.append("출처 %s 가 없거나 답이 없는 확인 항목이다" % part)
                else:
                    lines_cited.append(self._q_answers()[part])
                continue
            m = re.match(r"^(NFR-\d{3})\s+요구 항목\s+(\d+)$", part)
            if m:
                t = self.by_id.get(m.group(1))
                rows = (t.table("요구 항목") or [])[1:] if t else []
                if not t or int(m.group(2)) > len(rows):
                    out.append("출처 %s 가 가리키는 비기능 요구 행이 없다" % part)
                else:
                    lines_cited.append(" ".join(rows[int(m.group(2)) - 1]))
                continue
            m = re.match(r"^((?:FN|POL)-\d{3})\s+(.+?)(?:\s+(\d+))?$", part)
            if not m:
                out.append("출처 `%s` 의 형식이 틀렸다 — `FN-001 기본 흐름 2`·`UI-01`·`Q-01` 처럼 쓴다" % part)
                continue
            did, sec, num = m.group(1), m.group(2), m.group(3)
            if did not in allowed:
                out.append("출처 %s 가 관련 기능·정책 ID 에 없다" % did)
                continue
            t = self.by_id.get(did)
            if t is None:
                continue
            if sec not in t.by:
                out.append("출처 %s 에 `## %s` 절이 없다" % (did, sec))
                continue
            lines = _norm_lines(t.by[sec])
            if num:
                hit = [l for l in lines if re.match(r"^%s\.\s" % num, l)]
                if not hit:
                    out.append("출처 %s `## %s` 에 %s번 항목이 없다" % (did, sec, num))
                    continue
                lines = hit
            lines_cited += lines
            if any(UNDECIDED in l for l in lines) and UNDECIDED not in text:
                out.append("출처 %s %s%s 에 [미결정] 이 있는데 이 행에 [미결정] 표시가 없다"
                           % (did, sec, (" " + num) if num else ""))
        # 수치 정합성 — 행의 숫자는 출처 줄에 있어야 한다. UI 결정만 가리킨 행은 대조할 원본 줄이 없다 (스펙 0104 §2.3)
        if lines_cited and not out:
            strip = lambda s: re.sub(r"(?:FN|POL|REQ|NFR|SCR|RQD|TR|PRE|Q|UI)-\d+", " ", s)
            have = set(re.findall(r"\d+(?:\.\d+)?", strip(" ".join(lines_cited))))
            extra = [n for n in dict.fromkeys(re.findall(r"\d+(?:\.\d+)?", strip(text))) if n not in have]
            if extra and not any(UI_ID_RX.match(p.strip()) for p in src.split(",")):
                out.append("숫자 %s 가 출처 원본 줄에 없다 — 원본의 값을 쓰거나 `%s` 로 둔다" % (", ".join(extra), UI_PROPOSAL))
        return out

    def _check_screen_coverage(self):
        """주의 — 출시 범위 기능의 화면 연결. 화면 정의서가 하나라도 있는 저장소에서만 본다 (스펙 0114 §2.2)."""
        if not any(d.kind == "SCR" for d in self.docs):
            return
        if not hasattr(self, "req_scope"):
            self._req_index()
        for d in self.docs:
            if d.kind != "FN" or not d.id or d.state == "폐기":
                continue
            scope = [self.req_scope.get(r) for r in d.req_refs()]
            if not scope or all(s in ("후속", "제외") for s in scope):
                continue
            screens = self.screens_of(d.id)
            none = screen_none(d)
            if not screens and not none:
                self.note("화면", d.id, d.rel, "출시 범위 기능인데 수행 화면이 없다 — 화면 정의서의 관련 기능 ID 에 넣거나, "
                          "화면이 필요 없으면 `## 화면` 에 `없음: 이유` 를 쓴다")
            elif screens and none:
                self.note("화면", d.id, d.rel, "`## 화면` 이 없음인데 %s 가 이 기능을 가리킨다" % ", ".join(s.id for s in screens))

    def reviews_of(self, fid):
        return [d for d in self.docs if d.kind == "TR" and d.target() == fid]

    def _check_header(self, d):
        keys = HEADERS[d.kind]
        if d.header is None:
            self.fail("D6", d.id, d.rel, "제목 아래 머리표가 없다")
            return
        for k in keys:
            if k not in d.header:
                self.fail("D6", d.id, d.rel, "머리표에 `%s` 칸이 없다" % k)
        h = {k: _ws(v) for k, v in d.header.items()}
        if "ID" in h and h["ID"] != d.id:
            self.fail("D6", d.id, d.rel, "머리표 ID(%s)가 제목의 ID 와 다르다" % h["ID"])
        if d.id and not d.path.name.startswith(d.id):
            self.fail("D6", d.id, d.rel, "파일 이름이 ID(%s)로 시작하지 않는다" % d.id)
        sec_id = d.value(d.expected[0])
        if sec_id and sec_id != d.id:
            self.fail("D6", d.id, d.rel, "`## %s` 절(%s)이 제목의 ID 와 다르다" % (d.expected[0], sec_id))
        if "상태" in h and h["상태"] != d.state:
            self.fail("D6", d.id, d.rel, "머리표 상태(%s)가 `## 상태` 절(%s)과 다르다" % (h["상태"], d.state))
        if d.kind == "FN":
            if "참조 정책 ID" in h:
                hv = set() if h["참조 정책 ID"] in ("없음", "-") else set(_ids_in(h["참조 정책 ID"], "POL"))
                if hv != set(d.policy_refs()):
                    self.fail("D6", d.id, d.rel, "머리표 참조 정책 ID(%s)가 `## 참조 정책 ID` 절(%s)과 다르다"
                              % (", ".join(sorted(hv)) or "없음", ", ".join(sorted(set(d.policy_refs()))) or "없음"))
            if "근거 요구" in h:
                reqs = d.req_refs()
                same = ((set(_ids_in(h["근거 요구"], "REQ")) == set(reqs)) if reqs
                        else (_basis_text([h["근거 요구"]]) == _basis_text(_norm_lines(d.by.get("근거 요구", [])))))
                if not same:
                    self.fail("D6", d.id, d.rel, "머리표 근거 요구가 `## 근거 요구` 절과 다르다")
        elif d.kind == "POL":
            if "정책명" in h and h["정책명"] != _ws(d.name):
                self.fail("D6", d.id, d.rel, "머리표 정책명(%s)이 제목의 이름(%s)과 다르다" % (h["정책명"], d.name))
        elif d.kind in ("NFR", "RQD"):
            pass    # 머리표 칸은 ID(·상태)뿐이고 위에서 대조했다
        else:
            # 검토서 — 머리표의 값 칸은 같은 이름 절의 첫 줄과 같다
            for k in keys[1:]:
                if k in h and k in d.by and h[k] != d.first(k):
                    self.fail("D6", d.id, d.rel, "머리표 %s(%s)가 `## %s` 절(%s)과 다르다" % (k, h[k], k, d.first(k)))

    def _check_approvals(self):
        rel = "%s/%s" % (PLAN_DIR, APPROVALS)
        for n in self.case_variants:
            self.fail("D5", "", n, "승인 대장 이름이 `%s` 와 대소문자만 다르다 — 이 파일은 승인으로 세지 않는다" % rel)
        for f in self.plan.iterdir():
            n = "%s/%s" % (PLAN_DIR, f.name)
            if f.name.lower() == APPROVALS and f.name != APPROVALS and n not in self.case_variants:
                self.fail("D5", "", n, "승인 대장 이름이 `%s` 와 대소문자만 다르다 — 이 파일은 승인으로 세지 않는다" % rel)
        if self.wt_text is None:
            return
        rows, hdr = parse_approvals(self.wt_text)
        for msg in hdr:
            self.fail("D5", "", rel, msg)
        if not hdr and not rows and not self.wt_text.strip():
            return
        for i, rid, msg in approval_row_defects(rows):
            self.fail("D5", rid, rel, "%d행: %s" % (i, msg))
        for i, c in rows:
            if c and ID_RX.match(c[0]) and c[0] not in self.by_id:
                self.fail("D5", c[0], rel, "%d행이 없는 문서 ID 를 가리킨다" % i)

    def features_referring(self, tid):
        """정책 ID·요구사항 ID 를 참조하는 기능. `--impact` 와 렌더의 정책 화면이 함께 쓴다 (ADR 0087 결정 5)."""
        return [d for d in self.docs if d.kind == "FN"
                and (tid in d.policy_refs() if tid.startswith("POL-") else tid in d.req_refs())]

    # 인계 검증 H1~H8
    def handoff_failures(self, fid):
        """기능 하나의 인계 실패 [(조건, ID, 경로, 문구)]. `fails` 에 더하지 않는다. 렌더가 기능별로 쓴다."""
        d = self.by_id.get(fid)
        if d is None or d.kind != "FN":
            return [("H1", fid, "-", "인계 대상 기능이 없다")]
        if d.state == "폐기":
            return [("H1", fid, d.rel, "인계 대상 기능이 폐기다")]
        out = []
        st = self.status(d)
        if st != APPROVED:
            out.append(("H2", fid, d.rel, "기능이 승인 상태가 아니다 (계산 상태: %s)" % st))
        left = d.unresolved_kinds((UNDECIDED, HYPOTHESIS))
        if left:
            out.append(("H3", fid, d.rel, "%s 이 남아 있다" % "·".join(left)))
        basis = d.value("근거 요구")
        if not (d.req_refs() or any(l.lstrip("- ").startswith("출처:") for l in _norm_lines(d.by.get("근거 요구", [])))):
            out.append(("H4", fid, d.rel, "근거 요구가 요구사항 ID 도 `출처:` 도 아니다: %s" % (basis or "(비었다)")))
        if not hasattr(self, "req_scope"):
            self._req_index()
        for r in dict.fromkeys(d.req_refs()):
            sc = self.req_scope.get(r)
            if sc is not None and sc != "MVP":
                # 첫 출시가 아닌 요구에 근거한 기능은 넘기지 않는다 (ADR 0093 결정 4)
                out.append(("H4", fid, d.rel, "근거 요구 %s 의 출시 범위가 `%s` 다 — MVP 요구에 근거한 기능만 인계한다"
                            % (r, sc or "(없다)")))
            if sc is not None and self.rqd_verdict(r) == "차단":
                # 검증에서 막힌 요구에 근거한 기능은 넘기지 않는다 (ADR 0094 결정 5)
                out.append(("H4", fid, d.rel, "근거 요구 %s 가 든 요구사항 정의서의 검증 결과가 `차단` 이다" % r))
        for pid in d.policy_refs():
            p = self.by_id.get(pid)
            if p is None:
                out.append(("H5", fid, d.rel, "참조한 정책 %s 이 없다" % pid))
                continue
            pst = self.status(p)
            if pst != APPROVED:
                out.append(("H5", fid, p.rel, "참조한 정책 %s 이 승인 상태가 아니다 (계산 상태: %s)" % (pid, pst)))
            pleft = p.unresolved_kinds()
            if pleft:
                out.append(("H6", fid, p.rel, "참조한 정책 %s 에 %s 이 남아 있다" % (pid, "·".join(pleft))))
        out += self._h7(d)
        out += self._h8(fid)
        return out

    def _h8(self, fid):
        """H8 — 비기능 요구서가 있고, 승인됐고, 표시가 없다. 대상 기능과 상관없이 모든 인계가 기다린다 (ADR 0090)."""
        live = self.nfr_docs()
        if not live:
            return [("H8", fid, "%s/%s" % (PLAN_DIR, KIND_DIR["NFR"]),
                     "비기능 요구서가 없다 — 요구가 없으면 `요구 항목` 에 `없음` 을 쓴 NFR-001 을 승인한다")]
        n, out = live[0], []
        st = self.status(n)
        if st != APPROVED:
            out.append(("H8", fid, n.rel, "비기능 요구서 %s 이 승인 상태가 아니다 (계산 상태: %s)" % (n.id, st)))
        left = n.unresolved_kinds()
        if left:
            out.append(("H8", fid, n.rel, "비기능 요구서 %s 에 %s 이 남아 있다" % (n.id, "·".join(left))))
        return out

    def _h7(self, d):
        """H7 — 기술 검토서가 있고, 판정이 `차단` 이 아니고, 검토 대상 지문이 지금 기능·참조 정책의 지문과 같다.

        판정은 feasibility-reviewer 가 쓴 값을 그대로 센다. 검토서는 승인 대장의 대상이 아니라서 작업 트리의 파일을
        읽는다 (스펙 0090 §2.4). 개발 저장소의 변경은 보지 않는다 — 기획 문서가 바뀐 것만 낡음으로 친다."""
        trs = self.reviews_of(d.id)
        if not trs:
            return [("H7", d.id, d.rel, "기술 검토서가 없다 — feasibility-reviewer 에게 상세 기술 검토를 맡긴다")]
        tr, out = trs[0], []
        if tr.first("판정") == BLOCK:
            out.append(("H7", d.id, tr.rel, "기술 검토서 %s 의 판정이 `차단` 이다" % tr.id))
        fps = tr.reviewed_fps()
        # 비기능 요구서도 검토 대상이다 — 목표값이 바뀌면 검토가 낡는다. 없으면 H8 이 막으므로 행을 요구하지 않는다
        for x in [d] + [self.by_id[p] for p in d.policy_refs() if p in self.by_id] + self.nfr_docs()[:1]:
            if x.id not in fps:
                out.append(("H7", d.id, tr.rel, "기술 검토서 %s 의 검토 대상 지문에 %s 의 행이 없다" % (tr.id, x.id)))
            elif fps[x.id] != x.fp:
                out.append(("H7", d.id, tr.rel, "기술 검토서 %s 를 쓴 뒤에 %s 가 바뀌었다 — 다시 검토한다" % (tr.id, x.id)))
        return out

    def check_handoff(self, targets):
        if targets is None:
            targets = [d.id for d in self.docs if d.kind == "FN" and d.state != "폐기"]
        for fid in targets:
            self.fails += self.handoff_failures(fid)
        return targets


# ── 출력 ────────────────────────────────────────────────────────────────

def _emit(level, cond, did, rel, msg):
    print("  %-4s  %-4s %-8s %s — %s" % (level, cond, did or "-", rel, msg))


def write_json(path, mode, judge, code, extra=None):
    gate_ledger.counts(0 if judge.fails else 1, len(judge.fails))
    for cond in judge.fails:
        gate_ledger.fail_item(cond[0])   # 조건 부호 (D11 등) — 장부에 싣는 이름이다 (ADR h0143)
    if not path:
        return
    checks = [{"section": c, "status": "fail", "name": "%s %s" % (c, i or "-"), "detail": "%s — %s" % (r, m)}
              for c, i, r, m in judge.fails]
    checks += [{"section": c, "status": "note", "name": "%s %s" % (c, i or "-"), "detail": "%s — %s" % (r, m)}
               for c, i, r, m in judge.notes]
    body = {"tool": NAME, "mode": mode, "target": str(judge.root), "documents": len(judge.docs),
            "pass": 0 if judge.fails else 1, "fail": len(judge.fails), "note": len(judge.notes),
            "checks": checks, "exit": code}
    if extra:
        body.update(extra)
    Path(path).write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print()
    print("  보고  %s (--json)" % path)


def write_skip_json(path, mode, target, reason):
    """미실행(exit 2)도 --json 이 있으면 사유를 남긴다. 호출자가 파일 부재를 통과로 읽지 않게 하려는 것이다."""
    if not path:
        return
    body = {"tool": NAME, "mode": mode, "target": str(target), "documents": 0, "pass": 0, "fail": 0, "note": 0,
            "checks": [], "exit": EXIT_ENVIRONMENT, "skipped": reason}
    Path(path).write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _one_id(text):
    """인자로 받은 ID 하나의 정규형 — 토큰이 하나가 아니면 받은 그대로 둔다(뒤의 형식 판정이 거른다)."""
    toks = id_tokens(text)
    return toks[0][1] if len(toks) == 1 else text.strip()


def gate(args):
    """게이트 장부 선언 (ADR h0140). 판정이면 (노드 id, 대상 경로), 판정하지 않는 호출이면 None."""
    # --render 는 출력 디렉토리 밖에 쓰지 않는다는 계약이 있다 (원본 저장소를 건드리지 않는다).
    # 장부도 그 밖의 쓰기라서, 렌더 실행은 남기지 않는다. 지문·영향 조회는 판정이 아니다
    if (args.fingerprint or args.impact or getattr(args, "render", False) or getattr(args, "figma", False)
            or getattr(args, "book_archive", False) or getattr(args, "edition", None) is not None):
        return None
    return "plan-docs-check", args.target


def run(args):
    json_out = args.json_out or ""
    if json_out and not re.match(r"^(/|[A-Za-z]:[/\\])", json_out):
        json_out = str(Path.cwd() / json_out)
    root = Path(args.target or ".").resolve()
    want_figma = bool(getattr(args, "figma", False))     # --figma 는 --render 를 겸한다 (스펙 0227)
    modes = [m for m, on in (("handoff", args.handoff is not None), ("fingerprint", bool(args.fingerprint)),
                             ("impact", bool(args.impact)), ("render", bool(getattr(args, "render", False)) or want_figma),
                             ("book-archive", bool(getattr(args, "book_archive", False))),
                             ("edition", getattr(args, "edition", None) is not None)) if on]
    mode = modes[0] if modes else "docs"

    def skip(reason):
        print("미실행: %s" % reason)
        write_skip_json(json_out, mode, root, reason)
        return EXIT_ENVIRONMENT

    if len(modes) > 1:
        return skip("--handoff·--fingerprint·--impact·--render·--book-archive·--edition 은 하나만 준다 (받은 것: %s)"
                    % ", ".join("--" + m for m in modes))
    if not root.is_dir():
        return skip("대상 디렉토리 없음 — %s" % args.target)
    if not (root / PLAN_DIR).is_dir():
        return skip("%s/ 가 없다 — 기획 스택 설치본이 아니거나 기획 문서 디렉토리가 없다 (ADR 0086 결정 4)" % PLAN_DIR)
    judge = Judge(root)

    if getattr(args, "book_archive", False):
        return book_archive(root, judge, skip)
    if getattr(args, "edition", None) is not None:
        return add_edition(root, judge, args.edition, skip)

    if args.fingerprint:
        d = judge.by_id.get(args.fingerprint)
        if d is None:
            print("FAIL: %s 문서가 없다" % args.fingerprint)
            return EXIT_FAILURE
        if d.kind == "RQD":
            print(judge.verify_fp(d))
            print("  참고  검증 지문이다 — 승인 지문이 아니다. `## 검증 결과` 의 검증 대상에 앞 12자를 쓴다 (ADR 0094)")
            return EXIT_OK
        if d.kind not in NORMATIVE:
            print("FAIL: 지문은 승인 대상(기능 정의서·정책서·비기능 요구서)만 계산한다 — %s 는 승인 대상이 아니다" % d.id)
            return EXIT_FAILURE
        print(d.fp)
        left = d.unresolved_kinds()
        if left:
            print("  주의  %s 에 %s 이 남아 있다 — 이 지문으로 승인해도 인계 검증은 FAIL 이다" % (d.id, "·".join(left)))
        if d.state != "검토 중":
            print("  주의  %s 의 상태가 `%s` 다 — 승인은 `검토 중` 문서에만 계산된다" % (d.id, d.state))
        return EXIT_OK

    if args.impact:
        tid = _one_id(args.impact)
        if not ID_RX.match(tid) or not tid.startswith(("POL-", "REQ-")):
            print("FAIL: 영향 조회는 정책 ID(POL-001) 또는 요구사항 ID(REQ-001)를 받는다 — %s" % tid)
            return EXIT_FAILURE
        hits = judge.features_referring(tid)
        print("== 영향 조회: %s ==" % tid)
        if tid.startswith("POL-") and tid not in judge.by_id:
            print("  주의  %s 정책서가 없다 — 참조만 남은 기능을 보인다" % tid)
        for d in hits:
            print("  %s  %s  %s" % (d.id, judge.status(d), d.rel))
        print("== 결과: 기능 %d건 ==" % len(hits))
        write_json(json_out, "impact", judge, EXIT_OK,
                   {"impact": tid, "features": [{"id": d.id, "status": judge.status(d), "path": d.rel} for d in hits]})
        return EXIT_OK

    if mode == "render":
        return render(root, judge, json_out, skip, figma=want_figma)

    handoff = args.handoff is not None
    if handoff and not judge.head_ok:
        return skip("인계 검증은 HEAD 커밋의 승인 대장으로 승인을 센다 — %s" % judge.head_why)
    print("== 기획 %s: %s (문서 %d건) ==" % ("인계 검증" if handoff else "문서 검증", root.name, len(judge.docs)))
    if not judge.head_ok:
        print("  참고  %s — 승인 계산 없이 문서 검증만 한다" % judge.head_why)
    judge.check_docs()
    targets = None
    if handoff:
        targets = [_one_id(t) for t in args.handoff.split(",") if t.strip()] or None
        targets = judge.check_handoff(targets)
        print("  대상  %s" % (", ".join(targets) or "(없음)"))
    for c, i, r, m in judge.fails:
        _emit("FAIL", c, i, r, m)
    for c, i, r, m in judge.notes:
        _emit("주의", c, i, r, m)
    if not handoff:
        for d in judge.docs:
            if d.kind in NORMATIVE:
                print("  상태  %-8s %s" % (d.id, judge.status(d)))
            elif d.kind == "TR":
                print("  검토  %-8s %s → %s" % (d.id, d.first("판정") or "-", d.target() or "-"))
    print()
    print("== 결과: 문서 %d / 실패 %d / 주의 %d ==" % (len(judge.docs), len(judge.fails), len(judge.notes)))
    code = EXIT_FAILURE if judge.fails else EXIT_OK
    if handoff and not judge.fails:
        print("인계 대상 기능·참조 정책·비기능 요구서가 전부 승인됐고 [가설]·[미결정] 이 없으며, 기술 검토가 지금 문서 기준으로 통과다.")
    write_json(json_out, mode, judge, code, {"targets": targets} if handoff else None)
    return code


# ── 렌더 (스펙 0089 · ADR 0087) ─────────────────────────────────────────

def _shell_assets():
    """복사할 자산 {이름: 원본 경로} 와 없는 것. 셸은 dev-docs, 포털은 plan-docs-check 스킬이 가진다."""
    skills = ENGINE.parent / ".claude" / "skills"
    src = {n: skills / "dev-docs" / "assets" / n for n in SHELL_ASSETS}
    src.update({n: skills / "plan-docs-check" / "assets" / n for n in PORTAL_ASSETS + BOOK_ASSETS})
    return src, [str(p) for p in src.values() if not p.is_file()]


# ── 판 (스펙 0225 · ADR h0183 결정 4~6) ───────────────────────────────

def _git(root, *a, text=True):
    try:
        if text:
            return subprocess.run(["git"] + list(a), cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
        return subprocess.run(["git"] + list(a), cwd=str(root), capture_output=True)
    except OSError:
        return None


def edition_rows(text):
    """판 기록의 행 [(날짜, 사유)]. 머리와 구분 줄은 뺀다."""
    rows = []
    for l in (text or "").splitlines():
        c = [x.strip() for x in l.strip().strip("|").split("|")] if l.strip().startswith("|") else []
        if len(c) >= 2 and re.match(r"\d{4}-\d{2}-\d{2}$", c[0]):
            rows.append((c[0], c[1]))
    return rows


def editions(root):
    """판 [{label, sha, date, ids, who, note}] — 승인 대장이나 판 기록을 바꾼 커밋 하나가 한 판이고 가장 오래된 것이 v1 이다.

    ids 는 그 판의 대장에서 앞 판에 없거나 지문이 달라진 행의 ID, who 는 그 행들의 승인자다. note 는 그 커밋이 판 기록에
    더한 사유다 (스펙 0232)."""
    rel, erel = "%s/%s" % (PLAN_DIR, APPROVALS), "%s/%s" % (PLAN_DIR, EDITIONS)
    r = _git(root, "log", "--reverse", "--date=short", "--format=%H%x09%ad", "--", rel, erel)
    if r is None or r.returncode:
        return []
    out, prev, said = [], {}, 0
    for line in [l for l in r.stdout.splitlines() if "\t" in l]:
        sha, date = line.split("\t", 1)
        shown = _git(root, "show", "%s:./%s" % (sha, rel))
        rows = {}
        if shown is not None and shown.returncode == 0:
            parsed, _ = parse_approvals(shown.stdout.lstrip("\ufeff"))
            for _, c in parsed:
                if len(c) >= 3 and c[0]:
                    rows.setdefault(c[0], (c[1], c[2]))
        ids = [k for k, v in rows.items() if prev.get(k, ("",))[0] != v[0]]
        noted = _git(root, "show", "%s:./%s" % (sha, erel))
        why = edition_rows(noted.stdout) if noted is not None and noted.returncode == 0 else []
        out.append({"label": "v%d" % (len(out) + 1), "sha": sha, "date": date, "ids": ids,
                    "who": list(dict.fromkeys(rows[k][1] for k in ids if rows[k][1])),
                    "note": " / ".join(x[1] for x in why[said:])})
        prev, said = rows, max(said, len(why))
    return out


def add_edition(root, judge, reason, skip):
    """승인 없이 판을 올린다 — 판 기록에 한 줄을 더한다. 커밋은 사람이 한다 (스펙 0232).

    승인한 문서의 규범 절이 바뀌어 다시 승인해야 하는 문서가 있으면 막는다. 그 문서는 다시 승인하면 그 커밋이 판이 된다."""
    if not judge.head_ok:
        return skip("%s — 판은 git 의 커밋으로 센다" % judge.head_why)
    reason = re.sub(r"\s+", " ", reason or "").strip()
    rel = "%s/%s" % (PLAN_DIR, EDITIONS)
    print("== 판 올리기: %s ==" % root.name)

    def fail(msg):
        print("  FAIL  %s" % msg)
        return EXIT_FAILURE
    if not reason or "|" in reason:
        return fail("사유가 비었거나 `|` 가 들어 있다 — `--edition=\"설정 화면을 나눴다\"` 처럼 한 줄로 쓴다")
    stale = [d.id for d in judge.docs if judge.status(d) == REREVIEW]
    if stale:
        return fail("다시 승인해야 하는 문서가 있다 (%s) — 승인 대장을 고쳐 커밋하면 그 커밋이 새 판이다" % ", ".join(stale))
    st = _git(root, "status", "--porcelain", "--", rel)
    if st is None or st.stdout.strip():
        return fail("%s 에 커밋하지 않은 행이 있다 — 먼저 커밋한다" % rel)
    eds = editions(root)
    if eds and not working_changed(root, eds[-1]["sha"]):
        return fail("마지막 판(%s) 뒤에 바뀐 기획 문서가 없다" % eds[-1]["label"])
    path = root / PLAN_DIR / EDITIONS
    try:
        text = path.read_text(encoding="utf-8") if path.is_file() else EDITIONS_HEAD
        path.write_text(text.rstrip("\n") + "\n| %s | %s |\n" % (datetime.date.today().isoformat(), reason), encoding="utf-8", newline="\n")
    except OSError as e:
        return skip("판 기록에 쓰지 못했다 — %s" % e)
    print("  적음  %s — %s" % (rel, reason))
    print("== 결과: 이 줄을 기획 문서와 함께 커밋하면 그 커밋이 v%d 이다 — 커밋하는 것은 사람이다 ==" % (len(eds) + 1))
    return EXIT_OK


def working_changed(root, sha):
    """기획 문서가 그 커밋과 다른가 — 커밋되지 않은 변경과 그 커밋 뒤의 커밋을 함께 본다."""
    st = _git(root, "status", "--porcelain", "--", PLAN_DIR)
    df = _git(root, "diff", "--quiet", sha, "HEAD", "--", PLAN_DIR)
    return bool(st is None or st.stdout.strip() or df is None or df.returncode)


def view_at(root, sha):
    """그 커밋의 기획 문서로 만든 화면용 dict. 원본을 임시 폴더에 꺼내 읽고 대상 저장소에는 쓰지 않는다. 못 꺼내면 None 이다."""
    r = _git(root, "archive", "--format=tar", sha, "--", PLAN_DIR, text=False)
    if r is None or r.returncode:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / root.name
        base.mkdir()
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tar:
            try:
                tar.extractall(base, filter="data")
            except TypeError:        # filter 인자가 없는 파이썬
                tar.extractall(base)
        if not (base / PLAN_DIR).is_dir():
            return None
        judge = Judge(base)
        judge.check_docs()
        return render_view(base, judge)


def _history(eds):
    return [{k: e.get(k, "") for k in ("label", "date", "ids", "who", "note")} for e in reversed(eds)]


def _book_html(view, assets, prev, edition):
    return render_book.book_page(view, *(assets[n].read_text(encoding="utf-8") for n in BOOK_ASSETS),
                                 base_css=assets["planning.css"].read_text(encoding="utf-8"), prev=prev, edition=edition)


def working_edition(root, judge):
    """지금 작업 트리의 한 권이 견줄 앞 판과 판 정보 (앞 판의 화면용 dict 또는 None, edition).

    기획 문서가 마지막 판의 커밋과 같으면 그 판이고 그 앞 판과 견준다. 다르면 `작업 중` 이고 마지막 판과 견준다."""
    eds = editions(root) if judge.head_ok else []
    if not eds:
        return None, {"label": EDITION_DRAFT}
    changed = working_changed(root, eds[-1]["sha"])
    base = eds[-1] if changed else (eds[-2] if len(eds) > 1 else None)
    history = _history(eds)
    if changed:
        history.insert(0, {"label": EDITION_WORKING, "date": datetime.date.today().isoformat(), "ids": [], "who": [],
                           "note": "%s 뒤에 고친 내용이다" % eds[-1]["label"]})
    up = "../" * len(Path(RENDER_DIR).parts)
    versions = [{"label": e["label"], "current": not changed and e is eds[-1],
                 "href": up + "%s/%s.html" % (BOOK_ARCHIVE_DIR, e["label"])
                 if (root / BOOK_ARCHIVE_DIR / (e["label"] + ".html")).is_file() and (changed or e is not eds[-1]) else ""} for e in eds]
    if changed:
        versions.append({"label": EDITION_WORKING, "current": True, "href": ""})
    return (view_at(root, base["sha"]) if base else None), {
        "label": EDITION_WORKING if changed else eds[-1]["label"], "history": history, "versions": list(reversed(versions))}


def book_archive(root, judge, skip):
    """판마다 한 권을 보관한다. 이미 있는 판의 파일은 다시 만들지 않고, 판 목록은 다시 만든다."""
    if not judge.head_ok:
        return skip("%s — 판은 git 의 커밋으로 센다" % judge.head_why)
    assets, missing = _shell_assets()
    if missing:
        return skip("화면 셸 자산이 없다 — %s" % ", ".join(missing))
    eds = editions(root)
    print("== 기획서 한 권 보관: %s (판 %d개) ==" % (root.name, len(eds)))
    if not eds:
        print("  판이 없다 — 승인 대장(%s/%s)이나 판 기록(%s/%s)을 바꾼 커밋이 없다" % (PLAN_DIR, APPROVALS, PLAN_DIR, EDITIONS))
        return EXIT_OK
    out = root / BOOK_ARCHIVE_DIR
    views = {}

    def view(i):
        if i not in views:
            views[i] = view_at(root, eds[i]["sha"])
        return views[i]
    try:
        out.mkdir(parents=True, exist_ok=True)
        made = 0
        for i, e in enumerate(eds):
            dest = out / (e["label"] + ".html")
            if dest.exists():
                print("  있음  %s" % dest.relative_to(root).as_posix())
                continue
            cur = view(i)
            if cur is None:
                print("  건너뜀  %s — 그 커밋의 기획 문서를 꺼내지 못했다" % e["label"])
                continue
            edition = {"label": e["label"], "history": _history(eds[:i + 1]), "index": BOOK_ARCHIVE_INDEX,
                       "versions": [{"label": x["label"], "current": x is e, "href": "" if x is e else x["label"] + ".html"}
                                    for x in reversed(eds[:i + 1])]}
            dest.write_text(_book_html(cur, assets, view(i - 1) if i else None, edition), encoding="utf-8", newline="\n")
            made += 1
            print("  만듦  %s" % dest.relative_to(root).as_posix())
        name = render_book.Book(view(len(eds) - 1) or {"docs": [], "site": root.name, "project": root.name}).name
        (out / BOOK_ARCHIVE_INDEX).write_text(
            render_book.archive_index(name, _history(eds), assets["book.css"].read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    except OSError as e:
        return skip("보관 폴더에 쓰지 못했다 — %s" % e)
    print("== 결과: 새로 만든 판 %d / 전체 %d — 보관 파일을 커밋하는 것은 사람이다 ==" % (made, len(eds)))
    return EXIT_OK


def render_view(root, judge):
    """화면용 dict. 계산 상태·남은 표시·참조 기능·인계 실패는 모두 판정기의 계산이다 (ADR 0087 결정 5)."""
    import datetime
    docs, pages, used = [], {}, set()
    # 요구사항 → 그것을 근거 요구로 쓰는 기능 (스펙 0100 §2.3). 기능 쪽 근거 요구 읽기(req_refs)를 그대로 뒤집는다
    req_users = {}
    for f in judge.docs:
        if f.kind == "FN" and f.id:
            for r in dict.fromkeys(f.req_refs()):
                req_users.setdefault(r, []).append(f.id)
    anchors = {}     # 요구사항·확인 항목 ID → (문서 ID, 화면 안 앵커). 본문 링크가 소절·행으로 이어진다
    for d in judge.docs:
        if d.kind not in RENDER_KINDS:
            continue
        inner = d.path.relative_to(judge.plan / KIND_DIR[d.kind]).with_suffix("").as_posix()
        page = render_planning.page_path(KIND_DIR[d.kind], inner)
        n = 1
        while page.lower() in used:     # `a/b` 와 `a__b`, 대소문자만 다른 이름(Windows) — 한 화면이 다른 화면을 덮지 않게
            n += 1
            page = render_planning.page_path(KIND_DIR[d.kind], "%s-%d" % (inner, n))
        used.add(page.lower())
        if d.kind in BOOK_KINDS:
            page = "%s#%s" % (BOOK_FILE, d.id) if d.id else BOOK_FILE
        if d.id and judge.by_id.get(d.id) is d:
            pages[d.id] = page
        handoff = None
        if d.kind == "FN" and judge.head_ok and d.state != "폐기":
            handoff = judge.handoff_failures(d.id) if judge.by_id.get(d.id) is d else []
        sections = [[name, list(body)] for name, body in d.sections]
        reqs = []
        if d.kind == "RQD":
            for name, body in sections:
                if name in REQ_SECTIONS:
                    reqs += [m.group(1) for m in (REQ_HEAD_RX.match(l.rstrip()) for l in body) if m]
                if name == "확인 필요 항목":
                    for row in _rows(body)[1:]:
                        if row and Q_REF_RX.fullmatch(row[0]):
                            anchors.setdefault(row[0], (d.id, row[0].lower()))
            for r in reqs:
                anchors.setdefault(r, (d.id, r.lower()))
        rqd = _rqd_view(d, sections, page) if d.kind == "RQD" else {}
        for r in rqd.get("req_detail", []):
            r["page"] = "%s#%s" % (BOOK_FILE, r["id"])
            pages.setdefault(r["id"], r["page"])
        docs.append({"description": _ws(" ".join(_norm_lines(d.by.get("기능 설명", [])))) if d.kind == "FN" else "",
                     "flow_labels": flow_labels(d) if d.kind == "FN" else {},
                     "flow_detail": flow_detail(d) if d.kind == "FN" else {},
                     "flow_drawn": flow_drawn(d) if d.kind == "FN" else False,
                     "area": (_norm_lines(d.by.get("업무 영역", [])) or [""])[0] if d.kind == "FN" else "",
                     "limits": [{**x, "refs": [list(r) for r in x["refs"]]} for x in (limit_rows(d) or [])]
                     if d.kind == "POL" else [],
                     "key_limits": [{**x, "refs": [list(r) for r in x["refs"]]} for x in (key_limit_rows(d) or [])]
                     if d.kind == "FN" else [],
                     "has_key_limits": d.kind == "FN" and "핵심 제한" in d.by,
                     "summary": _ws(" ".join(_norm_lines(d.by.get("서비스 요약", [])))) if d.kind == "RQD" else "",
                     "review_items": count_mismatches(d) if d.kind == "RQD" else [],
                     **rqd,"kind": d.kind, "id": d.id, "name": d.name, "file": d.path.stem, "rel": d.rel, "page": page,
                     "state": d.state if d.kind in NORMATIVE or d.kind == "SCR" else "",
                     "status": judge.status(d) if d.kind in NORMATIVE else "",
                     "marks": d.unresolved_marks() if d.kind in NORMATIVE else [],
                     "handoff": handoff, "policies": d.policy_refs() if d.kind == "FN" else [],
                     "reqs": list(dict.fromkeys(d.req_refs())) if d.kind == "FN" else reqs,
                     "req_users": {r: req_users.get(r, []) for r in reqs} if d.kind == "RQD" else {},
                     "reviews": [(t.id, t.first("판정")) for t in judge.reviews_of(d.id)] if d.kind == "FN" and d.id else [],
                     "screens": [s.id for s in judge.screens_of(d.id)] if d.kind == "FN" and d.id else [],
                     "scr_features": d.screen_refs("관련 기능 ID") if d.kind == "SCR" else [],
                     "scr_policies": d.screen_refs("관련 정책 ID") if d.kind == "SCR" else [],
                     "ui_decisions": scr_decisions(judge, d) if d.kind == "SCR" else [],
                     "ui_records": (judge.ui_records(d) or {}) if d.kind == "SCR" else {},
                     "screen_none": screen_none(d) if d.kind == "FN" else "",
                     "device": _ws((d.header or {}).get(MAP_DEVICE_KEY, "")) if d.kind == "MAP" else "",
                     "target": d.target() if d.kind == "TR" else "",
                     "verdict": d.first("판정") if d.kind == "TR" else d.first("권고") if d.kind == "PRE" else "",
                     "referrers": [f.id for f in judge.features_referring(d.id)] if d.kind == "POL" and d.id else [],
                     "fails": [f for f in judge.fails if f[2] == d.rel], "sections": sections})
    _scopes(judge, docs)
    rev = git_rev(root)
    names = {x["id"]: x["name"] for x in docs if x["id"]}
    names.update({r["id"]: r["name"] for x in docs for r in x.get("req_detail", [])})
    # 용어 — 폐기가 아닌 용어 정의서의 용어와 뜻. 문서별 화면은 만들지 않고 한 권 기획서의 용어 장만 쓴다 (스펙 0224)
    terms = [{"term": t, "meaning": m} for d in judge.docs if d.kind == "GLS" and d.state != "폐기" for t, m in judge.terms(d) if t and m]
    return {"site": "%s 기획 문서" % root.name, "project": root.name, "docs": docs, "pages": pages, "anchors": anchors, "terms": terms,
            "names": names,
            "fails": list(judge.fails), "notes": list(judge.notes), "size_reqs": judge.size_requirements(),
            "handoff_ok": judge.head_ok, "handoff_why": judge.head_why,
            # 판정기가 근거를 확인한 자동 이동 — 화면 구조 생성기는 이것만 '자동 이동' 으로 그린다 (스펙 0138)
            "map_auto": {k: {"ids": sorted(v["ids"]), "pairs": sorted(v["pairs"])} for k, v in judge.map_auto_valid.items()},
            "meta": {"head": (rev or {}).get("commit"), "harnessVersion": harness_version(), **engine_info(root),
                     "generatedAt": datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()}}


def _scopes(judge, docs):
    """문서의 출시 범위 — 기능은 근거 요구의 출시 범위, 정책은 참조하는 기능의 출시 범위다 (스펙 0106 §2.2).

    근거 요구가 모두 `후속`·`제외` 면 `후속`(모두 `제외` 면 `제외`), 아니면 `MVP`, 근거 요구가 없으면 "" 다."""
    if not hasattr(judge, "req_scope"):
        judge._req_index()
    by = {x["id"]: x for x in docs if x["id"]}
    for x in docs:
        x["scope"] = ""
    for x in docs:
        if x["kind"] == "FN" and x["reqs"]:
            sc = [judge.req_scope.get(r) for r in x["reqs"]]
            if all(s == "제외" for s in sc):
                x["scope"] = "제외"
            elif all(s in ("후속", "제외") for s in sc):
                x["scope"] = "후속"
            else:
                x["scope"] = "MVP"
    for x in docs:
        if x["kind"] == "POL" and x["referrers"]:
            fs = [by[f]["scope"] for f in x["referrers"] if f in by]
            x["scope"] = "후속" if fs and all(s in ("후속", "제외") for s in fs) else "MVP"
        elif x["kind"] == "NFR":
            x["scope"] = "MVP"


REQ_FIELD_RX = re.compile(r"^- ([^:：]+)[:：]\s*(.*)$")
CRITERION_RX = re.compile(r"^\s+(\d+)\.\s+(.*)$")


def _rqd_view(d, sections, page):
    """요구사항 정의서 화면 값 — 요구 소절의 필드·수용 기준, 확인 항목 행, 검증 요약 (스펙 0101 §2.3).

    소절은 `### REQ-NNN 이름` 아래 `- 근거:`·`- 출시 범위:`·`- 분류:`·`- 내용:`·`- 수용 기준:` 줄로 읽는다 (스펙 0095)."""
    reqs = []
    for name, body in sections:
        if name not in REQ_SECTIONS:
            continue
        cur = None
        for line in body:
            m = REQ_HEAD_RX.match(line.rstrip())
            if m:
                rid = m.group(1)
                cur = {"id": rid, "name": line.rstrip()[len("### ") + len(rid):].strip(), "kind": name[:-len(" 요구사항")],
                       "fields": {}, "criteria": [], "lines": [],
                       "page": page[:-len(".html")] + "__%s.html" % rid}
                reqs.append(cur)
                continue
            if cur is None:
                continue
            cur["lines"].append(line)
            c = CRITERION_RX.match(line)
            f = REQ_FIELD_RX.match(line.strip()) if not line.startswith((" ", "\t")) else None
            if c and cur["fields"].get("_last") == "수용 기준":
                cur["criteria"].append(c.group(2).strip())
            elif f:
                cur["fields"][f.group(1).strip()] = f.group(2).strip()
                cur["fields"]["_last"] = f.group(1).strip()
    for r in reqs:
        r["fields"].pop("_last", None)
    qrows = d.table("확인 필요 항목")
    questions = [dict(zip(qrows[0], c)) for c in qrows[1:]] if qrows and qrows[0] == Q_TABLE else []
    vrows = d.table("검증 결과")
    vmap = {c[0]: c[1] for c in vrows[1:] if len(c) >= 2} if vrows else {}
    found = [c for c in _rows([l for n, b in sections if n == "검증 결과" for l in b]) if len(c) == len(FINDING_TABLE)]
    confirm = sum(1 for c in found[1:] if c[-1].startswith("사용자 확인"))
    return {"req_detail": reqs, "questions": questions,
            "verify": {"verdict": vmap.get("검증 결과", ""), "confirm": confirm, "findings": max(0, len(found) - 1)}}


def _render_dir_problem(root, out):
    """출력 위치가 저장소 안의 `_workspace/planning-docs` 그대로인지 본다. 문제가 있으면 사유, 없으면 "".

    링크(정션 포함)를 따라가면 `docs/planning/` 같은 원본 디렉토리에 쓰거나 지울 수 있다 (스펙 A11)."""
    p = root
    for part in Path(RENDER_DIR).parts:
        p = p / part
        if p.is_symlink() or (p.exists() and p.resolve() != root.resolve() / p.relative_to(root)):
            return "%s 가 링크다 — 렌더는 링크를 따라가 쓰거나 지우지 않는다" % p.relative_to(root).as_posix()
    if out.exists() and not out.is_dir():
        return "%s 가 디렉토리가 아니다" % RENDER_DIR
    return ""


def output_setting(root):
    """프로젝트 설정의 기획서 결과물 — {"kind": HTML|Figma, "figma": 파일 주소, "unknown": 읽지 못한 값}.

    절이나 `결과물:` 줄이 없으면 HTML 이다. 값이 HTML·Figma 가 아니면 HTML 로 보고 그 값을 unknown 에 담는다."""
    out = {"kind": OUTPUT_KINDS["html"], "figma": "", "unknown": ""}
    try:
        text = (root / "claude_docs" / "project.md").read_text(encoding="utf-8")
    except OSError:
        return out
    body = re.search(r"^## %s[ \t]*\n(.*?)(?=^## |\Z)" % re.escape(OUTPUT_SECTION), text, re.M | re.S)
    if not body:
        return out
    for line in body.group(1).splitlines():
        key, sep, val = line.strip().lstrip("-").strip().partition(":")
        val = val.strip().strip("`")
        if not sep or not val:
            continue
        if key.strip() == OUTPUT_KEY:
            if val.lower() in OUTPUT_KINDS:
                out["kind"] = OUTPUT_KINDS[val.lower()]
            else:
                out["unknown"] = val
        elif key.strip() == OUTPUT_FILE_KEY:
            out["figma"] = val
    return out


def render(root, judge, json_out, skip, figma=False):
    assets, missing = _shell_assets()
    if missing:
        return skip("화면 셸 자산이 없다 — %s" % ", ".join(missing))
    print("== 기획 문서 렌더: %s (문서 %d건) ==" % (root.name, len(judge.docs)))
    if not judge.head_ok:
        print("  참고  %s — 승인 계산 없이 렌더하고 인계 판정은 미실행으로 적는다" % judge.head_why)
    judge.check_docs()
    view = render_view(root, judge)
    out = root / RENDER_DIR
    why = _render_dir_problem(root, out)
    if why:
        return skip(why)
    # 첫 화면은 한 권이다. 한 권에 실리는 문서의 화면은 따로 만들지 않고, 작성자가 보는 문서 목록·검증 자료와 한 권에 싣지 않는
    # 문서(비기능 요구서·검토서)의 화면만 만든다 (스펙 0226). 화면 배치의 그림은 planning.css 위에 한 권의 스타일을 얹어 그린다
    prev, edition = working_edition(root, judge)
    edition["docs"] = DOCUMENTS_FILE
    files = {BOOK_FILE: _book_html(view, assets, prev, edition), "checks.html": render_planning.checks_page(view),
             DOCUMENTS_FILE: render_planning.documents_page(view)}
    for doc in view["docs"]:
        if doc["kind"] not in BOOK_KINDS:
            files[doc["page"]] = render_planning.doc_page(view, doc)
    pages = len(files)
    setting = output_setting(root)
    want, figma = figma or setting["kind"] == OUTPUT_KINDS["figma"], {}
    if want:
        figma = render_book.figma_export(view, assets["book.css"].read_text(encoding="utf-8"),
                                         assets["planning.css"].read_text(encoding="utf-8"), prev, edition)
        files.update({"%s/%s" % (FIGMA_DIR, n): text for n, text in figma.items()})
    try:
        if out.exists():
            shutil.rmtree(out)
        (out / "assets").mkdir(parents=True)
        for n, p in assets.items():
            if n not in BOOK_ASSETS:
                (out / "assets" / n).write_bytes(p.read_bytes())
        for rel, text in files.items():
            f = out / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, encoding="utf-8", newline="\n")
    except OSError as e:
        return skip("출력 디렉토리에 쓰지 못했다 — %s" % e)
    for c, i, r, m in judge.fails:
        _emit("FAIL", c, i, r, m)
    for c, i, r, m in judge.notes:
        _emit("주의", c, i, r, m)
    index = (out / "index.html").as_posix()
    print()
    print("  화면  %s (%d개) — 첫 화면이 기획서 한 권이다" % (index, pages))
    if figma:
        print("  Figma 묶음  %s (HTML %d개) — 넣는 순서는 %s 의 pages 와 그 안의 parts 다" % (
            (out / FIGMA_DIR).as_posix(), sum(n.endswith(".html") for n in figma), "frames.json"))
        if not json.loads(figma["frames.json"])["fit"]:
            print("  참고  장의 높이를 잴 브라우저(Edge·Chrome)를 찾지 못해 글의 양으로 어림해 나눴다 — 프레임 높이가 같지 않다")
    print("== 결과: 문서 %d / 실패 %d / 주의 %d ==" % (len(judge.docs), len(judge.fails), len(judge.notes)))
    code = EXIT_FAILURE if judge.fails else EXIT_OK
    if setting["unknown"]:
        print("  참고  %s 의 `%s: %s` 를 읽지 못했다 — HTML 로 만들었다. 값은 HTML 이나 Figma 다" % (
            "claude_docs/project.md", OUTPUT_KEY, setting["unknown"]))
    if setting["kind"] == OUTPUT_KINDS["figma"]:
        print("  결과물  Figma — %s" % (setting["figma"] or "파일을 아직 정하지 않았다. `%s:` 줄에 주소를 적는다" % OUTPUT_FILE_KEY))
        print("          넣는 절차는 plan-docs-check 스킬의 `## Figma 로 내보내기` 다")
    else:
        print("  결과물  HTML")
    extra = {"index": index, "pages": pages, "book": (out / BOOK_FILE).as_posix(),
             "output": {"kind": setting["kind"], "figma": setting["figma"]}}
    if figma:
        extra["figma"] = (out / FIGMA_DIR).as_posix()
    write_json(json_out, "render", judge, code, {"render": extra})
    return code
