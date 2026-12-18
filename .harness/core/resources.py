"""엔진 리소스 해석 — 프로젝트 오버라이드 우선, 없으면 엔진 자기 위치.

E2E 가 잡은 결함의 일반화: 대상 프로젝트(워크트리 포함)에 .harness/ 가 없어도
엔진 소유 리소스(rules/*.yaml, prompts/*.md)는 엔진 설치 위치에서 찾는다.
엔진 위치는 **읽기 전용**으로만 쓴다 — 쓰기는 전부 대상 프로젝트의
_workspace/ 아래다 (병렬 워크트리가 엔진 위치를 공유해도 안전한 이유).
"""

from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parents[1]  # .harness/


def harness_version():
    """설치본(대상 루트의 version.txt) 또는 원본 저장소의 하네스 버전. 화면 머리·보고에 싣는다."""
    for cand in (ENGINE_DIR.parent / "version.txt", ENGINE_DIR / "version.txt"):
        if cand.is_file():
            return cand.read_text(encoding="utf-8").strip()
    return "unknown"


def _install_record(root):
    """설치 기록(`.harness-version`)의 {version, rev}. 없으면 None."""
    p = Path(root) / ".harness-version"
    if not p.is_file():
        return None
    rec = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            rec[k.strip()] = v.strip()
    return rec if rec.get("rev") else None


def engine_info(root):
    """화면을 만든 엔진과 대상 저장소에 설치된 하네스 (스펙 0106 §2.4).

    돌려주는 것: {"engine": 표시 글자, "installed": 표시 글자 또는 "", "mismatch": 둘의 커밋이 다른가}.
    설치본 엔진은 자기 설치 기록을, 하네스 원본은 `원본` 과 원본 저장소의 커밋을 쓴다."""
    import subprocess
    own = _install_record(ENGINE_DIR.parent)
    if own:
        engine, rev = "%s (%s)" % (own.get("version", "?"), own["rev"]), own["rev"]
    else:
        rev = ""
        try:
            r = subprocess.run(["git", "-C", str(ENGINE_DIR.parent), "rev-parse", "--short=8", "HEAD"],
                               capture_output=True, text=True, timeout=20)
            rev = r.stdout.strip() if r.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            pass
        engine = "원본 %s (%s 이후)" % (rev or "?", harness_version())
    target = _install_record(root)
    installed = "%s (%s)" % (target.get("version", "?"), target["rev"]) if target else ""
    mismatch = bool(target) and not (rev and (target["rev"].startswith(rev) or rev.startswith(target["rev"])))
    return {"engine": engine, "installed": installed, "mismatch": mismatch}


def resource_path(root, rel):
    """root/.harness/rel 이 있으면 그것(프로젝트 오버라이드), 없으면 엔진 것, 둘 다 없으면 None."""
    project = Path(root) / ".harness" / rel
    if project.is_file():
        return project
    engine = ENGINE_DIR / rel
    if engine.is_file():
        return engine
    return None


def display_path(path, root):
    """보고용 경로 — 루트 안이면 상대, 엔진 리소스면 <engine>/ 접두, 그 외 절대."""
    p = Path(path).resolve()
    try:
        return p.relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        pass
    try:
        return "<engine>/" + p.relative_to(ENGINE_DIR).as_posix()
    except ValueError:
        return str(p)
