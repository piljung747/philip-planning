"""하네스 공통 오류와 종료 코드.

종료 코드 규약은 기존 셸 하네스(fe-check.sh·smoke.sh)와 동일하다:
  0 = 통과 / 1 = 결함·실패 / 2 = 환경 문제·사용법 오류 (판정이 실행되지 못함)

1 과 2 를 구분하는 이유: 2 를 1 로 뭉개면 "환경이 없어 못 본 것"이
"검사했고 결함이 있다"로 읽힌다 — 미실행을 통과로도 실패로도 세지 않는다.
"""

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_ENVIRONMENT = 2


class HarnessError(Exception):
    """명령이 의도적으로 중단할 때 던진다. message 는 사용자에게 그대로 보인다."""

    exit_code = EXIT_FAILURE

    def __init__(self, message, *, hint=None):
        super().__init__(message)
        self.hint = hint


class UsageError(HarnessError):
    """인자·옵션이 잘못됐다 — 판정 자체가 시작되지 않았다."""

    exit_code = EXIT_ENVIRONMENT


class EnvError(HarnessError):
    """실행 환경이 전제를 충족하지 않는다 (도구 부재, 프로젝트 루트 미발견 등)."""

    exit_code = EXIT_ENVIRONMENT


class ConfigError(HarnessError):
    """harness.yaml 이 깨졌다. 어디가 깨졌는지 줄 번호를 메시지에 포함한다."""

    exit_code = EXIT_ENVIRONMENT
