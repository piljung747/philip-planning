#!/usr/bin/env bash
# graph.yaml 파서 — **정의를 읽는 유일한 구현**이다.
#
# `graph-check`(정의↔실물 대조)와 `graph-run`(실행) 둘 다 이것을 source 한다.
# 복사하지 않는 이유: 파서가 두 벌이면 형식을 바꿀 때 한쪽이 낡고, 그때 두 도구가
# 같은 파일을 다르게 읽는다 (이 저장소가 셸↔Python 사본에서 겪은 부류).
#
# 쓰는 법:
#   . <경로>/graph-parse.sh
#   TSV=$(graph_parse "<정의 파일>")     # id \t kind \t stack \t script \t json \t gate \t runtime \t live \t base \t command
#   IGNORE=$(graph_ignore "<정의 파일>")
#   graph_row "$TSV" <id>                # 한 노드만
#   graph_engine_exec <command> <launcher> <base> <json> [<추가 인자>...]   # 엔진 노드 실행 (아래)
#
# 빈 값은 `-` 로 나온다 — 탭은 IFS **공백류**라 연속 구분자가 하나로 합쳐지고,
# 그러면 뒤 필드가 앞으로 밀린다 (실측: gate 없는 노드에서 runtime 이 GATE 로).
# 읽는 쪽에서 `-` 를 되돌린다.

graph_parse() {
  # ── 정의 파싱 ─────────────────────────────────────────────────────
  #   `node: id` 와 그 아래 두 칸 들여쓴 키를 한 줄(TSV)로 편다.
  #   중첩·앵커를 금지한 이유가 이것이다 — 셸에서 YAML 을 흉내내지 않는다.
  # 빈 값은 `-` 로 내보낸다 — 탭은 IFS 공백류라 **연속 구분자가 하나로 합쳐져서**
  # 빈 필드가 있으면 뒤 필드가 앞으로 밀린다 (실측: gate 없는 노드에서 runtime 이 GATE 로).
  awk -F': *' '
  function d(v) { return (v == "" ? "-" : v) }
  /^[[:space:]]*#/ { next }
  /^node:[[:space:]]*/ {
    if (id != "") print id "\t" d(kind) "\t" d(stack) "\t" d(script) "\t" d(json) "\t" d(gate) "\t" d(runtime) "\t" d(live) "\t" d(base) "\t" d(command)
    id = $2; kind = ""; stack = ""; script = ""; json = ""; gate = ""; runtime = "shell"; live = ""; base = ""; command = ""
    sub(/[[:space:]]+$/, "", id); next
  }
  /^  [a-z]+:/ {
    k = $1; v = $2
    sub(/^[[:space:]]+/, "", k); sub(/[[:space:]]+$/, "", v)
    if (k == "kind")   kind = v
    if (k == "stack")  stack = v
    if (k == "script") script = v
    if (k == "json")   json = v
    if (k == "gate")   gate = v
    if (k == "runtime") runtime = v
    if (k == "live")   live = v
    if (k == "base")   base = v
    if (k == "command") command = v
    next
  }
  END { if (id != "") print id "\t" d(kind) "\t" d(stack) "\t" d(script) "\t" d(json) "\t" d(gate) "\t" d(runtime) "\t" d(live) "\t" d(base) "\t" d(command) }
' "$1"
}

# 엔진 노드(`runtime: engine`)를 부른다 — 호출 자리 셋(graph-run 의 노드·게이트, ci-gate)이
# 이 함수 하나를 공유한다. 서브커맨드는 graph.yaml 의 `command:` 가 정하고, 커맨드마다 다른
# 인자(`check` 의 `--strict`·`--base`, `--json` 의 모양)는 여기서만 가른다 (ADR h0145).
# 전에는 세 자리가 `check --strict` 를 고정으로 불러 rn-design 이 check 로 돌았다 (이슈 #442).
#
#   graph_engine_exec <command> <launcher> <base> <json> [<추가 인자>...]
#     base  `check` 에만 간다 (PR 기준 ref). 빈 값이면 넘기지 않는다
#     json  보고서 파일 경로. 빈 값이면 `--json` 을 붙이지 않는다.
#           `check` 의 `--json` 은 stdout 플래그라 리다이렉트로 파일을 만들고,
#           그 밖의 커맨드(`rn-design` 등)의 `--json` 은 파일 경로를 인자로 받는다
#     추가 인자는 서브커맨드 뒤 옵션 앞에 그대로 놓인다 (대상 경로 등)
graph_engine_exec() {
  local cmd=$1 launcher=$2 base=${3:-} json=${4:-}
  shift 4
  local argv=("$cmd")
  case "$cmd" in
    check)
      # 표시 모드는 컴파일·변경 추적을 못 해도 0 을 내서 체인이 미실행을 통과로 셌다 (이슈 #224)
      argv+=(--strict)
      [ -n "$base" ] && argv+=(--base "$base")
      if [ -n "$json" ]; then
        bash "$launcher" "${argv[@]}" "$@" --json > "$json"
        return $?
      fi ;;
    *)
      [ -n "$json" ] && argv+=(--json "$json") ;;
  esac
  bash "$launcher" "${argv[@]}" "$@"
}

