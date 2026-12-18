# Harness Engine (Python)

하네스의 실행 로직을 소유하는 Python 엔진이다. **실행 로직의 SSOT 는 이 엔진이고 `.sh`·`.cmd` 는
얇은 호환 런처다**. 소유자·경계는 ADR 0029 의 전환표가 SSOT 이고, 엔진은 백엔드·프론트 양 스택에
배포된다 (ADR 0033, 배포 목록은 `core/deploy.py`).

엔진이 소유하는 것:
- AI 파이프라인 `new-api`·`new-service`, 검증 `check`·`context`
- 조회·점검 `info`·`doctor`·`validate`, 저장소 검증 진입점 `verify`·`selftest`
- 설치 도구 `install`·`scan`·`rebind`·`update`·`integrity-check`
- 백엔드 생성기 전부 `add-api`·`add-service`·`render-dockerfile`·`add-gateway`·`add-batch-job`·
  `add-external-client`·`add-internal-client`·`add-ums`·`remove-service`·`scaffold`
  (필드 규칙은 `core/domainspec.py`, 템플릿 렌더 공통은 `core/tplrender.py`)
- 판정기 `smoke`(HTTP 는 urllib+cookiejar, curl 불요)·`spec-check`·`fe-check`

셸에 로직이 있는 것은 ADR 0029·0033 이관 순서에서 아직 옮기지 않은 것이다: `graph-check`·`graph-run`,
`metrics`·`harness-report`·`ci-setup`, `contract-check`·`e2e-check`·`render-shot` 과 프론트 판정기 일부.

## 실행

