"""`harness update` — 대상 설치본이 스스로 하네스를 갱신한다 (스펙 0017 · ADR 0045).

사용법: update [<대상>] [--rev=<태그|커밋>] [--stack=backend|frontend|mobile|planning]
               [--dry-run] [--no-verify] [--json=<파일>]

갱신 수단이 `install <하네스-저장소> <대상>` 하나뿐이면, 갱신하는 사람이 하네스 클론의
위치를 기억하고 그 클론에서 fetch·checkout 을 하고 대상마다 --stack 을 맞춰야 한다.
이 커맨드는 그 셋을 대상 쪽 설정(`harness.yaml` 의 `source` 절)에서 읽어 없앤다.
복사 자체는 **소스 저장소의 install 을 그대로 호출한다** — 규칙을 두 벌로 만들지 않는다.

소스 두 갈래 (`harness.yaml` 의 `source:`):
  path  로컬 클론. **git 상태를 건드리지 않는다** — fetch·checkout 없이 체크아웃된
        그대로를 복사 원본으로 쓴다. 사용자가 그 저장소에서 작업 중일 수 있기 때문이다.
        최신 릴리스 태그가 아니면 알리기만 한다 (스펙 0017 요청자 확정).
  url   git URL. 공용 캐시에 클론해 fetch 하고, 기본은 최신 릴리스 태그 `v*` 를
        체크아웃한다 (`--rev` 로 지정 가능). 태그가 기본인 이유는 integrity-check 가
        기준판 태그 `v{version}` 을 집을 수 있는 유일한 지점이기 때문이다 (ADR 0041).

종료 코드: 0 갱신 완료 / 1 거부·실패 / 2 미실행(소스 미등록·git 부재·접근 실패)

하지 않는 것: 대상의 git 에 쓰지 않는다 (커밋·브랜치는 사람이다 — ADR 0004).
              하네스 저장소의 `FLEET.md` 에 기록하지 않는다 (스펙 0017 요청자 확정 —
              경로 모드에서 사용자 클론의 추적 파일을 고치지 않기 위해서다).
"""

import copy
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from core import deploy
from core.errors import EXIT_ENVIRONMENT, EXIT_FAILURE, EXIT_OK
from core.project import manifest_stack
from core.workspace import Workspace

NAME = "update"
HELP = "하네스를 최신 릴리스로 갱신한다 — 대상 설치본에서 실행 (스펙 0017)"

MANIFEST = ".harness-manifest"
DEFAULT_CACHE = Path.home() / ".cache" / "du-nbiz-harness"
_TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


def register(sub, common):
    # 공통 부모의 --json(store_true)을 `--json=<파일>` 로 넓힌다 (integrity-check 와 같은 방식)
    p = sub.add_parser(NAME, help=HELP, parents=[copy.deepcopy(common)], conflict_handler="resolve")
    p.add_argument("target", nargs="?", help="대상 프로젝트 (기본: 현재 위치에서 탐색)")
    p.add_argument("--rev", default="", help="가져올 태그·커밋 (기본: 최신 릴리스 태그 v*) — url 소스에서만")
    p.add_argument("--stack", default="",
                   help=" | ".join(deploy.STACKS) + " (기본: 직전 .harness-manifest 의 stack → harness.yaml 의 project.stack)")
    p.add_argument("--dry-run", action="store_true", dest="dry_run", help="계획만 출력하고 아무것도 쓰지 않는다")
    p.add_argument("--no-verify", action="store_true", dest="no_verify",
                   help="갱신 뒤 verify·integrity-check 를 돌리지 않는다")
    p.add_argument("--json", metavar="파일", default="", dest="json_out", help="결과 JSON 출력 경로")
    return p


# ── 재료 (테스트가 이걸 본다) ────────────────────────────────────────────

def latest_release_tag(tags):
    """`v{semver}` 중 가장 높은 것. 하나도 없으면 None — 정렬은 문자열이 아니라 숫자 셋이다
    (문자열 정렬은 v1.10.0 을 v1.9.0 보다 낮게 본다)."""
    found = []
    for t in tags:
        m = _TAG_RE.match(t.strip())
        if m:
            found.append(((int(m.group(1)), int(m.group(2)), int(m.group(3))), t.strip()))
    if not found:
        return None
    return max(found)[1]


def cache_slug(url):
    """URL → 캐시 디렉토리 이름. 경로 구분자와 자격 정보를 지운다."""
    s = url.rstrip("/")
    s = s.split("@")[-1]                      # 토큰·사용자 제거 (캐시 경로에 자격을 남기지 않는다)
    s = re.sub(r"\.git$", "", s)
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-")
    return s or "harness"


