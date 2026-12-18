#!/usr/bin/env bash
# 게이트 장부 적재기 (셸) — 판정기가 끝나는 시점에 자기 실행 한 줄을 쓴다 (ADR h0140 · 스펙 0169).
#
# source 해서 쓴다. 실행 파일이 아니다.
#   gate_ledger_arm <노드-id> [<통과 변수명> <실패 변수명> <건너뜀 변수명> [<경고 변수명>]]
#       대상 프로젝트로 cd 한 **뒤에** 부른다. EXIT trap 을 걸어, 스크립트가 어느 exit 로 끝나든
#       그때의 종료 코드와 수치 변수를 장부에 쓴다.
#   gate_ledger_arm_notrap <같은 인자>
#       이미 EXIT trap 이 있는 스크립트용. trap 은 걸지 않는다 — 그 스크립트가 자기 trap 문자열의
#       **맨 앞**에 gate_ledger_emit 을 둔다(맨 앞이어야 $? 가 스크립트의 종료 코드다).
#   gate_ledger_item <이름>
#       실패한 항목의 이름 하나 (ADR h0143). 실패 수를 올리는 자리에서 부른다. 이름은 변하지 않는
#       문구여야 한다 — 변수 전개를 넣지 않는다 (.harness/tests/test_gate_fail_items.py 가 지킨다).
#   gate_ledger_disarm
#       판정 없이 끝나는 경로(--plan 등)에서 부른다. 그 실행은 기록하지 않는다.
#   gate_ledger_write <노드> <종류> <runner> <rc> <duration_ms> <pass> <fail> <skip> [<warn> [<줄 끝에 붙일 선택 키>]]
#       한 줄을 쓴다. 현재 디렉토리의 _workspace/metrics/gate-runs.jsonl 에 붙인다.
#
# 왜 판정기 안에서 쓰는가: 판정기를 직접 부른 실행이 장부 밖에 있었고(45일 실측 약 94%),
#   파이프 뒤에서는 호출한 쪽이 종료 코드를 알 수 없다. 스크립트 자신의 $? 는 가려지지 않는다.
# 왜 프로세스를 띄우지 않는가: 엔진 기동이 700ms 대라 360ms 짜리 판정기가 세 배로 느려진다.
#   그래서 printf·매개변수 확장 같은 셸 내장만 쓴다 (date·mkdir 은 내장이 없을 때만 부른다).
#
# 줄 모양(ADR 0022 결정 4)은 엔진 적재기 .harness/core/gate_ledger.py 와 같아야 한다 —
#   한쪽만 고치면 .harness/tests/test_gate_self_record.py 의 대조가 실패한다.
#
# 적재는 판정을 건드리지 않는다: 출력하지 않고, 실패를 삼키고, 종료 코드를 바꾸지 않는다.

GATE_LEDGER_FILE="_workspace/metrics/gate-runs.jsonl"

# 아래 도우미는 값을 출력하지 않고 _GL_R 에 둔다 — $(…) 는 서브셸을 띄우고, Git Bash 에서는
# 그 한 번이 수십 ms 다. 적재 한 줄에 열 번이면 판정기보다 적재가 오래 걸린다.
_gl_jesc() {
  _GL_R=$1
  _GL_R=${_GL_R//\\/\\\\}; _GL_R=${_GL_R//\"/\\\"}
  _GL_R=${_GL_R//$'\n'/}; _GL_R=${_GL_R//$'\r'/}; _GL_R=${_GL_R//$'\t'/}
}

_gl_num() { case "${1:-}" in ''|*[!0-9]*) _GL_R=null ;; *) _GL_R=$1 ;; esac; }

