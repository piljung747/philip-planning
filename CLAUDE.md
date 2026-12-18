# Claude Code 진입점 (기획 저장소)

프로젝트 AI 지시문은 `AGENTS.md` 를 SSOT 로 둔다. 작업을 시작할 때 `AGENTS.md` 를 읽고 그 지시를 따른다.

**도구 호출 인자 인코딩:** Always write Korean (and other non-ASCII) strings in tool-call parameters as literal UTF-8; never as `\uXXXX` unicode escapes.

## 하네스: 기획 스택 (planning)

**목표:** 요구 원문을 요구사항 정의서로 정리하고, 기능 정의서·정책서·비기능 요구서로 구체화하고, 개발 저장소의 코드에 비추어 검토한 뒤, 사람이 승인한 기능만 개발로 인계한다. 작성 규칙은 `claude_docs/conventions/planning-docs.md` 다.

**트리거:** 요구사항 정리 요청에는 `requirements-analyst` 를, 기능 정의·정책 수립 요청에는 `service-planner` 를, 사전 검토·기술 검토 요청에는 `feasibility-reviewer` 를, 개발 저장소 등록 요청에는 `link-dev` 스킬을, 기획 문서 판정·인계 확인·승인 지문·영향 조회 요청에는 `plan-docs-check` 스킬을 쓴다. 승인 대장은 사람만 쓴다.

**변경 이력:**

| 날짜 | 변경 요약 |
|------|----------|
| 2026-12-18 | 하네스 설치 — ai-secretary-plan 기준 (planning 스택) |
