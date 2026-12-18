"""프로젝트 루트 탐색과 스택·이름 판정.

루트 판정 마커(우선순위 순): .harness/ → claude_docs/ → .git
스택 판정은 scan.sh 와 같은 규칙이다 (위에서부터 먼저 맞는 것):
  react-native.config.* 또는 package.json 의 dependencies 에 react-native → mobile
  / settings.gradle(.kts) → backend
  / package.json → frontend / 아무것도 없으면 unknown
저장소 이름(`{REPO}`)의 도출 규칙도 여기가 소유한다 — scan 과 install 이 같은 함수를 쓴다
(ADR 0046). 두 벌로 구현하면 한쪽만 고쳐지는 날 project.md 의 {REPO} 와 harness.yaml 의
project.name 이 조용히 갈린다.
"""

import re
from pathlib import Path

from core.errors import EnvError

_ROOT_MARKERS = (".harness", "claude_docs", ".git")


def find_root(start=None, override=None):
    """현재 위치에서 위로 올라가며 마커를 찾는다. override 가 있으면 그 경로를 쓴다."""
    if override:
        p = Path(override).resolve()
        if not p.is_dir():
            raise EnvError(f"--project 경로가 디렉토리가 아니다: {p}")
        return p
    cur = Path(start).resolve() if start else Path.cwd().resolve()
    for p in (cur, *cur.parents):
        for marker in _ROOT_MARKERS:
            if (p / marker).exists():
                return p
    raise EnvError(
        f"프로젝트 루트를 찾지 못했다 (시작점: {cur})",
        hint=".harness/ 나 .git 이 있는 디렉토리 안에서 실행하거나 --project 로 지정한다",
    )


# React Native 앱 저장소의 근거. **프론트보다 먼저 묻는다** — RN 저장소에도
# package.json 이 있어서 순서를 뒤집으면 전부 frontend 로 간다. 백엔드 근거인
# settings.gradle 은 루트만 보므로 RN 의 android/settings.gradle 과 겹치지 않는다.
# `ios/`+`android/` 는 근거로 쓰지 않는다. Capacitor 처럼 웹 앱을 감싸는 저장소도 둘을
# 함께 가져서 웹 저장소가 mobile 로 뒤집힌다. RN 앱은 설정 파일이 없어도 dependencies 에
# react-native 가 반드시 있고, 그 웹 저장소에는 없다 (ADR h0115 2026-12-08 개정).
# 셸 판정(graph-parse.sh 의 graph_stack)이 같은 근거를 쓴다 — 회귀가 둘을 대조한다.
_RN_CONFIG = ("react-native.config.js", "react-native.config.ts", "react-native.config.cjs")
_RN_DEP_RX = re.compile(r'"dependencies"\s*:\s*\{[^}]*"react-native"\s*:')
# 설치본의 스택 단서 — 순서가 판정이다. BE·FE 단서가 먼저고, 기획 스킬은 코드 스택 단서가
# 하나도 없을 때만 본다 (ADR 0086 결정 2: 하네스 저장소에는 new-backend-api 가 있어 planning 으로
# 판정되지 않는다). graph-check.sh·ci-gate.sh 의 셸 판정(graph_stack)이 같은 순서다 — 회귀가 대조한다.
# 모바일(`rn-app`)은 스킬이 아니라 코드 근거(is_rn_app)로 가린다. 셸 판정이 그렇게 정했고, 두 판정이
# 같은 저장소를 다른 스택으로 보면 안 된다. 프론트 설치 단서 뒤에 두므로 프론트 설치본은 앞에서
# 갈리고, RN 의 settings.gradle 은 android/ 아래라 루트만 보는 백엔드 단서와 겹치지 않는다.
# 이 행이 없을 때 모바일 설치본은 "" 로 떨어져 integrity-check 가 미실행(exit 2)이었다.
INSTALLED_STACK_PROBES = (
    ("backend", ".claude/skills/new-backend-api", "dir"),
    ("backend", "settings.gradle", "file"),
    ("frontend", ".claude/skills/new-frontend-domain", "dir"),
    ("mobile", "", "rn-app"),
    ("planning", ".claude/skills/plan-docs-check", "dir"),
)


def installed_stack(root):
    """설치된 하네스 자산(모바일은 RN 앱 근거)으로 스택을 판정한다. 단서가 없으면 "" (integrity-check·verify 가 쓴다)."""
    root = Path(root)
    for stack, rel, kind in INSTALLED_STACK_PROBES:
        if kind == "rn-app":
            hit = is_rn_app(root)
        else:
            p = root / rel
            hit = p.is_dir() if kind == "dir" else p.is_file()
        if hit:
            return stack
    return ""


