"""Claude Code CLI provider.

헤드리스 모드(claude -p)로 컨텍스트를 stdin 에 넘긴다 — 인자로 넘기면
Windows 명령줄 길이 제한에 걸린다. --permission-mode acceptEdits 로 파일
편집을 허용한다: 이 provider 를 부르는 파이프라인이 사전에 git 작업 트리가
깨끗한지 확인하므로(core/pipeline.py) 모든 변경은 diff 로 검토·되돌리기 가능하다.
"""

from core import log, proc
from runners import AIProvider, RunResult, register

_log = log.get("runners.claude")


class ClaudeProvider(AIProvider):
    name = "claude"

    def available(self):
        return proc.which("claude") is not None

    def run(self, context_text, *, cwd, timeout=900):
        _log.info("claude -p 실행 (컨텍스트 %s자, cwd=%s)", f"{len(context_text):,}", cwd)
        # ai.options.claude — model·permission_mode·extra_args. 비우면 CLI 기본값
        cmd = ["claude", "-p", "--output-format", "text",
               "--permission-mode", str(self.options.get("permission_mode") or "acceptEdits")]
        model = str(self.options.get("model") or "").strip()
        if model:
            cmd += ["--model", model]
        extra = self.options.get("extra_args")
        if isinstance(extra, list):
            cmd += [str(a) for a in extra]
        r = proc.run(cmd, cwd=cwd, timeout=timeout, input=context_text)
        output = r.stdout
        if r.stderr.strip():
            output = output + "\n[stderr]\n" + r.stderr.strip()
        return RunResult(self.name, r.returncode, output, r.duration)


register(ClaudeProvider())
