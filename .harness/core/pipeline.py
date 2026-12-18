"""AI 실행 파이프라인 공통 골격 — 생성 커맨드(new-api·new-service 등)가 공유한다.

단계: 모듈 확인 → 컨텍스트 조립(context/builder) → 토큰 예산 → 최종 컨텍스트 저장
     → 안전 가드(git 작업 트리) → AI 실행(runners) → 변경 확인(git) → Mutation
     Guard·공유 파일 위험 → 컴파일/테스트 → 결과 보고(report.json).

커맨드에는 작업 특화분만 남긴다: 입력 검증, 예제/추가 파일 선정, 요청문(request)
작성, 검증 gradle 태스크 결정. 나머지는 전부 여기다 — 사본은 낡는다.

병렬·워크트리 원칙:
- 모든 쓰기는 **현재 프로젝트 루트의 _workspace/runs/{run-id}/** 아래다.
  전역(홈 디렉토리) 상태가 없고, 같은 워크트리에서 동시에 돌아도 run-id 로 갈린다.
- git 은 읽기만 한다 (status·diff·rev-parse). reset/clean/checkout/commit 은 없다.
- AI 는 git 작업 트리가 깨끗할 때만 실행한다 (--allow-dirty 로만 우회) —
  실행 주체가 사람이든 Orca 의 어느 에이전트든 같은 가드를 받는다.
"""

import hashlib
import json
import os
import secrets
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import runners
from context.builder import ContextBuilder, Limits
from core import contracts, log, mutation, proc, security, test_context
from core.errors import EXIT_ENVIRONMENT, EXIT_FAILURE, EXIT_OK, EnvError, HarnessError
from core.project import worktree_info

_log = log.get("pipeline")

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"
_MARK = {OK: "✓", WARN: "△", FAIL: "✗", SKIP: "·"}


def new_run_id():
    """실행 격리 단위 — 같은 워크트리 안의 병렬 실행도 이걸로 갈린다."""
    return time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


# report.json 없이 이만큼 손대지 않은 run 은 중단된 것으로 본다 — AI 호출 제한(기본 900초)
# 보다 훨씬 길게 잡아, 도는 중인 실행이 정리에 걸리지 않게 한다 (이슈 #225)
RUN_STALE_SECONDS = 24 * 3600


def _last_modified(run_dir):
    """run 디렉터리와 그 안 파일의 가장 늦은 수정 시각. 못 읽으면 지금으로 본다(보존)."""
    try:
        return max([run_dir.stat().st_mtime]
                   + [f.stat().st_mtime for f in run_dir.iterdir()])
    except OSError:
        return time.time()


@dataclass
class Step:
    name: str
    status: str
    detail: str = ""


@dataclass
class PipelineResult:
    run_id: str = ""
    steps: list = field(default_factory=list)
    bundle: object = None
    context_path: Path = None
    report_path: Path = None
    ai_output: str = None
    changes: list = field(default_factory=list)  # porcelain 라인
    mutation: object = None  # MutationReport
    module_name: str = None
    module_rel: str = ""
    contract_impact: object = None  # core.contracts.evaluate 결과 (없으면 None)
    security: list = field(default_factory=list)  # core.security.scan_paths 결과
    test_context: list = field(default_factory=list)  # core.test_context.scan_paths 결과
    error: str = None
    exit_code: int = EXIT_OK

    def step(self, name, status, detail=""):
        self.steps.append(Step(name, status, detail))
        _log.debug("step %s: %s %s", name, status, detail)

    def print_report(self):
        for s in self.steps:
            print(f"  {_MARK[s.status]} {s.name:<14} {s.detail}")

    def files_by_kind(self):
        created, modified, deleted = [], [], []
        for line in self.changes:
            status, path = mutation.parse_porcelain(line)
            if "D" in status:
                deleted.append(path)
            elif status.strip() == "??" or "A" in status:
                created.append(path)
            else:
                modified.append(path)
        return created, modified, deleted


