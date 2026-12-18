"""배포 목록 — 하네스가 대상 프로젝트에 무엇을 보내고 무엇을 남기는가의 SSOT (ADR 0029 2단계).

예전엔 이 목록이 셸 install.sh 의 변수였고, 엔진(validators/harness_verify ⑪ · commands/doctor ②)이
그 셸 텍스트를 정규식으로 읽었다 — 데이터의 소유자가 셸이라 Python 이 파싱을 흉내내는 두 벌
구조였다(중복 ⑦). 이제 여기 하나가 소유하고 install 커맨드·검증기·doctor 가 import 한다.
selftest 셸 케이스가 목록을 읽어야 할 때는 `harness install --print-lists` 가 셸 대입문 모양으로 낸다.

목록의 **내용**은 셸판 그대로다 — 이 파일로 옮긴 것뿐, 무엇을 배포하는지는 바꾸지 않았다.
각 목록의 "왜" 는 셸판 주석에서 그대로 가져왔다.
"""

# 갱신 시 보존 — 프로젝트 고유 자산이라 덮어쓰면 안 된다.
# (.harness/harness.yaml — 엔진 설정은 프로젝트 것이다. ADR 0003)
# (contracts.md — 소비자 등록이 쌓이는 문서다. 덮으면 그 프로젝트의 계약 등록이
#  조용히 전멸하고, 아무 검사도 못 잡는다 — 커맨드 스텁 현장 검증 중 발견)
PRESERVE = ["claude_docs/project.md", "claude_docs/glossary.md", "claude_docs/context.md",
            "claude_docs/contracts.md", "CLAUDE.md", ".harness/harness.yaml"]

# 대상 소유 디렉토리 — 아래의 파일은 하네스가 **하나도** 배포하지 않는다 (README 포함).
# PRESERVE 는 파일 단위라 실행마다 파일이 늘어나는 자리를 담지 못한다. 배포하지 않으면 manifest 에
# 오르지 않고, 갱신의 덮어쓰기·고아 정리·무결성 대조 어느 것도 그 파일에 닿지 않는다.
# (claude_docs/benchmarks/ — 커밋되는 벤치마크 장부. 팀원 Run 이 쌓이는 실측 데이터다. ADR 0059)
# (docs/planning/ — 기획 문서·승인 대장. 기획자가 쓰고 사람이 승인한다. ADR 0086 결정 4)
# (claude_docs/carryover/ — 이월 지적 장부. 팀 실행이 고치지 않은 검토 지적을 실행마다 파일 하나로 적는다. ADR h0151)
TARGET_OWNED_DIRS = ["claude_docs/benchmarks/", "docs/planning/", "claude_docs/carryover/"]

# REPO_ONLY: 하네스 저장소에서만 쓰는 도구라 대상에 복사하지 않는다.
#   대상 프로젝트가 또 다른 프로젝트를 설치·생성할 일은 없고,
#   번들 템플릿까지 딸려가면 대상 저장소에 남의 보일러플레이트가 쌓인다.
#   저장소 전용 스킬/커맨드를 새로 만들면 여기에 함께 등록한다.
REPO_ONLY_SKILL = ["harness-install", "new-backend-project", "new-frontend-project",
                   "new-rn-project"]
REPO_ONLY_CMD = ["new-project", "new-fe-project", "new-rn-project", "issues", "issue"]

# STACK: 스택 전용 자산. 다른 스택 프로젝트에 보내면 해롭다 —
#   docs-router 가 그 문서로 라우팅하고, 생성기가 그 스택 코드를 만들자고 제안한다.
#   프론트 저장소에 MyBatis 규약과 Feign 생성기가 있으면 그 자체가 오답이다.
#   공통 자산(에이전트 7·네이밍·ADR·감사·결함 리뷰·리뷰 관점)은 스택과 무관하므로 항상 간다.
# playbook-runner 는 **스택 무관**이다 — 양쪽에 playbook 이 있기 때문이다.
BACKEND_SKILL = ["add-backend-gateway", "new-backend-api", "new-backend-service", "new-backend-batch-job", "new-backend-ums",
                 "remove-backend-service", "new-external-client", "new-internal-client", "runtime-verify",
                 "backend-dev-team"]
BACKEND_CMD = ["new-api", "new-service", "new-batch-job", "new-ums", "remove-service", "add-gateway",
               "new-external-client", "new-internal-client", "smoke"]
