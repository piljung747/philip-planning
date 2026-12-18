"""`harness integrity-check` — 설치본이 하네스 릴리스 실물과 같은지 대조한다 (스펙 0014 · ADR 0041).

사용법: integrity-check [<대상>] [--json=<파일>]
  환경변수:
    HARNESS_REPO_URL    하네스 저장소 주소 (필수 — git 이 clone 할 수 있는 URL·로컬 경로).
                        대상 파일에서 읽지 않는다: 저장소 주소가 대상 안에 있으면 같은 PR 이
                        위조 기준판으로 바꿔칠 수 있다 (ADR 0041 결정 3).
    HARNESS_REPO_TOKEN  사설 저장소 읽기 토큰 (https URL 에 주입한다. 출력하지 않는다)

종료 코드: 0 전부 일치 / 1 결함(변조·삭제·표식 손상·다운그레이드) / 2 미실행(옵트아웃·접근 실패)

무엇을 막나:
  CI 게이트는 대상 저장소에 체크아웃된 하네스 사본(판정기·graph.yaml)을 그대로 신뢰한다.
  규칙을 어기는 PR 이 같은 PR 에서 판정기를 고치면 게이트가 고쳐진 판정기로 돌아 초록이
  된다. 이 판정기는 설치본을 **릴리스 태그의 재설치 재현**과 대조해 그 수정을 잡는다.

기준판 (ADR 0041 결정 2):
  하네스 저장소를 임시로 받아, 대상 버전 표식(`.harness-version`)이 가리키는 태그
  `v{semver}` 를 체크아웃하고, **그 시점의 install 을 임시 대상에 실행**해 신선 설치본을
  만든 뒤 거기서 나온 `.harness-manifest`(변환 후 해시·PRESERVE 제외)와 대상 실물을
  대조한다. 비교 집합·변환 로직이 전부 기준판 쪽 코드에서 나오므로 대상 사본의 어떤
  수정도 비교 집합을 줄이지 못한다. 대상의 `.harness-manifest` 는 판정에 쓰지 않는다.

보류(2)와 결함(1)의 경계 (ADR 0041 결정 4 — 누가 만들 수 있는 상태인가):
  URL 미설정·저장소 접근 실패는 환경의 문제라 보류다. 표식 부재·손상·최소 버전 미만·
  태그 없는 버전 선언은 PR 이 만들 수 있는 상태라 결함이다 — 보류로 두면 표식 삭제가
  우회로가 된다.

대조하지 않는 것:
  libs/du-nbiz-java-common-*.jar (manifest 밖 + 빌드가 참조하는 구버전 유지가 정상 상태다
  — ADR 0041 결정 6) · PRESERVE(대상 소유 — project.md·glossary.md·contracts.md·CLAUDE.md 등) ·
  판정기 자신이 같은 PR 에서 무력화되는 것 (CODEOWNERS 레시피 몫 — .harness/README.md)
"""

import copy
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from core import project as core_project
from core import gate_ledger
from core.errors import EXIT_ENVIRONMENT, EXIT_FAILURE, EXIT_OK

NAME = "integrity-check"
HELP = "설치본 무결성 대조 — 하네스 소유 파일을 릴리스 태그의 재설치 재현과 대조 (ADR 0041)"

MARKER = ".harness-version"
MANIFEST = ".harness-manifest"
MIN_FILE = "min-version.txt"
ENV_URL = "HARNESS_REPO_URL"
ENV_TOKEN = "HARNESS_REPO_TOKEN"
EXCLUDED = ["libs/du-nbiz-java-common-*.jar (구버전 유지가 정상 상태 — ADR 0041)",
            "PRESERVE — project.md·glossary.md·context.md·contracts.md·CLAUDE.md·harness.yaml (대상 소유)",
            "대상 소유 디렉토리 — claude_docs/benchmarks/·docs/planning/·claude_docs/carryover/ (배포하지 않으므로 기준 manifest 에 없다)"]


def register(sub, common):
    # 공통 부모의 --json(store_true)을 이 커맨드에서만 `--json=<파일>` 로 넓힌다 (spec-check 와 같은 방식)
    p = sub.add_parser(NAME, help=HELP, parents=[copy.deepcopy(common)], conflict_handler="resolve")
    p.add_argument("target", nargs="?", default=".", help="대상 프로젝트 (하네스가 설치된 루트)")
    p.add_argument("--json", metavar="파일", default="", dest="json_out", help="판정 결과 JSON 출력 경로")
    return p


# ── 재료 ────────────────────────────────────────────────────────────────

