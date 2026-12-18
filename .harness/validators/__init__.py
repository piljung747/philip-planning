"""검증기 레지스트리.

검증기 계약:
  @register("이름") 를 붙인 fn(ws: Workspace) -> list[Finding]

파일 하나를 추가하면 자동 등재된다 (commands/ 와 같은 발견 방식).
verify 정합성 항목(①~⑬)은 harness_verify 가 소유한다 (P1-4 — 셸 verify.sh 는 얇은 래퍼).
fe-check 는 이 레지스트리가 아니라 엔진 커맨드 `commands/fe_check.py` 가 소유한다 (스펙 0012,
ADR 0033 — 엔진은 프론트 설치에도 배포된다). 셸 fe-check.sh 는 그것을 부르는 런처다.
"""

import importlib
import pkgutil
from dataclasses import dataclass

_REGISTRY = {}
_loaded = False


@dataclass
class Finding:
    validator: str
    level: str  # "fail" | "warn" | "info"
    message: str


def register(name):
    def deco(fn):
        if name in _REGISTRY:
            raise ValueError(f"검증기 이름 중복: {name}")
        _REGISTRY[name] = fn
        return fn
    return deco


def all_validators():
    """내장 검증기 모듈을 로드한 뒤 (이름, 함수) 목록을 준다."""
    global _loaded
    if not _loaded:
        for m in pkgutil.iter_modules(__path__):
            if not m.name.startswith("_"):
                importlib.import_module(f"{__name__}.{m.name}")
        _loaded = True
    return sorted(_REGISTRY.items())