```bash
./harness <cmd> …                   # 런처 (POSIX). Windows 는 harness.cmd
python .harness/main.py info        # 루트·스택·설정·문서 인벤토리
python .harness/main.py doctor      # 환경·충돌 점검 (읽기 전용)
python .harness/main.py validate    # 등록된 검증기 실행
./harness verify [<대상>] [--source <원본>]   # 하네스 정합성 — verify.sh 와 같은 출력 (저장소 전용)
./harness selftest [--keep] [--only=…] [--json[=<파일>]]   # 회귀 세 구간 — 셸·커맨드·Python (저장소 전용, exit 0/1/2)
./harness smoke <프로젝트> [--timeout=] [--keep] [--no-gateway] [--plan] [--attach] [--json=<파일>]   # 실기동 스모크 — smoke.sh 와 같은 출력 (exit 0/1/2, curl 불요)
./harness install <원본> <대상> [--stack=backend|frontend]   # 하네스 설치/갱신 — 배포 목록은 core/deploy.py (--print-lists) (저장소 전용)
./harness update [<대상>] [--rev=] [--stack=] [--dry-run] [--no-verify] [--json=<파일>]
#   설치본이 스스로 갱신 — 소스는 harness.yaml 의 source 절(path 우선, 없으면 url 을 캐시에 클론).
#   경로 소스의 git 상태는 건드리지 않고, 기본 시점은 최신 릴리스 태그다 (ADR 0045, 종료 0/1/2)
./harness scaffold <대상> <프로젝트명> [옵션]                 # 신규 백엔드 프로젝트 — scaffold.sh 와 같은 출력·트리 (저장소 전용)
./harness scan <대상> [--write] [--org=] [--project=]         # 코드베이스 → project.md 초안 (저장소 전용)
./harness rebind <대상> <새-이름> [새-조직]                   # project.md §1~§2 식별자 치환 (저장소 전용)
./harness naming-candidates [<프로젝트>] --names=<파일> [--out=] [--glossary=]   # 네이밍 판정 입력 — 이름마다 용어사전 후보 행 (양 스택, ADR 0062)
./harness glossary-check [<프로젝트>] [--base=<ref>|--all] [--glossary=] [--json=]   # 용어사전 변경 행 비고 판정 — 상한·경위·빈 칸 (양 스택, ADR 0073, 종료 0/1/2)
./harness prose-check [<프로젝트>] [--base=<ref>|--all] [--files=] [--preserve] [--json=]   # Markdown 바뀐 문단 문장 판정 — 엠대시 둘 이상·피하는 표현·보존 대조 (양 스택, ADR 0077, 종료 0/1/2)
./harness telemetry <send|enable|disable|relay> [--endpoint=] [--header=] [--relay-port=] [--yes]   # 하네스 세션의 텔레메트리만 본문 없이 수집기로 — 켜기·끄기는 사용자 설정, send 는 훅이, relay(이 PC 의 중계기)는 send 가 띄운다 (세 스택, 스펙 0170·0171)
./harness doc-size-check [<프로젝트>] [--files=] [--json=]   # 매 실행 읽히는 문서 크기 경고 — 실행 문서 48KB·등록형 SSOT 256KB·행 2KB (양 스택, ADR 0084, 경고만 — 종료 0/2)
./harness flow-trace [<프로젝트>] [--task=] [--slug=] [--transcript=] [--since=]   # 세션 기록에서 실행 흐름 trace 생성 (세 스택, ADR h0180, 판정 없음)
./harness security-check [<프로젝트>] [--mode=changed|full|dependency|verify] [--base=<ref>] [--out=] [--triage=] [--json=] [--bench]   # Spring Boot·Next.js 보안 검사 — Semgrep·Gitleaks·Trivy·하네스 규칙, PASS/WARN/FAIL/NOT_RUN (양 스택, ADR 0082, 종료 0/1/2)
./harness dev-docs <analyze|build|check|flows-propose|status|test-capture|serve> [--be=] [--fe=] [--out=]   # 개발 산출물 생성·정합성 판정 (양 스택, ADR 0081, check 종료 0/1/2)
./harness project-view [<프로젝트>] --service=<이름> [--keyword=] [--with=auth,deploy,design] [--out=]   # 브리프 입력 — 작업 서비스 기준 project.md 뷰 (양 스택, ADR 0063)
./harness scope [<프로젝트>] [--base=<ref>] [--ran=<작업> --by=<역할>] [--out=] [--json=]   # 검증 범위 등급·같은 트리 장부 — 팀 실행의 테스트 양 (백엔드, ADR 0064)
./harness bench --ledger=<tsv> [--timing=T/C=<log>]... [--out=]   # 서브에이전트 transcript 집계 — 과제·조건·역할별 턴·토큰 (저장소 전용, ADR 0066)
./harness improve <init|plan|probe|verify|analyze|propose|evaluate|decide|adopt|reflect|report|loop> --exp=<id>   # 자기 개선 루프 — 숨김 채점 탐침·문제 검출·후보 비교·판정 (저장소 전용, ADR 0091)
./harness improve bottlenecks [--exps=<id>,…] [--out=] · improve snapshot --out=<id>   # 원시 로그 병목·협업 분석(LLM 없음), 미커밋 작업 트리 해시 기록
./harness improve export [--out=<폴더>]   # 실험 기록 정제 사본 — 로컬 경로(드라이브·MSYS·~ 표기)·git 사용자 식별자를 자리표시자로, 남은 누출 목록·출처 해시 (원본 그대로)
./harness add-api <프로젝트> <서비스> <도메인> --fields="이름:타입[!][:크기][=논리명[#설명]],…" [--comment=논리명] [--unique=] [--path=] [--table=] [--dry-run]
#   add-api.sh 의 엔진판 — templates/domain 을 LLM 없이 결정적으로 렌더 (백엔드 설치본에 배포, 종료 0/1). 필드 규칙은 core/domainspec
./harness add-service <프로젝트> <서비스명> --port=N [--no-observability] [--feign] [--no-db] [--auth] [--docker|--no-docker] [--error-band=N] [--dry-run]
#   add-service.sh 의 엔진판 — 모듈 골격·스텁 도메인·등록 5곳·Dockerfile·인증 3계층 오버레이 (렌더 공통은 core/tplrender)
./harness render-dockerfile <프로젝트> <서비스명>            # Dockerfile-dev/-stage/-live 렌더 — 파일 단위 비덮어쓰기 (ADR 0025)
./harness add-gateway <프로젝트> [--port=9090] [--dry-run]                  # api-gateway 모듈 + 기존 서비스 라우트(컨트롤러에서 읽음)
./harness add-batch-job <프로젝트> <Job> --type=tasklet|chunk [--fields=…] [--comment=…]  # 배치 Job (없으면 batch-service 부트스트랩)
./harness add-external-client <프로젝트> <벤더> [--auth=] [--op=] [--service=]  # 벤더 클라이언트 + 배선 4곳
./harness add-internal-client <프로젝트> <대상서비스> <도메인> [--service=] [--force]  # Feign 클라이언트 — 대상 컨트롤러를 읽어 생성
./harness remove-service <프로젝트> <서비스> [--apply]                       # 서비스 폐기 — 계획 기본, 등록 5곳 역연산 (ADR 0009)
python .harness/main.py check [--module X] [--task new-api] [--strict] [--run-tests] [--base REF] [--json]
#   AI 없이 현재 워크트리의 미커밋 변경을 검증 — Mutation Guard·공유 파일
#   위험(머지 충돌)·컴파일·report.json. 외부 오케스트레이터(Orca 등)의 접점.
#   --base REF: 기준을 REF...HEAD 의 **커밋된** 변경으로 (CI 클린 체크아웃 —
#   기준 없이는 정책·보안 판정이 스킵된 채 초록불이 켜진다. ADR 0019)
#   노드 체인 실행은 `/graph-run` 이 한다 — ADR 0013. 엔진은 **git 에 쓰지 않는다**:
#   커밋·브랜치·머지·워크트리 격리는 사람·외부 도구 몫이다.
#   --module 은 컴파일에만 필수 (없으면 정책 판정만 모듈 무관, 컴파일은 전 모듈).
#   위반은 기본 표시(exit 0) — 종료 코드로 걸러야 하면 --strict 옵트인
#   --strict: 정책 밖 변경 1 / gradlew 부재로 컴파일 미실행 2 / git 변경 추적 불가 2 (겹치면 1 이 앞선다)
#            --no-build 는 명시적 옵트아웃이라 그대로 0 이다 (이슈 #97)
python .harness/main.py <cmd> --json   # 기계 소비용 JSON (stdout)

# AI Context Builder — 작업에 필요한 최소 컨텍스트 선별 (러너 중립)
python .harness/main.py context new-api --module example-service --domain coupon
#   기본 출력은 명세(무엇이 몇 줄/토큰 들어가는지) — AI 호출 전 사람 확인 단계
python .harness/main.py context new-api --module example-service --domain coupon --emit   # 번들 본문 stdout
python .harness/main.py context review --diff --out ctx.md   # diff 포함 번들을 파일로
python .harness/main.py context review --build-log build.log # 빌드 로그는 오류 주변만 추출
python .harness/main.py context --list-tasks                 # 작업 유형 목록
#   선별 규칙: rules/context-map.yaml / 예산·우선순위: harness.yaml context 절
#   -v 로 포함·제외 상세 + Context Summary(분류별 토큰). 예산 초과분은 낮은
#   우선순위(low→normal→high)부터 제거되고 제거 내역이 남는다. required 는 안 지운다

# AI 파이프라인 커맨드 — 컨텍스트 선별→토큰 예산→AI 실행→변경 확인→컴파일 검증
python .harness/main.py new-api example-service coupon --fields "..." --dry-run
#   --dry-run: 아무것도 쓰지 않고 계획만 (생성/수정 예정·정책·gradle 명령. --json 가능)
python .harness/main.py new-api example-service coupon --fields "name:String!:100=쿠폰명,amount:BigDecimal=금액#원 단위" --no-ai
#   --no-ai: 컨텍스트(_workspace/runs/{run-id}/)까지만 만들어 검토 — 권장 첫 실행
python .harness/main.py new-api example-service coupon --fields "..."   # AI 실행 (git 트리가 깨끗해야 함)
python .harness/main.py new-service order-service --port 8082 --no-ai
#   AI provider 는 harness.yaml ai.provider (runners/ 어댑터 — claude·codex·gemini, 같은 계약으로 추가 가능)
#   주의: Claude Code 세션 안에서 new-api 를 AI 모드로 돌리면 claude CLI 가 중첩 실행된다
```