def parse_marker(text):
    """`.harness-version` 의 key=value 행 — 주석·빈 줄 제외."""
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def parse_semver(text):
    """`X.Y.Z` → (X, Y, Z). 아니면 None — 표식 손상은 결함이다."""
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)$", (text or "").strip())
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def parse_manifest(text):
    """[(해시, 경로)] — install.py 의 판독과 같다."""
    out = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) == 2:
            out.append((parts[0], parts[1].strip()))
    return out


def sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def authed_url(url, token):
    """https URL 에 읽기 토큰을 끼운다. 이미 자격이 있거나 https 가 아니면 그대로 둔다."""
    if token and url.startswith("https://") and "@" not in url:
        return "https://x-access-token:%s@%s" % (token, url[len("https://"):])
    return url


def detect_stack(root):
    """ci-gate.sh 와 같은 기준 — 다른 스택 자산은 애초에 배포되지 않았다 (규칙은 core.project 가 소유한다)."""
    return core_project.installed_stack(root)


def _git(args, cwd, env=None):
    e = os.environ.copy()
    e["GIT_TERMINAL_PROMPT"] = "0"   # 자격 프롬프트로 CI 가 멎지 않게 — 실패는 실패로 받는다
    if env:
        e.update(env)
    return subprocess.run(["git"] + args, cwd=str(cwd), capture_output=True,
                          text=True, encoding="utf-8", errors="replace", env=e)