BACKEND_AGENT = ["spring-implementer", "runtime-verifier", "spring-security-reviewer"]   # runtime-verifier 는 smoke.sh(Spring 기동) 전용이다
FRONTEND_AGENT = ["frontend-implementer", "design-comparer", "nextjs-security-reviewer"]
# fullstack-dev-team 은 프론트 전용이다 — 진입점이 FE 저장소(페어 등록이 그쪽에만 있다)라
#   백엔드 설치본에 가면 페어 경로 없이 도는 오케스트레이터가 된다 (ADR 0014).
FRONTEND_SKILL = ["new-frontend-domain", "frontend-verify", "front-dev-team", "link-backend", "link-design",
                  "link-component", "contract-check", "fullstack-dev-team", "e2e-check", "story-check", "fe-build-check"]
FRONTEND_CMD = ["new-fe-domain", "fe-check", "link-backend", "link-design", "link-component",
                "code-connect-check", "design-check", "contract-check", "fullstack", "e2e-check", "story-check"]

# 스택 전용 문서. 다른 스택에 보내면 docs-router 가 그리로 라우팅한다 —
# 프론트 저장소에 MyBatis 규약이 있으면 그 자체가 오답이다.
# `playbooks/` 는 프론트 전용(`fe-*.md`)을 빼면 전부 백엔드 절차다 — 목록이 아니라 파일명으로 가른다.
# 예외가 COMMON_PLAYBOOK 이다. 세 코드 스택에 다 가는 절차는 스택 접두를 달 수 없어 목록으로 선언한다
# (스펙 0182 · ADR h0153). 스택마다 다른 줄은 본문의 줄 끝 표식(`<!-- BE -->` 등)으로 가른다.
BACKEND_DOC = ["claude_docs/architecture.md",
               "claude_docs/conventions/api.md", "claude_docs/conventions/batch.md", "claude_docs/conventions/build.md",
               "claude_docs/conventions/code-style.md",
               "claude_docs/conventions/clients.md", "claude_docs/conventions/config.md", "claude_docs/conventions/error-codes.md",
               "claude_docs/conventions/file.md", "claude_docs/conventions/logging.md", "claude_docs/conventions/persistence.md"]
FRONTEND_DOC = ["claude_docs/conventions/frontend.md"]
MOBILE_DOC = ["claude_docs/conventions/mobile.md"]
COMMON_PLAYBOOK = ["claude_docs/playbooks/change-existing.md"]
MOBILE_AGENT = ["rn-implementer", "rn-device-verifier", "rn-design-extractor"]
MOBILE_SKILL = ["mobile-verify", "mobile-dev-team"]
MOBILE_CMD = ["rn-check", "rn-e2e"]
# conventions/ 는 목록에 없으면 **기본값으로 양쪽에 간다** — batch.md 가 BACKEND_DOC 에
# 누락돼 FE 설치본에 BE 전용 토큰이 미바인딩으로 샌 실사례(2026-08-27). 그래서 공용도
# 선언이다: 배포 로직은 이 목록을 읽지 않지만(미등재=공용 기본값 유지), verify ⑪ 이
# "스택 목록과 공용 목록이 conventions 실물을 정확히 분할하는가"를 원본에서 대조한다.
COMMON_DOC = ["claude_docs/conventions/comment.md", "claude_docs/conventions/report.md",
              "claude_docs/conventions/prose.md", "claude_docs/conventions/explain.md",
              "claude_docs/conventions/review.md", "claude_docs/conventions/compliance.md",
              "claude_docs/conventions/security.md", "claude_docs/conventions/lean.md"]