class AIPipeline:
    def __init__(self, ws, task, provider_name=None, limits=None):
        self.ws = ws
        self.task = task
        self.builder = ContextBuilder(ws, limits)
        self.provider_name = provider_name or str(ws.config.get("ai.provider", "claude"))
        self.timeout = int(ws.config.get("ai.timeout_seconds", 900) or 900)
        self.run_id = new_run_id()
        # 마지막 git 추적이 실패한 사유 — (False, []) 만으로는 Git 부재·무효 저장소·
        # dubious ownership 이 갈리지 않아 환경 문제를 추적할 수 없다 (이슈 #223)
        self.git_error = None

    @property
    def run_dir(self):
        return self.ws.workspace_dir / "runs" / self.run_id

    # ── 개별 단계 (커맨드가 조합·주입한다) ────────────────────────────

    def build_context(self, *, module=None, domain=None, request_text=None,
                      extras=None, include_diff=None, build_log=None, budget_tokens=None):
        return self.builder.build(
            task=self.task, module=module, domain=domain, request_text=request_text,
            extras=extras, include_diff=include_diff, build_log=build_log,
            budget_tokens=budget_tokens)

    def save_context(self, bundle):
        """최종 컨텍스트를 run 디렉토리에 남긴다 — AI 호출 전 사람이 확인하는 산출물."""
        self.run_dir.mkdir(parents=True, exist_ok=True)
        path = self.run_dir / f"context-{self.task}.md"
        path.write_text(bundle.to_markdown(), encoding="utf-8")
        return path

    def git_status(self):
        """(추적 가능 여부, 변경 경로 목록) — **현재 루트(워크트리)만** 본다."""
        if not self._git_available():
            return False, []
        # core.quotepath=false — 기본값(true)이면 비ASCII(한글) 경로가
        # "\355\225\234.java" 식 octal 로 이스케이프되어 나와 Mutation 정책 매칭·
        # _workspace 필터·보고서가 전부 깨진다. 한국어 프로젝트에서는 상시 조건이다.
        # -uall — 미추적 디렉토리를 "dir/" 한 줄로 접지 않고 파일 단위로 나열한다.
        # 접힌 채로는 그 안에 새 파일이 생겨도 porcelain 라인이 그대로라 감지 불가.
        r = proc.run(["git", "-C", str(self.ws.root), "-c", "core.quotepath=false",
                      "status", "--porcelain", "-uall"])
        if not r.ok:
            self.git_error = f"git status 실패: {r.tail(1) or f'exit {r.returncode}'}"
            return False, []
        self.git_error = None
        # 파이프라인 자신의 산출물(_workspace/)은 오염으로 세지 않는다 —
        # 컨텍스트 저장이 안전 가드를 걸어 넘어뜨리면 안 된다
        ws_name = self.ws.workspace_dir.name
        entries = []
        for ln in r.stdout.splitlines():
            if not ln.strip():
                continue
            path = ln[3:].strip().strip('"')
            if path == ws_name or path.startswith(ws_name + "/"):
                continue
            entries.append(ln)
        return True, entries

    def git_diff_base(self, ref):
        """(추적 가능 여부, 변경 경로 목록) — ``ref...HEAD`` 의 **커밋된** 변경.

        CI 클린 체크아웃에는 미커밋 변경이 없어 git_status 가 0건을 낸다 — PR 이
        바꾼 것은 커밋 안에 있다 (ADR 0019: 기준 없이 돌리면 Mutation·보안 판정이
        스킵된 채 초록불이 켜지는 공허 통과다). three-dot 은 merge-base 대비라
        대상 브랜치의 진행이 이 변경으로 섞이지 않는다.

        라인은 porcelain 모양(``XY <path>``)으로 만들어 하류(mutation·security·
        contracts)가 미커밋 경로와 같은 계약으로 읽는다. rename 은 porcelain 과
        같이 ``R  old -> new`` 로 편다 (parse_porcelain 이 새 경로를 취한다).

        기준 ref 가 없으면 **판정을 시작하지 않는다** (EnvError → exit 2) —
        조용히 미커밋 폴백하면 CI 에서 그게 바로 공허 통과다.
        """
        if not self._git_available():
            return False, []
        r = proc.run(["git", "-C", str(self.ws.root), "-c", "core.quotepath=false",
                      "diff", "--name-status", f"{ref}...HEAD"])
        if not r.ok:
            raise EnvError(
                f"--base 기준을 해석할 수 없다 — git diff {ref}...HEAD: {r.tail(1)}",
                hint="ref 가 로컬에 있어야 한다. CI 는 fetch-depth: 0 (또는 대상 브랜치 fetch) 이 필요하다")
        ws_name = self.ws.workspace_dir.name
        entries = []
        for ln in r.stdout.splitlines():
            parts = [p.strip().strip('"') for p in ln.split("\t")]
            if len(parts) < 2 or not parts[0]:
                continue
            st = parts[0][0]
            if len(parts) >= 3:  # R100/C75 old new — porcelain 의 rename 모양으로
                shaped = f"{st}  {parts[1]} -> {parts[2]}"
                path = parts[2]
            else:
                shaped = f"{st}  {parts[1]}"
                path = parts[1]
            if path == ws_name or path.startswith(ws_name + "/"):
                continue
            entries.append(shaped)
        return True, entries

    def _git_available(self):
        if proc.which("git") is None:
            self.git_error = "git 실행 파일이 PATH 에 없다"
            return False
        if not (self.ws.root / ".git").exists():
            self.git_error = f".git 이 없다 — git 저장소가 아니다: {self.ws.root}"
            return False
        self.git_error = None
        return True

    def _content_digests(self, lines):
        """porcelain 라인들의 파일 내용 지문 — --allow-dirty 재편집 감지용."""
        out = {}
        for ln in lines:
            _, path = mutation.parse_porcelain(ln)
            f = self.ws.root / path
            try:
                if f.is_file():
                    out[path] = hashlib.sha1(f.read_bytes()).hexdigest()
            except OSError:
                pass
        return out

    def _collect_changes(self, before, before_digests, after):
        """AI 실행 전후 porcelain 차이 + 재편집된 기존 더러운 파일.

        라인 차집합만 보면 이미 ` M x` 였던 파일을 AI 가 더 고쳐도 라인이
        문자열로 동일해 사라진다 — 그 파일만 고친 실행은 실제로 일했는데
        "변경 없음" FAIL 로 끝난다. 내용 지문 비교로 그 부류를 되살린다.
        """
        changed = set(after) - before
        for ln in after:
            if ln not in before:
                continue
            _, path = mutation.parse_porcelain(ln)
            old = before_digests.get(path)
            if old is None:
                continue
            f = self.ws.root / path
            try:
                if f.is_file() and hashlib.sha1(f.read_bytes()).hexdigest() != old:
                    changed.add(ln)
            except OSError:
                pass
        return sorted(changed)

    def run_ai(self, context_text):
        provider = runners.get_provider(self.provider_name)
        if not provider.available():
            raise EnvError(
                f"AI provider '{provider.name}' 를 실행할 수 없다 (CLI 미설치)",
                hint="--no-ai 로 컨텍스트만 만들거나, provider CLI 를 설치한다")
        # provider 별 설정 주입 — 모델명·추가 플래그를 넘길 통로가 없으면
        # 두 번째 어댑터(codex·gemini)를 붙이는 순간 막힌다
        provider.configure(self.ws.config.get(f"ai.options.{provider.name}", {}))
        return provider.run(context_text, cwd=self.ws.root, timeout=self.timeout)

    def gradle_verify(self, tasks):
        """(status, detail). gradle wrapper 로 태스크를 돌린다 — 없으면 skip."""
        root = self.ws.root
        wrapper = None
        if sys.platform == "win32" and (root / "gradlew.bat").is_file():
            wrapper = root / "gradlew.bat"
        elif (root / "gradlew").is_file():
            wrapper = root / "gradlew"
        if wrapper is None:
            return SKIP, "gradlew 없음 — 컴파일 검증 생략 (수동 확인 필요)"
        cmd = [str(wrapper), *tasks, "-q"]
        # POSIX 에서 gradlew 에 실행 비트가 없으면(zip 해제·비 git 복사) which 가
        # 못 찾아 "실행 파일이 없다" 로 죽는다 — smoke.sh 와 같은 sh 우회를 쓴다
        if sys.platform != "win32" and not os.access(wrapper, os.X_OK):
            cmd = ["sh", str(wrapper), *tasks, "-q"]
        r = proc.run(cmd, cwd=root, timeout=600)
        if r.ok:
            return OK, f"{' '.join(tasks)} 통과"
        return FAIL, f"{' '.join(tasks)} 실패:\n{r.tail(15)}"

    def evaluate_mutation(self, res):
        """변경 목록을 정책으로 분류하고 단계·결과에 남긴다. 막지 않는다 — 표시한다."""
        res.mutation = mutation.evaluate(
            res.changes, task=self.task, module_rel=res.module_rel, root=self.ws.root)
        m = res.mutation
        if m.violations:
            res.step("mutation", WARN,
                     f"정책 밖 변경 {len(m.violations)}건: " + ", ".join(m.violations[:5]))
        else:
            detail = f"허용 {len(m.allowed)}"
            if m.conditional:
                detail += f" / 조건부 {len(m.conditional)} ({', '.join(m.conditional[:3])})"
            res.step("mutation", OK, detail)
        if m.shared:
            res.step("shared", WARN,
                     f"공유 파일 변경 {len(m.shared)}건 — 머지 충돌 위험 {m.merge_risk}: "
                     + ", ".join(s["path"] for s in m.shared[:5]))
        else:
            res.step("shared", OK, "공유 파일 변경 없음")
        self.evaluate_contracts(res)
        self.evaluate_security(res)
        self.evaluate_context(res)


    def evaluate_security(self, res):
        """변경분의 보안 정적 판정 (conventions/security.md).

        **막는다 — 표시하지 않는다.** mutation·contract 와 다른 저울인 이유:
        그 둘은 "이 변경이 이 작업 범위인가"라는 판단 작업이라 사람이 diff 를
        읽어야 하지만, 매퍼의 ``${}`` 와 yml 의 평문 시크릿은 **판단이 필요 없는
        객관적 결함**이다 (컴파일 실패와 같은 칸). 예외가 필요하면 코드에
        ``SECURITY-OK: 사유`` 를 남기는 길이 이미 열려 있고, 그 선언은 diff 에
        남아 리뷰가 읽는다. 판정 실패는 ADR 0011 의 판정기 계약대로 종료 코드 1 이다.
        """
        paths = [mutation.parse_porcelain(ln)[1] for ln in res.changes]
        try:
            found = security.scan_paths(self.ws.root, paths)
        except OSError as e:  # 판정 실패가 본 작업을 끊으면 안 된다
            _log.warning("보안 판정 실패: %s", e)
            res.step("security", WARN, "판정 실패 — 미실행 (통과로 세지 않는다)")
            return
        res.security = found
        if not found:
            res.step("security", OK, "매퍼 바인딩·시크릿 하드코딩 없음")
            return
        sql = [f for f in found if f["kind"] == "sql"]
        sec = [f for f in found if f["kind"] == "secret"]
        parts = []
        if sql:
            parts.append("매퍼 ${} 문자열 치환 %d건 (SQL 인젝션): %s"
                         % (len(sql), ", ".join(f"{f['path']}:{f['line']}" for f in sql[:3])))
        if sec:
            parts.append("시크릿 하드코딩 %d건 (커밋되면 이력에서 안 지워진다 — 회전이 대응): %s"
                         % (len(sec), ", ".join(f"{f['path']}:{f['line']}" for f in sec[:3])))
        parts.append("정당한 예외면 그 줄에 'SECURITY-OK: 사유'")
        res.step("security", FAIL, " · ".join(parts))
        res.exit_code = EXIT_FAILURE

    def evaluate_context(self, res):
        """변경분 테스트 소스의 컨텍스트 분열 판정 (ADR h0118).

        security 와 같은 저울로 **막는다.** 표시는 에이전트가 넘어가고, 정당한 예외는
        파일의 ``CONTEXT-OK: 사유`` 라는 길이 이미 열려 있어 막아도 정당한 작업을 막지 않는다.
        """
        paths = [mutation.parse_porcelain(ln)[1] for ln in res.changes]
        try:
            found = test_context.scan_paths(self.ws.root, paths)
        except OSError as e:  # 판정 실패가 본 작업을 끊으면 안 된다
            _log.warning("테스트 컨텍스트 판정 실패: %s", e)
            res.step("test-context", WARN, "판정 실패 — 미실행 (통과로 세지 않는다)")
            return
        res.test_context = found
        if not found:
            res.step("test-context", OK, "테스트 클래스의 컨텍스트 설정 직접 선언 없음")
            return
        shown = ", ".join(
            f"{f['path']}(" + " ".join("@" + a for a in f["annotations"]) + ")"
            for f in found[:3])
        more = f" 외 {len(found) - 3}파일" if len(found) > 3 else ""
        res.step("test-context", FAIL, " · ".join([
            f"테스트 클래스가 컨텍스트 설정을 직접 선언 {len(found)}파일"
            f" (컨텍스트가 클래스마다 따로 뜬다): {shown}{more}",
            "고치는 법: 서비스의 공통 베이스 {Service}IntegrationTestBase 를 상속하고"
            " 대역은 @Autowired 로 받는다. 데이터는 클래스 단위 @Sql 의 schema.sql 재적재로"
            " 초기화한다. 베이스가 아직 없으면 먼저 만든다",
            "정당한 예외면 그 파일에 'CONTEXT-OK: 사유'",
            "규칙: claude_docs/playbooks/write-tests.md",
        ]))
        res.exit_code = EXIT_FAILURE

    def evaluate_contracts(self, res):
        """제공 계약에 소비자가 등록된 도메인을 건드렸는지 표시한다.

        차단하지 않는다 — 파괴적 변경인지는 diff 를 읽어야 아는 판단 작업이다.
        표는 "누구에게 알릴지"를 알려줄 뿐이고(contracts.md 자신의 서술), 이
        단계는 그 표를 **실제로 읽는 유일한 기계**다.
        """
        paths = [mutation.parse_porcelain(ln)[1] for ln in res.changes]
        try:
            res.contract_impact = contracts.evaluate(self.ws.root, paths)
        except OSError as e:  # 판정 실패가 본 작업을 끊으면 안 된다
            _log.warning("계약 영향 판정 실패: %s", e)
            return
        ci = res.contract_impact
        if not ci:
            return  # 제공 표가 비었다 = 판정할 계약이 없다 (단계를 만들지 않는다)
        if ci["impacted"]:
            names = {i["endpoint"] for i in ci["impacted"]}
            who = {i["consumer"] for i in ci["impacted"]}
            res.step("contract", WARN,
                     f"소비자 있는 계약의 도메인 변경 {len(ci['impacted'])}건 — "
                     + ", ".join(sorted(names)[:3])
                     + f" (소비자: {', '.join(sorted(who)[:3])}) · 파괴적이면 소비 측에 알린다")
        else:
            res.step("contract", OK, f"제공 계약 {ci['rows']}건 — 해당 도메인 변경 없음")
        if ci["unmapped"]:
            # 못 본 것을 "영향 없음" 으로 침묵하면 이 가드가 지키려는 것과 같은 구멍이 된다
            res.step("contract-unmapped", WARN,
                     "컨트롤러를 찾지 못한 계약 행 — 영향 판정 불가: "
                     + ", ".join(ci["unmapped"][:5]))

    def report_dict(self, res):
        created, modified, deleted = res.files_by_kind()
        s = res.bundle.stats() if res.bundle else {}
        return {
            "success": res.exit_code == EXIT_OK and res.error is None,
            "command": self.task,
            "run_id": self.run_id,
            "project_root": str(self.ws.root),
            "worktree": worktree_info(self.ws.root),
            "target_module": res.module_name or res.module_rel or None,
            "steps": [{"name": st.name, "status": st.status, "detail": st.detail}
                      for st in res.steps],
            "changed_files": [mutation.parse_porcelain(ln)[1] for ln in res.changes],
            "created_files": created,
            "modified_files": modified,
            "deleted_files": deleted,
            "mutation": res.mutation.to_dict() if res.mutation else None,
            "shared_file_changes": res.mutation.shared if res.mutation else [],
            "contract_impact": res.contract_impact,
            "security_findings": res.security,
            "context_findings": res.test_context,
            "context_summary": res.bundle.summary() if res.bundle else None,
            "context_file": str(res.context_path) if res.context_path else None,
            "validation": next((st.status for st in res.steps if st.name == "verify"), None),
            "warnings": [f"{st.name}: {st.detail}" for st in res.steps if st.status == WARN],
            "error": res.error,
            # success 하나로는 실패(1)와 미실행(2)이 갈리지 않는다 — 소비자가 "규약을
            # 어겼다" 와 "판정을 받지 않았다" 를 다르게 다루려면 이 값을 읽는다 (이슈 #97)
            "exit_code": res.exit_code,
        }

    def write_report(self, res):
        """실행별 report.json — Orca 든 사람이든 이 파일 하나로 결과를 읽는다."""
        try:
            self.run_dir.mkdir(parents=True, exist_ok=True)
            res.report_path = self.run_dir / "report.json"
            res.report_path.write_text(
                json.dumps(self.report_dict(res), ensure_ascii=False, indent=2),
                encoding="utf-8")
        except OSError as e:  # 보고 실패가 본 작업 결과를 바꾸면 안 된다
            _log.warning("report.json 저장 실패: %s", e)
        self._finalize_runs()

    def _finalize_runs(self):
        """latest 포인터 갱신 + 오래된 run 정리.

        runs/ 는 실행마다 쌓이는데 정리 수단이 없어 무한 누적이었고, 외부 도구가
        최신 실행을 찾으려면 run-id 를 직접 파싱해야 했다. 잠금 없이 병렬 안전 —
        report.json 은 실행의 마지막에 쓰이므로 그것이 있는 run 만 완료로 세고, 완료된
        run 중 최신 keep 개 밖만 지운다. report.json 이 없는 run 은 아직 도는 중이라
        개수로는 지우지 않는다 — 긴 실행 하나가 컨텍스트를 저장한 뒤 늦게 시작한 빠른
        실행 keep 개가 끝나면 그 실행의 폴더가 지워졌다 (이슈 #225). 다만 마지막 수정이
        RUN_STALE_SECONDS 를 넘긴 미완료 run 은 중단된 것으로 보고 지운다.
        """
        runs = self.ws.workspace_dir / "runs"
        try:
            (runs / "latest").write_text(self.run_id + "\n", encoding="utf-8")
        except OSError as e:
            _log.warning("latest 포인터 갱신 실패: %s", e)
        try:
            keep = int(self.ws.config.get("runs.keep", 20) or 0)
        except (TypeError, ValueError):
            keep = 20
        if keep <= 0:  # 0 이하 = 무제한 보존
            return
        try:
            dirs = sorted(d for d in runs.iterdir() if d.is_dir())
        except OSError:
            return
        done = [d for d in dirs if (d / "report.json").is_file()]
        now = time.time()
        stale = [d for d in dirs
                 if d not in done and now - _last_modified(d) > RUN_STALE_SECONDS]
        for d in done[:-keep] + stale:
            if d.name == self.run_id:  # 같은 초의 hex 순서로 자기가 밀려도 자기는 안 지운다
                continue
            shutil.rmtree(d, ignore_errors=True)
            _log.debug("오래된 run 정리: %s", d.name)

    # ── 표준 실행 흐름 ────────────────────────────────────────────────

    def run(self, *, module=None, domain=None, request_text, extras=None,
            include_diff=None, build_log=None, budget_tokens=None,
            no_ai=False, allow_dirty=False, verify_tasks=None):
        """모듈 확인부터 검증까지의 표준 흐름. 어떤 경로로 끝나도 report.json 을 남긴다."""
        res = PipelineResult(run_id=self.run_id)
        try:
            self._execute(res, module=module, domain=domain, request_text=request_text,
                          extras=extras, include_diff=include_diff, build_log=build_log,
                          budget_tokens=budget_tokens, no_ai=no_ai,
                          allow_dirty=allow_dirty, verify_tasks=verify_tasks)
        except HarnessError as e:
            res.error = str(e)
            res.exit_code = e.exit_code
            self.write_report(res)
            raise
        self.write_report(res)
        return res

    def _execute(self, res, *, module, domain, request_text, extras,
                 include_diff, build_log, budget_tokens, no_ai, allow_dirty, verify_tasks):
        bundle = self.build_context(
            module=module, domain=domain, request_text=request_text, extras=extras,
            include_diff=include_diff, build_log=build_log, budget_tokens=budget_tokens)
        res.bundle = bundle
        res.module_name = bundle.module
        if bundle.module and bundle.module != ".":
            res.module_rel = bundle.module.replace(":", "/")
        s = bundle.stats()
        res.step("context", OK,
                 f"{s['files']}파일 ~{s['tokens']:,} tokens"
                 + (f" (예산 제거 {s['removed']}건)" if s["removed"] else ""))

        res.context_path = self.save_context(bundle)
        res.step("context-save", OK, str(res.context_path.relative_to(self.ws.root)))

        if no_ai:
            res.step("ai", SKIP, "--no-ai — 컨텍스트 검토 후 다시 실행한다")
            return

        # 안전 가드 — AI 편집 전 작업 트리가 깨끗해야 diff 검토·롤백이 가능하다
        trackable, dirty = self.git_status()
        if trackable and dirty and not allow_dirty:
            res.step("safety", FAIL, f"작업 트리에 미커밋 변경 {len(dirty)}건")
            res.exit_code = EXIT_FAILURE
            raise HarnessError(
                "git 작업 트리가 깨끗하지 않다 — AI 편집분을 구분할 수 없다",
                hint="변경을 커밋/스태시하거나 --allow-dirty 로 명시적으로 우회한다")
        if not trackable:
            res.step("safety", WARN, "git 추적 불가 — 변경 확인·롤백 수단이 없다")
        else:
            res.step("safety", OK,
                     "작업 트리 깨끗함" if not dirty else f"--allow-dirty (기존 변경 {len(dirty)}건)")
        before = set(dirty)
        # --allow-dirty 실행에서만 의미 있다 — 깨끗한 트리는 before 가 비어 있다
        before_digests = self._content_digests(dirty) if dirty else {}

        try:
            ai = self.run_ai(bundle.to_markdown())
        except EnvError as e:
            # 타임아웃·CLI 부재 — 타임아웃이면 파일이 반쯤 편집됐을 수 있으므로
            # 조용히 죽지 않고 변경 목록까지 보고한 뒤 환경 코드로 끝낸다
            res.step("ai", FAIL, str(e))
            if trackable:
                _, after = self.git_status()
                res.changes = self._collect_changes(before, before_digests, after)
                if res.changes:
                    res.step("changes", WARN,
                             f"중단 시점까지 변경 {len(res.changes)}건 — git diff 로 검토한다")
                    self.evaluate_mutation(res)
            res.error = str(e)
            res.exit_code = EXIT_ENVIRONMENT
            return
        res.ai_output = ai.output
        res.step("ai", OK if ai.ok else FAIL,
                 f"{ai.provider} exit {ai.returncode} ({ai.duration:.0f}s)")
        if not ai.ok:
            res.exit_code = EXIT_FAILURE
            return

        if trackable:
            _, after = self.git_status()
            res.changes = self._collect_changes(before, before_digests, after)
            if res.changes:
                res.step("changes", OK, f"변경 {len(res.changes)}건")
                self.evaluate_mutation(res)
            else:
                res.step("changes", FAIL, "AI 실행 후 변경된 파일이 없다")
                res.exit_code = EXIT_FAILURE
                return
        else:
            res.step("changes", WARN, "git 없음 — 변경 목록을 만들 수 없다")

        if verify_tasks:
            status, detail = self.gradle_verify(verify_tasks)
            res.step("verify", status, detail)
            if status == FAIL:
                res.exit_code = EXIT_FAILURE
        else:
            res.step("verify", SKIP, "검증 태스크 미지정")