def _rmtree(path):
    """임시 clone 정리 — Windows 의 .git 읽기 전용 개체 때문에 chmod 후 재시도한다."""
    def onerr(fn, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            fn(p)
        except OSError:
            pass
    shutil.rmtree(path, onerror=onerr)


# ── 본 판정 ─────────────────────────────────────────────────────────────

def gate(args):
    """게이트 장부 선언 (ADR h0140). 판정이면 (노드 id, 대상 경로), 판정하지 않는 호출이면 None."""
    return "integrity-check", args.target


def run(args):
    root = Path(args.target).resolve()
    report = {"tool": NAME, "target": str(root), "reference": "", "version": "",
              "checked": 0, "defects": [], "excluded": EXCLUDED, "exit": 0}

    def finish(code, *lines):
        for l in lines:
            print(l)
        report["exit"] = code
        if args.json_out:
            Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.json_out).write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print("(보고서: %s)" % args.json_out)
        return code

    if not root.is_dir():
        return finish(EXIT_ENVIRONMENT, "미실행: 대상 디렉토리 없음 — %s" % args.target)
    if (root / ".claude/skills/harness-install").is_dir():
        return finish(EXIT_ENVIRONMENT,
                      "미실행: 하네스 저장소 자신은 대상이 아니다 — 이 저장소가 곧 원본이라 대조가 성립하지 않는다 (스펙 0014)")

    url = os.environ.get(ENV_URL, "").strip()
    if not url:
        return finish(EXIT_ENVIRONMENT,
                      "미실행: %s 미설정 — 무결성 게이트는 옵트인이다 (토큰 배선 레시피: .harness/README.md)" % ENV_URL,
                      "        미실행은 통과가 아니다.")
    token = os.environ.get(ENV_TOKEN, "").strip()

    stack = detect_stack(root)
    if not stack:
        return finish(EXIT_ENVIRONMENT, "미실행: 스택을 판정할 수 없다 (BE·FE·기획 스킬도, RN 앱 근거도 없다) — 하네스가 설치된 프로젝트가 아니다")

    print("== 설치본 무결성 대조: %s ==" % root.name)
    print("   스택 : %s" % stack)
    for x in EXCLUDED:
        print("   제외 : %s" % x)

    defects = report["defects"]

    def defect(kind, path, note):
        gate_ledger.fail_item(kind)   # 결함 종류 — 장부에 싣는 이름이다 (ADR h0143)
        defects.append({"kind": kind, "path": path, "note": note})
        print("  FAIL  %-6s %s — %s" % (kind, path, note))

    tmp = Path(tempfile.mkdtemp(prefix="harness-integrity-"))
    try:
        ref = tmp / "ref"
        # 1) 기준 저장소 확보 — 실패는 환경의 문제라 보류다 (PR 안에서 만들 수 없다)
        r = _git(["clone", "--depth", "1", "--quiet", authed_url(url, token), str(ref)], cwd=tmp)
        if r.returncode != 0:
            return finish(EXIT_ENVIRONMENT,
                          "미실행: 하네스 저장소에 접근할 수 없다 — %s (네트워크·토큰을 확인한다. 토큰은 출력하지 않는다)" % ENV_URL,
                          "        미실행은 통과가 아니다.")
        min_ver = parse_semver((ref / MIN_FILE).read_text(encoding="utf-8")) if (ref / MIN_FILE).is_file() else None
        if min_ver is None:
            return finish(EXIT_ENVIRONMENT,
                          "미실행: 기준 저장소 기본 브랜치에 %s 가 없거나 손상됐다 — 하네스 쪽 배선 문제다" % MIN_FILE)

        # 2) 버전 표식 — 기준판이 살아 있는데 대조 불가능한 상태는 PR 이 만들 수 있다: 결함이다
        marker = parse_marker((root / MARKER).read_text(encoding="utf-8")) if (root / MARKER).is_file() else None
        if marker is None:
            defect("표식", MARKER, "버전 표식이 없다 — 릴리스 설치본이 아니거나 표식이 제거됐다. install.sh 재설치로 복원한다")
            return finish(EXIT_FAILURE, "", "== 결과: 대조 0 / 결함 1 ==")
        ver = parse_semver(marker.get("version", ""))
        report["version"] = marker.get("version", "")
        if ver is None:
            defect("표식", MARKER, "version=%r 는 semver 가 아니다 — 표식이 손상됐다" % marker.get("version", ""))
            return finish(EXIT_FAILURE, "", "== 결과: 대조 0 / 결함 1 ==")
        if ver < min_ver:
            defect("구버전", MARKER, "설치본 %s < 최소 허용 %s — 다운그레이드는 미실행이 아니라 실패다 (스펙 0014 A11)"
                   % (marker["version"], ".".join(map(str, min_ver))))
            return finish(EXIT_FAILURE, "", "== 결과: 대조 0 / 결함 1 ==")

        # 3) 태그 체크아웃 — 릴리스가 아닌 버전 선언은 결함이다 (보류로 두면 우회로가 된다)
        tag = "v" + marker["version"]
        report["reference"] = tag
        r = _git(["fetch", "--depth", "1", "--quiet", "origin", "tag", tag], cwd=ref)
        if r.returncode != 0:
            defect("표식", MARKER, "선언한 버전의 태그 %s 가 기준 저장소에 없다 — 릴리스가 아닌 버전 선언이다" % tag)
            return finish(EXIT_FAILURE, "", "== 결과: 대조 0 / 결함 1 ==")
        _git(["-c", "advice.detachedHead=false", "checkout", "--quiet", "FETCH_HEAD"], cwd=ref)
        tag_rev = _git(["rev-parse", "--short", "FETCH_HEAD"], cwd=ref).stdout.strip()
        mark_rev = marker.get("rev", "")
        if not mark_rev or not (tag_rev.startswith(mark_rev) or mark_rev.startswith(tag_rev)):
            defect("표식", MARKER, "rev=%s 가 태그 %s 의 커밋(%s)이 아니다 — 릴리스 커밋에서 설치되지 않았다"
                   % (mark_rev or "(없음)", tag, tag_rev))

        # 4) 재설치 재현 — 그 태그 시점의 install 이 신선 설치본과 기준 manifest 를 만든다
        print("   기준 : %s (%s)" % (tag, tag_rev))
        fresh = tmp / "fresh"
        fresh.mkdir()
        env = os.environ.copy()
        env["HARNESS_NO_FLEET"] = "1"   # 재현 설치가 기준 저장소의 FLEET.md 를 건드리지 않게
        r = subprocess.run([sys.executable, str(ref / ".harness" / "main.py"), "install",
                            str(ref), str(fresh), "--stack=%s" % stack],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        if r.returncode != 0 or not (fresh / MANIFEST).is_file():
            return finish(EXIT_ENVIRONMENT,
                          "미실행: 기준판 재설치 재현이 실패했다 (%s 의 install, exit %d) — 하네스·Python 환경 문제다"
                          % (tag, r.returncode),
                          (r.stderr or r.stdout or "").strip()[-400:])

        # 5) 대조 — 기준 manifest(변환 후 해시·PRESERVE 제외)의 파일마다 대상 실물을 본다
        entries = parse_manifest((fresh / MANIFEST).read_text(encoding="utf-8"))
        for h, rel in entries:
            f = root / rel
            if not f.is_file():
                defect("삭제", rel, "기준판에 있는 하네스 소유 파일이 대상에 없다")
            elif sha1_of(f) != h:
                defect("변조", rel, "기준판 %s 와 내용이 다르다 — 로컬 수정이거나 무력화 시도다" % tag)
        report["checked"] = len(entries)

        print()
        print("== 결과: 대조 %d / 결함 %d ==" % (len(entries), len(defects)))
        if defects:
            print("설치본이 릴리스 %s 와 다르다 — 하네스 갱신(install.sh)으로 복원하거나, 의도한 변경이면 하네스 저장소에 제보한다 (harness-report — 면제 수단은 없다, 스펙 0014)." % tag)
            return finish(EXIT_FAILURE)
        print("설치본이 릴리스 %s 와 일치한다." % tag)
        return finish(EXIT_OK)
    finally:
        _rmtree(tmp)