# 기획 스택(planning)은 **허용 목록**이다 (ADR 0086 결정 1). 백엔드·프론트는 거부 목록이라
#   새 공용 코드 자산(감사 스킬·conventions)이 표시 없이 따라가는데, 기획 저장소에 그것이 가면
#   코드 규약이 기획 문서를 판정하는 오답이 된다. 허용 목록이면 누락은 "안 간다" 쪽으로 드러난다.
# *_ONLY_* 은 기획 전용이라 백엔드·프론트 설치본에서 뺀다 (스펙 0088 A6).
PLANNING_AGENT = ["requirements-analyst", "service-planner", "feasibility-reviewer"]
PLANNING_ONLY_SKILL = ["plan-docs-check", "link-dev"]
PLANNING_SKILL = ["plan-docs-check", "link-dev", "integrity-check", "graph-check", "harness-report"]
PLANNING_CMD = ["integrity-check", "graph-check", "harness-report", "harness-update"]
PLANNING_RULE = ["markdown"]
# 스킬 디렉토리 통째가 아니라 파일 하나씩 보내는 것 — 기획 문서 렌더(plan-docs-check --render)가 dev-docs 화면 셸을
#   쓰려고 셸 자산 두 개만 받는다. SKILL.md 가 가지 않으므로 기획 설치본에 dev-docs 스킬은 등록되지 않는다 (ADR 0087 결정 3).
PLANNING_FILE = [".claude/skills/dev-docs/assets/docs.css", ".claude/skills/dev-docs/assets/docs.js",
                 # 기획 포털의 흐름·상태 전이 그림 — 번들 Mermaid 와 그 라이선스 (스펙 0100 · ADR 0098)
                 ".claude/skills/dev-docs/assets/mermaid.min.js", ".claude/skills/dev-docs/assets/mermaid.LICENSE"]
PLANNING_ONLY_DOC = ["claude_docs/conventions/planning-docs.md", "claude_docs/conventions/planning-screens.md",
                     "claude_docs/conventions/planning-flow.md", "claude_docs/conventions/planning-decisions.md",
                     "claude_docs/conventions/planning-screen-map.md",
                     "claude_docs/conventions/planning-html.md"]
PLANNING_DOC = PLANNING_ONLY_DOC + ["claude_docs/project.md", "claude_docs/context.md",
                                    "claude_docs/conventions/prose.md", "claude_docs/conventions/report.md",
                                    "claude_docs/conventions/explain.md", "claude_docs/conventions/compliance.md"]

# 스택 이름의 SSOT — 설치 분기(install.py)·`--stack` 검사·CI 감지가 이 값을 읽는다 (ADR h0115, ADR 0086).
STACKS = ("backend", "frontend", "mobile", "planning")
# 코드를 만드는 스택. 아래 표(STACK_DOC·STACK_ASSET·STACK_ONLY_ENGINE_CMD)는 이 셋의
# 거부 목록이다 — "내 것이 아닌 스택 전용을 뺀다". planning 은 허용 목록이라 표에 넣지 않고
# 각 판정 함수가 맨 앞에서 따로 처리한다 (ADR 0086 결정 1).
CODE_STACKS = ("backend", "frontend", "mobile")
# 화면을 그리는 스택. `NNNN-ui-*` ADR 이 가는 곳이다 (ADR h0114) — 화면 권한의 fail-open,
# 구현 근거 우선순위, Figma 좌표 이식처럼 웹과 앱에 똑같이 성립하고 백엔드에는
# 해당하지 않는 결정이 실재한다. 네 번째 UI 스택이 생기면 여기만 더한다.
UI_STACKS = ("frontend", "mobile")
# 코드 스택 → 그 스택에만 가는 문서. skip_doc 의 분기와 verify ⑪ 의 대조가 같은 표를 읽는다 —
# 두 벌이면 목록에 더하고 분기에 안 더한 문서가 조용히 양쪽으로 샌다 (batch.md 실사례).
STACK_DOC = {"backend": BACKEND_DOC, "frontend": FRONTEND_DOC, "mobile": MOBILE_DOC}
# 코드 스택 → (에이전트, 스킬, 커맨드). pruned 가 이 표 하나를 읽는다 — 2분기 시절에는
# "백엔드면 프론트 것을 빼고, 아니면 백엔드 것을 뺀다" 였는데, 스택이 셋이 되면
# 그 식은 모바일 설치본에 프론트 자산을 그대로 보낸다 (ADR h0115).
# backend 의 에이전트가 비어 있는 것은 BACKEND_AGENT 가 "다른 스택에서 빠진다" 가
# 아니라 "백엔드에만 간다" 라서다 — 그 비대칭은 pruned 아래 한 줄이 맡는다.
STACK_ASSET = {
    "backend": ((), BACKEND_SKILL, BACKEND_CMD),
    "frontend": (FRONTEND_AGENT, FRONTEND_SKILL, FRONTEND_CMD),
    "mobile": (MOBILE_AGENT, MOBILE_SKILL, MOBILE_CMD),
}