전제: Python 3.9+ (표준 라이브러리만 사용 — 외부 의존 0).

테스트 (하네스 원본 저장소 전용 — 배포본에는 `tests/` 가 없다. 배포본 점검은 `./harness doctor`):

```bash
python -m unittest discover -s .harness/tests
```

## 구조

```
.harness/
├── main.py          CLI 진입점 — 라우팅·공통 오류 처리만
├── harness.yaml     프로젝트별 설정 (YAML 부분집합 — core/config.py 참고)
├── commands/        서브커맨드 (파일 추가 = 자동 등재). 작업 특화 로직만 둔다
├── core/            공통 기능 — errors·log·config·project·workspace·proc·pipeline·deploy(배포 목록 SSOT)·domainspec(필드 규칙 SSOT)·tplrender(템플릿 블록·치환 공통)·
│                    mutation(변경 정책 판정)·contracts(소비자 가드)·
│                    security(매퍼 ${} · 시크릿 하드코딩 — conventions/security.md)·
│                    test_context(테스트 컨텍스트 분열 — playbooks/write-tests.md)·
│                    resources(프로젝트 오버라이드→엔진 폴백)
│                    pipeline.py: 생성 커맨드 공통 골격 (컨텍스트→예산→AI→검증)
├── context/         AI 컨텍스트 계층 — builder(선별·예산)·selectors(모듈/계층)·
│                    gitdiff·tokens(추정 어댑터)·buildlog(오류 추출)
├── runners/         AI provider 어댑터 (claude·codex·gemini — 같은 계약으로 추가)
├── validators/      검증기 레지스트리 (파일 추가 = 자동 등재)
├── prompts/         엔진 소유 프롬프트 (마크다운) — 규칙 SSOT 아님
├── rules/           엔진 소유 판정 규칙 — context-map.yaml(작업→문서·계층·예산)·
│                    mutation-policy.yaml(커맨드별 변경 허용/공유 파일 위험)
└── tests/           stdlib unittest (python -m unittest discover -s .harness/tests)
```

