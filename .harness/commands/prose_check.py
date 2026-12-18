"""`harness prose-check` — 이번 변경이 고친 Markdown 의 **바뀐 문단**을 문장 규약으로 판정한다 (ADR 0077).

사용법: prose-check [<대상>] [--base=<ref>|--all] [--files=<a.md,b.md>] [--preserve] [--json=<파일>]
  (기본)        작업 트리를 HEAD 와 대조한다 — 미커밋 변경 + 새 파일의 바뀐 문단만 판정
  --base=<ref>  <ref> 와의 merge-base 판본과 대조한다 (CI 클린 체크아웃용 — 커밋된 변경 + 미커밋)
  --all         대상 문서 전체를 판정한다 — 래칫 없이 정리 대상을 세는 용도다. 게이트로 쓰지 않는다
  --files       판정할 파일을 고른다 (쉼표 구분). 기준 판본은 위와 같다. 지정한 파일은 경로 범위 밖(_workspace/ 등)이어도
                판정하고, git 에 판본이 없으면 전체 문단을 본다 (스펙 0151)
  --preserve    가독성만 고친 편집용 — 고치기 전 판본과 보존 대상(아래 P)을 함께 대조한다
  --json=<파일> 판정 결과를 JSON 으로 (판정기 공통 계약 — ADR 0011. 미실행(2)에는 쓰지 않는다)

종료 코드: 0 판정 통과 / 1 결함 / 2 미실행(git 기준 판본을 못 구함·판정할 문서 없음)

대상: `conventions/prose.md` `## 적용 대상` 의 문서다. 경로가 claude_docs/·.claude/·.cursor/·harness_docs/·
.harness/·benchmarks/·docs/planning/ 아래이거나 저장소 최상위에 있는 Markdown 이고, EXCLUDE 는 뺀다.
판정 단위는 산문 문단과 목록 항목이다. frontmatter·코드 블록·HTML 주석·제목·표는 보지 않는다.

FAIL (형태가 결정 가능하다):
  D  한 문장에 엠대시(—)가 둘 이상이다 — prose.md "한 문장에 두 번 이상 쓰고 있으면 문장을 나눈다"
  P  (--preserve) frontmatter·코드 블록·제목·백틱 코드·링크 대상·숫자·표 모양·HTML 주석 중 하나가 고치기 전과 다르다
경고:
  B  prose.md `### 피하는 표현` 표의 표현이 나온다. 백틱·큰따옴표 안의 인용은 보지 않는다
  M  엠대시를 한 번 쓴 문장이 있다 — 관계를 접속사로 풀 수 있는지 본다 (파일마다 한 줄로 센다)
  S  (--preserve) 강도 표현(반드시·않는다·금지 등)의 수가 고치기 전과 다르다 — 뜻이 같은지 사람이 본다

판정하지 않는 것: 문장이 읽기 쉬운가, 주체·조건이 분명한가, 용어 설명이 필요한가는 사람과 에이전트가
prose.md `## 작성 절차와 검사` 3번으로 검토한다. 이 검사의 통과는 그 검토를 대신하지 않는다.
"""

import copy
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from core import gate_ledger
from core.fsutil import target_root
from core.errors import EXIT_ENVIRONMENT, EXIT_FAILURE, EXIT_OK

NAME = "prose-check"
HELP = "Markdown 바뀐 문단의 문장 판정 — 엠대시 둘 이상·피하는 표현, --preserve 는 보존 대상 대조 (ADR 0077)"

PROSE_DOC = "claude_docs/conventions/prose.md"
# docs/planning/ — 기획 설치본의 기획 문서 (ADR 0086 결정 5). 백엔드·프론트 저장소에는 없어 판정이 바뀌지 않는다
SCOPE_DIRS = ("claude_docs/", ".claude/", ".cursor/", "harness_docs/", ".harness/", "benchmarks/", "docs/planning/")
EXCLUDE = ("CHANGELOG.md", "CLAUDE.history.md", "FLEET.md", "claude_docs/glossary.md",
           ".claude/skills/harness-install/templates/glossary.md",
           ".claude/skills/new-backend-project/templates/glossary-md/scaffold-rows.md")