def resolve_source(cfg, root):
    """설정의 `source` 절 → (종류, 값). 종류는 'path' | 'url' | '' (미등록).

    path 가 있으면 그것이 이긴다 — 로컬에 클론이 있는데 네트워크를 타지 않는다.
    """
    path = str(cfg.get("source.path") or "").strip()
    url = str(cfg.get("source.url") or "").strip()
    if path:
        p = Path(os.path.expanduser(path))
        if not p.is_absolute():
            p = root / p
        return "path", p.resolve()
    if url:
        return "url", url
    return "", ""


def is_harness_source(p):
    """복사 원본으로 쓸 수 있는 하네스 저장소인가 — claude_docs 와 엔진이 함께 있어야 한다."""
    return (Path(p) / "claude_docs").is_dir() and (Path(p) / ".harness" / "main.py").is_file()


def parse_manifest_paths(text):
    """`.harness-manifest` 의 (해시, 경로) — install.py·integrity_check.py 와 같은 판독."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) == 2:
            out.append((parts[0], parts[1]))
    return out


def _git(args, cwd=None):
    e = os.environ.copy()
    e["GIT_TERMINAL_PROMPT"] = "0"   # 자격 프롬프트로 멎지 않게 — 실패는 실패로 받는다
    return subprocess.run(["git"] + args, cwd=str(cwd) if cwd else None, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", env=e)


def _engine(src, sub_args, extra_env=None):
    """소스 저장소의 엔진으로 커맨드를 돈다 — 대상 사본이 아니라 **갱신본의 로직**이 판정한다."""
    env = os.environ.copy()
    env["HARNESS_NO_FLEET"] = "1"    # FLEET.md 에 기록하지 않는다 (스펙 0017)
    if extra_env:
        env.update(extra_env)
    return subprocess.run([sys.executable, str(Path(src) / ".harness" / "main.py")] + sub_args,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)


def sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


# ── 갱신 요약 ───────────────────────────────────────────────────────────

VERSION_MARKER = ".harness-version"
SUMMARY_DIR = "harness-update"


def read_marker(root):
    """대상의 `.harness-version` → {version, rev, date}. 없으면 빈 값.

    **install 이 이 파일을 덮으므로 갱신 전에 읽어야 한다** — 이전 시점은 그 뒤로 사라진다.
    """
    out = {"version": "", "rev": "", "date": ""}
    p = Path(root) / VERSION_MARKER
    if not p.is_file():
        return out
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() in out:
            out[k.strip()] = v.strip()
    return out


def scan_install_output(text):
    """install 출력 → 사람이 읽어야 할 것만 센다. 출력 문구가 SSOT 다 (install.py).

    로컬 수정과 고아 제거는 **건수만 세지 않고 경로를 그대로 들고 온다** — 요약이
    경고를 지우면 요약하지 않느니만 못하다.
    """
    counts = {"복사": 0, "보존": 0, "제거": 0}
    modified, removed, kept = [], [], []
    in_modified = False
    for line in text.splitlines():
        s = line.strip()
        for key in counts:
            if s.startswith(key + "  ") or s.startswith(key + " "):
                counts[key] += 1
                break
        if s.startswith("제거  "):
            removed.append(s[4:].strip())
        if "수정돼 있었다" in s:
            in_modified = True
            continue
        if in_modified:
            if s and not s.startswith(("수정본 백업", "공통 규칙 변경", "기록", "등록", "복사", "보존")):
                modified.append(s)
            else:
                in_modified = False
        if "남겨둔" in s:
            kept.append(s)
    return {"counts": counts, "modified": modified, "removed": removed, "kept": kept}


def source_log(src, old_rev, new_rev, has_git, limit=40):
    """소스 클론에서 old..new 커밋 한 줄 목록. 못 구하면 빈 목록 — 지어내지 않는다."""
    if not (has_git and old_rev and new_rev and old_rev != new_rev):
        return []
    r = _git(["-C", str(src), "log", "--oneline", "--no-decorate",
              "-%d" % limit, "%s..%s" % (old_rev, new_rev)])
    if r.returncode != 0:
        return []
    return [l.strip() for l in r.stdout.splitlines() if l.strip()]


def render_summary(before, after, kind, value, stack, scan, log, verify, integrity, when):
    """요약 한 장(markdown). 대화창·터미널이 같은 것을 읽는다."""
    def ver(m):
        v, r = m.get("version") or "-", m.get("rev") or "-"
        return "%s (%s)" % (v, r)

    lines = ["# 하네스 갱신 요약 — %s" % when, "",
             "| 항목 | 값 |", "|---|---|",
             "| 이전 | %s |" % ver(before),
             "| 이후 | %s |" % ver(after),
             "| 소스 | %s (%s) |" % (value, kind),
             "| 스택 | %s |" % stack]
    c = scan["counts"]
    lines.append("| 파일 | 복사 %d · 보존 %d · 제거 %d |" % (c["복사"], c["보존"], c["제거"]))
    if verify is not None:
        lines.append("| verify | exit %d |" % verify)
    if integrity is not None:
        lines.append("| integrity-check | exit %d |" % integrity)
    lines.append("")

    if scan["modified"]:
        lines += ["## 덮인 로컬 수정 (%d)" % len(scan["modified"]), "",
                  "하네스 판으로 덮었고 수정본은 `_workspace/harness-local-backup/` 에 있다.",
                  "필요한 변경이면 하네스 저장소에 반영한다 — 대상 로컬 수정은 갱신마다 다시 덮인다.", ""]
        lines += ["- `%s`" % m for m in scan["modified"]] + [""]
    if scan["removed"]:
        lines += ["## 정리된 고아 파일 (%d)" % len(scan["removed"]), ""]
        lines += ["- `%s`" % m for m in scan["removed"]] + [""]
    if scan["kept"]:
        lines += ["## 지우지 않고 남긴 것", ""] + ["- %s" % m for m in scan["kept"]] + [""]

    lines += ["## 이 갱신에 담긴 커밋", ""]
    if log:
        lines += ["- %s" % l for l in log] + [""]
    else:
        lines += ["확인하지 못했다 — 이전 rev 를 모르거나 소스에서 로그를 읽지 못했다.", ""]

    lines += ["## 다음", "",
              "커밋은 사람이다 (ADR 0004). 변경분을 보고 하네스 파일만 담는다.", ""]
    return "\n".join(lines)


def write_summary(root, text, keep):
    """`_workspace/harness-update/<타임스탬프>.md` 로 남기고 최근 keep 개만 둔다."""
    d = Path(root) / "_workspace" / SUMMARY_DIR
    d.mkdir(parents=True, exist_ok=True)
    p = d / (_dt.datetime.now().strftime("%Y-%m-%d-%H%M%S") + ".md")
    p.write_text(text, encoding="utf-8", newline="\n")
    if keep and keep > 0:
        for old in sorted(d.glob("*.md"), reverse=True)[keep:]:
            old.unlink()
    return p


# ── 본 실행 ─────────────────────────────────────────────────────────────

def run(args):
    ws = Workspace.create(args.target or args.project)
    root = ws.root
    report = {"tool": NAME, "target": str(root), "source": "", "kind": "", "rev": "",
              "stack": "", "dry_run": bool(args.dry_run), "changed": None,
              "verify": None, "integrity": None, "exit": 0,
              "before": None, "after": None, "files": None,
              "overwritten": None, "orphans_removed": None, "summary": ""}

    def finish(code, *lines):
        for line in lines:
            if line:
                print(line)
        report["exit"] = code
        if args.json_out:
            out = Path(args.json_out)
            if out.parent and str(out.parent) not in ("", "."):
                out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return code

    print("== 하네스 갱신 ==")
    print("  대상 : %s" % root)

    # 1) 원본에서는 성립하지 않는다 — 갱신할 상류가 없다
    if ws.harness_repo:
        return finish(EXIT_FAILURE,
                      "거부: 여기는 하네스 저장소 자신이다 — 갱신할 상류가 없다.",
                      "  대상 프로젝트에서 실행한다 (설치는 `harness install <하네스> <대상>`).")

    # 2) 소스 결정
    kind, value = resolve_source(ws.config, root)
    if not kind:
        return finish(EXIT_ENVIRONMENT,
                      "미실행: 하네스 소스가 등록되지 않았다 — .harness/harness.yaml 에 다음을 적는다.",
                      "",
                      "  source:",
                      "    path: ../du-nbiz-ai-harness      # 로컬 클론 (있으면 이게 이긴다)",
                      "    url: \"\"                          # 또는 git URL (공용 캐시에 클론한다)",
                      "",
                      "  캐시 위치를 바꾸려면 source.cache 에 디렉토리를 적는다.")
    report["kind"] = kind

    has_git = bool(shutil.which("git"))

    # 3) 대상 작업 트리 — 더러우면 거부한다. 하네스 덮어쓰기가 팀의 미커밋 작업과 섞이면
    #    어느 변경이 갱신분인지 구분되지 않는다 (install 이 대상 파일을 커밋에 담지 않는 것과 같은 선).
    if not (root / ".git").exists():
        print("  주의 : 대상이 git 저장소가 아니다 — 갱신을 되돌릴 수단이 없다.")
    elif has_git:
        # -uall: 미추적 디렉토리를 "?? src/" 로 접지 않고 파일까지 편다 — 무엇이 걸렸는지 보여야 한다
        st = _git(["-C", str(root), "status", "--porcelain", "-uall"])
        dirty = [line for line in st.stdout.splitlines() if line.strip()]
        if dirty:
            return finish(EXIT_FAILURE,
                          "거부: 대상 작업 트리가 깨끗하지 않다 — 갱신분과 섞인다.",
                          "\n".join("    " + line for line in dirty[:20]),
                          ("    … 외 %d 건" % (len(dirty) - 20)) if len(dirty) > 20 else "",
                          "  커밋하거나 stash 한 뒤 다시 실행한다.")

    # 4) 소스 확보
    if kind == "path":
        src = Path(value)
        if not is_harness_source(src):
            return finish(EXIT_ENVIRONMENT,
                          "미실행: source.path 가 하네스 저장소가 아니다 — %s" % src,
                          "  claude_docs/ 와 .harness/main.py 가 있는 클론을 가리켜야 한다.")
        if args.rev:
            return finish(EXIT_FAILURE,
                          "거부: --rev 는 url 소스에서만 쓴다 — 경로 소스의 git 상태는 건드리지 않는다.",
                          "  그 클론에서 원하는 rev 를 직접 체크아웃하거나, source.url 로 갱신한다.")
        rev, tag_now = _describe(src, has_git)
        report["rev"] = tag_now or rev
        print("  소스 : %s (로컬 클론 — git 상태를 건드리지 않는다)" % src)
        print("  시점 : %s" % (tag_now or rev or "미상"))
        if has_git:
            # 태그 커밋이어도 작업 트리가 더러우면 복사되는 것은 태그가 아니라 그 작업분이다.
            # integrity-check 는 태그 실물과 대조하므로 그 차이가 갱신 직후 '변조' 로 나온다 (실측).
            src_dirty = [line for line in
                         _git(["-C", str(src), "status", "--porcelain", "-uno"]).stdout.splitlines()
                         if line.strip()]
            if src_dirty:
                print("  주의 : 소스 클론에 미커밋 변경 %d 건이 있다 — 복사되는 것은 태그가 아니라 "
                      "그 작업 트리다." % len(src_dirty))
        if has_git and not tag_now:
            latest = latest_release_tag(_git(["-C", str(src), "tag", "-l", "v*"]).stdout.splitlines())
            if latest:
                print("  주의 : 릴리스 태그 커밋이 아니다 (로컬 최신 태그 %s) — integrity-check 가 "
                      "기준판을 집지 못한다." % latest)
    else:
        if not has_git:
            return finish(EXIT_ENVIRONMENT, "미실행: git 이 없다 — url 소스는 clone·fetch 가 필요하다.")
        cache_root = str(ws.config.get("source.cache") or "").strip()
        base = Path(os.path.expanduser(cache_root)) if cache_root else DEFAULT_CACHE
        src = (base / cache_slug(value)).resolve()
        if (src / ".git").exists():
            print("  소스 : %s (캐시 클론 — fetch)" % src)
            r = _git(["-C", str(src), "fetch", "--tags", "--prune", "--quiet", "origin"])
            if r.returncode != 0:
                return finish(EXIT_ENVIRONMENT,
                              "미실행: fetch 실패 — %s" % (r.stderr or r.stdout).strip()[-300:])
        else:
            src.parent.mkdir(parents=True, exist_ok=True)
            print("  소스 : %s (캐시에 새로 clone)" % src)
            # --config 로 준 값은 클론된 .git/config 에 남아 이후 fetch·checkout 에도 적용된다.
            # Windows 기본값(LongPathsEnabled=0)에서 260자를 넘는 경로가 체크아웃되지 않는다 (이슈 #80).
            r = _git(["clone", "--quiet", "--config", "core.longpaths=true", value, str(src)])
            if r.returncode != 0:
                return finish(EXIT_ENVIRONMENT,
                              "미실행: clone 실패 — %s" % (r.stderr or r.stdout).strip()[-300:])
        rev = args.rev or latest_release_tag(_git(["-C", str(src), "tag", "-l", "v*"]).stdout.splitlines())
        if not rev:
            return finish(EXIT_ENVIRONMENT,
                          "미실행: 릴리스 태그(v*)가 하나도 없다 — --rev 로 시점을 지정한다.")
        # 이 수정 이전에 만들어진 캐시에는 clone 의 --config 가 없으므로 여기서도 준다 (이슈 #80)
        r = _git(["-C", str(src), "-c", "core.longpaths=true",
                  "-c", "advice.detachedHead=false", "checkout", "--quiet", rev])
        if r.returncode != 0:
            return finish(EXIT_ENVIRONMENT, "미실행: 체크아웃 실패 (%s) — %s"
                          % (rev, (r.stderr or r.stdout).strip()[-300:]))
        if not is_harness_source(src):
            return finish(EXIT_ENVIRONMENT, "미실행: 캐시 클론이 하네스 저장소가 아니다 — %s" % src)
        report["rev"] = rev
        print("  시점 : %s" % rev)
    report["source"] = str(src)

    # 5) 스택 — 사람이 매번 맞추던 자리를 설정 판정으로 대신한다.
    #    직전 manifest 헤더가 설정 판정보다 앞선다 — 지난번에 실제로 깐 스택이고, 설정 판정(auto)은
    #    package.json 과 settings.gradle 이 함께 있는 저장소에서 backend 로 기운다 (이슈 #149).
    #    명시한 --stack 이 그와 다르면 계획(--dry-run)도 틀린 스택으로 세므로 여기서 멈춘다.
    #    의도적 전환은 install 의 --switch-stack 몫이다 — 갱신 경로에 전환 수단을 두지 않는다.
    prev = manifest_stack(root)
    if args.stack and prev and args.stack.lower() != prev:
        return finish(EXIT_ENVIRONMENT,
                      "미실행: --stack=%s 이 직전 설치의 스택과 다르다 (.harness-manifest 헤더 stack=%s)."
                      % (args.stack, prev),
                      "  --stack 을 빼고 다시 실행하면 직전 스택을 따른다. 스택을 바꾸려면 하네스 저장소에서",
                      "  `harness install <하네스> <대상> --stack=%s --switch-stack` 으로 한다." % args.stack)
    stack = (args.stack or prev or ws.stack or "").lower()
    if stack not in deploy.STACKS:
        return finish(EXIT_ENVIRONMENT,
                      "미실행: 스택을 판정하지 못했다 (판정값: %s)" % (stack or "없음"),
                      "  harness.yaml 의 project.stack 에 %s 중 하나를 적거나 --stack 으로 준다." % "·".join(deploy.STACKS))
    report["stack"] = stack
    basis = ("--stack 명시" if args.stack else
             "직전 .harness-manifest" if prev else "harness.yaml project.stack")
    print("  스택 : %s (%s)" % (stack, basis))

    # 6) 계획 — 갱신본을 임시 디렉토리에 신선 설치해 **무엇이 바뀌는지 실물로** 센다.
    #    목록을 따로 계산하면 install 과 두 벌이 되고 한쪽이 낡는다.
    if args.dry_run:
        changed, added, err = _plan(src, stack, root)
        if err:
            return finish(EXIT_ENVIRONMENT, "미실행: 계획 산출 실패 — %s" % err)
        report["changed"] = {"modified": len(changed), "added": len(added)}
        print()
        print("계획 (--dry-run — 아무것도 쓰지 않았다):")
        print("  내용이 달라지는 하네스 소유 파일: %d" % len(changed))
        print("  새로 생기는 파일: %d" % len(added))
        for rel in (changed + added)[:20]:
            print("    %s" % rel)
        if len(changed) + len(added) > 20:
            print("    … 외 %d 건" % (len(changed) + len(added) - 20))
        print()
        print("실제로 갱신하려면 --dry-run 없이 다시 실행한다.")
        return finish(EXIT_OK)

    # 7) 복사 — 소스의 install 을 그대로 호출한다.
    #    **이전 시점은 install 이 .harness-version 을 덮기 전에 읽어 둔다** (그 뒤로는 사라진다).
    before = read_marker(root)
    print()
    r = _engine(src, ["install", str(src), str(root), "--stack=%s" % stack])
    print((r.stdout or "").rstrip())
    if r.returncode == EXIT_ENVIRONMENT:
        return finish(EXIT_ENVIRONMENT, "미실행: install 이 멈췄다 (exit 2) — 대상은 바뀌지 않았다",
                      (r.stderr or "").strip()[-400:])
    if r.returncode != 0:
        return finish(EXIT_FAILURE, "갱신 실패: install exit %d" % r.returncode,
                      (r.stderr or "").strip()[-400:])
    after = read_marker(root)
    scan = scan_install_output(r.stdout or "")
    report["before"] = before
    report["after"] = after
    report["files"] = scan["counts"]
    report["overwritten"] = scan["modified"]
    report["orphans_removed"] = scan["removed"]

    # 8) 검증 — 갱신본의 판정기로 돈다
    rc = EXIT_OK
    if not args.no_verify:
        print()
        print("== 검증 ==")
        v = _engine(src, ["verify", str(root), "--source", str(src)])
        report["verify"] = v.returncode
        print((v.stdout or "").rstrip())
        if v.returncode != EXIT_OK:
            rc = EXIT_FAILURE
        url_for_integrity = value if kind == "url" else str(src)
        i = _engine(src, ["integrity-check", str(root)], {"HARNESS_REPO_URL": url_for_integrity})
        report["integrity"] = i.returncode
        print((i.stdout or "").rstrip())
        if i.returncode == EXIT_FAILURE:
            rc = EXIT_FAILURE
        elif i.returncode == EXIT_ENVIRONMENT:
            print("  (무결성 대조는 미실행이다 — 기준판을 확보하지 못했다. 통과로 세지 않는다)")

    # 9) 요약 — 긴 출력에서 사람이 읽어야 할 것만 한 장으로 남긴다.
    #    _workspace/ 는 커밋되지 않는 자리다 (install 이 대상 .gitignore 에 넣는다).
    log = source_log(src, before.get("rev"), after.get("rev"), has_git)
    when = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    text = render_summary(before, after, kind, value, stack, scan, log,
                          report["verify"], report["integrity"], when)
    keep = int(ws.config.get("update.keep", 10) or 0)
    try:
        path = write_summary(root, text, keep)
        report["summary"] = str(path)
    except OSError as e:
        path = None
        print("  주의 : 갱신 요약을 남기지 못했다 — %s" % e)

    print()
    print("== 갱신 요약 ==")
    print("  버전 : %s (%s) → %s (%s)"
          % (before.get("version") or "-", before.get("rev") or "-",
             after.get("version") or "-", after.get("rev") or "-"))
    c = scan["counts"]
    print("  파일 : 복사 %d · 보존 %d · 제거 %d" % (c["복사"], c["보존"], c["제거"]))
    if scan["modified"]:
        print("  경고 : 로컬 수정 %d 건을 덮었다 — _workspace/harness-local-backup/ 에 백업" % len(scan["modified"]))
    if log:
        print("  커밋 : %d 건" % len(log))
    if path:
        print("  상세 : %s" % path)

    print()
    if rc == EXIT_OK:
        print("갱신 완료. 변경분을 확인하고 커밋하는 것은 사람이다 (ADR 0004).")
    else:
        print("갱신은 됐으나 검증에서 확인 필요 항목이 나왔다 — 위 출력을 보고 처리한다.")
    return finish(rc)


def _describe(src, has_git):
    """(짧은 rev, HEAD 가 가리키는 릴리스 태그 또는 None)."""
    if not has_git or not (Path(src) / ".git").exists():
        return "", None
    rev = _git(["-C", str(src), "rev-parse", "--short", "HEAD"]).stdout.strip()
    tags = _git(["-C", str(src), "tag", "--points-at", "HEAD"]).stdout.split()
    return rev, latest_release_tag(tags)


def _plan(src, stack, root):
    """신선 설치본과 대상 실물을 대조해 (바뀌는 파일, 새로 생기는 파일, 오류) 를 낸다."""
    tmp = Path(tempfile.mkdtemp(prefix="harness-update-plan-"))
    try:
        fresh = tmp / "fresh"
        fresh.mkdir()
        r = _engine(src, ["install", str(src), str(fresh), "--stack=%s" % stack])
        if r.returncode != 0 or not (fresh / MANIFEST).is_file():
            return [], [], (r.stderr or r.stdout or "").strip()[-300:]
        changed, added = [], []
        for h, rel in parse_manifest_paths((fresh / MANIFEST).read_text(encoding="utf-8")):
            cur = root / rel
            if not cur.is_file():
                added.append(rel)
            elif sha1_of(cur) != h:
                changed.append(rel)
        return changed, added, ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
