#!/usr/bin/env bash
# 노드 그래프 정의(graph.yaml)를 **실물과 대조**한다.
#
# 사용법: graph-check.sh [<프로젝트>] [--json=<파일>]
#   --json=<파일>  판정 결과를 JSON 으로 (판정기 공통 계약 — ADR 0011)
#
# 종료 코드: 0 정의와 실물이 일치 / 1 어긋남 / 2 미실행(정의 없음·경로 없음)
#
# 왜 필요한가:
#   정의만 두면 죽은 설정이 된다 — 아무도 안 읽는 yaml 은 문서량만 늘린다.
#   이 검사기가 정의를 읽는 유일한 기계고, 보는 것은 **정의와 코드의 드리프트**다.
#   새 생성기를 만들고 정의에 안 적으면 그래프는 그 노드를 영영 모른다 (ADR 0012).
#
# **이 스크립트는 그래프를 돌지 않는다.** 실행은 외부 오케스트레이터 몫이고
# (ADR 0004), 여기서 하는 것은 판정뿐이다.
#
# 무엇을 판정하지 않는가:
#   - 그래프가 옳은가 (어떤 판정기가 어떤 생성기 뒤에 서야 하는지는 사람의 판단)
#   - 에이전트 순서·병렬·재작업 (SKILL.md 가 SSOT — 판단이 섞여 있어 데이터가 아니다)
set -uo pipefail

DST="."; JSON_OUT=""
for a in "$@"; do
  case "$a" in
    --json=*)  JSON_OUT="${a#--json=}" ;;
    -h|--help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
    -*)        echo "오류: 알 수 없는 옵션 — $a" >&2; exit 2 ;;
    *)         DST="$a" ;;
  esac
done
# --json 경로는 cd 전에 절대경로로 고정한다 (다른 판정기와 같은 이유)
case "$JSON_OUT" in
  ""|/*|[A-Za-z]:[/\\]*) ;;
  *) JSON_OUT="$(pwd)/$JSON_OUT" ;;
esac
# 게이트 장부 자체 적재 (ADR h0140) — 어떻게 불리든 이 실행이 장부에 한 줄 남는다.
# cd 전에 읽는다(상대 경로로 불렸을 때 스크립트 위치를 잃지 않으려는 것). 라이브러리가 없는
# 부분 설치에서는 적재 없이 판정만 한다.
_GL_DIR="${BASH_SOURCE[0]//\\//}"; case "$_GL_DIR" in */*) _GL_DIR="${_GL_DIR%/*}" ;; *) _GL_DIR=. ;; esac
. "$_GL_DIR/../lib/gate-ledger.sh" 2>/dev/null \
  || { gate_ledger_arm() { :; }; gate_ledger_disarm() { :; }; gate_ledger_emit() { :; }; gate_ledger_item() { :; }; }
cd "$DST" 2>/dev/null || { echo "오류: 대상 디렉토리 없음 — $DST" >&2; exit 2; }
gate_ledger_arm graph-check PASS FAILN SKIPN

DEF=".claude/skills/graph-check/graph.yaml"
[ -f "$DEF" ] || { echo "미실행: $DEF 가 없다 — 하네스가 설치된 프로젝트가 아니다" >&2; exit 2; }

