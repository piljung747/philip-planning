"""컨텍스트 번들 조립 — 작업에 필요한 최소 파일만 예산 안에서 고른다.

AI 러너 중립: 산출물은 데이터(ContextBundle)와 그 표현(to_markdown/manifest)뿐이다.
Claude·Codex·Gemini 어느 러너든 markdown 본문 또는 manifest JSON 을 소비하면 된다 —
특정 CLI 호출·API 형식은 여기 없다 (러너는 이후 Phase 의 별도 계층이다).

선별 우선순위: prompt(엔진 소유) → docs(claude_docs 참조) → build → 계층(작업
프로파일 순서) → config. 예산(max_files·max_lines_per_file·max_chars)은 이
순서대로 소진되고, 밀려난 파일은 사유와 함께 excluded 에 남는다.

토큰 예산(max_tokens)은 조립 **후** 적용된다: 우선순위가 낮은 항목부터 제거하고
(required 는 자동 제거하지 않는다), 무엇을 뺐는지 removed 에 남긴다 — 조용히
빠뜨리지 않는다 (silent cap 금지, fe-check 가 겪은 부류). "전체를 강제로 다
보내는" 기본 경로는 없다 — 예산을 끄려면 설정으로 0 을 명시해야 한다.
"""

from dataclasses import dataclass, field
from pathlib import Path

from core import config as config_mod
from core import log
from core.errors import ConfigError, UsageError
from core.resources import display_path, resource_path
from context import buildlog as buildlog_mod
from context import gitdiff, selectors, tokens

_log = log.get("context")

_LANG = {
    ".java": "java", ".kt": "kotlin", ".kts": "kotlin", ".xml": "xml",
    ".yml": "yaml", ".yaml": "yaml", ".gradle": "groovy", ".sql": "sql",
    ".properties": "properties", ".md": "markdown", ".ts": "ts", ".tsx": "tsx",
    ".js": "js", ".json": "json", ".sh": "bash", ".py": "python",
}

TASK_MAP_RELPATH = Path(".harness") / "rules" / "context-map.yaml"

# 한 파일을 통째로 메모리에 읽는 상한 — 컨텍스트 후보가 될 수 없는 크기다
_MAX_READ_BYTES = 2_000_000

# context-map.yaml 이 없을 때의 최소 폴백 — 파일이 진짜 SSOT 다
_FALLBACK_MAP = {"generic": {"docs": ["claude_docs/project.md"]}}

# ── 우선순위 ──────────────────────────────────────────────────────────
# 예산이 부족하면 숫자가 큰(낮은) 쪽부터 뺀다. required 는 자동 제거하지 않는다.
P_REQUIRED, P_HIGH, P_NORMAL, P_LOW = 0, 1, 2, 3
PRIORITY_NAMES = {P_REQUIRED: "required", P_HIGH: "high", P_NORMAL: "normal", P_LOW: "low"}
_NAME_TO_PRIORITY = {v: k for k, v in PRIORITY_NAMES.items()}

# 역할 → 기본 우선순위. 작업 프로파일(context-map)의 priorities 로 역할별 오버라이드.
#   required: 커맨드 프롬프트·핵심 규칙 / high: 작업 대상·직접 관련 구현
#   normal:  build·설정·git diff / low: 참고용·빌드 로그
_ROLE_PRIORITY = {
    "prompt": P_REQUIRED, "docs": P_REQUIRED,
    "controller": P_HIGH, "service": P_HIGH, "domain": P_HIGH, "mapper": P_HIGH,
    "build": P_NORMAL, "config": P_NORMAL, "diff": P_NORMAL,
    "buildlog": P_LOW, "other": P_LOW,
}

# 요약 표기용 분류
_ROLE_CATEGORY = {"prompt": "prompt", "docs": "rules", "diff": "git_diff", "buildlog": "build_log"}


@dataclass
class Limits:
    max_files: int = 20
    max_lines_per_file: int = 500
    max_chars: int = 0  # 0 = 무제한
    max_tokens: int = 0  # 0 = 무제한 (전체 토큰 예산)
    include_git_diff: bool = False
    git_diff_max_lines: int = 400
    build_log_mode: str = "errors-only"  # errors-only | full | off
    build_log_max_lines: int = 200
    token_estimator: str = "heuristic"

    @classmethod
    def from_config(cls, cfg):
        return cls(
            max_files=int(cfg.get("context.max_files", 20) or 0),
            max_lines_per_file=int(cfg.get("context.max_lines_per_file", 500) or 0),
            max_chars=int(cfg.get("context.max_chars", 0) or 0),
            max_tokens=int(cfg.get("context.max_tokens", 0) or 0),
            include_git_diff=bool(cfg.get("context.include_git_diff", False)),
            git_diff_max_lines=int(cfg.get("context.git_diff_max_lines", 400) or 0),
            build_log_mode=str(cfg.get("context.build_log_mode", "errors-only") or "errors-only"),
            build_log_max_lines=int(cfg.get("context.build_log_max_lines", 200) or 0),
            token_estimator=str(cfg.get("context.token_estimator", "heuristic") or "heuristic"),
        )


