"""`harness doc-size-check` — 매 실행 읽히는 문서의 파일 크기와 행 길이를 상한과 대조해 경고한다 (ADR 0084).

사용법: doc-size-check [<대상>] [--files=<a.md,b.md>] [--json=<파일>]
  (기본)        아래 두 부류의 문서를 전부 본다. 판정은 물리 파일 단위이고 변경분이 아니라 파일 전체다
  --files       판정할 파일을 고른다 (쉼표 구분, 대상 루트 상대). 부류에 들지 않는 파일은 건너뛴다
  --json=<파일> 판정 결과를 JSON 으로 (판정기 공통 계약 — ADR 0011. 미실행(2)에는 쓰지 않는다)

종료 코드: 0 판정함(경고가 있어도 0) / 2 미실행(대상 디렉토리 없음·판정할 문서 없음).
  1 은 쓰지 않는다. 지금은 경고만 내고 막지 않으며, 래칫으로 올릴 때 1 을 쓴다 (ADR 0084 결정 2).

부류와 상한 (UTF-8 바이트. 행 길이에 줄끝 문자는 넣지 않는다):
  실행 문서     .claude/skills/*/SKILL.md · .claude/skills/*/references/*.md · .claude/agents/*.md · claude_docs/conventions/*.md · AGENTS.md
                파일 48KB(49,152 B) · 행 2KB(2,048 B)
  등록형 SSOT   claude_docs/glossary.md · contracts.md · project.md · context.md
                파일 256KB(262,144 B) · 행 2KB(2,048 B)

경고:
  F  파일이 부류의 파일 상한을 넘는다 — 실행 문서는 절 단위로 나누고, 등록형 SSOT 는 낡은 행을 보관하거나 나눈다
  L  행이 2KB 를 넘는다 — 행에는 요약과 스펙·ADR 링크만 두고 상세는 그 문서로 옮긴다
처리 방법은 `conventions/compliance.md` `## 문서 크기와 행 길이` 에 있다.

판정하지 않는 것: 문서 내용이 그 문서에 있어야 하는가, 나눈 자리가 맞는가는 docs-curator 와 리뷰어가 본다.
"""

import copy
import fnmatch
import json
import os
import re
import sys
from pathlib import Path

from core import gate_ledger
from core.fsutil import target_root
from core.errors import EXIT_ENVIRONMENT, EXIT_OK

NAME = "doc-size-check"
HELP = "매 실행 읽히는 문서의 크기 경고 — 실행 문서 48KB·등록형 SSOT 256KB·행 2KB (경고만, ADR 0084)"

KB = 1024
LINE_MAX = 2 * KB
# (부류, 파일 상한, 경로 패턴). 패턴의 `*` 는 경로 구분자를 넘지 않는다
CLASSES = (
    ("실행 문서", 48 * KB, (".claude/skills/*/SKILL.md", ".claude/skills/*/references/*.md", ".claude/agents/*.md",
                          "claude_docs/conventions/*.md", "AGENTS.md")),
    ("등록형 SSOT", 256 * KB, ("claude_docs/glossary.md", "claude_docs/contracts.md",
                             "claude_docs/project.md", "claude_docs/context.md")),
)
SHOW_LINES = 5   # 사람 출력에서 파일마다 보일 긴 행 번호 수. JSON 에는 전부 싣는다


def register(sub, common):
    p = sub.add_parser(NAME, help=HELP, parents=[copy.deepcopy(common)], conflict_handler="resolve")
    p.add_argument("target", nargs="?", default=None, help="대상 프로젝트 루트")
    p.add_argument("--files", metavar="목록", default="", help="판정할 파일 (쉼표 구분)")
    p.add_argument("--json", metavar="파일", default="", dest="json_out", help="판정 결과 JSON 출력 경로")
    return p


# ── 대상 ────────────────────────────────────────────────────────────────

def classify(rel):
    """(부류, 파일 상한) 또는 None."""
    parts = rel.split("/")
    for label, limit, patterns in CLASSES:
        for pat in patterns:
            pp = pat.split("/")
            if len(pp) == len(parts) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(parts, pp)):
                return label, limit
    return None


def discover(root):
    found = set()
    for _, _, patterns in CLASSES:
        for pat in patterns:
            found.update(p.relative_to(root).as_posix() for p in root.glob(pat) if p.is_file())
    return sorted(found)


# ── 판정 ────────────────────────────────────────────────────────────────

