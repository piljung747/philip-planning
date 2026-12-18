#!/usr/bin/env bash
# 설치본이 하네스 릴리스 실물과 같은지 대조한다 — 런처.
# 로직은 .harness/commands/integrity_check.py 에 있고 이 파일은 프로젝트 루트의 `harness` 를
# exec 할 뿐이다 (spec-check 와 같은 모양 — ADR 0029·0041).
#
# 사용법: integrity-check.sh [<프로젝트>] [--json=<파일>]
#   == ./harness integrity-check …    (Windows: harness.cmd integrity-check …)
#   환경변수: HARNESS_REPO_URL(필수 — 없으면 미실행) · HARNESS_REPO_TOKEN(사설 저장소)
#
# 종료 코드: 0 전부 일치 / 1 결함(변조·삭제·표식 손상·다운그레이드) / 2 미실행(옵트아웃·접근 실패·엔진 없음)
set -uo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SELF_DIR/../../../.." && pwd)"
[ -f "$ROOT/harness" ] || { echo "미실행: 엔진 런처가 없다 — $ROOT/harness (하네스 설치본에는 .harness 엔진이 함께 간다)" >&2; exit 2; }

exec bash "$ROOT/harness" integrity-check "$@"