# Python 엔진(.harness + 루트 런처)이 가는 스택 — **전 스택**이다 (ADR 0033 이 0006 을 대체).
# 프론트에 Python 3.9+ 전제가 생기고, 모바일도 같다 — rn-check 가 엔진 커맨드라
# 엔진이 없으면 그 스택에 판정기가 하나도 없다 (ADR h0116). 런처는 전부 간다 —
# bash 부재가 이 배포의 동기라 `harness.cmd` 가 없으면 목적이 성립하지 않는다
# (스펙 0011 미해결 ① 요청자 확정).
# 기획 판정기(plan-docs-check)가 엔진 명령이라 기획 설치본에도 엔진이 간다 (ADR 0086 결정 1).
ENGINE_STACKS = ("backend", "frontend", "mobile", "planning")

# 엔진 커맨드의 3계층. 커맨드는 pkgutil 자동 발견이라(commands/__init__) **목록이 아니라
# 복사 여부가 prune 이다** — 안 보낸 모듈은 등재되지도 광고되지도 않는다. 이것이 ADR 0003 의
# 기각 사유였던 "React 저장소에서 `harness new-api` 가 광고된다" 를 푸는 자리다 (ADR 0033 결정 1).
# 이름은 **모듈 파일명**이다 (커맨드 이름과 다를 수 있다 — spec_check.py → `spec-check`).
#
# REPO_ONLY: 대상 어느 스택에도 보내지 않는다. selftest 는 `.harness/tests/` 를 도는데
#   그 디렉토리는 대상에 가지 않으므로(ADR 0003) 대상에서는 Python 구간이 빈 채로 도는
#   반쪽이다 — "빈 디렉토리를 가리키는 실행 엔진" 그대로다 (스펙 0011 A9).
REPO_ONLY_ENGINE_CMD = ["bench", "improve", "issue", "issues", "selftest"]
# 저장소 전용 엔진 패키지 — 자기 개선 루프(ADR 0091)는 채점 재료가 있는 하네스 저장소에서만 돈다
REPO_ONLY_ENGINE_DIRS = [".harness/selfimprove/"]
# 백엔드 전용: Gradle/Java 트리를 전제한다 (실측 — smoke gradle 17회 · check 3회).
BACKEND_ENGINE_CMD = ["add_api", "add_batch_job", "add_external_client", "add_gateway",
                      "add_internal_client", "add_service", "add_ums", "check", "ctx", "new_api",
                      "new_service", "remove_service", "render_dockerfile", "scaffold", "scope", "smoke"]
# 프론트 전용: 백엔드 설치본에는 가지 않는다 (Java 저장소에 프론트 판정기가 있으면
# 그 자체가 오답이다 — 스킬·커맨드 목록과 같은 선).
FRONTEND_ONLY_ENGINE_CMD = ["fe_check"]
# 모바일 전용: RN 트리를 전제한다. 웹·백엔드 설치본에 가면 판정할 대상이 없다.
MOBILE_ONLY_ENGINE_CMD = ["rn_check", "rn_design", "rn_device", "rn_e2e"]
# 코드 스택 → 그 스택에만 가는 커맨드. prune_engine 이 이 표 하나를 읽는다 —
# "내 것이 아닌 전부를 뺀다" 가 스택 수와 무관하게 성립해야 한다 (ADR h0115).
STACK_ONLY_ENGINE_CMD = {"backend": BACKEND_ENGINE_CMD,
                         "frontend": FRONTEND_ONLY_ENGINE_CMD,
                         "mobile": MOBILE_ONLY_ENGINE_CMD}
# 프론트에 남는 것 — **선언이다.** 배포는 REPO_ONLY·BACKEND 를 빼는 방식이고, 이 목록은
# 그 결과(공용 + 프론트 전용)와 일치해야 한다 (test_deploy_lists 가 대조한다 — 스펙 0011 A10).
FRONTEND_ENGINE_CMD = ["dev_docs", "doc_size_check", "doctor", "fe_check", "flow_trace", "glossary_check", "info", "install", "integrity_check", "link_planning", "naming_candidates", "prose_check",
                       "project_view", "rebind", "scan", "security_check", "spec_check", "telemetry", "update", "validate", "verify"]