def print_result(title, result, *, no_ai=False, verbose=False):
    """커맨드 공통 결과 출력 — 커맨드마다 같은 출력 로직을 복제하지 않는다."""
    print(f"== {title} ==")
    result.print_report()
    if result.report_path:
        print(f"  · {'report':<14} {result.report_path}")
    if no_ai and result.context_path:
        print(f"\n컨텍스트 검토: {result.context_path}")
        print("문제 없으면 --no-ai 를 빼고 다시 실행한다")
    if result.changes:
        print("\n변경된 파일:")
        for line in result.changes:
            print(f"  {line}")
    if result.mutation and (result.mutation.violations or result.mutation.shared):
        m = result.mutation
        print(f"\nChange Risk  (머지 충돌 위험: {m.merge_risk})")
        for v in m.violations:
            print(f"  정책 밖   : {v}")
        for sf in m.shared:
            print(f"  공유 파일 : {sf['path']}  [{sf['risk']}]")
    ci = result.contract_impact
    if ci and ci["impacted"]:
        print("\n계약 영향  (contracts.md 제공 표 — 차단 아님, 통지 대상이다)")
        for i in ci["impacted"]:
            print(f"  {i['endpoint']}  ← {i['consumer']}   ({i['path']})")
        print("  파괴적 변경(필드명·타입·경로·필수 강화)이면 소비 측에 알린다 — contracts.md '계약을 바꿀 때'")
    if verbose and result.ai_output:
        print("\n[AI 출력 꼬리]")
        print("\n".join(result.ai_output.splitlines()[-10:]))
