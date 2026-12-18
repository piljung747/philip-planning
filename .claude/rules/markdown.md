---
paths:
  - "*.md"
  - "**/*.md"
---

# Markdown 파일을 쓰거나 고치기 전에

이 규칙은 Markdown 파일을 **새로 만들거나 고칠 때** 적용한다. 읽기만 하는 작업에는 적용하지 않는다.

1. **첫 Write·Edit 전에** `claude_docs/conventions/prose.md` 를 실제로 읽는다. 경로를 안다고 읽은 것으로 치지 않는다.
   이미 고친 뒤에 이 규칙을 봤다면 지금 읽고, 고친 부분을 그 기준으로 다시 검토한다.
   `prose.md` 의 `## 적용 대상` 이 이 파일을 대상에서 빼면(코드 이름 용어사전·`CHANGELOG.md`·쌓이는 기록) 여기서 멈춘다.
2. 하네스 원본 저장소에서는 쓸 내부 용어의 정의를 `harness_docs/07-GLOSSARY.md` 에서 확인한다.
3. 쓴 뒤에는 `prose.md` `## 작성 절차와 검사` 의 검토 질문으로 다시 읽고, `./harness prose-check`
   (Windows `harness.cmd prose-check`)를 돌린다. 가독성만 고친 편집이면 `--preserve` 를 붙인다.
   등록형 SSOT(`glossary.md`·`contracts.md`·`project.md`·`context.md`)나 실행 문서(SKILL.md·에이전트 정의·
   `conventions/`·`AGENTS.md`)를 고쳤으면 `./harness doc-size-check` 도 돌린다 (`compliance.md` `## 문서 크기와 행 길이`).
4. 보고에 검토 결과와 검사 결과를 적는다. 명령을 실행할 수 없어 검사를 돌리지 못했으면 미실행이라고 적고,
   호출자(오케스트레이터나 사용자)가 돌리도록 남긴다.
