"""템플릿 렌더 공통 — 조건부 블록·토큰 치환·트리 복사 (ADR 0029 3단계).

셸 생성기들(add-service·add-gateway·add-batch-job·스캐폴딩)이 각자 갖던 `strip_block`(awk)·
`sed -f SUBST`·경로 치환·빌드 산출물 프룬을 한 벌로 둔다. 규칙은 셸판 그대로다:
  @@NAME_BEGIN@@ … [@@NAME_ELSE@@ …] @@NAME_END@@   keep 이면 BEGIN 절, 아니면 ELSE 절을 남긴다
  @@TOKEN@@                                        본문·경로 양쪽에서 치환한다
"""

import os
import re
import shutil
from pathlib import Path

PRUNE_DIRS = (".gradle", "build", "bin", ".idea")


def strip_block(text, name, keep):
    """조건부 블록 하나를 처리한다 (셸 strip_block 과 같은 판정 — 마커 줄은 항상 사라진다)."""
    out = []
    state = 0   # 0 밖 / 1 BEGIN 절 / 2 ELSE 절
    for line in text.split("\n"):
        if f"@@{name}_BEGIN@@" in line:
            state = 1
            continue
        if f"@@{name}_ELSE@@" in line:
            state = 2
            continue
        if f"@@{name}_END@@" in line:
            state = 0
            continue
        if state == 1 and not keep:
            continue
        if state == 2 and keep:
            continue
        out.append(line)
    return "\n".join(out)


def substitute(text, subst):
    for k, v in subst.items():
        text = text.replace(k, v)
    return text


def bind_token(pm_text, tok):
    """project.md 표의 `| \\`{TOK}\\` | \\`값\\` | … |` 3번째 칸 — 백틱·@·공백 제거 (셸 bind() 와 같다)."""
    needle = f"`{tok}`"
    for line in pm_text.splitlines():
        if needle in line:
            parts = line.split("|")
            return re.sub(r"[`@ ]", "", parts[2]) if len(parts) > 2 else ""
    return ""


def pascal(name):
    """order-service → OrderService (하이픈 구분 단어마다 첫 글자만 올린다)."""
    return "".join(p[:1].upper() + p[1:] for p in name.split("-"))


def copy_tree(src, dst):
    """cp -R src/. dst/ — 기존 파일은 덮는다. 빌드 산출물 디렉토리는 옮기지 않는다."""
    src, dst = Path(src), Path(dst)
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = sorted(d for d in dirnames if d not in PRUNE_DIRS)
        rel = Path(dirpath).relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for f in filenames:
            shutil.copy2(Path(dirpath) / f, dst / rel / f)


def render_dir(root, subst, blocks):
    """root 아래 모든 파일에 블록 처리 → 토큰 치환 → 경로 치환. blocks: {이름: keep}."""
    root = Path(root)
    files = [p for p in root.rglob("*") if p.is_file()]
    for p in files:
        text = p.read_text(encoding="utf-8", errors="replace")
        for name, keep in blocks.items():
            text = strip_block(text, name, keep)
        text = substitute(text, subst)
        p.write_text(text, encoding="utf-8", newline="\n")
    for p in files:
        rel = p.relative_to(root).as_posix()
        if "@@" not in rel:
            continue
        new_rel = substitute(rel, subst)
        if new_rel == rel:
            continue
        target = root / new_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(target))
    # 비어 버린 @@ 디렉토리 정리 (find -depth -type d -path '*@@*' -exec rmdir)
    for d in sorted((d for d in root.rglob("*") if d.is_dir() and "@@" in d.relative_to(root).as_posix()),
                    key=lambda d: len(d.parts), reverse=True):
        try:
            d.rmdir()
        except OSError:
            pass


def list_files(base, rel_to):
    """base 아래 파일을 rel_to 기준 상대 경로로 (정렬) — 셸 `find | sed | sort` 출력용."""
    base = Path(base)
    return sorted(p.relative_to(rel_to).as_posix() for p in base.rglob("*") if p.is_file())


def yml_server_port(path):
    """application.yml 의 `server:` 블록 안 port 숫자 — 셸 awk 판정과 같다 (${ENV:8082} 도 8082)."""
    f = False
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("server:"):
            f = True
            continue
        if f and line and not line[0].isspace() and not line.startswith("#"):
            f = False
        if f and line.split()[:1] == ["port:"]:
            parts = line.split()
            return re.sub(r"[^0-9]", "", parts[1]) if len(parts) > 1 else ""
    return ""


def display_abs(path):
    """프로젝트 경로 표기 — 셸판이 `cd <경로> && pwd` 로 찍던 모양. Git Bash 아래(cygpath 가 있을 때)선
    POSIX 모양을 유지하고, 아니면 OS 경로다. install·add-service·mutator 전부 이것 하나를 쓴다."""
    import os as _os
    import shutil as _sh
    import subprocess as _sp
    p = str(Path(path).resolve())
    if _os.name == "nt" and _sh.which("cygpath"):
        try:
            r = _sp.run(["cygpath", "-u", p], capture_output=True, text=True, encoding="utf-8", errors="replace")
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip()
        except OSError:
            pass
    return p
