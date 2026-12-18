"""`harness link-dev` — 기획 저장소에 개발 저장소를 읽기 전용으로 등록한다 (스펙 0090 §2.1 · ADR 0088).

사용법: link-dev <기획 저장소> <개발 저장소> [--name=<이름>]
        link-dev <기획 저장소> --remove=<이름>
        link-dev <기획 저장소> --new-system

등록은 기획 저장소 `claude_docs/project.md` 의 `## 개발 저장소` 절 표(이름·경로·스택) 한 행이다.
같은 이름으로 다시 등록하면 그 행을 바꾼다. 개발 저장소의 파일은 읽기만 하고 쓰지 않는다.
경로는 받은 그대로 적는다 — 상대 경로면 기획 저장소 루트 기준이다. 절대 경로는 머신마다 달라 경고한다.

`--new-system` 은 개발 저장소가 아직 없는 신규 시스템이라는 선언 줄을 같은 절에 쓴다 (스펙 0091 · ADR 0089).
등록이 하나라도 있으면 선언하지 않고, 선언된 저장소에 개발 저장소를 등록하면 선언 줄을 지운다.

종료 코드: 0 등록·삭제 / 1 지울 이름이 없음 / 2 미실행(경로 없음, 대상이 기획 설치본이 아님,
           개발 저장소가 기획 설치본, project.md 없음, 표를 깨는 글자, 등록이 있는데 신규 시스템 선언)
"""

import copy
import re
from pathlib import Path

from core.errors import EXIT_ENVIRONMENT, EXIT_FAILURE, EXIT_OK
from core.project import detect_stack, installed_stack, manifest_stack

NAME = "link-dev"
HELP = "기획 저장소에 개발 저장소(이름·경로·스택)를 읽기 전용으로 등록한다 (ADR 0088)"

PROJECT_MD = "claude_docs/project.md"
SECTION = "## 개발 저장소"
COLUMNS = ["이름", "경로", "스택"]
UNKNOWN = "미확인"
NEW_SYSTEM = "신규 시스템: 예"
INTRO = ("`/link-dev` 가 쓴다. 기획 저장소가 읽기만 하는 개발 저장소다. 상대 경로는 이 저장소 루트 기준이다.\n"
         "feasibility-reviewer 가 사전 검토·기술 검토의 근거를 여기 적힌 저장소에서 찾는다.")


def register(sub, common):
    p = sub.add_parser(NAME, help=HELP, parents=[copy.deepcopy(common)], conflict_handler="resolve")
    p.add_argument("target", help="기획 저장소 루트")
    p.add_argument("dev", nargs="?", default="", help="개발 저장소 경로 (상대 경로 권장)")
    p.add_argument("--name", default="", help="등록 이름 — 생략하면 개발 저장소 디렉토리 이름")
    p.add_argument("--remove", metavar="이름", default="", help="그 이름의 등록을 지운다")
    p.add_argument("--new-system", action="store_true",
                   help="개발 저장소가 아직 없는 신규 시스템이라고 선언한다 (ADR 0089)")
    return p


def is_planning(root):
    return manifest_stack(root) == "planning" or installed_stack(root) == "planning"


def dev_stack(root):
    """개발 저장소의 스택 — 직전 설치의 manifest, 없으면 코드베이스 판정, 둘 다 아니면 미확인."""
    st = manifest_stack(root)
    if st in ("backend", "frontend"):
        return st
    st = detect_stack(root)
    return st if st in ("backend", "frontend") else UNKNOWN


FENCE = re.compile(r"^\s*(```|~~~)")
SEP_ROW = re.compile(r"^\|[\s|:-]*\|?$")


def _cells(line):
    return [x.strip() for x in line.strip().strip("|").split("|")]


