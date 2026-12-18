"""토큰 수 추정 — 어댑터 레지스트리.

정확한 모델별 tokenizer 에 의존하지 않는다. 기본은 유지보수가 쉬운 휴리스틱이고,
실제 tokenizer 가 필요해지면 어댑터를 등록해 harness.yaml 의
context.token_estimator 로 갈아끼운다 (예: "tiktoken", "anthropic").

어댑터 계약: name(str) + count(text) -> int. register() 로 등재한다.
"""

from core.errors import ConfigError


class HeuristicEstimator:
    """문자 기반 추정. ASCII ≈ 4자/토큰, 비ASCII(한글 등) ≈ 1.7자/토큰.

    정밀도보다 단조성(더 큰 텍스트 → 더 큰 값)과 자릿수가 맞는 것이 목적이다 —
    예산 판정용이지 과금 계산용이 아니다.
    """

    name = "heuristic"

    def count(self, text):
        if not text:
            return 0
        non_ascii = sum(1 for ch in text if ord(ch) > 127)
        ascii_n = len(text) - non_ascii
        return int(ascii_n / 4 + non_ascii / 1.7) + 1


_REGISTRY = {}


def register(estimator):
    _REGISTRY[estimator.name] = estimator
    return estimator


register(HeuristicEstimator())


def get_estimator(name="heuristic"):
    key = (name or "heuristic").lower()
    if key not in _REGISTRY:
        raise ConfigError(
            f"모르는 token_estimator: {name}",
            hint="사용 가능: " + ", ".join(sorted(_REGISTRY)))
    return _REGISTRY[key]
