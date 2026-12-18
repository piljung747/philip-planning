"""Gemini CLI provider.

컨텍스트를 stdin 으로 넘기고 **지시는 `-p` 로 따로 준다.** claude 와 결정적으로
다른 지점이다: claude -p 는 stdin 전체를 실행할 프롬프트로 받지만, gemini 는
stdin 을 **배경 입력**으로 취급한다 (`-p` 도움말: "Appended to input on stdin").
E2E 실측에서 stdin 만 주자 31k 컨텍스트를 읽고 **"I am ready. How can I help
you?" 로 끝났다** — 번들 안의 [request]·[prompt] 절을 지시로 실행하지 않았다.
그래서 짧은 실행 지시(KICKER)를 `-p` 로 붙인다. 컨텍스트 본문을 인자로 넘기지
않는 것은 동일하다 (Windows 명령줄 길이 제한).

파일 편집은 `--approval-mode auto_edit`(편집 도구만 자동 승인 — claude 의
acceptEdits 대응)로 허용한다: 파이프라인이 사전에 git 작업 트리가 깨끗한지
확인하므로(core/pipeline.py) 모든 변경은 diff 로 검토·되돌리기 가능하다.

인증 함정 (실측 2건): ①무자격이면 브라우저 로그인 대기로 **블록** —
ai.timeout_seconds 가 유일한 방어 ②Code Assist 라이선스 계정은
GOOGLE_CLOUD_PROJECT 요구로 즉시 exit 1. API 키는 GEMINI_API_KEY +
selectedAuthType gemini-api-key.
"""

from core import log, proc
from runners import AIProvider, RunResult, register

_log = log.get("runners.gemini")

# stdin 번들을 지시로 승격시키는 실행 지시. 이것이 없으면 gemini 는 컨텍스트를
# 읽기만 하고 기다린다 (위 docstring 실측). ai.options.gemini.instruction 으로 교체 가능.
KICKER = ("위 입력은 작업 컨텍스트 번들이다. [request] 절의 요청을 [prompt] 절의 "
          "지시대로 지금 수행하라. 계획 설명이나 확인 질문 없이 도구로 파일을 "
          "생성·수정하고, 마지막에 변경한 파일 목록만 보고하라.")


class GeminiProvider(AIProvider):
    name = "gemini"

    def available(self):
        return proc.which("gemini") is not None

    def run(self, context_text, *, cwd, timeout=900):
        _log.info("gemini 실행 (컨텍스트 %s자, cwd=%s)", f"{len(context_text):,}", cwd)
        # ai.options.gemini — model·approval_mode·instruction·extra_args. 비우면 auto_edit
        cmd = ["gemini",
               "--approval-mode", str(self.options.get("approval_mode") or "auto_edit"),
               "-p", str(self.options.get("instruction") or KICKER)]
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


register(GeminiProvider())
