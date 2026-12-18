"""Mutation Guard — 커맨드별 파일 변경 정책과 공유 파일 위험 표시.

정책은 코드가 아니라 rules/mutation-policy.yaml 선언이다 (프로젝트 오버라이드
가능). 차단이 아니라 **표시**가 기본이다 — 워크트리 병렬 작업에서 진짜 위험은
작업 중 충돌이 아니라 머지 시점의 공유 파일 충돌이므로, 결과 보고에 위험을
명확히 남겨 오케스트레이터(사람·Orca)가 판단하게 한다.

분류:
  allowed      정책이 허용한 범위 (target module 등)
  conditional  조건부 허용 (공통 모듈 등록 지점 등) — 정상이지만 눈에 띄게
  violations   정책 밖 — 다른 서비스 모듈, 인프라 등
공유 파일(shared)은 위 분류와 **독립**으로 표시한다 — 허용된 변경이라도
settings.gradle 은 머지 충돌 위험이 HIGH 다.
"""

import fnmatch
from dataclasses import dataclass, field
from pathlib import Path

from core import config as config_mod
from core import log
from core.resources import resource_path

_log = log.get("mutation")

POLICY_RELPATH = Path("rules") / "mutation-policy.yaml"

# 정책 파일이 없을 때의 최소 폴백 — 파일이 진짜 SSOT 다
_FALLBACK = {
    "shared": ["settings.gradle", "settings.gradle.kts", "build.gradle",
               "build.gradle.kts", "gradle.properties", "gradle/libs.versions.toml",
               "build-logic/**", "buildSrc/**", "common/**"],
    "generic": {"allow": ["{module}/**"], "conditional": ["claude_docs/**"]},
}


@dataclass
class MutationReport:
    task: str
    module: str  # 루트 상대 모듈 경로 ('' = 미지정)
    allowed: list = field(default_factory=list)
    conditional: list = field(default_factory=list)
    violations: list = field(default_factory=list)
    shared: list = field(default_factory=list)  # [{"path", "risk"}]

    @property
    def merge_risk(self):
        if self.shared:
            return "HIGH"
        if self.violations:
            return "MEDIUM"
        return "LOW"

    def to_dict(self):
        return {"task": self.task, "module": self.module,
                "allowed": self.allowed, "conditional": self.conditional,
                "violations": self.violations, "shared_file_changes": self.shared,
                "merge_conflict_risk": self.merge_risk}


def load_policy(root):
    path = resource_path(root, POLICY_RELPATH)
    if path is None:
        _log.warning("rules/mutation-policy.yaml 이 없다 — 내장 최소 정책만 쓴다")
        return dict(_FALLBACK)
    data = config_mod.parse(path.read_text(encoding="utf-8-sig"), source=str(path))
    merged = dict(_FALLBACK)
    merged.update(data)
    return merged


def parse_porcelain(line):
    """`git status --porcelain` 한 줄 → (status, path). rename 은 새 경로를 쓴다."""
    status = line[:2]
    path = line[3:].strip().strip('"')
    if " -> " in path:
        path = path.split(" -> ", 1)[1].strip().strip('"')
    return status, path.replace("\\", "/")


def _match(path, pattern):
    if pattern == "**":
        return True
    if pattern.endswith("/**"):
        base = pattern[:-3]
        return path == base or path.startswith(base + "/")
    if any(ch in pattern for ch in "*?["):
        return fnmatch.fnmatch(path, pattern)
    return path == pattern


def evaluate(changed_lines, *, task, module_rel, root):
    """porcelain 변경 목록을 정책으로 분류한다. 판정만 하고 아무것도 막지 않는다."""
    policy = load_policy(root)
    spec = policy.get(task) or policy.get("generic") or _FALLBACK["generic"]

    def expand(patterns):
        out = []
        for p in patterns or []:
            if "{module}" in p:
                # 단일 모듈(루트=모듈)이면 저장소 전체가 작업 범위다
                out.append(p.replace("{module}", module_rel)
                           if module_rel not in ("", ".") else "**")
            else:
                out.append(p)
        return out

    allow = expand(spec.get("allow"))
    conditional = expand(spec.get("conditional"))
    shared_patterns = policy.get("shared") or _FALLBACK["shared"]

    report = MutationReport(task=task, module=module_rel or "")
    for line in changed_lines:
        _, path = parse_porcelain(line)
        if not path:
            continue
        if any(_match(path, p) for p in shared_patterns):
            report.shared.append({"path": path, "risk": "HIGH"})
        if any(_match(path, p) for p in allow):
            report.allowed.append(path)
        elif any(_match(path, p) for p in conditional):
            report.conditional.append(path)
        else:
            report.violations.append(path)
            _log.warning("정책 밖 변경[%s]: %s", task, path)
    return report
