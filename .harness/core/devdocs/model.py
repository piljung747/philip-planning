"""메타데이터 공통 규칙 — 확인 상태·근거·다이제스트·민감값 차단 (ADR 0081 결정 2)."""

import hashlib
import json
import re
import subprocess

SCHEMA_VERSION = 1

CONFIRMED = "CONFIRMED"      # 구현 확인
DESIGN_ONLY = "DESIGN_ONLY"  # 설계 문서에만 존재
MISMATCH = "MISMATCH"        # 구현과 설계 불일치
INFERRED = "INFERRED"        # 추정 가능하지만 검증되지 않음
UNKNOWN = "UNKNOWN"          # 확인할 수 없음
STATUSES = (CONFIRMED, DESIGN_ONLY, MISMATCH, INFERRED, UNKNOWN)
STATUS_LABEL = {CONFIRMED: "구현 확인", DESIGN_ONLY: "설계에만 존재", MISMATCH: "불일치",
                INFERRED: "추정(미검증)", UNKNOWN: "확인 불가"}

KINDS = ("erd", "tables", "apis", "screens", "sequences", "glossary", "errors", "batch", "monitoring", "external", "release", "config", "architecture", "operations")

# 산출물과 메타데이터에 실리면 안 되는 값의 모양 — 소스 문자열을 옮기는 칸(기본값·예시)에서 걸러낸다
SECRET = re.compile(r"(?i)(password\s*[=:]\s*\S+|bearer\s+[a-z0-9._\-]{8,}|jdbc:[a-z]+://\S+|"
                    r"(?:secret|token|api[-_]?key)\s*[=:]\s*['\"]?[a-z0-9._\-]{12,})")


def ev(path, line, symbol=""):
    """근거 한 건 — 저장소 상대 경로·줄·심볼."""
    out = {"file": path, "line": line}
    if symbol:
        out["symbol"] = symbol
    return out


def scrub(value):
    """민감값 모양이면 지운다. 소스의 기본값·예시를 옮기는 칸에만 쓴다."""
    if isinstance(value, str) and SECRET.search(value):
        return "(민감값 제외)"
    return value


def digest(obj):
    """정렬된 JSON 의 sha256 앞 16자 — 산출물 종류별 변경 감지 (ADR 0081 결정 9)."""
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def git_rev(root):
    """저장소 HEAD 커밋과 미커밋 변경 여부. git 이 아니면 None."""
    try:
        rev = subprocess.run(["git", "-C", str(root), "rev-parse", "--short=8", "HEAD"],
                             capture_output=True, text=True, timeout=20)
        if rev.returncode != 0:
            return None
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True, timeout=60)
        return {"commit": rev.stdout.strip(), "dirty": bool(dirty.stdout.strip())}
    except (OSError, subprocess.SubprocessError):
        return None


def strip_java(text):
    """주석과 문자열·문자 리터럴을 같은 길이의 공백으로 바꾼다 — 줄 번호와 오프셋을 보존한다.

    문자열 안의 괄호·중괄호가 깊이 계산을 흐트러뜨리지 않게 하려는 것이다. 문자열 값이 필요한
    자리(경로·코드)는 원문에서 같은 오프셋으로 읽는다.
    """
    out = list(text)
    i, n = 0, len(text)

    def blank(a, b):
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
        elif c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            blank(i, j)
            i = j
        elif text.startswith('"""', i):
            j = text.find('"""', i + 3)
            j = n if j < 0 else j + 3
            blank(i + 1, j - 1)
            i = j
        elif c in "\"'":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            blank(i + 1, min(j, n))
            i = j + 1
        else:
            i += 1
    return "".join(out)


def line_of(text, offset):
    return text.count("\n", 0, offset) + 1


def match_close(text, start, open_ch="(", close_ch=")"):
    """text[start] 이 open_ch 일 때 짝이 되는 닫는 문자의 오프셋. 없으면 -1."""
    depth = 0
    for k in range(start, len(text)):
        ch = text[k]
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return k
    return -1


def split_top(text, sep=","):
    """괄호·꺾쇠·중괄호 밖의 구분자로 나눈다."""
    parts, depth, cur = [], 0, []
    for ch in text:
        if ch in "(<{[":
            depth += 1
        elif ch in ")>}]":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]