def is_rn_app(root):
    """RN 앱 저장소인가 — RN 설정 파일, 또는 package.json 의 dependencies 에 react-native.

    package.json 을 JSON 으로 풀지 않고 셸 판정과 같은 문자열 규칙으로 본다. 두 벌이
    같은 입력에 같은 답을 내야 하는데, 셸에는 JSON 파서가 없다. 키는 정확히
    `"react-native"` 여야 한다 — `react-native-web`·`react-native-config` 는 근거가 아니다.
    devDependencies·peerDependencies 는 보지 않는다. 거기에만 있으면 앱이 아니라 라이브러리다.
    """
    root = Path(root)
    if any((root / f).is_file() for f in _RN_CONFIG):
        return True
    pkg = root / "package.json"
    if not pkg.is_file():
        return False
    try:
        text = pkg.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return bool(_RN_DEP_RX.search(text.replace("\r", "").replace("\n", "")))


def detect_stack(root):
    root = Path(root)
    if is_rn_app(root):
        return "mobile"
    if (root / "settings.gradle").is_file() or (root / "settings.gradle.kts").is_file():
        return "backend"
    if (root / "package.json").is_file():
        return "frontend"
    return "unknown"


def pair_backend(root):
    """프론트 project.md 의 `## 페어 백엔드` 절(/link-backend 가 만든다)의 `경로` 칸. 없으면 "".

    값은 적힌 그대로다(상대 경로면 프론트 루트 기준). 미등록 표기 `-` 도 그대로 돌려준다.
    """
    pm = Path(root) / "claude_docs" / "project.md"
    try:
        lines = pm.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    found = False
    for line in lines:
        if line.startswith("## "):
            found = line.startswith("## 페어 백엔드")
            continue
        if found and re.match(r"^\|[ \t]*경로[ \t]*\|", line):
            cells = line.replace("`", "").split("|")
            return cells[2].strip() if len(cells) > 2 else ""
    return ""


_MANIFEST_STACK_RX = re.compile(r"^#\s*rev=\S*\s+stack=(\S+)")


def manifest_stack(root):
    """직전 설치가 `.harness-manifest` 헤더(`# rev=… stack=… date=…`)에 적은 스택. 없으면 None.

    install 은 manifest 도입(2026-08-12)부터 매 설치·갱신마다 이 헤더를 쓴다. 갱신에서는 이 값이
    스택의 첫 근거다 — 코드베이스 판정보다 앞선다. 판정은 추측이지만 이 값은 **지난번에 실제로
    깐 것**이기 때문이다. 이 값을 보지 않고 기본값(backend)으로 프론트 설치본을 갱신해 백엔드
    자산이 깔리고 프론트 자산이 고아로 지워진 실측이 있다 (이슈 #149).
    """
    f = Path(root) / ".harness-manifest"
    if not f.is_file():
        return None
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()[:5]
    except OSError:
        return None
    for line in lines:
        m = _MANIFEST_STACK_RX.match(line)
        if m:
            return m.group(1).lower()
    return None


def repo_name(root, stack=None):
    """저장소 식별자 `{REPO}` — 빌드 파일이 선언한 이름, 없으면 디렉토리명.

    backend         settings.gradle(.kts) 의 rootProject.name
    frontend·mobile package.json 의 name (`@조직/이름` 스코프면 그대로 둔다 — scan 이 거기서 ORG 를 가른다)
    stack 을 주지 않으면 detect_stack 으로 판정한다.
    """
    root = Path(root)
    if stack is None:
        stack = detect_stack(root)
    if stack == "backend":
        settings = ""
        for n in ("settings.gradle", "settings.gradle.kts"):
            f = root / n
            if f.is_file():
                settings += f.read_text(encoding="utf-8", errors="replace")
        for line in settings.splitlines():
            if "rootProject.name" in line:
                name = re.sub(r"[\"']", "", re.sub(r".*=\s*", "", line)).rstrip()
                if name:
                    return name
    elif stack in ("frontend", "mobile"):
        f = root / "package.json"
        if f.is_file():
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                if '"name"' in line:
                    name = re.sub(r'".*', "", re.sub(r'.*: *"', "", line, count=1), count=1)
                    if name:
                        return name
                    break
    return root.name


def is_harness_repo(root):
    """하네스 원본 저장소인가 — REPO_ONLY 스킬 존재 여부 (install.sh 와 같은 기준)."""
    return (Path(root) / ".claude" / "skills" / "harness-install").is_dir()


def worktree_info(root):
    """{is_repo, is_worktree, branch}. git worktree 의 .git 은 디렉토리가 아니라
    **파일**(gitdir 포인터)이다 — 그걸로 워크트리를 판정한다. 어떤 경우에도
    현재 루트의 정보만 본다 (다른 워크트리·원본 저장소를 참조하지 않는다)."""
    from core import proc  # 순환 회피 — proc 은 project 를 모른다
    git_ref = Path(root) / ".git"
    info = {"is_repo": git_ref.exists(), "is_worktree": git_ref.is_file(), "branch": None}
    if info["is_repo"] and proc.which("git"):
        r = proc.run(["git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD"])
        if r.ok:
            info["branch"] = r.stdout.strip()
    return info