EXCLUDE_DIRS = ("node_modules/", "_workspace/", "build/", "dist/", ".git/", ".serena/")
# 쌓이는 기록 — 자기 개선 루프 정제본은 실험 중 에이전트가 쓴 보고서 원문이라 문장을 고치면 기록이 바뀐다(ADR 0091)
RECORD_DIRS = ("benchmarks/self-improve-export/",)
# 피하는 표현의 정의·사례를 적은 문서 — 표현이 나오는 것이 본문이다
BAN_EXEMPT = (PROSE_DOC, "harness_docs/07-GLOSSARY.md", ".claude/rules/markdown.md")

FENCE = re.compile(r"^\s*(```|~~~)")
HEADING = re.compile(r"^#{1,6}\s")
LIST = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
CODE = re.compile(r"`+[^`]*`+")
QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|「[^」]*」")
SENT_END = re.compile(r"(?<=[.?!])[*_)\]\"'”’]*\s+")
LINK = re.compile(r"\]\(([^)\s]+)")
NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,:]\d+)*")
STRENGTH = ("반드시", "않는다", "않고", "금지", "필수", "말라", "안 된다", "하지 마", "아니다")
EMDASH = "—"
HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)


def register(sub, common):
    p = sub.add_parser(NAME, help=HELP, parents=[copy.deepcopy(common)], conflict_handler="resolve")
    p.add_argument("target", nargs="?", default=None, help="대상 프로젝트 루트")
    p.add_argument("--base", metavar="ref", default="", help="변경 기준 — merge-base 판본과 대조 (CI 용)")
    p.add_argument("--all", action="store_true", dest="all_files", help="대상 문서 전체 판정 (래칫 없음)")
    p.add_argument("--files", metavar="목록", default="", help="판정할 파일 (쉼표 구분)")
    p.add_argument("--preserve", action="store_true", help="가독성만 고친 편집 — 보존 대상도 대조")
    p.add_argument("--json", metavar="파일", default="", dest="json_out", help="판정 결과 JSON 출력 경로")
    return p


# ── 대상 ────────────────────────────────────────────────────────────────

def in_scope(rel):
    if not rel.endswith(".md") or rel in EXCLUDE:
        return False
    if any(("/" + d) in ("/" + rel) for d in EXCLUDE_DIRS) or rel.startswith(RECORD_DIRS):
        return False
    return "/" not in rel or rel.startswith(SCOPE_DIRS)


def _picked_ok(rel):
    """--files 로 지정한 파일 — 경로 범위(SCOPE_DIRS·EXCLUDE_DIRS)를 묻지 않는다 (스펙 0151).

    `_workspace/` 의 추출본처럼 git 이 보지 않는 문서도 사람이 지정하면 판정한다. 코드 이름 용어사전과
    쌓이는 기록(EXCLUDE·RECORD_DIRS)은 문서 표현을 이유로 고치지 않으므로 지정해도 뺀다.
    """
    return (rel.endswith(".md") and rel not in EXCLUDE and not rel.startswith(RECORD_DIRS)
            and Path(rel).is_file())


# ── 문서 구조 ───────────────────────────────────────────────────────────