def _layout(lines):
    """(절 시작, 절 끝, 표 시작, 표 끝) — 줄 번호. 없으면 None.

    코드 블록 안의 제목·표는 보지 않는다. 절은 다음 `#`·`##` 제목에서 끝난다. 표는 절 안에서 머리 행이
    `| 이름 | 경로 | 스택 |` 인 첫 표이고, 바꾸는 것은 그 표뿐이다. 절 안의 다른 문단·소절·표는 사람 것이라 그대로 둔다."""
    fence, start, end = False, None, len(lines)
    for i, l in enumerate(lines):
        if FENCE.match(l):
            fence = not fence
            continue
        if fence:
            continue
        if start is None and l.strip() == SECTION:
            start = i
        elif start is not None and re.match(r"^#{1,2} ", l):
            end = i
            break
    if start is None:
        return None, None, None, None
    fence, t0, t1 = False, None, None
    for i in range(start + 1, end):
        if FENCE.match(lines[i]):
            fence = not fence
            continue
        if fence:
            continue
        s = lines[i].strip()
        if t0 is None and s.startswith("|") and _cells(s) == COLUMNS:
            t0 = t1 = i + 1
            continue
        if t0 is not None:
            if s.startswith("|"):
                t1 = i + 1
            else:
                break
    return start, end, t0, t1


def parse(text):
    """(줄 목록, 등록 행 [[이름, 경로, 스택]] 또는 None, 배치). 절이나 등록 표가 없으면 행은 None 이다."""
    lines = text.split("\n")
    lay = _layout(lines)
    start, _, t0, t1 = lay
    if start is None or t0 is None:
        return lines, None, lay
    rows = [_cells(l) for l in lines[t0:t1] if not SEP_ROW.match(l.strip())]
    return lines, rows, lay


def marker_at(lines, lay):
    """선언 줄의 줄 번호 또는 None. 절 안에서 코드 블록 밖의 `신규 시스템: 예` 한 줄만 센다."""
    start, end, _, _ = lay
    if start is None:
        return None
    fence = False
    for i in range(start + 1, end):
        if FENCE.match(lines[i]):
            fence = not fence
        elif not fence and lines[i].strip() == NEW_SYSTEM:
            return i
    return None


def declared_new_system(root):
    """기획 저장소가 신규 시스템을 선언했는가 — plan-docs-check 의 D7 이 읽는다."""
    pm = Path(root) / PROJECT_MD
    if not pm.is_file():
        return False
    lines = pm.read_text(encoding="utf-8-sig").replace("\r\n", "\n").split("\n")
    return marker_at(lines, _layout(lines)) is not None


def with_marker(lines, on):
    """선언 줄을 더하거나 지운 줄 목록. 더할 때는 등록 표 바로 위에 둔다."""
    lay = _layout(lines)
    at = marker_at(lines, lay)
    if not on:
        if at is None:
            return lines
        # 뒤따르는 빈 줄까지 지워야 다시 선언·등록을 반복해도 빈 줄이 쌓이지 않는다
        drop = 2 if at + 1 < len(lines) and not lines[at + 1].strip() else 1
        return lines[:at] + lines[at + drop:]
    if at is not None:
        return lines
    t0 = lay[2]  # rebuild 를 거친 줄 목록이라 등록 표가 반드시 있다
    return lines[:t0 - 1] + [NEW_SYSTEM, ""] + lines[t0 - 1:]


def table(rows):
    return ["| " + " | ".join(COLUMNS) + " |", "|---|---|---|"] + ["| %s |" % " | ".join(r) for r in rows]


def rebuild(lines, rows, lay):
    """등록 표만 바꾼 줄 목록. 절이 없으면 파일 끝에, 절은 있고 표가 없으면 절 끝에 표를 더한다."""
    start, end, t0, t1 = lay
    if start is None:
        while lines and not lines[-1].strip():
            lines = lines[:-1]
        return lines + ["", SECTION, "", INTRO, ""] + table(rows) + [""]
    if t0 is None:
        cut = end
        while cut > start + 1 and not lines[cut - 1].strip():
            cut -= 1
        return lines[:cut] + [""] + table(rows) + [""] + lines[end:]
    return lines[:t0 - 1] + table(rows) + lines[t1:]