# 모바일에 남는 것 — 프론트와 같은 공용 바닥에 rn_check 하나다. 이것도 **선언이라**
# 배포 결과(공용 + 모바일 전용)와 일치해야 한다 (test_deploy_lists 가 대조한다).
MOBILE_ENGINE_CMD = ["dev_docs", "doc_size_check", "doctor", "flow_trace", "glossary_check", "info", "install",
                     "integrity_check", "link_planning", "naming_candidates", "project_view", "prose_check",
                     "rebind", "rn_check", "rn_design", "rn_device", "rn_e2e", "scan", "security_check", "spec_check", "telemetry", "update",
                     "validate", "verify"]
# 기획 전용: 코드 스택 설치본에는 가지 않는다.
PLANNING_ONLY_ENGINE_CMD = ["link_dev", "plan_docs_check"]
# 기획에 가는 것 — **허용 목록이 곧 배포다** (프론트·모바일의 선언과 달리 이 목록이 prune 을 정한다).
PLANNING_ENGINE_CMD = ["doc_size_check", "info", "install", "integrity_check", "link_dev", "plan_docs_check", "prose_check",
                       "telemetry", "update"]

# .gitignore 에 보태는 줄. `.project.md.bak` 은 scan/rebind 의 일회성 백업(claude_docs/ 밖).
IGNORES = ["_workspace/", "_workspace_prev/", "settings.local.json", ".project.md.bak"]
# 엔진이 돌면 생긴다 — 대상 저장소가 추적하지 않게. **엔진이 가는 스택에 붙는다**
# (ADR 0033 이후 양 스택). 이름은 셸 시절 목록명을 유지한다 — selftest 가 읽는 장부다.
IGNORES_BACKEND = ["__pycache__/"]

# .gitattributes 에 최소 보장하는 줄끝 규칙 — 재클론 시 .sh CRLF 오염 방지
GITATTRIBUTES_LINES = ["*.sh text eol=lf", "harness text eol=lf", "*.cmd text eol=crlf"]

SHELL_LIST_ORDER = ["PRESERVE", "REPO_ONLY_SKILL", "REPO_ONLY_CMD", "BACKEND_SKILL", "BACKEND_CMD",
                    "BACKEND_AGENT", "FRONTEND_AGENT", "FRONTEND_SKILL", "FRONTEND_CMD",
                    "MOBILE_AGENT", "MOBILE_SKILL", "MOBILE_CMD",
                    "BACKEND_DOC", "FRONTEND_DOC", "MOBILE_DOC", "COMMON_DOC", "COMMON_PLAYBOOK",
                    "REPO_ONLY_ENGINE_CMD", "BACKEND_ENGINE_CMD", "FRONTEND_ONLY_ENGINE_CMD",
                    "FRONTEND_ENGINE_CMD", "MOBILE_ONLY_ENGINE_CMD", "MOBILE_ENGINE_CMD",
                    "PLANNING_AGENT", "PLANNING_ONLY_SKILL", "PLANNING_SKILL",
                    "PLANNING_CMD", "PLANNING_RULE", "PLANNING_FILE", "PLANNING_ONLY_DOC", "PLANNING_DOC",
                    "PLANNING_ONLY_ENGINE_CMD", "PLANNING_ENGINE_CMD"]


def doc_lists():
    """verify ⑪ 이 대조하는 목록 — 코드 스택 전용 셋, 공용 하나, 기획 전용 하나 (ADR 0086 결정 1)."""
    out = {f"{stack.upper()}_DOC": list(paths) for stack, paths in STACK_DOC.items()}
    out["COMMON_DOC"] = list(COMMON_DOC)
    out["PLANNING_ONLY_DOC"] = list(PLANNING_ONLY_DOC)
    return out