@dataclass
class TaskSpec:
    name: str
    docs: list
    layers: list
    build: bool
    config: bool
    git_diff: object   # True/False/None(미지정 — Limits 기본값을 따른다)
    budget_tokens: int  # 0 = 미지정 (Limits.max_tokens 를 따른다)
    priorities: dict    # 역할 → 우선순위 이름 오버라이드


@dataclass
class ContextFile:
    path: str  # 루트 상대 POSIX
    role: str
    content: str
    chars: int
    lines: int        # 포함된 줄 수
    total_lines: int
    truncated: bool
    tokens: int = 0
    priority: int = P_NORMAL


@dataclass
class Exclusion:
    path: str
    reason: str


@dataclass
class Removal:
    """토큰 예산에 밀려 조립 후 제거된 항목 — 무엇이 왜 빠졌는지의 기록."""
    section: str  # file | diff | buildlog
    path: str
    role: str
    priority: int
    tokens: int


@dataclass
class ContextBundle:
    task: str
    module: str = None
    domain: str = None
    request: str = None        # 사용자 요청 — required, 예산 제거 대상이 아니다
    request_tokens: int = 0
    files: list = field(default_factory=list)
    excluded: list = field(default_factory=list)
    removed: list = field(default_factory=list)
    git_diff: str = None
    diff_note: str = None
    git_diff_tokens: int = 0
    build_log: str = None
    build_log_note: str = None
    build_log_tokens: int = 0
    limits: dict = field(default_factory=dict)
    budget_tokens: int = 0  # 이 번들에 실제 적용된 예산 (0 = 무제한)
    estimator: str = "heuristic"

    def total_tokens(self):
        return (sum(f.tokens for f in self.files)
                + (self.request_tokens if self.request else 0)
                + (self.git_diff_tokens if self.git_diff is not None else 0)
                + (self.build_log_tokens if self.build_log is not None else 0))

    def stats(self):
        return {
            "files": len(self.files),
            "chars": sum(f.chars for f in self.files),
            "tokens": self.total_tokens(),
            "excluded": len(self.excluded),
            "removed": len(self.removed),
            "diff_lines": self.git_diff.count("\n") + 1 if self.git_diff else 0,
        }

    def summary(self):
        """분류별 토큰 요약 — Debug Mode 의 Context Summary 원장."""
        cats = {"prompt": {"tokens": 0, "items": 0},
                "rules": {"tokens": 0, "items": 0},
                "source_files": {"tokens": 0, "items": 0},
                "git_diff": {"tokens": 0, "items": 0},
                "build_log": {"tokens": 0, "items": 0}}
        for f in self.files:
            cat = _ROLE_CATEGORY.get(f.role, "source_files")
            cats[cat]["tokens"] += f.tokens
            cats[cat]["items"] += 1
        if self.request:
            cats["prompt"]["tokens"] += self.request_tokens
            cats["prompt"]["items"] += 1
        if self.git_diff is not None:
            cats["git_diff"] = {"tokens": self.git_diff_tokens, "items": 1}
        if self.build_log is not None:
            cats["build_log"] = {"tokens": self.build_log_tokens, "items": 1}
        return {
            "categories": cats,
            "total_tokens": self.total_tokens(),
            "budget_tokens": self.budget_tokens,
            "removed": {"items": len(self.removed),
                        "tokens": sum(r.tokens for r in self.removed)},
            "estimator": self.estimator,
        }

    def manifest(self):
        """AI 호출 전 사람이 확인하는 내용물 명세 — 본문 없이 목록·사유만."""
        return {
            "task": self.task,
            "module": self.module,
            "domain": self.domain,
            "limits": self.limits,
            "stats": self.stats(),
            "summary": self.summary(),
            "files": [{"path": f.path, "role": f.role, "lines": f.lines,
                       "total_lines": f.total_lines, "chars": f.chars,
                       "tokens": f.tokens, "priority": PRIORITY_NAMES[f.priority],
                       "truncated": f.truncated} for f in self.files],
            "excluded": [{"path": e.path, "reason": e.reason} for e in self.excluded],
            "removed": [{"section": r.section, "path": r.path, "role": r.role,
                         "priority": PRIORITY_NAMES[r.priority], "tokens": r.tokens}
                        for r in self.removed],
            "request": {"included": self.request is not None, "tokens": self.request_tokens},
            "git_diff": {"included": self.git_diff is not None, "note": self.diff_note,
                         "lines": self.stats()["diff_lines"], "tokens": self.git_diff_tokens},
            "build_log": {"included": self.build_log is not None,
                          "note": self.build_log_note, "tokens": self.build_log_tokens},
        }

    def to_markdown(self):
        """러너 중립 번들 본문. 내용에 ``` 가 있어도 깨지지 않게 4-백틱 펜스를 쓴다."""
        out = [f"# AI Context — {self.task}"]
        meta = []
        if self.module:
            meta.append(f"모듈: {self.module}")
        if self.domain:
            meta.append(f"도메인: {self.domain}")
        s = self.stats()
        meta.append(f"파일 {s['files']}개 / {s['chars']:,}자 / ~{s['tokens']:,} tokens")
        out.append("- " + " · ".join(meta))
        out.append("")
        if self.request:
            out.append("## [request] 현재 요청")
            out.append(self.request.rstrip())
            out.append("")
        for f in self.files:
            lang = _LANG.get(Path(f.path).suffix.lower(), "")
            head = f"## [{f.role}] {f.path}"
            if f.truncated:
                head += f" (전체 {f.total_lines}줄 중 앞 {f.lines}줄)"
            out.append(head)
            out.append(f"````{lang}")
            out.append(f.content.rstrip("\n"))
            out.append("````")
            out.append("")
        if self.git_diff is not None:
            head = "## [diff] git diff"
            if self.diff_note:
                head += f" ({self.diff_note})"
            out.append(head)
            out.append("````diff")
            out.append(self.git_diff.rstrip("\n"))
            out.append("````")
            out.append("")
        if self.build_log is not None:
            head = "## [buildlog] 빌드 로그"
            if self.build_log_note:
                head += f" ({self.build_log_note})"
            out.append(head)
            out.append("````")
            out.append(self.build_log.rstrip("\n"))
            out.append("````")
            out.append("")
        return "\n".join(out)


