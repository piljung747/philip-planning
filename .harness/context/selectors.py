"""파일 선별 — Gradle 모듈 식별, 계층(Controller/Service/Domain/Mapper) 분류, 도메인 매칭.

Repository 전체를 훑지 않는다: 모듈 디렉토리 안의 src/ 만 걷고,
build·.gradle·node_modules·.git 류는 걷기 단계에서 프룬한다.
"""

import os
import re
from pathlib import Path

from core.errors import UsageError

# scan.sh 의 제외 목록과 같은 판단 + 엔진/AI 도구 디렉토리
# (.claude/.cursor 는 배포 템플릿의 @@토큰@@ 이 섞이므로 제외 — scan.sh 가 겪은 사고)
EXCLUDE_DIRS = {
    "build", ".gradle", "node_modules", ".git", "out", "bin", "dist", ".next",
    "coverage", ".idea", "_workspace", "_workspace_prev", "__pycache__",
    ".harness", ".claude", ".cursor",
}

BINARY_EXTS = {
    ".jar", ".class", ".war", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf",
    ".zip", ".gz", ".tar", ".exe", ".dll", ".so", ".dylib", ".woff", ".woff2",
    ".ttf", ".eot", ".mp4", ".keystore", ".jks", ".p12", ".db",
}

_GRADLE_SETTINGS = ("settings.gradle", "settings.gradle.kts")
_SRC_EXTS = {".java", ".kt", ".xml", ".sql"}


def walk_files(base):
    """제외 디렉토리를 프룬하며 파일을 낸다. rglob 대신 이걸 쓴다 — rglob 은 프룬이 안 된다."""
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDE_DIRS)
        for f in sorted(filenames):
            yield Path(dirpath) / f


def is_binary(path):
    """확장자 우선, 아니면 앞 8KB 의 NUL 바이트로 판정한다."""
    if path.suffix.lower() in BINARY_EXTS:
        return True
    try:
        with open(path, "rb") as fh:
            return b"\x00" in fh.read(8192)
    except OSError:
        return True  # 못 읽는 파일은 컨텍스트에 넣을 수 없다


def gradle_modules(root):
    """settings.gradle include 문 → {모듈명(콜론 표기): 디렉토리}. 없으면 빈 dict (단일 모듈)."""
    root = Path(root)
    settings = None
    for name in _GRADLE_SETTINGS:
        if (root / name).is_file():
            settings = root / name
            break
    if settings is None:
        return {}
    mods = {}
    for line in settings.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        stripped = line.strip()
        # 주석 속 include 를 문으로 오인하지 않는다 (add-gateway.sh 가 겪은 사고)
        if not stripped.startswith("include"):
            continue
        for m in re.findall(r"['\"]:?([A-Za-z0-9:_.-]+)['\"]", stripped):
            name = m.lstrip(":")
            mods[name] = root.joinpath(*name.split(":"))
    return mods


def resolve_module(root, requested=None):
    """(모듈명, 디렉토리). 단일 모듈이면 (None, root) — scan.sh 의 3단 폴백과 같은 판단.

    requested 는 ':apps:x' / 'apps:x' / 'x' / 'apps/x' 어느 표기든 받는다.
    """
    root = Path(root)
    mods = gradle_modules(root)
    if not mods:
        return None, root
    if requested:
        req = requested.replace("/", ":").replace("\\", ":").strip(":")
        if req in mods:
            return req, mods[req]
        tails = [name for name in mods if name.split(":")[-1] == req]
        if len(tails) == 1:
            return tails[0], mods[tails[0]]
        if len(tails) > 1:
            raise UsageError(f"모듈명이 모호하다: {requested}",
                             hint="전체 경로로 지정한다: " + ", ".join(sorted(tails)))
        raise UsageError(f"모듈을 찾지 못했다: {requested}",
                         hint="사용 가능: " + ", ".join(sorted(mods)))
    if len(mods) == 1:
        name = next(iter(mods))
        return name, mods[name]
    raise UsageError("모듈이 여러 개다 — --module 로 지정한다",
                     hint="사용 가능: " + ", ".join(sorted(mods)))


def classify(path):
    """경로·이름 관례로 계층을 판정한다 (conventions 의 배치 규칙과 같은 근거)."""
    stem = path.stem
    parts = {seg.lower() for seg in path.parts}
    if stem.endswith("Controller") or "controller" in parts:
        return "controller"
    if path.suffix == ".xml" and ("mapper" in parts or stem.endswith("Mapper")):
        return "mapper"
    if stem.endswith(("Mapper", "Repository", "Dao")):
        return "mapper"
    if stem.endswith(("Service", "ServiceImpl")) or "service" in parts:
        return "service"
    if stem.endswith(("Request", "Response", "Dto", "DTO", "Entity")) \
            or parts & {"domain", "dto", "entity", "model"}:
        return "domain"
    if path.suffix == ".sql":
        return "domain"
    return "other"


