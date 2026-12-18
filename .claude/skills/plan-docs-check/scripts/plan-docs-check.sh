#!/usr/bin/env bash
# 기획 문서(기능 정의서·정책서·승인 대장)를 판정한다 — 런처.
# 로직은 .harness/commands/plan_docs_check.py 에 있고 이 파일은 프로젝트 루트의 `harness` 를
# exec 할 뿐이다 (ADR 0029 · ADR 0086 결정 7).
#
# 사용법: plan-docs-check.sh [<기획 저장소>] [--handoff[=FN-001,FN-002]] [--fingerprint=<ID>]
#                            [--impact=<ID>] [--json=<파일>]
#   == ./harness plan-docs-check …    (Windows: harness.cmd plan-docs-check …)
#
# 종료 코드: 0 통과 / 1 FAIL / 2 미실행(docs/planning/ 없음·엔진 없음·인계 검증에서 git HEAD 없음)
set -uo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SELF_DIR/../../../.." && pwd)"
[ -f "$ROOT/harness" ] || { echo "미실행: 엔진 런처가 없다 — $ROOT/harness (기획 설치본에는 .harness 엔진이 함께 간다)" >&2; exit 2; }

exec bash "$ROOT/harness" plan-docs-check "$@"
