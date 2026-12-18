"""OpenAI Codex CLI provider.

비대화 모드(codex exec)로 컨텍스트를 stdin 에 넘긴다 — 프롬프트 자리에 `-` 를
주면 stdin 을 읽는다. claude 어댑터와 같은 이유다: 인자로 넘기면 Windows
명령줄 길이 제한에 걸린다. 파일 편집은 sandbox 수준(workspace-write)으로
허용한다: 이 provider 를 부르는 파이프라인이 사전에 git 작업 트리가 깨끗한지
확인하므로(core/pipeline.py) 모든 변경은 diff 로 검토·되돌리기 가능하다.

실제 codex CLI 상대 E2E 는 **미검증**이다 (이 저장소 환경에 CLI 부재).
계약(stdin 전달·플래그 조립·종료 코드 해석·stderr 병합)은 unittest 로
고정한다 — claude 어댑터도 E2E 전에 같은 상태로 시작했다.
"""

from core import log, proc
from runners import AIProvider, RunResult, register

_log = log.get("runners.codex")


class CodexProvider(AIProvider):
    name = "codex"

    def available(self):
        return proc.which("codex") is not None

    def run(self, context_text, *, cwd, timeout=900):
        _log.info("codex exec 실행 (컨텍스트 %s자, cwd=%s)", f"{len(context_text):,}", cwd)
        # ai.options.codex — model·sandbox_mode·extra_args. 비우면 workspace-write
        cmd = ["codex", "exec",
               "--sandbox", str(self.options.get("sandbox_mode") or "workspace-write")]
        model = str(self.options.get("model") or "").strip()
        if model:
            cmd += ["--model", model]
        extra = self.options.get("extra_args")
        if isinstance(extra, list):
            cmd += [str(a) for a in extra]
        cmd += ["-"]  # 프롬프트는 stdin — 옵션 뒤 마지막 인자여야 한다
        r = proc.run(cmd, cwd=cwd, timeout=timeout, input=context_text)
        output = r.stdout
        if r.stderr.strip():
            output = output + "\n[stderr]\n" + r.stderr.strip()
        return RunResult(self.name, r.returncode, output, r.duration)


register(CodexProvider())
