#!/usr/bin/env bash
# 하네스 결함 제보 초안 한 건을 만든다 (ADR 0030).
#
# 사용법: harness-report.sh [<프로젝트>] --title=<한 줄> --kind=<분류> \
#                          [--node=<id>] [--exit=<rc>] [--log=<파일>] \
#                          [--detail=<문장>] [--spec=<번호>] [--auto] [--out=<파일>]
#   --title=<한 줄>   이슈 제목. 무엇이 어긋났는지 한 줄로
#   --kind=<분류>     harness-defect | convention-gap | needs-spec
#                     (반려 라벨 target-issue 는 접수자만 붙인다 — ADR 0030 결정 4)
#   --node=<id>       제보를 부른 노드·커맨드 id (graph.yaml 기준). 모르면 생략
#   --exit=<rc>       그 실행의 종료 코드
#   --log=<파일>      게이트 출력 로그 — 꼬리 40줄을 증거로 옮긴다
#   --detail=<문장>   "무슨 일이 있었나" 본문. 없으면 제보자가 채울 자리로 남는다
#   --spec=<번호>     관련 스펙 번호
#   --auto            오케스트레이터 자동 초안 (auto-draft 라벨이 붙는다)
#   --out=<파일>      출력 경로. 기본 _workspace/reports/<날짜시각>-<슬러그>.md
#
# 종료 코드: 0 초안 생성 / 1 인자 오류·쓰기 실패·하네스 원본 저장소.
# **판정하지 않는다** — 노드가 아니라 오케스트레이터가 부르는 기반 도구다
# (graph.yaml ignore — metrics-log.sh 와 같은 부류).
#
# 왜 이런 모양인가 (ADR 0030):
#   - **접수 장부는 하네스 저장소의 GitHub Issue 하나다.** 대상 저장소에 제보를 커밋하지
#     않는다 — _workspace/ 는 커밋되지 않고 하네스 소유 경로는 다음 install 이 덮는다.
#   - **네트워크를 쓰지 않는다.** 증거는 전부 로컬에서 모으고, gh 명령줄은 출력할 뿐
#     실행하지 않는다 — 외부 발신은 사람이다 (ADR 0004).
#   - **양 스택 Bash 다.** 엔진(.harness)은 백엔드에만 가는데(ADR 0003·0029) fleet 절반이
#     프론트고 거기서 도는 오케스트레이터가 제보의 주요 발생지다.
set -uo pipefail

REPO_SLUG="${HARNESS_ISSUE_REPO:-datauniverse-lab/du-nbiz-ai-harness}"

DST="."; TITLE=""; KIND=""; NODE=""; RC=""; LOG=""; DETAIL=""; SPEC=""; AUTO=0; OUT=""
for a in "$@"; do
  case "$a" in
    --title=*)  TITLE="${a#--title=}" ;;
    --kind=*)   KIND="${a#--kind=}" ;;
    --node=*)   NODE="${a#--node=}" ;;
    --exit=*)   RC="${a#--exit=}" ;;
    --log=*)    LOG="${a#--log=}" ;;
    --detail=*) DETAIL="${a#--detail=}" ;;
    --spec=*)   SPEC="${a#--spec=}" ;;
    --out=*)    OUT="${a#--out=}" ;;
    --auto)     AUTO=1 ;;
    -h|--help)  sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
    -*)         echo "오류: 알 수 없는 옵션 — $a" >&2; exit 1 ;;
    *)          DST="$a" ;;
  esac
done

[ -n "$TITLE" ] || { echo "오류: --title= 가 없다" >&2; exit 1; }
case "$KIND" in
  harness-defect|convention-gap|needs-spec) ;;
  target-issue) echo "오류: target-issue 는 반려 라벨이라 접수자만 붙인다 (ADR 0030 결정 4)" >&2; exit 1 ;;
  "")           echo "오류: --kind= 가 없다 (harness-defect | convention-gap | needs-spec)" >&2; exit 1 ;;
  *)            echo "오류: 알 수 없는 분류 — $KIND" >&2; exit 1 ;;
