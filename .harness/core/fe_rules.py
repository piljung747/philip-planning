"""프론트(JS·TS) 소스의 보안 정적 판정 재료 — `fe-check` 와 `security-check` 가 함께 쓴다.

`fe-check` 는 프론트 설치본에만 가지만 `security-check` 는 두 스택에 간다 (ADR 0082).
판정을 두 벌로 두면 한쪽이 낡으므로, 순회·주석 제거·마커·패턴을 여기 한 벌만 둔다.
`fe-check` 의 출력과 판정은 이 모듈로 옮기기 전과 같다.
"""

import os
import re
from pathlib import Path

# 빌드 산출물·의존성은 우리 코드가 아니다. 제외하지 않으면 @tanstack 의 타입 선언이
# 'queryKey: [' 에 걸려 오탐이 난다 (실제로 그랬다).
#
# `_workspace/` 는 **게이트가 쓰는 스크래치**다 (gitignore 대상 — core/deploy.py IGNORES).
# e2e-check 는 로그를 남기고 story-check 는 스토리북 번들을 통째로 낸다. 실측
# (2026-09-23 mnalist-demo-web): `story-check` 가 만든 `_workspace/story/static` 안의
# React·Storybook 런타임이 보안 판정 셋(dangerouslySetInnerHTML·토큰 저장·죽은
# eslint-disable)에 걸려 **13/0 이던 게이트가 10/3 으로 떨어졌다.** 남의 라이브러리
# 코드를 우리 코드로 세는 것이라 `storybook-static` 과 같은 이유로 제외한다.
#
# `.claude/` 는 하네스가 설치한 자산이다. dev-docs 번들(docs.js·mermaid.min.js)의
# innerHTML·eval 이 XSS 판정에 걸려 갓 생성한 프로젝트의 fe-check 가 항상 실패했다
# (이슈 #352). 대상이 고칠 수 없는 파일이고 다음 갱신이 덮으므로 대상 코드로 세지 않는다.
# `.cursor`·`.harness` 도 하네스 도구라 앱 번들에 들지 않는다 — security-check 의 EXCL_DIRS 와 같은 자리다.
EXCL_DIRS = ("node_modules", ".next", "dist", "build", ".turbo", "storybook-static",
             "_workspace", "_workspace_prev", ".claude", ".cursor", ".harness")

def _walk(base, suffixes):
    """`grep -r --include=… --exclude-dir=…` 의 순회. 정렬하지 않는다 — 셸도 안 했다."""
    # base 문자열을 그대로 넘긴다 — Path(".") 를 쓰면 `./` 접두가 사라져
    # `/services/` 같은 경로 필터와 슬라이스가 통째로 어긋난다. 셸 `grep -r .` 은
    # `./services/…` 를 내고, 아래 판정들이 그 모양을 전제한다 (A1 대조에서 적발).
    if not os.path.isdir(base):
        return
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d not in EXCL_DIRS]
        for fn in filenames:
            if suffixes and not fn.endswith(suffixes):
                continue
            yield os.path.join(dirpath, fn).replace("\\", "/")


def _read(p):
    try:
        return Path(p).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _strip_comments(text):
    """TS/JS 주석(`//`·`/* */`)을 걷어낸다 — 문자열·템플릿 리터럴 안은 건드리지 않는다.

    계약 대조가 주석 속 경로 문자열을 '소비 중'으로 읽는 오탐(이슈 #17)의 방어다 —
    "왜 이 경로를 아직 안 여는지"를 설명하는 주석은 그 경로를 문자로 가리킬 수밖에
    없는데, 그것을 소비로 세면 주석에서 경로를 못 적게 된다. 권한 규칙 평가의
    _RULE_EVAL_JS 와 같은 상태 추적이되, 정규식 리터럴 갈래는 두지 않는다 —
    이 함수가 읽는 파일(constants.ts·index.ts)의 경로 선언에는 그 갈래가 없다."""
    out = []
    i, n = 0, len(text)
    mode, q = "code", ""
    while i < n:
        c = text[i]
        d = text[i + 1] if i + 1 < n else ""
        if mode == "code":
            if c == "/" and d == "/":
                mode = "line"
                i += 2
                continue
            if c == "/" and d == "*":
                mode = "block"
                i += 2
                continue
            if c in "'\"`":
                mode, q = "str", c
            out.append(c)
            i += 1
            continue
        if mode == "line":
            if c == "\n":
                mode = "code"
                out.append(c)
            i += 1
            continue
        if mode == "block":
            if c == "*" and d == "/":
                mode = "code"
                i += 2
                continue
            if c == "\n":
                out.append(c)
            i += 1
            continue
        # str — 이스케이프와 종결자만 본다
        if c == "\\":
            out.append(c + d)
            i += 2
            continue
        if c == q or (c == "\n" and q != "`"):
            mode = "code"
        out.append(c)
        i += 1
    return "".join(out)


