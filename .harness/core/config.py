"""harness.yaml 로더.

외부 의존을 두지 않기 위해(PyYAML 미사용) YAML 의 **부분집합**만 파싱한다:
  - 들여쓰기 기반 중첩 매핑 (스페이스만 — 탭은 거부)
  - `키: 스칼라` / `키:` + 하위 블록
  - 스칼라 리스트 (`- 값`)
  - 주석(#), 작은/큰따옴표 문자열, true/false/null/숫자 변환

지원하지 않는 문법(앵커, 플로우 스타일, 멀티라인 문자열, 매핑 리스트)은
줄 번호와 함께 ConfigError 로 거부한다 — 조용히 오독하는 것이 최악이다.
설정 파일이 이 부분집합을 넘어설 실수요가 생기면 그때 파서를 키운다.
"""

import copy
import re
from dataclasses import dataclass
from pathlib import Path

from core import log
from core.errors import ConfigError

_log = log.get("config")

CONFIG_RELPATH = Path(".harness") / "harness.yaml"

DEFAULTS = {
    "project": {"name": "", "stack": "auto"},
    # 갱신(`harness update`)이 하네스를 어디서 받아오는가 — 대상 소유 설정이라 PRESERVE 다.
    #   path  로컬 클론 (있으면 이게 이긴다. git 상태를 건드리지 않는다)
    #   url   git URL (공용 캐시에 클론해 최신 릴리스 태그를 체크아웃한다)
    #   cache 캐시 위치. 비우면 ~/.cache/du-nbiz-harness/
    "source": {"path": "", "url": "", "cache": ""},
    "paths": {"docs": "claude_docs", "skills": ".claude/skills", "workspace": "_workspace"},
    "logging": {"level": "info", "file": ""},
    "ai": {
        "provider": "claude",  # runners/ 어댑터 이름 (claude — codex·gemini 는 추가 등록)
        "timeout_seconds": 900,
        "options": {},  # provider 별 자유형 절 (ai.options.{provider}.*) — 키는 어댑터가 해석
    },
    "design_compare": {},  # 자유형 절 — responsive 하위 키는 e2e-check/scripts/responsive-check.cjs 가 해석한다 (스펙 0037)
    "runs": {
        "keep": 20,  # _workspace/runs/ 완료 run 보존 개수 (report.json 없는 run 은 세지 않는다). 0 이하 = 무제한
    },
    "update": {
        "keep": 10,  # _workspace/harness-update/ 요약 보존 개수. 0 이하 = 무제한
    },
    "context": {
        "max_files": 20,
        "max_lines_per_file": 500,
        "max_chars": 0,  # 전체 문자 예산. 0 = 무제한
        "max_tokens": 0,  # 전체 토큰 예산. 0 = 무제한 (작업 프로파일 budget_tokens 가 우선)
        "token_estimator": "heuristic",  # context/tokens.py 어댑터 이름
        "include_git_diff": False,  # 작업 프로파일이 지정하지 않을 때의 기본값
        "git_diff_max_lines": 400,
        "build_log_mode": "errors-only",  # errors-only | full | off
        "build_log_max_lines": 200,
    },
}

_KEY_RE = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_.-]*):(?:\s+(.*))?$")


@dataclass
class Config:
    data: dict
    path: Path  # 실제로 읽은 파일. 없었으면 None (기본값만으로 동작)

    def get(self, dotted, default=None):
        cur = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur


def _warn_unknown_keys(user, defaults, prefix=""):
    """DEFAULTS 에 없는 키를 경고한다 — 차단은 아니다.

    파서는 문법 오류에 줄 번호까지 내며 엄격한데, `max_file:` 같은 오타는
    조용히 병합만 되고 기본값으로 돌았다 — 설정을 고쳤다고 믿는 쪽이 틀린다.
    """
    for k, v in user.items():
        if not isinstance(defaults, dict) or k not in defaults:
            _log.warning("harness.yaml 모르는 키: %s%s — 오타면 조용히 무시된다 (알려진 키: %s)",
                         prefix, k,
                         ", ".join(sorted(defaults)) if isinstance(defaults, dict) else "-")
            continue
        if isinstance(v, dict) and isinstance(defaults[k], dict):
            # 기본값이 빈 매핑인 절은 자유형이다 (ai.options 의 provider 절 등) —
            # 그 안의 키는 어댑터가 해석하므로 스키마 경고 대상이 아니다
            if defaults[k]:
                _warn_unknown_keys(v, defaults[k], prefix + k + ".")