esac
[ -z "$RC" ] || case "$RC" in [0-9]|[0-9][0-9]|[0-9][0-9][0-9]) ;; *) echo "오류: --exit= 가 숫자가 아니다 — '$RC'" >&2; exit 1 ;; esac

cd "$DST" 2>/dev/null || { echo "오류: 대상 디렉토리 없음 — $DST" >&2; exit 1; }

# 하네스 원본 저장소에서는 제보가 아니라 수정이다 (ADR 0030 — 발동 조건 "쓰지 않는 경우").
if [ -d ".claude/skills/harness-install" ]; then
  echo "오류: 여기는 하네스 원본 저장소다 — 제보 대상이 아니라 수정 대상이다" >&2
  echo "      결함은 여기서 바로 고치고 회귀 케이스를 selftest 에 심는다 (ADR 0030 결정 5)" >&2
  exit 1
fi

# ── 증거 수집 (전부 로컬) ─────────────────────────────────────────
# 하네스 rev·스택·설치일은 .harness-manifest 헤더가 소유한다 (install 이 찍는다).
# 양 스택 공통이다 — .harness/ENGINE_VERSION 은 백엔드에만 있다.
H_REV="미상"; H_STACK="미상"; H_DATE="미상"
if [ -f ".harness-manifest" ]; then
  hdr=$(grep -m1 '^# rev=' .harness-manifest 2>/dev/null || true)
  [ -n "$hdr" ] && {
    H_REV=$(printf '%s' "$hdr"   | sed -n 's/.*rev=\([^ ]*\).*/\1/p')
    H_STACK=$(printf '%s' "$hdr" | sed -n 's/.*stack=\([^ ]*\).*/\1/p')
    H_DATE=$(printf '%s' "$hdr"  | sed -n 's/.*date=\([^ ]*\).*/\1/p')
  }
  : "${H_REV:=미상}"; : "${H_STACK:=미상}"; : "${H_DATE:=미상}"
fi

T_DIR="$(pwd)"
T_COMMIT="미상"; T_BRANCH="미상"; T_REMOTE="없음"
if command -v git >/dev/null 2>&1 && git rev-parse --git-dir >/dev/null 2>&1; then
  T_COMMIT=$(git rev-parse --short HEAD 2>/dev/null || echo 미상)
  T_BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo 미상)
  T_REMOTE=$(git remote get-url origin 2>/dev/null || echo 없음)
fi

TS="$(date +%Y-%m-%dT%H:%M:%S%z)"
STAMP="$(date +%Y%m%d-%H%M%S)"

# 지문 — 같은 결함의 재제보를 사람이 찾을 수 있게 하는 검색 키다.
# 판정은 하지 않는다(네트워크를 쓰지 않는다) — 검색 명령줄만 함께 낸다.
fp_src="$KIND|$NODE|$(printf '%s' "$TITLE" | tr '[:upper:]' '[:lower:]' | tr -s '[:space:]' ' ' | sed -e 's/^ //' -e 's/ $//')"
if command -v sha1sum >/dev/null 2>&1;  then fp=$(printf '%s' "$fp_src" | sha1sum | cut -c1-10)
elif command -v shasum >/dev/null 2>&1; then fp=$(printf '%s' "$fp_src" | shasum | cut -c1-10)
else fp=$(printf '%s' "$fp_src" | cksum | tr -d ' ' | cut -c1-10); fi
FP="hr-$fp"

SLUG=$(printf '%s' "$TITLE" | tr '[:upper:]' '[:lower:]' | tr -c '[:alnum:]' '-' \
       | sed -e 's/--*/-/g' -e 's/^-//' -e 's/-$//' | cut -c1-40)
[ -n "$SLUG" ] || SLUG="$KIND"

[ -n "$OUT" ] || OUT="_workspace/reports/$STAMP-$SLUG.md"
mkdir -p "$(dirname "$OUT")" 2>/dev/null || { echo "오류: 출력 디렉토리를 만들 수 없다 — $OUT" >&2; exit 1; }

WRITER="사람"; [ "$AUTO" -eq 1 ] && WRITER="자동 초안 (오케스트레이터 Phase 3)"
NODE_D="$NODE"; [ -n "$NODE_D" ] || NODE_D="(없음)"
[ -z "$RC" ] || NODE_D="$NODE_D (exit $RC)"
SPEC_ROW=""; [ -z "$SPEC" ] || SPEC_ROW="| 관련 스펙 | $SPEC |
"