def blocks(text):
    """문서를 갈래별로 나눈다. 돌려주는 것: dict(front, fences, headings, tables, paras).
    paras 는 (첫 줄 번호, [줄 번호], 문단 원문) — 산문 문단과 목록 항목이다."""
    lines = text.split("\n")
    out = {"front": "", "fences": [], "headings": [], "tables": [], "paras": [], "prose": []}
    i, n = 0, len(lines)
    if n and lines[0].strip() == "---":
        j = 1
        while j < n and lines[j].strip() != "---":
            j += 1
        out["front"] = "\n".join(lines[: j + 1])
        i = j + 1
    cur, cur_no = [], []

    def flush():
        if cur:
            out["paras"].append((cur_no[0], list(cur_no), " ".join(s.strip() for s in cur)))
            cur.clear()
            cur_no.clear()

    fence, comment = None, False
    while i < n:
        raw, no = lines[i], i + 1
        i += 1
        if fence is not None:
            fence.append(raw)
            if FENCE.match(raw):
                out["fences"].append("\n".join(fence))
                fence = None
            continue
        if comment:
            if "-->" in raw:
                comment = False
            continue
        if FENCE.match(raw):
            flush()
            fence = [raw]
            continue
        s = raw.strip()
        if s.startswith("<!--"):
            flush()
            comment = "-->" not in s
            continue
        if not s:
            flush()
            continue
        if HEADING.match(s):
            flush()
            out["headings"].append(s)
            continue
        if s.startswith("|"):
            flush()
            out["tables"].append(s.count("|"))
            out["prose"].append(s)
            continue
        body = re.sub(r"^(?:>\s?)+", "", s)
        if LIST.match(body):
            flush()
            body = LIST.sub("", body, count=1)
        out["prose"].append(s)
        cur.append(body)
        cur_no.append(no)
    if fence is not None:
        out["fences"].append("\n".join(fence))
    flush()
    return out


def plain(s):
    return CODE.sub(" ", s)


def sentences(para):
    return [x for x in SENT_END.split(plain(para)) if x.strip()]


def ban_words(root):
    """prose.md `### 피하는 표현` 표의 첫 열(백틱 안)."""
    p = root / PROSE_DOC
    if not p.is_file():
        return []
    words, inside = [], False
    for l in p.read_text(encoding="utf-8").split("\n"):
        if l.startswith("#"):
            inside = l.strip() == "### 피하는 표현"
            continue
        if inside and l.startswith("|"):
            m = re.match(r"^\|\s*`([^`]+)`\s*\|", l)
            if m:
                words.append(m.group(1))
    return words


# ── 판정 ────────────────────────────────────────────────────────────────

def judge_text(rel, new_text, old_text, bans):
    """(fails, notes) — 각 항목은 (부호, 줄, 문장). old_text 가 None 이면 모든 문단이 바뀐 것이다."""
    fails, notes = [], []
    old_lines = set(old_text.split("\n")) if old_text is not None else set()
    raw = new_text.split("\n")
    single = 0
    for first, nos, para in blocks(new_text)["paras"]:
        if old_text is not None and all(raw[k - 1] in old_lines for k in nos):
            continue
        for sent in sentences(para):
            c = sent.count(EMDASH)
            if c >= 2:
                fails.append(("D", first, "한 문장에 엠대시 %d개 — 문장을 나누거나 관계를 접속사로 푼다: %s"
                              % (c, sent.strip()[:70])))
            elif c == 1:
                single += 1
        if rel not in BAN_EXEMPT and bans:
            scan = QUOTED.sub(" ", plain(para))
            hit = [w for w in bans if w in scan]
            if hit:
                notes.append(("B", first, "피하는 표현 %s — prose.md `### 피하는 표현`" % "·".join(hit)))
    if single:
        notes.append(("M", 0, "엠대시를 한 번 쓴 문장 %d개 — 관계(인과·부연·대조·조건)를 접속사로 풀 수 있는지 본다" % single))
    return fails, notes


def _diff(a, b, limit=3):
    ca, cb = Counter(a), Counter(b)
    gone = list((ca - cb).elements())[:limit]
    new = list((cb - ca).elements())[:limit]
    parts = []
    if gone:
        parts.append("사라짐 " + " · ".join(x[:40] for x in gone))
    if new:
        parts.append("생김 " + " · ".join(x[:40] for x in new))
    return "; ".join(parts)


def _spans(b):
    joined = "\n".join(b["prose"])
    return CODE.findall(joined), LINK.findall(joined), NUMBER.findall(CODE.sub(" ", joined))


def _strength(b):
    t = plain("\n".join(b["prose"]))
    return sum(t.count(w) for w in STRENGTH)