def load(root):
    """root/.harness/harness.yaml 을 읽어 기본값 위에 깊은 병합한다. 파일이 없으면 기본값."""
    path = Path(root) / CONFIG_RELPATH
    data = copy.deepcopy(DEFAULTS)
    if path.is_file():
        try:
            # utf-8-sig: Windows 편집기(PowerShell Out-File 포함)가 붙이는 BOM 을
            # 벗겨 읽는다 — BOM 이 있으면 첫 키가 '﻿project' 로 오독된다
            text = path.read_text(encoding="utf-8-sig")
        except OSError as e:
            raise ConfigError(f"{path} 를 읽지 못했다: {e}") from e
        parsed = parse(text, source=str(path))
        _warn_unknown_keys(parsed, DEFAULTS)
        _deep_merge(data, parsed)
        return Config(data=data, path=path)
    return Config(data=data, path=None)


def parse(text, source="harness.yaml"):
    """YAML 부분집합 텍스트 → dict. 최상위는 매핑이어야 한다."""
    items = _lex(text, source)
    if not items:
        return {}
    if items[0][1] != 0:
        raise ConfigError(f"{source} {items[0][0]}행: 최상위 항목은 들여쓰기 0 이어야 한다")
    if items[0][2].startswith("-"):
        raise ConfigError(f"{source} {items[0][0]}행: 최상위는 매핑이어야 한다 (리스트 불가)")
    obj, nxt = _parse_map(items, 0, 0, source)
    if nxt < len(items):
        lineno = items[nxt][0]
        raise ConfigError(f"{source} {lineno}행: 구조를 해석하지 못했다 (들여쓰기 확인)")
    return obj


# ── 내부 ──────────────────────────────────────────────────────────────


def _lex(text, source):
    """(줄번호, 들여쓰기, 내용) 목록. 빈 줄·주석 제거, 탭 거부."""
    items = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = _strip_comment(raw)
        if not line.strip():
            continue
        head = line[: len(line) - len(line.lstrip())]
        if "\t" in head:
            raise ConfigError(f"{source} {lineno}행: 들여쓰기에 탭이 있다 — 스페이스만 지원한다")
        items.append((lineno, len(head), line.strip()))
    return items


def _strip_comment(raw):
    """따옴표 밖의 `#`(줄 시작 또는 공백 뒤)부터 주석으로 자른다."""
    out = []
    quote = None
    for ch in raw:
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            out.append(ch)
        elif ch == "#" and (not out or out[-1] in " \t"):
            break
        else:
            out.append(ch)
    return "".join(out)


def _parse_map(items, i, indent, source):
    obj = {}
    while i < len(items):
        lineno, ind, content = items[i]
        if ind < indent:
            break
        if ind > indent:
            raise ConfigError(f"{source} {lineno}행: 들여쓰기가 형제 항목과 어긋난다")
        if content.startswith("-"):
            raise ConfigError(f"{source} {lineno}행: 매핑 자리에 리스트 항목이 있다")
        m = _KEY_RE.match(content)
        if not m:
            raise ConfigError(f"{source} {lineno}행: `키: 값` 형태가 아니다 — {content!r}")
        key, val = m.group(1), m.group(2)
        if key in obj:
            raise ConfigError(f"{source} {lineno}행: 중복 키 {key!r}")
        if val is not None and val.strip():
            obj[key] = _scalar(val.strip())
            i += 1
        elif i + 1 < len(items) and items[i + 1][1] > indent:
            child_indent = items[i + 1][1]
            if items[i + 1][2].startswith("-"):
                obj[key], i = _parse_list(items, i + 1, child_indent, source)
            else:
                obj[key], i = _parse_map(items, i + 1, child_indent, source)
        else:
            obj[key] = None
            i += 1
    return obj, i


def _parse_list(items, i, indent, source):
    arr = []
    while i < len(items):
        lineno, ind, content = items[i]
        if ind < indent:
            break
        if ind > indent:
            raise ConfigError(f"{source} {lineno}행: 리스트 들여쓰기가 어긋난다")
        if not content.startswith("-"):
            break
        body = content[1:].strip()
        if not body:
            raise ConfigError(f"{source} {lineno}행: 빈 리스트 항목")
        if _KEY_RE.match(body):
            raise ConfigError(f"{source} {lineno}행: 매핑 리스트는 지원하지 않는다 — 스칼라만 둔다")
        arr.append(_scalar(body))
        i += 1
    return arr, i


def _scalar(tok):
    if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in "\"'":
        return tok[1:-1]
    low = tok.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~", "none"):
        return None
    try:
        return int(tok, 10)
    except ValueError:
        pass
    try:
        return float(tok)
    except ValueError:
        pass
    return tok


def _deep_merge(base, over):
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
    return base