def measure(data):
    """(파일 바이트, [(줄 번호, 행 바이트)] — 상한을 넘는 행만)."""
    long_lines = []
    for no, line in enumerate(data.split(b"\n"), 1):
        n = len(line.rstrip(b"\r"))
        if n > LINE_MAX:
            long_lines.append((no, n))
    return len(data), long_lines


def judge(rel, data, label, limit):
    """(파일 바이트, [(부호, 줄, 바이트, 메시지)]) — 경고만이다."""
    size, long_lines = measure(data)
    notes = []
    if size > limit:
        notes.append(("F", 0, size, "파일 %s B > %s 상한 %s B (%dKB) — 절 단위로 나누거나 낡은 내용을 보관한다"
                      % (format(size, ","), label, format(limit, ","), limit // KB)))
    for no, n in long_lines:
        notes.append(("L", no, n, "행 %s B > %s B (2KB) — 요약과 스펙·ADR 링크만 남기고 상세는 그 문서로 옮긴다"
                      % (format(n, ","), format(LINE_MAX, ","))))
    return size, notes


# ── 보고 ────────────────────────────────────────────────────────────────

def write_json(path, target, checks, npass, nnote, code):
    gate_ledger.counts(npass, 0)
    if not path:
        return
    out = {"tool": NAME, "target": target, "pass": npass, "fail": 0, "note": nnote,
           "checks": [{"section": s, "status": st, "name": n, "detail": d} for s, st, n, d in checks],
           "exit": code}
    Path(path).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print()
    print("  보고  %s (--json)" % path)


# ── 본체 ────────────────────────────────────────────────────────────────

def gate(args):
    """게이트 장부 선언 (ADR h0140). 판정이면 (노드 id, 대상 경로), 판정하지 않는 호출이면 None."""
    return "doc-size-check", target_root(args)


def run(args):
    cwd = Path.cwd()
    json_out = args.json_out or ""
    if json_out and not re.match(r"^(/|[A-Za-z]:[/\\])", json_out):
        json_out = str(cwd / json_out)
    try:
        os.chdir(target_root(args))
    except OSError:
        print("미실행: 대상 디렉토리 없음 — %s" % target_root(args), file=sys.stderr)
        return EXIT_ENVIRONMENT
    root = Path.cwd()
    picked = [f.strip().replace("\\", "/") for f in (args.files or "").split(",") if f.strip()]
    files = [f for f in (picked or discover(root)) if classify(f) and (root / f).is_file()]
    if not files:
        print("미실행: 판정할 문서가 없다 — 실행 문서(SKILL.md·references·에이전트·conventions·AGENTS.md)도 "
              "등록형 SSOT(glossary·contracts·project·context)도 찾지 못했다")
        return EXIT_ENVIRONMENT

    counts = {label: sum(1 for f in files if classify(f)[0] == label) for label, _, _ in CLASSES}
    print("== 문서 크기 판정: 문서 %d개 (%s) ==" % (len(files), " · ".join("%s %d" % kv for kv in counts.items())))
    print()
    checks, npass, nnote = [], 0, 0
    for rel in files:
        label, limit = classify(rel)
        size, notes = judge(rel, (root / rel).read_bytes(), label, limit)
        if not notes:
            npass += 1
            checks.append((rel, "pass", rel, "%s B" % format(size, ",")))
            continue
        lines = [x for x in notes if x[0] == "L"]
        for code, line, _, msg in notes:
            where = "%s:%d" % (rel, line) if line else rel
            nnote += 1
            checks.append((rel, "note", where, "%s %s" % (code, msg)))
            if code == "F":
                print("  WARN  %s — F %s" % (rel, msg))
        if lines:
            longest = max(lines, key=lambda x: x[2])
            shown = ", ".join(str(x[1]) for x in lines[:SHOW_LINES]) + (" …" if len(lines) > SHOW_LINES else "")
            print("  WARN  %s — L 2KB 넘는 행 %d개 (최장 :%d %s B) — 줄 %s"
                  % (rel, len(lines), longest[1], format(longest[2], ","), shown))

    print()
    print("== 결과: 통과 %d / 경고 %d (경고만 낸다 — 종료 코드 0) ==" % (npass, nnote))
    if nnote:
        print("처리 방법: claude_docs/conventions/compliance.md `## 문서 크기와 행 길이` (ADR 0084)")
    write_json(json_out, str(root), checks, npass, nnote, EXIT_OK)
    return EXIT_OK
