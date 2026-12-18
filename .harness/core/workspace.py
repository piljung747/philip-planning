"""실행 컨텍스트 한 벌 — 루트·설정·스택. 모든 커맨드가 이걸로 시작한다."""

from dataclasses import dataclass
from pathlib import Path

from core import config as config_mod
from core import log
from core.project import detect_stack, find_root, is_harness_repo


@dataclass
class Workspace:
    root: Path
    config: config_mod.Config
    stack: str  # backend | frontend | mobile | planning | unknown (planning 은 harness.yaml 의 project.stack 으로만 정해진다 — ADR 0086)
    harness_repo: bool

    @property
    def docs_dir(self):
        return self.root / str(self.config.get("paths.docs", "claude_docs"))

    @property
    def skills_dir(self):
        return self.root / str(self.config.get("paths.skills", ".claude/skills"))

    @property
    def workspace_dir(self):
        return self.root / str(self.config.get("paths.workspace", "_workspace"))

    @classmethod
    def create(cls, project=None):
        root = find_root(override=project)
        cfg = config_mod.load(root)
        stack = str(cfg.get("project.stack") or "auto").lower()
        if stack in ("auto", ""):
            stack = detect_stack(root)
        ws = cls(root=root, config=cfg, stack=stack, harness_repo=is_harness_repo(root))
        # 설정 파일의 로깅 지시는 루트를 알아야 적용할 수 있어 여기서 반영한다
        log.apply_config(cfg.get("logging.level"), cfg.get("logging.file"), root)
        return ws