## 계약 (셸 하네스에서 물려받은 것)

- **종료 코드**: 0 통과 / 1 결함·실패 / 2 환경·사용법 (fe-check.sh·smoke.sh 와 동일).
  미실행을 통과로도 실패로도 세지 않는다.
- **stdout/stderr 분리**: stdout 은 명령의 출력 계약(보고서·`--json`)만, 로그는 stderr.
  LLM 이 읽는 것은 stdout 뿐이므로, 이 분리가 토큰 제어의 기초다.
- **SSOT 비복제**: 개발 규칙·컨벤션의 SSOT 는 `claude_docs/` 다. `prompts/`·`rules/` 에
  복제하지 않는다 (복제하면 낡는다).
- **읽기 전용 우선**: `doctor`·`validate`·`info` 는 어떤 파일도 만들거나 고치지 않는다.
- **git 에 쓰지 않는다**: 브랜치·커밋·머지·푸시는 사람/오케스트레이터 몫이다 (ADR 0004).
  하네스가 주는 것은 판정(`check --strict`)과 위험 표시(report.json)까지다.

## 커밋 게이트 (옵트인 — ADR 0005)

훅은 하네스가 설치하지 않는다. 훅을 걸지 여부는 팀 정책으로 정하기 때문이다. 원하면 대상 저장소에서 직접 건다:

```bash
printf '#!/bin/sh\n./harness check --strict --no-build\n' > .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
```

`--no-build` 는 컴파일을 생략하고 Mutation 정책·공유 파일 위험 판정만 한다.
실측 0.5~0.6s (3앱 멀티모듈, 2026-08-12) 라 커밋할 때마다 돌리기에 맞는 가벼운 경로다.

CI 게이트는 표준화돼 있다 (ADR 0019): `/ci-setup` 이 워크플로를 렌더하고,
워크플로는 `ci-gate.sh` 한 줄만 불러 `graph.yaml` 의 판정기(Tier 1)를 돌린다.
CI 에서는 훅의 명령이 그대로가 아니라 **`check --strict --base <PR base>`** 다.
클린 체크아웃에는 미커밋 변경이 없어, 기준 없이는 검사할 변경이 없어 Mutation·보안 판정이 건너뛰어진 채 통과로 나오기 때문이다.

## 무결성 게이트 (옵트인 — 스펙 0014 · ADR 0041)

CI 게이트는 대상 저장소에 체크아웃된 하네스 사본을 그대로 신뢰한다. 그래서 규칙을 어기는
PR 이 같은 PR 에서 판정기·`graph.yaml` 을 고치면 게이트가 고쳐진 판정기로 돌아 통과로
표시된다. `integrity-check`(Tier 1 노드)가 설치본을 릴리스 실물과 대조해 그 수정을 잡지만,
**판정기 혼자서는 머지를 못 막는다.** 실제로 막으려면 저장소 설정 세 가지가 필요하고, 전부
대상 팀이 직접 건다 (하네스는 남의 저장소 설정을 만지지 않는다):

1. **읽기 토큰 시크릿** — 대상 저장소 Settings → Secrets and variables → Actions 에
   하네스 저장소 읽기 전용 토큰(fine-grained PAT: Contents Read)을 등록하고, 워크플로의
   게이트 스텝에 환경변수로 배선한다. 이것 없이는 `integrity-check` 가 상시 미실행(2)이다:

   ```yaml
   - name: harness gate (Tier 1)
     env:
       HARNESS_REPO_URL: https://github.com/{조직}/{하네스 저장소}.git
       HARNESS_REPO_TOKEN: ${{ secrets.HARNESS_REPO_TOKEN }}
     run: bash .claude/skills/ci-setup/scripts/ci-gate.sh . --base="origin/${{ github.base_ref }}"
   ```

2. **required status check** — Settings → Branches(또는 Rulesets)에서 기본 브랜치에
   PR 필수 + `harness-gate` 잡을 required 로 지정하고 관리자 우회를 끈다.
   이것 없이는 게이트가 실패해도 머지가 된다.

