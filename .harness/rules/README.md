# rules/

검증기(validators/)가 읽을 **선언적 판정 규칙**(마크다운·데이터 파일)을 두는 자리다.
판정 로직은 Python 에, 판정 기준은 파일에 둔다. 기준을 바꾸려고 코드를 고치지 않게 하기 위해서다.

**경계**: 개발 규칙·컨벤션의 SSOT 는 `claude_docs/` 다. 검증기가 컨벤션을 판정할 때는
`claude_docs/` 를 직접 읽는다. 여기에 요약본을 만들지 않는다. 여기 두는 것은
엔진 전용 기준(예: 검사 대상 글롭, 예외 목록)뿐이다.

내용물:

- `context-map.yaml` — 작업 유형→문서 로드맵·계층·예산 (`context/builder.py` 가 읽는다.
  `budget_tokens`·`priorities` 로 작업별 토큰 예산·우선순위도 선언할 수 있다)
- `mutation-policy.yaml` — 커맨드별 변경 허용/조건부 범위와 공유 파일(머지 충돌 위험)
  목록 (`core/mutation.py` 가 읽는다)
- `verify-scope.yaml` — 변경 표면 → 최소 검증 범위. 변경 파일마다 등급(0 none·1 compile·
  2 module·3 all·4 smoke)을 매기고 실행 전체는 가장 높은 등급을 따른다 (`commands/scope.py` 가
  읽는다, ADR 0064)
- `security/{spring,nextjs}/*.yml`: `security-check` 가 Semgrep 에 넘기는 보안 규칙 팩 (스펙 0069, ADR 0082).
  규칙의 대상 파일(`ruleid:`·`ok:` 주석)은 배포하지 않는 `tests/fixtures/security/rules/` 에 둔다.

프로젝트가 같은 상대 경로에 같은 이름을 두면 그쪽이 우선한다
(`core/resources.py` — 프로젝트 오버라이드 → 엔진 폴백).