def load_task_map(root):
    path = resource_path(root, Path("rules") / "context-map.yaml")
    if path is not None:
        data = config_mod.parse(path.read_text(encoding="utf-8-sig"), source=str(path))
    else:
        _log.warning("rules/context-map.yaml 이 없다 — 내장 기본(generic)만 쓴다")
        data = {}
    merged = dict(_FALLBACK_MAP)
    merged.update(data)
    return merged


def task_spec(root, name):
    task_map = load_task_map(root)
    if name not in task_map:
        raise UsageError(f"모르는 작업 유형: {name}",
                         hint="사용 가능: " + ", ".join(sorted(task_map)))
    raw = task_map[name] or {}
    priorities = {}
    for role, level in (raw.get("priorities") or {}).items():
        if level not in _NAME_TO_PRIORITY:
            raise ConfigError(
                f"context-map.yaml {name}.priorities.{role}: 모르는 우선순위 {level!r}",
                hint="사용 가능: " + ", ".join(_NAME_TO_PRIORITY))
        priorities[role] = level
    return TaskSpec(
        name=name,
        docs=list(raw.get("docs") or []),
        layers=list(raw.get("layers") or []),
        build=bool(raw.get("build")),
        config=bool(raw.get("config")),
        git_diff=raw.get("git_diff"),
        budget_tokens=int(raw.get("budget_tokens") or 0),
        priorities=priorities,
    )