def skip_doc(rel, stack):
    """claude_docs/*.md 하나를 이 스택 설치에서 **보내지 않는가** (셸 skip_doc 과 같은 판정).

    - 번호 스펙(specs/NNNN-*.md)은 그 프로젝트의 요구다 — 하네스 저장소의 요구를 남의
      요구 기록에 섞지 않는다. 유지 규칙(README)과 템플릿만 보낸다.
    - 스택 전용 문서(STACK_DOC)는 제 스택에만 간다.
    - ADR 은 파일명으로 가른다 (ADR h0114):
        NNNN-be-*  백엔드 전용
        NNNN-fe-*  프론트 전용
        NNNN-ui-*  **화면을 그리는 스택 전부** — 프론트와 모바일
        NNNN-mo-*  모바일 전용
        그 외       전 스택
      `-ui-` 가 있는 이유는 이분법으로 표현되지 않는 자리가 실재해서다. 화면 권한의
      fail-open·구현 근거 우선순위·Figma 좌표 이식은 웹과 앱에 똑같이 성립하는데
      백엔드에는 해당하지 않는다. `-fe-` 로 두면 앱이 못 받고, 접두를 떼면 백엔드가
      쓸 일 없는 규약을 받는다.
    - playbooks/ 는 fe-*.md 만 프론트 절차고 나머지는 전부 백엔드 절차다. 모바일 전용 절차는
      아직 없다 (스펙 0142 §2). 예외로 COMMON_PLAYBOOK 은 세 코드 스택 모두에 간다 (스펙 0182).
    - TARGET_OWNED_DIRS(벤치마크 장부·기획 문서·이월 지적 장부) 아래는 대상 소유다 — 스택과 무관하게 보내지 않는다.
    - planning 은 허용 목록(PLANNING_DOC)에 있는 것만 보낸다. 기획 전용 문서는 코드 스택에 가지 않는다.
    - ADR 의 스택 접두는 번호(`h` 접두가 있으면 `h` + 번호) 바로 뒤에서만 읽는다 (스펙 0122).
      `0109-dev-docs-guide-extension-and-fe-sentry` 의 `-and-fe-` 를 프론트 전용으로 읽지 않게 하려는 것이다.
    """
    import re
    if rel.startswith(tuple(TARGET_OWNED_DIRS)):
        return True
    if stack == "planning":
        return rel not in PLANNING_DOC
    if rel in PLANNING_ONLY_DOC:
        return True
    if re.match(r"claude_docs/specs/[0-9].*\.md$", rel):
        return True
    for owner, paths in STACK_DOC.items():
        if rel in paths:
            return owner != stack
    if rel in COMMON_PLAYBOOK:
        return False
    if re.match(r"claude_docs/playbooks/fe-.*\.md$", rel):
        return stack != "frontend"
    if rel.startswith("claude_docs/playbooks/"):
        return stack != "backend"
    if re.match(r"claude_docs/decisions/h?[0-9]{4}-fe-.*\.md$", rel):
        return stack != "frontend"
    if re.match(r"claude_docs/decisions/h?[0-9]{4}-be-.*\.md$", rel):
        return stack != "backend"
    if re.match(r"claude_docs/decisions/h?[0-9]{4}-ui-.*\.md$", rel):
        return stack not in UI_STACKS
    if re.match(r"claude_docs/decisions/h?[0-9]{4}-mo-.*\.md$", rel):
        return stack != "mobile"
    return False


def pruned(rel, stack):
    """.claude/·.cursor/ 파일 하나를 이 스택 설치에서 **빼는가** (셸 PRUNE 배열과 같은 판정)."""
    for s in REPO_ONLY_SKILL:
        if rel.startswith(f".claude/skills/{s}/"):
            return True
    for c in REPO_ONLY_CMD:
        if rel == f".claude/commands/{c}.md":
            return True
    if stack == "planning":
        return not _planning_allows(rel)
    for a in PLANNING_AGENT:
        if rel in (f".claude/agents/{a}.md", f".cursor/agents/{a}.md"):
            return True
    for s in PLANNING_ONLY_SKILL:
        if rel.startswith(f".claude/skills/{s}/") or rel.startswith(f".cursor/skills/{s}/"):
            return True
    for owner, (agents, skills, cmds) in STACK_ASSET.items():
        if owner == stack:
            continue
        for a in agents:
            if rel in (f".claude/agents/{a}.md", f".cursor/agents/{a}.md"):
                return True
        for sk in skills:
            if rel.startswith(f".claude/skills/{sk}/") or rel.startswith(f".cursor/skills/{sk}/"):
                return True
        for c in cmds:
            if rel == f".claude/commands/{c}.md":
                return True
    # BACKEND_AGENT 는 "다른 스택에서 빠진다" 가 아니라 **백엔드에만 간다** — 표의
    # backend 행이 에이전트를 비워 둔 비대칭을 여기 한 줄이 맡는다.
    if stack != "backend":
        for a in BACKEND_AGENT:
            if rel in (f".claude/agents/{a}.md", f".cursor/agents/{a}.md"):
                return True
    return False