graph_ignore() {  # 노드가 아닌 스크립트 목록 (basename)
  awk -F': *' '/^ignore:/ { print $2 }' "$1" | tr ',' '\n' | sed 's/^ *//;s/ *$//' | grep -v '^$'
}

graph_row() {  # $1 = TSV, $2 = 노드 id — 없으면 빈 문자열
  printf '%s\n' "$1" | awk -F'\t' -v n="$2" '$1 == n { print; exit }'
}

graph_rn_app() {  # RN 앱 저장소인가 — core/project.py 의 is_rn_app 과 같은 기준 (ADR h0115 2026-12-08 개정)
  # RN 설정 파일, 또는 package.json 의 dependencies 에 정확히 "react-native" 키가 있으면 앱이다.
  # ios/+android/ 는 근거가 아니다 — Capacitor 처럼 웹 앱을 감싸는 저장소도 둘을 가진다.
  # 줄바꿈을 지운 한 줄에서 dependencies 객체(중첩 없음) 안의 키를 찾는다. Python 쪽도
  # JSON 을 풀지 않고 같은 문자열 규칙을 쓴다 — 회귀(StackRuleSyncTest)가 둘의 답을 대조한다.
  [ -f react-native.config.js ] || [ -f react-native.config.ts ] || [ -f react-native.config.cjs ] && return 0
  [ -f package.json ] || return 1
  tr -d '\r\n' < package.json \
    | grep -qE '"dependencies"[[:space:]]*:[[:space:]]*\{[^}]*"react-native"[[:space:]]*:'
}

graph_stack() {  # 대상 저장소의 스택 — backend | frontend | mobile | planning | unknown
  # `graph-check` 와 `ci-gate` 가 같은 기준을 써야 해서 여기 둔다 (사본 두 벌이면
  # 한쪽만 새 스택을 알게 된다).
  #
  # 단서와 순서는 `core/project.py` 의 `INSTALLED_STACK_PROBES` 가 소유한다 (ADR 0086).
  # 회귀(test_integrity_check_cmd StackRuleSyncTest)가 이 함수의 단서들이 같은 순서인지
  # 대조하므로, 여기서 순서를 바꾸면 그쪽도 함께 바꾼다.
  #
  # 모바일은 그 표에서 `rn-app` 행이다. 모바일에는 대응 생성기 스킬이 없어서 코드 근거로만 가린다.
  # mobile-verify 를 근거로 쓰면 모든 스킬을 가진 하네스 원본 저장소가 모바일이 된다 (실측).
  # 모바일 근거(graph_rn_app)는 프론트 설치 근거 뒤에 둔다. 프론트 설치본이면 앞에서 이미
  # 갈리므로 모바일 근거를 볼 필요가 없다. RN 저장소의 settings.gradle 은 android/ 아래에
  # 있고 백엔드 근거는 루트만 보므로, 백엔드 근거가 앞에 있어도 겹치지 않는다 (스펙 0142 A8).
  #
  # 기획은 맨 뒤다. 코드 스택 단서가 하나도 없을 때만 기획이다 (ADR 0086 결정 2).
  if [ -d .claude/skills/new-backend-api ]; then echo backend
  elif [ -f settings.gradle ]; then echo backend
  elif [ -d .claude/skills/new-frontend-domain ]; then echo frontend
  elif graph_rn_app; then echo mobile
  elif [ -d .claude/skills/plan-docs-check ]; then echo planning
  else echo unknown; fi
}