PASS=0; FAILN=0; SKIPN=0; FAILED=""
CUR_SEC="graph"; JSON_CHECKS=""
# JSON 이스케이프는 bash 치환으로 한다 — 판정 한 줄마다 sed·tr 파이프를 띄우면 Windows(Git Bash)
# 에서 이 검사 한 번이 20초가 걸렸다. graph-run 이 실행마다 이 검사를 먼저 부르므로 그 비용이
# 모든 노드 실행에 붙는다. _je 는 결과를 _J 에 담는다 — $(…) 서브셸도 fork 라 피한다.
_je() { local bs='\' q='"'; _J=$1; _J=${_J//"$bs"/"$bs$bs"}; _J=${_J//"$q"/"$bs$q"}
        _J=${_J//$'\n'/}; _J=${_J//$'\r'/}; _J=${_J//$'\t'/}; }
jesc() { _je "$1"; printf '%s' "$_J"; }
jadd() { local s n d; _je "$CUR_SEC"; s=$_J; _je "$2"; n=$_J; _je "${3:-}"; d=$_J
         JSON_CHECKS="$JSON_CHECKS
    {\"section\":\"$s\",\"status\":\"$1\",\"name\":\"$n\",\"detail\":\"$d\"},"; }
ok()   { printf '  PASS  %s\n' "$1"; PASS=$((PASS+1)); jadd pass "$1" ""; }
bad()  { gate_ledger_item "${GL_ITEM-$1}" 2>/dev/null; printf '  FAIL  %s\n' "$1"; [ -n "${2:-}" ] && printf '        %s\n' "$2"
         FAILN=$((FAILN+1)); jadd fail "$1" "${2:-}"; FAILED="$FAILED
    - $1"; }
skip() { printf '  SKIP  %s\n' "$1"; SKIPN=$((SKIPN+1)); jadd skip "$1" ""; }

write_json() {  # $1 = 종료 코드. 판정을 끝낸 0/1 에서만 부른다
  [ -n "$JSON_OUT" ] || return 0
  {
    printf '{\n  "tool": "graph-check",\n'
    printf '  "target": "%s",\n  "stack": "%s",\n' "$(jesc "$(pwd)")" "$STACK"
    printf '  "pass": %d,\n  "fail": %d,\n  "skip": %d,\n' "$PASS" "$FAILN" "$SKIPN"
    printf '  "checks": [%s\n  ],\n' "${JSON_CHECKS%,}"
    printf '  "exit": %d\n}\n' "$1"
  } > "$JSON_OUT"
  echo
  echo "  보고  $JSON_OUT (--json)"
}

# ── 정의 파싱 ─────────────────────────────────────────────────────
#   파서는 `lib/graph-parse.sh` 하나뿐이다 — 실행기(graph-run)도 같은 것을 쓴다.
#   복사하면 형식을 바꿀 때 한쪽이 낡고, 두 도구가 같은 파일을 다르게 읽는다.
LIB="$(cd "$(dirname "$0")/../lib" 2>/dev/null && pwd)/graph-parse.sh"
[ -f "$LIB" ] || { echo "미실행: 파서가 없다 — $LIB" >&2; exit 2; }
. "$LIB"
TSV=$(graph_parse "$DEF")

# 이 설치의 스택을 판정한다 (판정은 lib 이 소유한다 — ci-gate 와 같은 기준이어야 한다).
# 다른 스택 노드의 스크립트는 애초에 배포되지 않으므로 실존을 요구하면
# 정상 설치본이 전부 FAIL 이 된다 (오탐).
STACK=$(graph_stack)

IGNORE=$(graph_ignore "$DEF")

IGNORE=$(awk -F': *' '/^ignore:/ { print $2 }' "$DEF" | tr ',' '\n' | sed 's/^ *//;s/ *$//' | grep -v '^$')
IDS=$(printf '%s\n' "$TSV" | cut -f1)

echo "== 그래프 정의 판정: $(basename "$(pwd)") =="
echo "   정의 : $DEF"
echo "   스택 : $STACK"
echo

if [ -z "$TSV" ]; then
  echo "미실행: 정의에 노드가 없다 — 형식이 어긋났을 수 있다 (node: <id> + 두 칸 들여쓰기)" >&2
  exit 2
fi

# ── 1. 노드별 계약 ────────────────────────────────────────────────
CUR_SEC="node"
while IFS=$'\t' read -r ID KIND STACKV SCRIPT JSONV GATE RUNTIME LIVE BASEV CMDV; do
  [ -n "$ID" ] || continue
  [ "$CMDV" = "-" ] && CMDV=""
  [ "$KIND" = "-" ] && KIND=""
  [ "$STACKV" = "-" ] && STACKV=""
  [ "$JSONV" = "-" ] && JSONV=""
  [ "$GATE" = "-" ] && GATE=""
  [ "$RUNTIME" = "-" ] && RUNTIME="shell"
  [ "$LIVE" = "-" ] && LIVE=""
  [ "$BASEV" = "-" ] && BASEV=""
  P=""
  case "$KIND" in
    verifier|mutator|advisor|llm) ;;
    *) GL_ITEM="kind 가 규약 밖이다" bad "$ID — kind 가 규약 밖이다: '$KIND'" "verifier/mutator/advisor/llm"; continue ;;
  esac
  case "$STACKV" in
    backend|frontend|mobile|planning|both|all) ;;
    *) GL_ITEM="stack 이 규약 밖이다" bad "$ID — stack 이 규약 밖이다: '$STACKV'" "backend/frontend/mobile/planning/both/all"; continue ;;
  esac

  # json 필드 ↔ 종류 (ADR 0011)
  if [ "$KIND" = verifier ] && [ "$JSONV" != yes ]; then P="$P;판정기인데 json: $JSONV"; fi
  # 조언 노드도 기계 판독 출력을 낸다 (ADR 0047) — 판정하지 않을 뿐이다.
  if [ "$KIND" = advisor ] && [ "$JSONV" != yes ]; then P="$P;조언 노드인데 json: $JSONV"; fi
  case "$KIND" in
    verifier|advisor) ;;
    *) [ "$JSONV" = yes ] && P="$P;$KIND 인데 json: yes (변경 목록의 SSOT 는 git)" ;;
  esac

  # gate 는 생성기만 가진다 — 판정기가 gate 를 가지면 연쇄가 사이클을 만든다
  if [ -n "$GATE" ] && [ "$KIND" != mutator ]; then P="$P;$KIND 인데 gate 를 가졌다"; fi

  # live 는 판정기만 가진다 — CI 게이트(ci-gate.sh)가 이 값으로 Tier 를 가른다 (ADR 0019).
  # 값이 규약 밖이면 ci-gate 가 그 노드를 조용히 잘못 분류한다.
  if [ -n "$LIVE" ]; then
    [ "$KIND" = verifier ] || P="$P;$KIND 인데 live 를 가졌다 (live 는 판정기의 실기동 표시다)"
    case "$LIVE" in yes|no) ;; *) P="$P;live 가 규약 밖이다: '$LIVE' (yes/no)" ;; esac
  fi

  # base 는 셸 판정기만 가진다 — ci-gate 가 PR base 를 `--base=<ref>` 로 넘길 노드다 (ADR 0051).
  # 엔진 노드(check)는 ci-gate 가 따로 넘기므로 이 표시를 받지 않는다.
  if [ -n "$BASEV" ]; then
    [ "$KIND" = verifier ] || P="$P;$KIND 인데 base 를 가졌다 (base 는 판정기의 변경분 판정 표시다)"
    [ "$RUNTIME" = engine ] && P="$P;엔진 노드인데 base 를 가졌다 (엔진 check 는 ci-gate 가 따로 넘긴다)"
    case "$BASEV" in yes|no) ;; *) P="$P;base 가 규약 밖이다: '$BASEV' (yes/no)" ;; esac
  fi

  # command 는 엔진 노드만 가진다 — 실행기(graph-run·ci-gate)가 이 값으로 엔진을 부른다 (ADR h0145)
  if [ "$RUNTIME" = engine ]; then
    [ -n "$CMDV" ] || P="$P;엔진 노드인데 command 가 없다 (실행기가 어느 서브커맨드를 부를지 모른다)"
  elif [ -n "$CMDV" ]; then
    P="$P;엔진 노드가 아닌데 command 를 가졌다: $CMDV"
  fi

  if [ "$KIND" = llm ]; then
    [ "$SCRIPT" = "-" ] || P="$P;llm 노드인데 script 가 있다: $SCRIPT"
  else
    [ -n "$SCRIPT" ] && [ "$SCRIPT" != "-" ] || P="$P;script 가 비었다"
  fi

  # 실물 대조는 **이 스택에 배포되는 노드만** 한다 (다른 스택 스크립트는 애초에 없다)
  APPLIES=0
  # both 는 코드 스택(백엔드·프론트·모바일), all 은 기획까지 네 스택 모두다 (ADR 0086 결정 7)
  [ "$STACKV" = all ] && APPLIES=1
  [ "$STACKV" = both ] && [ "$STACK" != planning ] && APPLIES=1
  [ "$STACKV" = "$STACK" ] && APPLIES=1
  if [ "$KIND" != llm ] && [ "$APPLIES" = 1 ] && [ "$STACK" != unknown ]; then
    if [ ! -e "$SCRIPT" ]; then
      P="$P;선언한 스크립트가 없다: $SCRIPT"
    elif [ "$RUNTIME" = engine ]; then
      # 엔진 커맨드는 Python 이라 셸 문자열 검사(--json·exit 2)가 성립하지 않는다 — 그 계약은
      # `.harness/tests` 회귀가 지킨다. 여기서 보는 것은 **command 가 이 설치본의 엔진에 등재된
      # 커맨드인가**다. 노드 id 와 엔진 커맨드를 같은 것으로 보던 가정이 깨져 rn-design 이 check 로
      # 돌았고, 정의가 실물에 없는 커맨드를 가리켜도 아무 검사가 잡지 못했다 (ADR h0145 · 이슈 #442).
      # 목록은 한 번만 뽑는다 — 엔진 노드마다 Python 을 띄우면 Windows 에서 비용이 쌓인다.
      if [ -z "${ENGINE_LIST+x}" ]; then ENGINE_LIST=$(bash harness --help 2>/dev/null); fi
      if [ -n "$CMDV" ]; then
        if [ -z "$ENGINE_LIST" ]; then
          # harness 를 실행하지 못했다 — 통과로 세지 않고 미실행으로 남긴다
          skip "$ID — 엔진 커맨드 '$CMDV' 실존 미확인: harness 를 실행하지 못했다"
          continue
        # 커맨드 이름 뒤는 설명이 같은 줄에 오거나(공백) 길면 다음 줄로 넘어간다(줄 끝)
        elif ! printf '%s\n' "$ENGINE_LIST" | grep -qE "^ {4}${CMDV}( |\$)"; then
          P="$P;엔진 커맨드가 없다: $CMDV (이 설치본의 ./harness 에 등재되지 않았다)"
        fi
      fi
    else
      # 계약이 코드에 실제로 있는가 — 정의만 맞고 코드가 다른 것이 드리프트다
      if [ "$KIND" = verifier ]; then
        grep -q -- '--json' "$SCRIPT" || P="$P;판정기로 선언됐는데 코드에 --json 이 없다"
        grep -qE '(^|[; ])exit 2' "$SCRIPT" || P="$P;판정기로 선언됐는데 미실행(exit 2) 경로가 없다"
      elif [ "$KIND" = advisor ]; then
        # 조언 노드의 계약은 "출력은 기계가 읽고, 판정은 하지 않는다" 다 (ADR 0047).
        # exit 1 이 있으면 그 순간 실패라는 상태가 생기고 게이트로 쓰이기 시작한다.
        grep -q -- '--json' "$SCRIPT" || P="$P;조언 노드로 선언됐는데 코드에 --json 이 없다"
        grep -qE '(^|[; ])exit 2' "$SCRIPT" || P="$P;조언 노드로 선언됐는데 미실행(exit 2) 경로가 없다"
        grep -qE '(^|[; ])exit 1' "$SCRIPT" && P="$P;조언 노드인데 exit 1 을 쓴다 (판정하지 않는다 — ADR 0047)"
        # 미실행 사유는 두 갈래로 갈린다 (이슈 #106). 설정이라서 안 돈 것(2)과 켜 두었는데
        # 모델에 닿지 못한 것(3)을 한 코드에 담으면, 워크플로가 둘을 다르게 다룰 수 없어
        # 자격증명 없는 저장소에 상시 빨간 X 가 남는다.
        grep -qE '(^|[; ])exit 3' "$SCRIPT" || P="$P;조언 노드로 선언됐는데 모델 호출 실패(exit 3) 경로가 없다 (이슈 #106)"
      else
        grep -q -- '--json' "$SCRIPT" && P="$P;생성기로 선언됐는데 코드에 --json 이 있다"
        grep -qE '(^|[; ])exit 2' "$SCRIPT" && P="$P;생성기로 선언됐는데 exit 2 를 쓴다 (생성기에 미실행은 없다)"
      fi
    fi
  elif [ "$KIND" != llm ] && [ "$APPLIES" = 0 ]; then
    skip "$ID — 이 스택($STACK)에 배포되지 않는 노드다 (stack: $STACKV)"
    continue
  fi

  if [ -n "$P" ]; then GL_ITEM="노드 정의가 실물과 어긋났다" bad "$ID [$KIND/$STACKV] — $(printf '%s' "${P#;}" | sed 's/;/ · /g')"
  else ok "$ID [$KIND/$STACKV]"; fi
done <<EOF
$TSV
EOF

# ── 2. gate 참조 ──────────────────────────────────────────────────
CUR_SEC="gate"
GP=""
# 노드 id → kind 를 한 번만 뽑아 둔다 (줄마다 "\n<id>\t<kind>"). gate 하나마다 awk·cut 을 띄우지 않는다.
IDKIND=$'\n'$(printf '%s\n' "$TSV" | cut -f1,2)
while IFS=$'\t' read -r ID KIND STACKV SCRIPT JSONV GATE RUNTIME LIVE BASEV CMDV; do
  [ "$GATE" = "-" ] && continue
  [ -n "$GATE" ] || continue
  for g in ${GATE//,/ }; do
    case "$IDKIND" in
      *$'\n'"$g"$'\t'*) gk=${IDKIND#*$'\n'"$g"$'\t'}; gk=${gk%%$'\n'*} ;;
      *) GP="$GP;$ID → $g (그런 노드가 없다)"; continue ;;
    esac
    [ "$gk" = verifier ] || GP="$GP;$ID → $g ($gk 다 — 생성기 뒤에는 판정기가 선다)"
  done
done <<EOF
$TSV
EOF
if [ -n "$GP" ]; then bad "gate 참조가 어긋났다" "$(printf '%s' "${GP#;}" | sed 's/;/ · /g')"
else ok "gate 참조 — 전부 실재하는 판정기를 가리킨다"; fi

# ── 3. 정의 커버리지 ──────────────────────────────────────────────
#   저장소의 노드 스크립트가 전부 선언돼 있는가. 이 검사가 없으면 새 생성기를
#   만들고 정의에 안 적어도 아무도 모른다 — 그래프가 그 노드를 영영 못 본다.
CUR_SEC="coverage"
MISSING=""
# 목록은 한 번만 만들고 파일마다 문자열 대조만 한다 (파일 수만큼 basename·grep·cut 을 띄우지 않는다).
# 대조는 줄 단위 완전 일치다 — 예전 `grep -qx` 와 같되, 이름의 `.` 을 정규식으로 읽지 않는다.
IGN_SET=$'\n'"$IGNORE"$'\n'
SCRIPT_SET=$'\n'$(printf '%s\n' "$TSV" | cut -f4)$'\n'
for f in .claude/skills/*/scripts/*.sh; do
  [ -f "$f" ] || continue
  b=${f##*/}
  case "$IGN_SET" in *$'\n'"$b"$'\n'*) continue ;; esac
  case "$SCRIPT_SET" in *$'\n'"$f"$'\n'*) continue ;; esac
  MISSING="$MISSING $b"
done
if [ -n "$MISSING" ]; then
  GL_ITEM="정의에 없는 노드 스크립트가 있다" bad "정의에 없는 노드 스크립트가 있다:$MISSING" "graph.yaml 에 node: 로 추가하거나, 노드가 아니면 ignore: 에 사유와 함께 넣는다"
else
  ok "정의 커버리지 — 저장소의 노드 스크립트가 전부 선언됐다"
fi

echo
echo "== 결과: 통과 $PASS / 실패 $FAILN / 건너뜀 $SKIPN =="
if [ "$FAILN" -gt 0 ]; then
  echo "실패 항목:$FAILED"
  echo
  echo "정의(graph.yaml)와 실물이 어긋났다 — 외부 오케스트레이터가 이 정의를 읽으면"
  echo "없는 노드를 부르거나 계약이 다른 노드를 판정기로 취급한다. 근거는 ADR 0011·0012."
  write_json 1
  exit 1
fi
echo "정의와 실물이 일치한다."
echo
echo "주의: 그래프가 **옳은지**는 판정하지 않았다 — 어떤 판정기가 어떤 생성기 뒤에"
echo "      서야 하는지는 사람의 판단이다. 이 검사기는 정의와 코드의 어긋남만 본다."
write_json 0
exit 0
