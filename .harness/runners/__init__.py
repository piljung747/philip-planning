"""AI Runner 어댑터 — 특정 AI CLI 에 결합하지 않는 실행 계층.

Provider 계약:
  name: str
  available() -> bool                 실행 가능 여부 (CLI 존재 등)
  run(context_text, *, cwd, timeout) -> RunResult

register() 로 등재하고 harness.yaml 의 ai.provider 로 고른다.
현재 구현: claude (claude_cli.py) · codex (codex_cli.py — 실 CLI 미검증) ·
gemini (gemini_cli.py — 플래그는 실 CLI 확인, 실 호출 E2E 미검증). 계약은
전부 unittest 고정. 다른 CLI 도 같은 계약으로 파일 하나를 추가하면 된다 —
파이프라인·컨텍스트 빌더는 provider 를 모른다.
"""

import importlib
import pkgutil
from dataclasses import dataclass

from core.errors import ConfigError

_REGISTRY = {}
_loaded = False


@dataclass
class RunResult:
    provider: str
    returncode: int
    output: str
    duration: float

    @property
    def ok(self):
        return self.returncode == 0


class AIProvider:
    """어댑터 베이스. 서브클래스가 name·available·run 을 채운다.

    provider 별 설정은 harness.yaml `ai.options.{name}` 절에서 온다 —
    파이프라인이 실행 직전 configure() 로 넘긴다. 키 해석은 어댑터 몫이다
    (claude 는 model·permission_mode·extra_args 를 읽는다).
    """

    name = "?"
    options = {}  # configure() 가 인스턴스 값으로 교체한다

    def configure(self, options):
        self.options = dict(options or {})

    def available(self):
        return False

    def run(self, context_text, *, cwd, timeout=900):
        raise NotImplementedError


def register(provider):
    # 조회(get_provider)가 이름을 lower() 로 정규화하므로 등록 키도 맞춘다 —
    # 안 맞추면 대문자 name 으로 등록된 provider 가 영구히 도달 불가다
    _REGISTRY[provider.name.lower()] = provider
    return provider


def _load_builtin():
    global _loaded
    if _loaded:
        return
    for m in pkgutil.iter_modules(__path__):
        if not m.name.startswith("_"):
            importlib.import_module(f"{__name__}.{m.name}")
    _loaded = True


def get_provider(name):
    _load_builtin()
    key = (name or "").lower()
    if key not in _REGISTRY:
        raise ConfigError(f"모르는 AI provider: {name}",
                          hint="사용 가능: " + ", ".join(sorted(_REGISTRY)))
    return _REGISTRY[key]