TS_SUF = (".ts", ".tsx")
JS_SUF = (".ts", ".tsx", ".js", ".jsx")


def _marked(s, key="SECURITY-OK"):
    """마커는 사유를 요구한다 — 주석 종료 기호는 사유가 아니다. 빈 면제는 면제가 아니다."""
    return bool(re.search(key + r":[ \t]*[^*/>#\s-]", s))


# 대문자 스네이크 상수 표기(REFRESH_TOKEN_REUSED·TOKEN_EXPIRED — 오류 코드 부류)를
# 걷어내는 필터 (이슈 #7). 언더스코어가 든 것만 — 단독 'TOKEN'·'JWT' 리터럴 저장은 남는다.
_UPPER_SNAKE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")


def _drop_upper_snake(line):
    return _UPPER_SNAKE.sub("", line)


def _sec_scan(base, pattern, drop=None, code_only=False, flags=re.I, limit=5):
    """줄 단위로 본다 — 파일 단위 판정은 마커가 파일 어디에 있든 통과시킨다.

    drop: 판정 전에 줄에서 걷어낼 표기 (이슈 #7 — 오류 코드 상수 속 token 이
    브라우저 토큰 저장으로 오탐된다). 마커(_marked)는 원문 줄로 본다.
    code_only: 주석을 걷은 줄로 판정한다 — `eval(` 처럼 흔한 낱말은 "쓰지 않는다" 는
    주석에도 나온다. _strip_comments 는 줄바꿈을 남기므로 줄 번호가 원문과 같다.
    limit: fe-check 는 앞 다섯 건만 보인다. security-check 는 None 으로 전부 받는다."""
    rx = re.compile(pattern, flags)
    hits = []
    for f in _walk(base, JS_SUF):
        text = _read(f)
        if not rx.search(text):
            continue
        lines = text.splitlines()
        hays = _strip_comments(text).splitlines() if code_only else lines
        prev = ""
        for i, line in enumerate(lines, 1):
            hay = hays[i - 1] if i - 1 < len(hays) else ""
            hay = drop(hay) if drop else hay
            if rx.search(hay) and not _marked(line) and not _marked(prev):
                hits.append("%s:%d" % (f, i))
            prev = line
    return hits[:limit] if limit else hits


# React 의 이스케이프를 우회하는 DOM 직접 주입과 문자열을 코드로 실행하는 경로 (이슈 #243).
# dangerouslySetInnerHTML 과 같은 축이지만 판정 행을 나눈다 — 기존 행의 PASS 문구를 소비하는 쪽이 있다.
_DOM_SINK = (r"\.(innerHTML|outerHTML)\s*\+?=(?!=)"
             r"|\binsertAdjacentHTML\s*\("
             r"|\bdocument\.write(ln)?\s*\("
             r"|(?<![\w.$])eval\s*\("
             r"|\bnew\s+Function\s*\("
             r"|\b(setTimeout|setInterval)\s*\(\s*['\"`]")
# 저장소 키가 상수여도 그 이름이 토큰을 말하면 토큰 저장이다 — 상수 제거(_drop_upper_snake)가
# `localStorage.setItem(ACCESS_TOKEN_KEY, …)` 를 통과시켰다 (이슈 #243)
#
# refresh 는 단독 낱말로 두지 않는다. 리프레시 토큰 자체(refreshToken·refresh_token·
# REFRESH_TOKEN)는 token 갈래가 잡고, 단독 refresh 는 토큰의 만료 시각 키
# (REFRESH_EXPIRE_DTM_STORAGE_KEY)·쿠키 수명 인자(refreshExpiresInSeconds)를 토큰
# 저장으로 잡았다 (이슈 #365).
_TOKEN_WORD = r"(token|jwt|credential|password|secret)"
_STORAGE_TOKEN_KEY = r"(localStorage|sessionStorage)\.(setItem|getItem)\(\s*[A-Za-z0-9_$.]*" + _TOKEN_WORD
# 저장소 호출과 토큰 낱말이 한 줄에 함께 있는 모양
_TOKEN_STORAGE = ("(localStorage|sessionStorage).*" + _TOKEN_WORD
                  + "|" + _TOKEN_WORD + ".*(localStorage|sessionStorage)")
_COOKIE_TOKEN = r"document\.cookie\s*=(?!=).*" + _TOKEN_WORD
_NEXT_CONFIGS = ("next.config.ts", "next.config.mjs", "next.config.js", "next.config.cjs")