{
  printf '# %s\n\n' "$TITLE"
  printf '| 항목 | 값 |\n|---|---|\n'
  printf '| 분류 | `%s` |\n' "$KIND"
  printf '| 지문 | `%s` |\n' "$FP"
  printf '| 하네스 rev | `%s` (%s, 설치 %s) |\n' "$H_REV" "$H_STACK" "$H_DATE"
  printf '| 대상 | `%s` @ `%s` (branch %s) |\n' "$T_DIR" "$T_COMMIT" "$T_BRANCH"
  printf '| 원격 | %s |\n' "$T_REMOTE"
  printf '| 발생 노드 | %s |\n' "$NODE_D"
  printf '%s' "$SPEC_ROW"
  printf '| 작성 | %s · %s |\n\n' "$TS" "$WRITER"

  printf '## 무슨 일이 있었나\n\n'
  if [ -n "$DETAIL" ]; then printf '%s\n\n' "$DETAIL"
  else printf '(제보자가 채운다 — 기대한 것과 실제가 어떻게 달랐는가)\n\n'; fi

  printf '## 재현\n\n'
  printf '```\n'
  if [ -n "$NODE" ]; then printf '# 노드: %s\n' "$NODE"; fi
  printf '# 대상: %s (%s)\n' "$T_DIR" "$T_COMMIT"
  printf '# 하네스 rev: %s\n' "$H_REV"
  printf '```\n\n'

  printf '## 증거\n\n'
  if [ -n "$LOG" ] && [ -f "$LOG" ]; then
    printf '`%s` 꼬리 40줄:\n\n```\n' "$LOG"
    tail -40 "$LOG" 2>/dev/null | sed 's/```/`` `/g'
    printf '\n```\n\n'
  else
    printf '(로그 없음 — `--log=` 로 게이트 출력을 넘기면 꼬리 40줄이 여기 들어온다)\n\n'
  fi

  printf '## 접수자 체크 (하네스 엔지니어)\n\n'
  printf -- '- [ ] 분류 확정 — `harness-defect` / `convention-gap` / `needs-spec` / `target-issue`(반려)\n'
  printf -- '- [ ] **재현 케이스를 selftest 에 심었다** (`selftest-harness.sh` · `selftest-commands.sh` · `.harness/tests/`) — 없으면 종결하지 않는다 (ADR 0030 결정 5)\n'
  printf -- '- [ ] 고쳤다 (판단이 필요했으면 스펙, 되돌리기 비싼 선택이었으면 ADR 을 남겼다)\n'
  printf -- '- [ ] `FLEET.md` 에서 영향 대상(이 rev 이하)을 아래에 적었다\n'
  printf -- '- [ ] 수정의 사유를 PR 본문과 커밋 본문에 적었다\n\n'
  printf '영향 대상: (접수자가 채운다 — `FLEET.md` 기준)\n'
} > "$OUT" || { echo "오류: 초안을 쓸 수 없다 — $OUT" >&2; exit 1; }

LABELS="$KIND"; [ "$AUTO" -eq 1 ] && LABELS="$KIND,auto-draft"

echo "  초안  $OUT ($KIND, 지문 $FP)"
echo
echo "  발신은 사람이다 (ADR 0004·0030). 본문을 읽고 비밀값이 섞였으면 지운 뒤 아래를 실행한다:"
echo
echo "    # 1. 중복 확인"
echo "    gh issue list --repo $REPO_SLUG --state all --search \"$FP\""
echo
echo "    # 2. 접수 (중복이 없을 때만)"
echo "    gh issue create --repo $REPO_SLUG --label \"$LABELS\" \\"
echo "      --title \"$TITLE\" --body-file \"$OUT\""
echo
echo "  라벨: 하네스 저장소에 쓰기 권한이 없으면 GitHub 이 --label 을 오류 없이 버린다."
echo "        그래도 이슈가 열릴 때 워크플로가 본문 머리 표의 분류를 읽어 붙인다 (이슈 #319)."
exit 0