gate_ledger_write() {
  local node kind runner rc=$4 dur p f s w=${9:-} ts tgt warnf=""
  # graph-run 의 실행 전 정의 검사처럼 체인의 일부가 아닌 내부 호출은 남기지 않는다
  [ "${HARNESS_GATE_LEDGER:-}" = off ] && return 0
  case "$rc" in ''|*[!0-9]*) return 0 ;; esac
  _gl_num "${5:-}"; dur=$_GL_R; _gl_num "${6:-}"; p=$_GL_R; _gl_num "${7:-}"; f=$_GL_R; _gl_num "${8:-}"; s=$_GL_R
  case "$w" in ''|*[!0-9]*) ;; *) warnf=",\"warn\":$w" ;; esac
  [ -d "${GATE_LEDGER_FILE%/*}" ] || mkdir -p "${GATE_LEDGER_FILE%/*}" 2>/dev/null || return 0
  # printf 의 %(…)T 는 bash 4.2+ 내장이다. 없으면(macOS 기본 bash 3.2) date 를 부른다
  ts=""
  printf -v ts '%(%Y-%m-%dT%H:%M:%S%z)T' -1 2>/dev/null
  case "$ts" in [0-9][0-9][0-9][0-9]-*) ;; *) ts=$(date +%Y-%m-%dT%H:%M:%S%z) ;; esac
  # Windows(Git Bash)에서는 D:/… 표기로 맞춘다 — 엔진 적재기의 Path.as_posix() 와 같은 표기다.
  # /d/… 꼴은 매개변수 확장으로 바꾼다. MSYS 가상 경로(/tmp·/home)는 그렇게 못 바꿔서 그때만
  # pwd -W 를 부른다 (서브셸 한 번 — 프로젝트가 그런 경로에 있는 일은 드물다)
  tgt=$PWD
  if [ -n "${MSYSTEM:-}" ]; then
    case "$tgt" in
      /[a-zA-Z]/*) local d=${tgt:1:1}; tgt="${d^^}:${tgt:2}" ;;
      *) tgt=$(pwd -W 2>/dev/null) || tgt=$PWD ;;
    esac
  fi
  _gl_jesc "$1"; node=$_GL_R; _gl_jesc "$2"; kind=$_GL_R; _gl_jesc "$3"; runner=$_GL_R; _gl_jesc "$tgt"; tgt=$_GL_R
  # Claude Code 세션 안에서 돈 실행이면 그 세션을 선택 키로 싣는다 (ADR h0141 결정 5) —
  # 텔레메트리 전송이 판정을 "그 판정기를 돌린 세션" 에 붙이려는 것이다. 식별자 꼴이 아니면 싣지 않는다
  local sess=""
  case "${CLAUDE_CODE_SESSION_ID:-}" in ''|*[!A-Za-z0-9-]*) ;; *) sess=",\"session\":\"$CLAUDE_CODE_SESSION_ID\"" ;; esac
  printf '{"ts":"%s","node":"%s","kind":"%s","runner":"%s","exit":%s,"duration_ms":%s,"pass":%s,"fail":%s,"skip":%s%s,"target":"%s"%s%s}\n' \
    "$ts" "$node" "$kind" "$runner" "$rc" "$dur" "$p" "$f" "$s" "$warnf" "$tgt" "$sess" "${10:-}" >>"$GATE_LEDGER_FILE" 2>/dev/null || return 0
}

# 실행 경로 — graph-run 이 환경변수로 알린다. 그 밖의 호출은 manual 이다
gate_ledger_runner() {
  case "${HARNESS_GATE_RUNNER:-}" in ''|*[!a-z0-9-]*) _GL_R=manual ;; *) _GL_R=$HARNESS_GATE_RUNNER ;; esac
}

_gl_now_us() {
  # EPOCHREALTIME 은 bash 5 내장 변수다 (로케일에 따라 소수점이 쉼표다). 없으면 초 단위 SECONDS
  if [ -n "${EPOCHREALTIME:-}" ]; then _GL_R=${EPOCHREALTIME/[.,]/}; else _GL_R="${SECONDS}000000"; fi
}

# 실패 항목의 이름 (ADR h0143 결정 3) — 엔진 적재기의 clean_items() 와 같은 규칙이다:
# 줄바꿈·탭을 지우고, 120자에서 자르고, 같은 이름은 한 번만, 받은 순서로 20개까지 싣는다.
gate_ledger_item() {
  local n=${1:-}
  n=${n//$'\n'/}; n=${n//$'\r'/}; n=${n//$'\t'/}
  # 글자 단위로 자른다 — C 로케일이면 바이트로 잘려 한글이 깨진다. 그 로케일이 없으면 그대로 자른다
  if [ "${#n}" -gt 120 ] || [ "${LC_ALL:-${LC_CTYPE:-${LANG:-C}}}" = C ]; then
    local LC_ALL=C.UTF-8 2>/dev/null
    n=${n:0:120}
  fi
  [ -n "$n" ] || return 0
  case "${_GL_ISEEN:-}" in *$'\n'"$n"$'\n'*) return 0 ;; esac
  _GL_ISEEN="${_GL_ISEEN:-$'\n'}$n"$'\n'
  _GL_IN=$(( ${_GL_IN:-0} + 1 ))
  [ "$_GL_IN" -le 20 ] || return 0
  _gl_jesc "$n"
  _GL_IJSON="${_GL_IJSON:+$_GL_IJSON,}\"$_GL_R\""
}

gate_ledger_arm_notrap() {
  _GL_NODE=$1; _GL_PV=${2:-}; _GL_FV=${3:-}; _GL_SV=${4:-}; _GL_WV=${5:-}
  _gl_now_us; _GL_T0=$_GL_R; _GL_ARMED=1
}

gate_ledger_arm() {
  gate_ledger_arm_notrap "$@"
  trap gate_ledger_emit EXIT
}

gate_ledger_disarm() { _GL_ARMED=0; }

# 종료 코드는 exit 를 감싸서 잡는다. 신호(INT·TERM)로 죽은 셸의 EXIT trap 에서 $? 는 스크립트의
# 종료 코드가 아니라 직전 명령의 상태다(실측: 시간 초과로 죽었는데 0). 그 값을 쓰면 죽은 판정기가
# 통과로 남는다. 신호 trap 을 걸어 잡는 방법은 쓰지 않는다 — trap 이 걸린 셸은 자식이 끝날 때까지
# 신호 처리를 미뤄서, 판정기가 TERM 에 바로 죽지 않게 된다.
exit() {
  local _gl_rc=$?
  [ $# -gt 0 ] && _gl_rc=$1
  _GL_RC=$_gl_rc
  builtin exit "$_gl_rc"
}

gate_ledger_emit() {
  local rc=$?
  [ "${_GL_ARMED:-0}" = 1 ] || return "$rc"
  _GL_ARMED=0
  # exit 를 거치지 않고 끝났다 — 신호로 죽은 실행이다. 판정이 없으니 남기지 않는다
  [ -n "${_GL_RC:-}" ] || return "$rc"
  rc=$_GL_RC
  local dur="" p="" f="" s="" w="" run items=""
  _gl_now_us
  case "$_GL_R$_GL_T0" in *[!0-9]*) ;; *) dur=$(( (_GL_R - _GL_T0) / 1000 )) ;; esac
  # 수치는 판정을 끝낸 실행(0·1)에만 싣는다. 미실행(2)과 그 밖의 종료는 세다 만 값이다
  # (보고서를 쓰지 않는 것과 같은 선)
  if [ "$rc" = 0 ] || [ "$rc" = 1 ]; then
    [ -n "$_GL_PV" ] && p=${!_GL_PV:-}
    [ -n "$_GL_FV" ] && f=${!_GL_FV:-}
    [ -n "$_GL_SV" ] && s=${!_GL_SV:-}
    [ -n "$_GL_WV" ] && w=${!_GL_WV:-}
    [ -n "${_GL_IJSON:-}" ] && items=",\"fail_items\":[$_GL_IJSON]"
    [ "${_GL_IN:-0}" -gt 20 ] && items="$items,\"fail_items_more\":$(( _GL_IN - 20 ))"
  fi
  gate_ledger_runner; run=$_GL_R
  gate_ledger_write "$_GL_NODE" verifier "$run" "$rc" "$dur" "$p" "$f" "$s" "$w" "$items" 2>/dev/null
  return "$rc"
}