def _planning_allows(rel):
    """기획 설치본이 받는 `.claude/` 파일인가 — 허용 목록 판정. `.cursor/` 는 하나도 받지 않는다."""
    if any(rel == f".claude/agents/{a}.md" for a in PLANNING_AGENT):
        return True
    if any(rel.startswith(f".claude/skills/{s}/") for s in PLANNING_SKILL):
        return True
    if any(rel == f".claude/commands/{c}.md" for c in PLANNING_CMD):
        return True
    if rel in PLANNING_FILE:
        return True
    return any(rel == f".claude/rules/{r}.md" for r in PLANNING_RULE)


def prune_engine(rel, stack):
    """`.harness/` 파일 하나를 이 스택 설치에서 **빼는가** (커맨드 3계층 — ADR 0033 결정 1).

    커맨드 모듈 파일만 본다. core/·validators/·context/ 는 공용 바닥이라 통째로 간다 —
    FE 로 가는 8종이 그것들만 import 한다(실측). tests/·__pycache__ 는 호출자가 이미 뺀다.
    """
    if rel.startswith(tuple(REPO_ONLY_ENGINE_DIRS)):
        return True
    if not rel.startswith(".harness/commands/") or not rel.endswith(".py"):
        return False
    mod = rel[len(".harness/commands/"):-len(".py")]
    if "/" in mod or mod.startswith("_"):
        return False
    if mod in REPO_ONLY_ENGINE_CMD:
        return True
    if stack == "planning":
        return mod not in PLANNING_ENGINE_CMD
    if mod in PLANNING_ONLY_ENGINE_CMD:
        return True
    for owner, mods in STACK_ONLY_ENGINE_CMD.items():
        if mod in mods:
            return owner != stack
    return False


def excluded(rel, stack):
    """배포 경로 하나를 이 스택 설치가 **보내지 않는가** — 복사 단계의 세 필터를 한 자리에서 묻는다."""
    if rel.startswith(tuple(TARGET_OWNED_DIRS)):
        return True
    if rel.startswith("claude_docs/"):
        return rel.endswith(".md") and skip_doc(rel, stack)
    if rel.startswith((".claude/", ".cursor/")):
        return pruned(rel, stack)
    if rel.startswith(".harness/"):
        return prune_engine(rel, stack)
    return False


def other_stack_only(rel, stack):
    """rel 이 **다른 스택 전용** 자산인가 — 이 스택은 안 보내고 다른 스택은 보낸다.

    고아 정리가 이것을 지우려 하면 원본에서 삭제된 파일이 아니라 스택이 바뀐 것일 수 있다 (이슈 #149).
    어느 스택도 안 보내는 것(REPO_ONLY·번호 스펙)은 해당하지 않는다. 다른 스택이 여럿이므로
    "그중 하나라도 보낸다" 로 본다 (ADR 0086 결정 1).
    """
    if not excluded(rel, stack):
        return False
    return any(not excluded(rel, other) for other in STACKS if other != stack)


def as_shell_lists():
    """셸 대입문 모양(`NAME="a b c"`) — selftest ① 이 복사 집합을 계산할 때 읽는다.
    문서 목록은 셸판처럼 줄바꿈 없이 공백으로 잇는다."""
    g = globals()
    return "".join(f'{name}="{" ".join(g[name])}"\n' for name in SHELL_LIST_ORDER)


def check_doc_lists(lists, actual_conv, exists):
    """문서 목록이 conventions 실물을 정확히 분할하는가 — verify ⑪ 의 판정.
    lists: {이름: [경로]}, actual_conv: 실물 경로 집합, exists: 경로 → bool. 결함 문구 목록을 준다."""
    notes = []
    owner = {}
    for var, paths in lists.items():
        for p in paths:
            if p in owner:
                notes.append(f"DUP(목록): {p} — {owner[p]} 와 {var} 양쪽에 등재됐다 (배포처가 목록 순서에 좌우된다)")
            else:
                owner[p] = var
            if not exists(p):
                notes.append(f"MISSING(실물): {p} — {var} 에는 있는데 파일이 없다")
    for p in sorted(set(actual_conv) - set(owner)):
        notes.append(f"UNLISTED: {p} — 어느 목록에도 없어 기본값(양쪽 배포)으로 샌다. BACKEND_DOC/FRONTEND_DOC/MOBILE_DOC/COMMON_DOC/PLANNING_ONLY_DOC 중 한 곳에 등재한다")
    return notes