def run(args):
    root = Path(args.target).resolve()

    def skip(reason):
        print("미실행: %s" % reason)
        return EXIT_ENVIRONMENT

    if not root.is_dir():
        return skip("기획 저장소 디렉토리가 없다 — %s" % args.target)
    if not is_planning(root):
        return skip("%s 는 planning 스택 설치본이 아니다 — 개발 저장소 등록은 기획 저장소에만 한다" % root)
    pm = root / PROJECT_MD
    if not pm.is_file():
        return skip("%s 가 없다 — harness install 로 기획 설치본을 갱신한다" % PROJECT_MD)
    data = pm.read_bytes()
    bom = data.startswith(b"\xef\xbb\xbf")
    raw = data.decode("utf-8-sig")
    nl = "\r\n" if "\r\n" in raw else "\n"
    lines, rows, lay = parse(raw.replace("\r\n", "\n"))
    rows = rows or []

    declared = marker_at(lines, lay) is not None

    def save(new_rows, new_system=None):
        out = rebuild(lines, new_rows, lay)
        if new_system is not None:
            out = with_marker(out, new_system)
        text = "\n".join(out).rstrip("\n") + "\n"
        pm.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.replace("\n", nl).encode("utf-8"))

    if args.new_system:
        if args.dev or args.remove:
            return skip("--new-system 은 개발 저장소 경로나 --remove 와 함께 주지 않는다")
        if rows:
            return skip("개발 저장소가 %d건 등록돼 있다 — 신규 시스템은 등록이 없을 때만 선언한다" % len(rows))
        if declared:
            print("유지  이미 신규 시스템으로 선언돼 있다")
            return EXIT_OK
        save(rows, new_system=True)
        print("선언  신규 시스템 — 기술 검토서는 개발 저장소 없이 코드 근거 없이 쓴다 (ADR 0089)")
        return EXIT_OK

    if args.remove:
        if args.dev:
            return skip("--remove 는 개발 저장소 경로와 함께 주지 않는다")
        kept = [r for r in rows if r and r[0] != args.remove]
        if len(kept) == len(rows):
            print("FAIL: `%s` 이름의 등록이 없다" % args.remove)
            return EXIT_FAILURE
        save(kept)
        print("삭제  %s (남은 등록 %d건)" % (args.remove, len(kept)))
        return EXIT_OK

    if not args.dev:
        return skip("개발 저장소 경로를 준다 (link-dev <기획 저장소> <개발 저장소>)")
    given = args.dev
    dev = Path(given) if Path(given).is_absolute() else root / given
    if not dev.is_dir():
        return skip("개발 저장소 경로가 없다 — %s (상대 경로는 기획 저장소 루트 기준이다)" % given)
    dev = dev.resolve()
    if dev == root or dev in root.parents or root in dev.parents:
        return skip("개발 저장소가 기획 저장소 자신이거나, 기획 저장소를 품거나, 그 안에 있다 — %s" % given)
    if is_planning(dev):
        return skip("%s 는 planning 설치본이다 — 개발 저장소(backend·frontend)만 등록한다" % given)
    name = args.name or dev.name
    shown = given.replace("\\", "/")
    for label, v in (("이름", name), ("경로", shown)):
        if "|" in v or "\n" in v or "`" in v or not v.strip():
            return skip("%s `%s` 에 표를 깨는 글자(|, `, 줄바꿈)가 있거나 비었다" % (label, v))
    stack = dev_stack(dev)
    row = [name, shown, stack]
    replaced = any(r and r[0] == name for r in rows)
    rows = [row if (r and r[0] == name) else r for r in rows] if replaced else rows + [row]
    save(rows, new_system=False if declared else None)
    print("%s  %s → %s (%s)" % ("갱신" if replaced else "등록", name, shown, stack))
    if declared:
        print("  안내  신규 시스템 선언을 지웠다 — 신규 기준으로 쓴 기술 검토서는 이 저장소의 코드로 다시 검토한다")
    if Path(given).is_absolute():
        print("  경고  절대 경로다 — 다른 머신에서는 깨진다. 기획 저장소 루트 기준 상대 경로를 권한다")
    if stack == UNKNOWN:
        print("  주의  스택을 판정하지 못했다 — .harness-manifest·settings.gradle·package.json 이 없다")
    return EXIT_OK