class ContextBuilder:
    def __init__(self, ws, limits=None):
        self.ws = ws
        self.limits = limits or Limits.from_config(ws.config)
        self.estimator = tokens.get_estimator(self.limits.token_estimator)

    def build(self, task="generic", module=None, domain=None, include_diff=None,
              build_log=None, budget_tokens=None, request_text=None, extras=None):
        spec = task_spec(self.ws.root, task)
        root = self.ws.root
        bundle = ContextBundle(task=task, domain=domain,
                               estimator=self.estimator.name,
                               limits={"max_files": self.limits.max_files,
                                       "max_lines_per_file": self.limits.max_lines_per_file,
                                       "max_chars": self.limits.max_chars,
                                       "max_tokens": self.limits.max_tokens})
        # 예산 결정: 호출 인자 > 작업 프로파일 > harness.yaml (커맨드별 오버라이드 확장점)
        if budget_tokens is not None:
            bundle.budget_tokens = budget_tokens
        elif spec.budget_tokens:
            bundle.budget_tokens = spec.budget_tokens
        else:
            bundle.budget_tokens = self.limits.max_tokens

        if request_text:
            # 사용자 요청은 required 다 — 예산 제거 루프의 대상이 아니며 항상 맨 앞에 실린다
            bundle.request = request_text
            bundle.request_tokens = self.estimator.count(request_text)

        candidates = []
        prompt = resource_path(root, Path("prompts") / f"{task}.md")
        if prompt is not None:
            candidates.append(("prompt", prompt))

        for rel in spec.docs:
            p = root / rel
            if p.is_file():
                candidates.append(("docs", p))
            else:
                bundle.excluded.append(Exclusion(rel, "파일 없음 (이 스택엔 미설치일 수 있다)"))

        module_dir = None
        if spec.layers or spec.build or spec.config or module:
            mod_name, module_dir = selectors.resolve_module(root, module)
            rel = module_dir.relative_to(root).as_posix() if module_dir != root else "."
            bundle.module = mod_name or rel

        if spec.build and module_dir is not None:
            for p in selectors.build_files(root, module_dir):
                candidates.append(("build", p))

        if spec.layers and module_dir is not None:
            if not domain:
                _log.warning("도메인 미지정 — 모듈의 %s 계층 전체가 후보다 (예산이 자른다)",
                             "/".join(spec.layers))
            found = selectors.layer_files(module_dir, domain=domain, layers=spec.layers)
            for layer in spec.layers:
                for p in found.get(layer, []):
                    candidates.append((layer, p))

        if spec.config and module_dir is not None:
            for p in selectors.app_configs(module_dir):
                candidates.append(("config", p))

        # 커맨드가 고른 추가 파일 (기존 구현 예제 등) — 역할은 호출자가 정한다
        for role, p in (extras or []):
            candidates.append((role, Path(p)))

        seen = set()
        for role, p in candidates:
            self._add(bundle, seen, p, role, spec)

        want_diff = include_diff
        if want_diff is None:
            want_diff = spec.git_diff if spec.git_diff is not None else self.limits.include_git_diff
        if want_diff:
            pathspecs = None
            if module_dir is not None and module_dir != root:
                pathspecs = [module_dir.relative_to(root).as_posix()]
            bundle.git_diff, bundle.diff_note = gitdiff.collect(
                root, pathspecs, self.limits.git_diff_max_lines)
            if bundle.git_diff is None:
                _log.debug("diff 미포함: %s", bundle.diff_note)
            else:
                bundle.git_diff_tokens = self.estimator.count(bundle.git_diff)

        if build_log is not None:
            self._add_build_log(bundle, build_log)

        self._apply_budget(bundle, spec)
        return bundle

    # ── 내부 ──────────────────────────────────────────────────────────

    def _priority(self, role, spec):
        if role in spec.priorities:
            return _NAME_TO_PRIORITY[spec.priorities[role]]
        return _ROLE_PRIORITY.get(role, P_NORMAL)

    def _add(self, bundle, seen, path, role, spec):
        # 루트 밖 경로는 엔진 리소스(<engine>/…)만 허용된다 — 다른 워크트리·
        # 원본 저장소를 읽는 일이 없도록 후보 수집이 전부 root/엔진 기준이다
        rel = display_path(path, self.ws.root)
        key = path.resolve()
        if key in seen:
            _log.debug("중복 제외: %s (이미 포함됨)", rel)
            return
        seen.add(key)
        try:
            if path.stat().st_size > _MAX_READ_BYTES:
                bundle.excluded.append(Exclusion(
                    rel, f"파일이 너무 크다 (>{_MAX_READ_BYTES // 1_000_000}MB) — 통째로 읽지 않는다"))
                return
        except OSError:
            bundle.excluded.append(Exclusion(rel, "읽기 실패"))
            return
        if selectors.is_binary(path):
            bundle.excluded.append(Exclusion(rel, "바이너리"))
            return
        if self.limits.max_files and len(bundle.files) >= self.limits.max_files:
            bundle.excluded.append(Exclusion(rel, f"max_files({self.limits.max_files}) 초과"))
            return
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        total_lines = text.count("\n") + 1
        truncated = False
        if self.limits.max_lines_per_file and total_lines > self.limits.max_lines_per_file:
            text = "\n".join(text.splitlines()[: self.limits.max_lines_per_file])
            truncated = True
        if self.limits.max_chars:
            used = sum(f.chars for f in bundle.files)
            if used + len(text) > self.limits.max_chars:
                bundle.excluded.append(Exclusion(rel, f"max_chars({self.limits.max_chars}) 초과"))
                return
        included_lines = min(total_lines, self.limits.max_lines_per_file) \
            if truncated else total_lines
        bundle.files.append(ContextFile(
            path=rel, role=role, content=text, chars=len(text),
            lines=included_lines, total_lines=total_lines, truncated=truncated,
            tokens=self.estimator.count(text), priority=self._priority(role, spec)))
        _log.debug("포함[%s]: %s (%d줄%s)", role, rel, total_lines, ", 잘림" if truncated else "")

    def _add_build_log(self, bundle, log_path):
        p = Path(log_path)
        if not p.is_file():
            bundle.build_log_note = f"빌드 로그 파일 없음: {log_path}"
            _log.warning(bundle.build_log_note)
            return
        mode = self.limits.build_log_mode
        text = p.read_text(encoding="utf-8-sig", errors="replace")
        if mode == "off":
            bundle.build_log_note = "build_log_mode=off — 미포함"
            return
        if mode == "full":
            lines = text.splitlines()
            cap = self.limits.build_log_max_lines
            if cap and len(lines) > cap:
                text = "\n".join(lines[:cap])
                bundle.build_log_note = f"전체 {len(lines)}줄 중 앞 {cap}줄 (full 모드)"
            extracted = text
        else:  # errors-only (기본) — 전체를 전달하지 않는다
            extracted, note = buildlog_mod.extract(
                text, max_lines=self.limits.build_log_max_lines)
            bundle.build_log_note = note
        if extracted is None:
            _log.info("빌드 로그 미포함: %s", bundle.build_log_note)
            return
        bundle.build_log = extracted
        bundle.build_log_tokens = self.estimator.count(extracted)

    def _apply_budget(self, bundle, spec):
        """토큰 예산 초과분을 낮은 우선순위부터 제거한다. required 는 자동 제거하지 않는다."""
        budget = bundle.budget_tokens
        if not budget:
            return
        total = bundle.total_tokens()
        if total <= budget:
            return
        _log.warning("토큰 예산 초과: ~%s > %s — 낮은 우선순위부터 제거한다",
                     f"{total:,}", f"{budget:,}")

        # (우선순위 낮은 순, 같은 우선순위면 나중에 담긴 순) 으로 제거 후보를 만든다
        items = [(f.priority, idx, "file", f) for idx, f in enumerate(bundle.files)]
        if bundle.git_diff is not None:
            items.append((self._priority("diff", spec), 1_000_000, "diff", None))
        if bundle.build_log is not None:
            items.append((self._priority("buildlog", spec), 1_000_001, "buildlog", None))
        items.sort(key=lambda it: (-it[0], -it[1]))

        drop_files = set()
        for priority, idx, section, f in items:
            if total <= budget:
                break
            if priority == P_REQUIRED:
                continue
            if section == "diff":
                bundle.removed.append(Removal("diff", "git diff", "diff", priority,
                                              bundle.git_diff_tokens))
                total -= bundle.git_diff_tokens
                bundle.git_diff, bundle.git_diff_tokens = None, 0
                bundle.diff_note = "토큰 예산 초과로 제거"
            elif section == "buildlog":
                bundle.removed.append(Removal("buildlog", "빌드 로그", "buildlog", priority,
                                              bundle.build_log_tokens))
                total -= bundle.build_log_tokens
                bundle.build_log, bundle.build_log_tokens = None, 0
                bundle.build_log_note = "토큰 예산 초과로 제거"
            else:
                bundle.removed.append(Removal("file", f.path, f.role, priority, f.tokens))
                total -= f.tokens
                drop_files.add(id(f))
        if drop_files:
            bundle.files = [f for f in bundle.files if id(f) not in drop_files]
        for r in bundle.removed:
            _log.warning("예산 제거[%s/%s]: %s (~%s tokens)",
                         r.section, PRIORITY_NAMES[r.priority], r.path, f"{r.tokens:,}")
        if total > budget:
            _log.warning("required 항목만으로도 예산 초과: ~%s > %s — "
                         "예산을 늘리거나 프로파일 docs 를 줄인다",
                         f"{total:,}", f"{budget:,}")