def matches_domain(path, domain):
    """파일명 또는 경로 세그먼트에 도메인(단수/복수 변형)이 있는가."""
    d = domain.lower()
    variants = {d, d + "s", d.rstrip("s")}
    variants.discard("")
    stem = path.stem.lower()
    if any(v in stem for v in variants):
        return True
    parts = {seg.lower() for seg in path.parts}
    return bool(parts & variants)


def layer_files(module_dir, domain=None, layers=()):
    """모듈 src/ 를 걸어 {계층: [파일]} 을 만든다. 도메인이 있으면 그 도메인만."""
    module_dir = Path(module_dir)
    base = module_dir / "src" if (module_dir / "src").is_dir() else module_dir
    out = {}
    for p in walk_files(base):
        if p.suffix.lower() not in _SRC_EXTS:
            continue
        role = classify(p)
        if role not in layers:
            continue
        if domain and not matches_domain(p, domain):
            continue
        out.setdefault(role, []).append(p)
    return out


def build_files(root, module_dir):
    """settings.gradle + 루트/모듈 build.gradle(.kts) 중 실재하는 것."""
    root = Path(root)
    module_dir = Path(module_dir)
    out = []
    for name in _GRADLE_SETTINGS:
        if (root / name).is_file():
            out.append(root / name)
            break
    for base in ((root,) if module_dir == root else (root, module_dir)):
        for name in ("build.gradle", "build.gradle.kts"):
            if (base / name).is_file():
                out.append(base / name)
                break
    return out


def existing_domains(module_dir):
    """모듈의 기존 도메인 목록 — *Controller.java 의 도메인 디렉토리명에서 읽는다.

    두 레이아웃을 모두 지원한다 (E2E 에서 스캐폴딩 산출물이 잡아준 결함):
      {domain}/XController.java             → 부모가 도메인
      {domain}/controller/XController.java  → 부모가 계층명이면 한 단계 위가 도메인
    새 도메인을 만들 때 "직접 관련된 기존 구현 예제" 를 고르는 근거다.
    """
    out = []
    layer_names = {"controller", "api", "web"}
    base = Path(module_dir) / "src" if (Path(module_dir) / "src").is_dir() else Path(module_dir)
    for p in walk_files(base):
        if p.name.endswith("Controller.java") or p.name.endswith("Controller.kt"):
            domain = p.parent.name
            if domain in layer_names:
                domain = p.parent.parent.name
            if domain and domain not in layer_names and not domain.startswith("v") \
                    and domain not in out:
                out.append(domain)
    return out


def find_error_codes(root):
    """*ErrorCodes.java 파일 — 에러코드 대역 SSOT. 없으면 None."""
    for p in walk_files(Path(root)):
        if p.name.endswith("ErrorCodes.java"):
            return p
    return None


def app_modules(root):
    """{모듈명: 디렉토리} 중 *Application.java 를 가진 앱 모듈만.

    scan.sh 와 같은 판단 — 이름 관례(apps: 접두)가 아니라 Application 클래스
    존재로 판정한다 (관례 없는 프로젝트에서 §5 가 통째로 비던 사고의 교훈).
    """
    out = {}
    for name, path in gradle_modules(Path(root)).items():
        src = path / "src"
        if not src.is_dir():
            continue
        for p in walk_files(src):
            if p.name.endswith("Application.java") or p.name.endswith("Application.kt"):
                out[name] = path
                break
    return out


def read_server_port(yml_path):
    """application.yml 의 최상위 server.port — 들여쓰기 플래그 방식 (범위 패턴 금지).

    redis/db 블록 안의 port 를 오인하지 않도록 최상위 server: 아래만 본다
    (scan.sh 의 server_port() 와 같은 판단).
    """
    p = Path(yml_path)
    if not p.is_file():
        return None
    in_server = False
    for line in p.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if indent == 0:
            in_server = line.strip().rstrip(":") == "server"
            continue
        if in_server and line.strip().startswith("port:"):
            val = line.split(":", 1)[1].strip()
            return int(val) if val.isdigit() else None
    return None


def app_configs(module_dir):
    """모듈의 application*.yml|yaml|properties. resources 관례 우선, 없으면 모듈 루트."""
    module_dir = Path(module_dir)
    res = module_dir / "src" / "main" / "resources"
    base = res if res.is_dir() else module_dir
    out = []
    for pattern in ("application*.yml", "application*.yaml", "application*.properties"):
        out.extend(sorted(base.glob(pattern)))
    return out