def judge_preserve(old_text, new_text):
    """(fails, notes) — 가독성만 고친 편집에서 바뀌면 안 되는 것."""
    fails, notes = [], []
    o, n = blocks(old_text), blocks(new_text)
    if o["front"] != n["front"]:
        fails.append(("P", 1, "frontmatter 가 바뀌었다 — description 은 도구가 발동 조건으로 읽는다"))
    if o["fences"] != n["fences"]:
        fails.append(("P", 0, "코드 블록이 바뀌었다 — %s" % (_diff(o["fences"], n["fences"]) or "순서")))
    if o["headings"] != n["headings"]:
        fails.append(("P", 0, "제목이 바뀌었다 — 다른 문서가 `## 제목` 으로 가리킨다: %s"
                      % (_diff(o["headings"], n["headings"]) or "순서")))
    if o["tables"] != n["tables"]:
        fails.append(("P", 0, "표의 행 수나 열 수가 바뀌었다"))
    oc, ol, on = _spans(o)
    nc, nl, nn = _spans(n)
    if set(oc) != set(nc):
        fails.append(("P", 0, "백틱 코드가 바뀌었다 — %s" % _diff(sorted(set(oc)), sorted(set(nc)))))
    if set(ol) != set(nl):
        fails.append(("P", 0, "링크 대상이 바뀌었다 — %s" % _diff(sorted(set(ol)), sorted(set(nl)))))
    if set(on) != set(nn):
        fails.append(("P", 0, "숫자가 바뀌었다 — %s" % _diff(sorted(set(on)), sorted(set(nn)))))
    oh, nh = HTML_COMMENT.findall(old_text), HTML_COMMENT.findall(new_text)
    if sorted(oh) != sorted(nh):
        fails.append(("P", 0, "HTML 주석이 바뀌었다 — 스택 표식(`<!-- BE -->`)은 설치기가 읽는다: %s" % _diff(oh, nh)))
    so, sn = _strength(o), _strength(n)
    if so != sn:
        notes.append(("S", 0, "강도 표현 수 %d → %d — 필수·금지의 뜻이 같은지 본다" % (so, sn)))
    return fails, notes


# ── git ─────────────────────────────────────────────────────────────────

def _git(*a):
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=off"] + list(a), capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
    except OSError:
        return None
    return r.stdout if r.returncode == 0 else None


def base_ref(base):
    """(ref, 사유). ref 가 None 이면 사유가 미실행 사유다."""
    if _git("rev-parse", "--show-toplevel") is None:
        return None, "git 저장소가 아니다 — 바뀐 문단을 가릴 기준이 없다 (전체는 --all)"
    if not base:
        if _git("rev-parse", "--verify", "HEAD") is None:
            return None, "HEAD 커밋이 없다"
        return "HEAD", ""
    mb = _git("merge-base", base, "HEAD")
    if mb is None:
        return None, "--base=%s 의 merge-base 를 구하지 못했다" % base
    return mb.strip(), ""


def changed_files(ref):
    prefix = (_git("rev-parse", "--show-prefix") or "").strip()
    out = (_git("diff", "--name-only", "--relative", ref) or "").split("\n")
    out += (_git("ls-files", "--others", "--exclude-standard") or "").split("\n")
    return sorted({f.strip() for f in out if f.strip()}), prefix


def old_body(ref, prefix, rel):
    return _git("show", "%s:%s%s" % (ref, prefix, rel))


# ── 보고 ────────────────────────────────────────────────────────────────

def _jesc(s):
    out = s.replace("\\", "\\\\").replace('"', '\\"')
    return "".join(ch for ch in out if ch not in "\n\r\t")


def write_json(path, checks, npass, nfail, nnote, code):
    gate_ledger.counts(npass, nfail)
    if not path:
        return
    body = "".join('\n    {"section":"%s","status":"%s","name":"%s","detail":"%s"},'
                   % (_jesc(sec), st, _jesc(name), _jesc(detail)) for sec, st, name, detail in checks)
    out = ('{\n  "tool": "prose-check",\n  "target": "%s",\n' % _jesc(str(Path.cwd())) +
           '  "pass": %d,\n  "fail": %d,\n  "note": %d,\n' % (npass, nfail, nnote) +
           '  "checks": [%s\n  ],\n' % body.rstrip(",") + '  "exit": %d\n}\n' % code)
    Path(path).write_text(out, encoding="utf-8", newline="\n")
    print()
    print("  보고  %s (--json)" % path)