3. **CODEOWNERS** — 판정기 자신·워크플로가 같은 PR 에서 고쳐지는 잔여 구멍은
   판정기가 원리적으로 못 막는다 (스펙 0014 "하지 않는 것"). 하네스 소유 경로에
   하네스 관리자 리뷰를 필수로 건다 (`.github/CODEOWNERS` + "Require review from
   Code Owners"):

   ```
   /.harness/            @{하네스-관리자}
   /.claude/             @{하네스-관리자}
   /.github/workflows/   @{하네스-관리자}
   /claude_docs/conventions/ @{하네스-관리자}
   /harness              @{하네스-관리자}
   /harness.cmd          @{하네스-관리자}
   ```

토큰을 배선한 대상은 **릴리스 태그 체크아웃에서만 설치·갱신한다**. 태그 밖 커밋에서
설치하면 `.harness-version` 의 rev 와 태그 커밋이 어긋나 판정이 실패한다 (ADR 0041).
로컬 패치 면제 수단은 없다. 패치가 필요하면 `harness-report` 로 업스트림에 제보한다.

## 워크트리·병렬 실행 (Orca 같은 오케스트레이터와 병행)

- 루트는 실행 위치에서 위로 탐색한다. 그래서 git worktree(.git 이 파일)도 그 워크트리를
  루트로 본다. **다른 워크트리·원본 저장소를 읽거나 쓰지 않는다.**
- 모든 실행 산출물은 `_workspace/runs/{run-id}/` (context·report.json) 에 남는다. 전역(홈)
  상태가 없고, 같은 워크트리의 병렬 실행도 run-id 로 갈린다. 잠금도 없다.
  최신 실행은 `runs/latest` 파일이 가리키고, 오래된 run 은 `runs.keep`(기본 20)
  개수만 남기고 정리된다. 개수는 **완료된 run**(report.json 이 있는 run)만 센다.
  report.json 이 없는 run 은 아직 도는 중으로 보고 지우지 않으므로, 긴 실행 하나가
  늦게 시작한 빠른 실행들에 밀려 지워지지 않는다 (이슈 #225). 다만 report.json 없이
  24시간 넘게 손대지 않은 run 은 중단된 것으로 보고 지운다. 보호 범위는 같은
  워크트리의 `_workspace/runs/` 이고, 다른 워크트리는 애초에 runs 를 공유하지 않는다.
- 변경 정책은 `rules/mutation-policy.yaml` 이 정한다. 커맨드별 허용/조건부 범위를 벗어난
  변경과 공유 파일(settings.gradle 등) 변경은 **차단이 아니라 위험으로 표시**된다
  (머지 충돌 위험 HIGH). 오케스트레이터가 report.json 으로 판단한다.
- AI 실행은 선택이다. `check`·`context`·`validate`·`--no-ai`·`--dry-run` 은
  provider CLI 없이 동작한다. 역할(구현/테스트/리뷰)은 하네스가 정하지 않는다.
  누가 실행하든 같은 규칙·같은 가드다.

## 기존 셸 하네스와의 관계

- `.harness/` 는 **양 스택 설치에 배포된다** (ADR 0003 이 백엔드에 열었고 ADR 0033 이
  프론트로 넓혔다. `tests/`·`__pycache__` 는 제외하고 루트 런처 `harness`·`harness.cmd` 는 포함한다).
  `.harness/harness.yaml` 은 대상 프로젝트 것이라 update 가 덮지 않는다.
  **등재되는 커맨드는 스택마다 다르다**. Gradle/Java 트리를 전제하는 커맨드(`check`·`ctx`·
  생성기 전부)는 백엔드에만, `fe-check` 는 프론트에만 간다. 목록의 SSOT 는 `core/deploy.py` 다.
- 검증 진입점은 `./harness selftest` 하나다. 셸 케이스(`selftest-harness.sh`)·커맨드 케이스
  (`selftest-commands.sh`)·`.harness/tests` unittest 세 구간을 `commands/selftest.py` 가 돌리고
  집계한다 (두 갈래로 두면 한쪽만 돌리고 통과로 믿는 사고가 가능하다). bash 는 Python 이 찾는다
  (`HARNESS_BASH` → Git for Windows → PATH, WSL·Store 스텁 제외). bash 가 없으면 셸 구간은 SKIP 되고 exit 2 로 끝난다.
  `verify.sh`·`selftest.sh` 는 `harness verify`·`harness selftest` 를 exec 하는 런처다 (ADR 0029 1단계).
  `scan.sh` 는 `.harness/` 를 스캔하지 않는다. 충돌 여부는 `doctor` 가 점검한다.
- 이전 순서와 최종 소유자는 ADR 0029 전환표가 정한다. 로직 사본을 양쪽에 두지 않는다
  (한 PR 에서 이동과 런처화를 함께 끝낸다). 프론트·양 스택 스크립트는 ADR 0033 이관 순서를 따르며, 그전까지는
  셸 소유다.
