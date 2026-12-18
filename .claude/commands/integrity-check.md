---
description: 설치본 무결성 대조 — 하네스 소유 파일을 릴리스 태그의 재설치 재현과 대조해 변조·삭제·다운그레이드를 판정 (integrity-check.sh)
argument-hint: [--json=<파일>]
disable-model-invocation: true
---

`integrity-check` 스킬을 실행한다. 절차 본문은 스킬에 있으므로 여기서 반복하지 않는다.
이 커맨드는 **인자를 받아 수동으로 트리거**하는 진입점일 뿐이다.

입력: `$ARGUMENTS`

## 처리 순서

**1. 실행** — 대상 프로젝트는 현재 작업 디렉토리다. `HARNESS_REPO_URL` 이 필요하다
(없으면 미실행이다. 이때 사용자에게 하네스 저장소 주소를 묻는다. 사설 저장소는
`HARNESS_REPO_TOKEN` 도).

```bash
HARNESS_REPO_URL=<하네스 저장소> bash .claude/skills/integrity-check/scripts/integrity-check.sh . [--json=<파일>]
# bash 가 없으면 엔진을 직접 부른다 (셸은 런처다 — ADR 0041)
harness.cmd integrity-check .
```

**2. 보고** — 종료 코드를 그대로 읽는다. `0` 일치 / `1` 결함(변조·삭제·표식·다운그레이드.
목록을 그대로 옮긴다) / `2` 미실행(옵트아웃·접근 실패. 사유를 명시한다. **통과로 적지 않는다**).

**3. 결함 후속** — `install.sh` 재설치로 복원하거나, 의도한 변경이면 `harness-report` 로
하네스 저장소에 제보한다. 면제 수단은 없다 (스펙 0014).

## 주의

- 기준판은 대상 파일이 아니라 하네스 저장소 릴리스에서 온다. 그래서 대상의 `.harness-manifest`
  는 판정에 쓰지 않는다.
- 하네스 저장소 자신에서는 미실행(2)이다. 자기 자신이 원본이라 대조가 성립하지 않기 때문이다.