# ── 본체 ────────────────────────────────────────────────────────────────

def gate(args):
    """게이트 장부 선언 (ADR h0140). 판정이면 (노드 id, 대상 경로), 판정하지 않는 호출이면 None."""
    return "prose-check", target_root(args)


def run(args):
    cwd = Path.cwd()
    json_out = args.json_out or ""
    if json_out and not re.match(r"^(/|[A-Za-z]:[/\\])", json_out):
        json_out = str(cwd / json_out)
    try:
        os.chdir(target_root(args))
    except OSError:
        print("오류: 대상 디렉토리 없음 — %s" % target_root(args), file=sys.stderr)
        return EXIT_ENVIRONMENT
    root = Path.cwd()
    picked = [f.strip().replace("\\", "/") for f in (args.files or "").split(",") if f.strip()]

    if args.all_files:
        listed = (_git("ls-files", "*.md") or "").split("\n")
        files = sorted(f for f in picked if _picked_ok(f)) if picked else             sorted(f for f in listed if f and in_scope(f) and Path(f).is_file())
        ref, prefix, label = None, "", "전체 %d개 문서" % len(files)
    else:
        ref, why = base_ref(args.base)
        if ref is None:
            print("미실행: %s" % why, file=sys.stderr)
            return EXIT_ENVIRONMENT
        changed, prefix = changed_files(ref)
        if picked:
            files = sorted(f for f in picked if _picked_ok(f))
        else:
            files = sorted(f for f in changed if in_scope(f) and Path(f).is_file())
        label = ("지정한 문서 %d개" % len(files)) if picked else             "%s 대비 바뀐 문서 %d개" % ("기준 " + args.base if args.base else "HEAD", len(files))
    if not files:
        print("미실행: 판정할 문서가 없다 — %s. 대상 Markdown 을 고치지 않은 변경이다" % label)
        return EXIT_ENVIRONMENT

    bans = ban_words(root)
    print("== 문장 판정: %s%s ==" % (label, " · 보존 대조" if args.preserve else ""))
    if not bans:
        print("  참고  %s 의 `### 피하는 표현` 표를 찾지 못해 B 경고를 내지 않는다" % PROSE_DOC)
    if args.preserve and ref is None:
        print("  참고  --all 에는 고치기 전 판본이 없어 --preserve 대조를 하지 않는다")
    print()
    checks, npass, nfail, nnote = [], 0, 0, 0
    for rel in files:
        new = Path(rel).read_text(encoding="utf-8")
        old = None if ref is None else old_body(ref, prefix, rel)
        fails, notes = judge_text(rel, new, old, bans)
        if args.preserve and old is not None:
            pf, pn = judge_preserve(old, new)
            fails += pf
            notes += pn
        if not fails and not notes:
            npass += 1
            checks.append((rel, "pass", rel, ""))
            continue
        for code, line, msg in fails:
            # 장부에 싣는 이름 (ADR h0143). D 의 문구에는 개수가, P 의 문구에는 " — " 뒤에 바뀐 내용이 든다
            gate_ledger.fail_item("D 한 문장에 엠대시가 둘 이상이다" if code == "D" else "P " + msg.split(" — ")[0])
            where = "%s:%d" % (rel, line) if line else rel
            print("  FAIL  %s — %s %s" % (where, code, msg))
            nfail += 1
            checks.append((rel, "fail", where, "%s %s" % (code, msg)))
        for code, line, msg in notes:
            where = "%s:%d" % (rel, line) if line else rel
            print("  WARN  %s — %s %s" % (where, code, msg))
            nnote += 1
            checks.append((rel, "note", where, "%s %s" % (code, msg)))
        if not fails:
            npass += 1

    print()
    print("== 결과: 통과 %d / 실패 %d / 경고 %d ==" % (npass, nfail, nnote))
    print("문맥 검토(주체·조건·용어 설명·뜻 보존)는 이 검사가 하지 않는다 — prose.md `## 작성 절차와 검사` 3번")
    code = EXIT_FAILURE if nfail else EXIT_OK
    write_json(json_out, checks, npass, nfail, nnote, code)
    return code
