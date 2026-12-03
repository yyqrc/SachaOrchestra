"""Run Sacha Orchestra's mechanical release steps.

Review, version choice, authorization, and Runtime acceptance stay with their
existing Owners. This script consumes those decisions and stops on failures.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Iterator


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "sacha-orchestra"
DEPLOYMENT_MANIFESTS = {
    ".agents/plugins/marketplace.json",
    "plugins/sacha-orchestra/plugin.json",
    "plugins/sacha-orchestra/.codex-plugin/plugin.json",
}
PRODUCTION_TESTED_MARKDOWN = {
    "plugins/sacha-orchestra/internal/document-project/assets/change-archive.md",
    "plugins/sacha-orchestra/internal/document-project/assets/roadmap.md",
    "plugins/sacha-orchestra/internal/document-project/assets/system-guide.md",
    "plugins/sacha-orchestra/skills/setup-agents/assets/agy/sacha-explorer/agent.md",
    "plugins/sacha-orchestra/skills/setup-agents/assets/agy/sacha-reviewer/agent.md",
}


class ReleaseError(RuntimeError):
    pass


def run(
    *args: str,
    check: bool = True,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            args,
            cwd=cwd or ROOT,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    except OSError as exc:
        raise ReleaseError(f"命令无法启动：{' '.join(args)}\n{exc}") from exc
    if check and result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise ReleaseError(f"命令失败（{result.returncode}）：{' '.join(args)}\n{detail}")
    return result


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return run("git", *args, check=check)


def current_python() -> str:
    return sys.executable


def codex_cli() -> str:
    sys.path.insert(0, str(PLUGIN / "scripts"))
    try:
        from acp_common import find_program
    finally:
        del sys.path[0]
    candidates = ("codex.exe", "codex.cmd") if sys.platform == "win32" else ("codex",)
    if path := find_program(*candidates):
        return path
    raise ReleaseError("未找到可执行的 Codex CLI")


def normalize_candidate_paths(expected: list[str]) -> list[str]:
    normalized: list[str] = []
    for raw_path in expected:
        path = Path(raw_path)
        if path.is_absolute() or ".." in path.parts or raw_path in ("", "."):
            raise ReleaseError(f"`--candidate-path` 必须是仓库内精确相对 path：{raw_path}")
        normalized.append(path.as_posix())
    if len(normalized) != len(set(normalized)):
        raise ReleaseError("`--candidate-path` 不能重复")
    return sorted(normalized)


def require_staged_candidate(expected: list[str]) -> list[str]:
    staged = [path for path in git("diff", "--cached", "--name-only", "-z").stdout.split("\0") if path]
    if not staged:
        raise ReleaseError("没有已暂存的发布文件")
    expected_paths = normalize_candidate_paths(expected)
    missing = sorted(set(expected_paths) - set(staged))
    unexpected = sorted(set(staged) - set(expected_paths))
    if missing or unexpected:
        raise ReleaseError(
            "暂存区与 `--candidate-path` 指定文件不一致："
            f"missing={missing}, unexpected={unexpected}"
        )
    conflicts = [path for path in git("diff", "--name-only", "--diff-filter=U", "-z").stdout.split("\0") if path]
    if conflicts:
        raise ReleaseError(f"存在未解决冲突：{', '.join(conflicts)}")
    unstaged = {
        path for path in git("diff", "--name-only", "-z").stdout.split("\0") if path
    }
    overlap = sorted(set(staged) & unstaged)
    if overlap:
        raise ReleaseError(
            "以下发布文件暂存后又有未暂存修改：" + ", ".join(overlap)
        )
    return staged


def frontmatter(text: str | None) -> str | None:
    if text is None:
        return None
    match = re.match(r"\A---[ \t]*\n.*?\n---[ \t]*(?=\n|\Z)", text, re.DOTALL)
    return match.group() if match else None


def staged_text(path: str, revision: str) -> str | None:
    try:
        result = subprocess.run(
            ("git", "show", f"{revision}:{path}"),
            cwd=ROOT,
            check=False,
            capture_output=True,
        )
    except OSError as exc:
        raise ReleaseError(f"无法读取 staged blob：{path}\n{exc}") from exc
    if result.returncode:
        return None
    try:
        return result.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None


def staged_deltas(staged: list[str]) -> dict[str, tuple[str | None, str | None]]:
    return {
        path: (staged_text(path, "HEAD"), staged_text(path, ""))
        for path in staged
    }


def staged_deleted_paths() -> set[str]:
    # The candidate list may contain only the destination of a detected rename.
    return {
        path
        for path in git(
            "diff", "--cached", "--no-renames", "--name-only", "--diff-filter=D", "-z"
        ).stdout.split("\0")
        if path
    }


def changed_skill_metadata_roots(
    staged: list[str],
    deltas: dict[str, tuple[str | None, str | None]],
    root: Path = ROOT,
    deleted_paths: set[str] | None = None,
) -> list[Path]:
    sources = (
        ("plugins/sacha-orchestra/skills/", root / "plugins" / "sacha-orchestra" / "skills"),
        (".agents/skills/", root / ".agents" / "skills"),
    )
    roots: set[Path] = set()
    deleted_paths = deleted_paths if deleted_paths is not None else set()
    for path in set(staged) | deleted_paths:
        for prefix, skill_root in sources:
            if not path.startswith(prefix) or "/" not in path[len(prefix) :]:
                continue
            relative = path[len(prefix) :]
            name, child = relative.split("/", 1)
            entrypoint = f"{prefix}{name}/SKILL.md"
            if entrypoint in deleted_paths:
                continue
            if path in deleted_paths:
                if (
                    (entrypoint not in deltas or deltas[entrypoint][1] is not None)
                    and (root / entrypoint).is_file()
                ):
                    roots.add(skill_root / name)
                continue
            before, after = deltas[path]
            if (
                child == "SKILL.md"
                and after is not None
                and (before is None or frontmatter(before) != frontmatter(after))
            ):
                roots.add(skill_root / name)
            elif child == "agents/openai.yaml" and after is not None:
                roots.add(skill_root / name)
    return sorted(roots)


def narrow_test_modules(staged: list[str], deleted_paths: set[str]) -> list[str]:
    mappings = (
        ((
            "scripts/release.py",
            "plugins/sacha-orchestra/scripts/acp_common.py",
            "plugins/sacha-orchestra/scripts/omp_acp.py",
            "plugins/sacha-orchestra/scripts/omp_readonly_guard.mjs",
            "plugins/sacha-orchestra/scripts/cbc_acp.py",
            "plugins/sacha-orchestra/adapters/antigravity/scripts/codex_exec.py",
            "plugins/sacha-orchestra/adapters/antigravity/scripts/codex_queue.py",
            "plugins/sacha-orchestra/adapters/codex/scripts/agy_acp.py",
            "tests/test_cli_contracts.py",
        ), "tests.test_cli_contracts"),
        ((
            "scripts/release.py",
            "tests/test_release.py",
            "tests/validate_release_coherence.py",
        ), "tests.test_release"),
        ((
            "scripts/release.py",
            "scripts/validate_skill.py",
            "tests/test_skill_validation.py",
        ), "tests.test_skill_validation"),
        ((
            "plugins/sacha-orchestra/skills/setup-project/scripts/",
            "tests/test_setup_project.py",
            "tests/project_test_support.py",
            "plugins/sacha-orchestra/scripts/project_integration.py",
            "plugins/sacha-orchestra/scripts/template_catalog.py",
        ), "tests.test_setup_project"),
        ((
            "plugins/sacha-orchestra/internal/document-project/scripts/",
            "tests/test_document_project.py",
            "tests/project_test_support.py",
            "plugins/sacha-orchestra/scripts/project_integration.py",
            "plugins/sacha-orchestra/scripts/template_catalog.py",
            "plugins/sacha-orchestra/internal/document-project/assets/change-archive.md",
            "plugins/sacha-orchestra/internal/document-project/assets/system-guide.md",
        ), "tests.test_document_project"),
        ((
            "plugins/sacha-orchestra/internal/document-project/scripts/",
            "plugins/sacha-orchestra/internal/document-project/assets/roadmap.json",
            "plugins/sacha-orchestra/internal/document-project/assets/roadmap.md",
            "plugins/sacha-orchestra/scripts/project_integration.py",
            "plugins/sacha-orchestra/scripts/template_catalog.py",
            "tests/project_test_support.py",
            "tests/test_roadmap_document.py",
        ), "tests.test_roadmap_document"),
        ((
            "plugins/sacha-orchestra/internal/document-project/scripts/",
            "plugins/sacha-orchestra/internal/document-project/assets/project-context.json",
            "plugins/sacha-orchestra/scripts/project_integration.py",
            "tests/project_test_support.py",
            "tests/test_project_context.py",
        ), "tests.test_project_context"),
        (("plugins/sacha-orchestra/skills/setup-agents/scripts/", "tests/test_setup_agents.py"), "tests.test_setup_agents"),
        (("plugins/sacha-orchestra/skills/setup-agents/assets/",), "tests.test_setup_agents"),
        ((
            "plugins/sacha-orchestra/adapters/codex/scripts/agy_acp.py",
            "plugins/sacha-orchestra/scripts/acp_common.py",
            "tests/test_agy_acp.py",
        ), "tests.test_agy_acp"),
        ((
            "plugins/sacha-orchestra/scripts/acp_common.py",
            "plugins/sacha-orchestra/scripts/omp_acp.py",
            "plugins/sacha-orchestra/scripts/omp_readonly_guard.mjs",
            "plugins/sacha-orchestra/skills/setup-agents/assets/agy/",
            "tests/test_omp_acp.py",
        ), "tests.test_omp_acp"),
        ((
            "plugins/sacha-orchestra/scripts/acp_common.py",
            "plugins/sacha-orchestra/scripts/cbc_acp.py",
            "plugins/sacha-orchestra/skills/setup-agents/assets/agy/",
            "tests/test_agy_acp.py",
            "tests/test_cbc_acp.py",
        ), "tests.test_cbc_acp"),
        ((
            "plugins/sacha-orchestra/adapters/antigravity/scripts/codex_exec.py",
            "plugins/sacha-orchestra/scripts/acp_common.py",
            "tests/test_codex_exec.py",
        ), "tests.test_codex_exec"),
        ((
            "plugins/sacha-orchestra/adapters/antigravity/scripts/codex_queue.py",
            "plugins/sacha-orchestra/adapters/antigravity/scripts/codex_exec.py",
            "plugins/sacha-orchestra/scripts/acp_common.py",
            "tests/test_codex_queue.py",
        ), "tests.test_codex_queue"),
        ((
            "plugins/sacha-orchestra/adapters/antigravity/scripts/codex_app_server.py",
            "plugins/sacha-orchestra/scripts/acp_common.py",
            "tests/test_codex_app_server.py",
        ), "tests.test_codex_app_server"),
        ((
            "plugins/sacha-orchestra/skills/setup-project/scripts/",
            "plugins/sacha-orchestra/scripts/project_integration.py",
            "tests/test_skill_loading.py",
            "tests/project_test_support.py",
        ), "tests.test_skill_loading"),
        (
            (
                "tests/test_runtime_scenario_verifiers.py",
                "tests/runtime-scenarios/packs/explore-shared-context-loop/",
                "tests/runtime-scenarios/packs/using-sacha-spec-intake/",
                "tests/runtime-scenarios/packs/roadmap-self-contained-document/",
                "tests/runtime-scenarios/packs/roadmap-spec-task-handoff/",
                "tests/runtime-scenarios/packs/reviewer-semantic-chain/",
            ),
            "tests.test_runtime_scenario_verifiers",
        ),
    )
    modules: set[str] = set()
    deleted_modules = {
        module
        for test_path, module in (
            ("tests/test_release.py", "tests.test_release"),
            ("tests/test_skill_validation.py", "tests.test_skill_validation"),
            ("tests/test_cli_contracts.py", "tests.test_cli_contracts"),
            ("tests/test_setup_project.py", "tests.test_setup_project"),
            ("tests/test_document_project.py", "tests.test_document_project"),
            ("tests/test_roadmap_document.py", "tests.test_roadmap_document"),
            ("tests/test_project_context.py", "tests.test_project_context"),
            ("tests/test_setup_agents.py", "tests.test_setup_agents"),
            ("tests/test_agy_acp.py", "tests.test_agy_acp"),
            ("tests/test_omp_acp.py", "tests.test_omp_acp"),
            ("tests/test_cbc_acp.py", "tests.test_cbc_acp"),
            ("tests/test_codex_exec.py", "tests.test_codex_exec"),
            ("tests/test_codex_queue.py", "tests.test_codex_queue"),
            ("tests/test_codex_app_server.py", "tests.test_codex_app_server"),
            ("tests/test_skill_loading.py", "tests.test_skill_loading"),
            ("tests/test_runtime_scenario_verifiers.py", "tests.test_runtime_scenario_verifiers"),
        )
        if test_path in deleted_paths
    }
    machine_paths = [
        path
        for path in staged
        if (
            Path(path).suffix.lower()
            in {".py", ".ps1", ".js", ".mjs", ".cjs", ".json", ".toml", ".yaml", ".yml"}
            or path in PRODUCTION_TESTED_MARKDOWN
        )
        and path not in DEPLOYMENT_MANIFESTS
        and not path.endswith("/agents/openai.yaml")
    ]
    for path in machine_paths:
        matched = False
        for prefixes, module in mappings:
            if any(path == prefix or path.startswith(prefix) for prefix in prefixes):
                if module not in deleted_modules:
                    modules.add(module)
                matched = True
        if not matched and path not in deleted_paths:
            raise ReleaseError(f"生产脚本缺少最窄测试映射：{path}")
    return sorted(modules)


def validation_commands(
    version: str,
    staged: list[str],
    root: Path = ROOT,
    deltas: dict[str, tuple[str | None, str | None]] | None = None,
    deleted_paths: set[str] | None = None,
) -> list[tuple[str, ...]]:
    if deltas is None:
        deltas = staged_deltas(staged)
    if deleted_paths is None:
        deleted_paths = set()
    python = current_python()
    commands: list[tuple[str, ...]] = [
        (
            python,
            "-B",
            "tests/validate_release_coherence.py",
            "--version",
            version,
            "--phase",
            "candidate",
        ),
    ]
    commands.extend(
        (python, "-B", "-m", "unittest", module)
        for module in narrow_test_modules(staged, deleted_paths)
    )
    skill_roots = changed_skill_metadata_roots(staged, deltas, root, deleted_paths)
    commands.extend(
        (python, "-B", "scripts/validate_skill.py", str(skill_root))
        for skill_root in skill_roots
    )
    return commands


@contextlib.contextmanager
def staged_snapshot() -> Iterator[tuple[Path, str]]:
    tree = git("write-tree").stdout.strip()
    temp_base = ROOT / ".temp"
    temp_base.mkdir(exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix="release-", dir=temp_base) as temp_dir:
            temp_root = Path(temp_dir)
            archive = temp_root / "candidate.tar"
            snapshot = temp_root / "tree"
            snapshot.mkdir()
            git("archive", "--format=tar", f"--output={archive}", tree)
            with tarfile.open(archive, "r") as package:
                package.extractall(snapshot, filter="data")
            archive.unlink()
            yield snapshot, tree
    finally:
        try:
            temp_base.rmdir()
        except OSError:
            pass


def run_validation(
    command: tuple[str, ...],
    cwd: Path,
) -> dict[str, object]:
    started = time.perf_counter()
    result = run(*command, check=False, cwd=cwd)
    return {
        "command": list(command),
        "returncode": result.returncode,
        "stdout": result.stdout.strip(),
        "stderr": result.stderr.strip(),
        "duration_seconds": round(time.perf_counter() - started, 3),
    }


def prepare(version: str, expected: list[str]) -> None:
    started = time.perf_counter()
    staged = require_staged_candidate(expected)
    deleted_paths = staged_deleted_paths()
    deltas = staged_deltas(staged)
    with staged_snapshot() as (snapshot, tree):
        commands = validation_commands(
            version, staged, snapshot, deltas, deleted_paths
        )
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(commands)) as pool:
            futures = [pool.submit(run_validation, command, snapshot) for command in commands]
            results = [future.result() for future in futures]
    failures = [result for result in results if result["returncode"] != 0]
    if failures:
        raise ReleaseError("验证失败：\n" + json.dumps(failures, ensure_ascii=False))
    print(
        json.dumps(
            {
                "phase": "candidate",
                "version": version,
                "tree": tree,
                "files": staged,
                "validation": results,
                "duration_seconds": round(time.perf_counter() - started, 3),
                "status": "pass",
            },
            ensure_ascii=False,
        )
    )


def remote_commit(remote: str, reference: str) -> str:
    output = git("ls-remote", remote, reference).stdout.strip()
    return output.split("\t", 1)[0] if output else ""


def publish(version: str, review: str, message: str, remote: str, expected: list[str]) -> None:
    started = time.perf_counter()
    staged = require_staged_candidate(expected)
    timings: dict[str, float] = {}
    tag = f"v{version}"
    if git("tag", "--list", tag).stdout.strip():
        raise ReleaseError(f"Tag 已存在：{tag}")
    phase_started = time.perf_counter()
    with staged_snapshot() as (snapshot, tree):
        run(
            current_python(),
            "-B",
            "tests/validate_release_coherence.py",
            "--version",
            version,
            "--phase",
            "candidate",
            cwd=snapshot,
        )
    timings["candidate_validation"] = round(time.perf_counter() - phase_started, 3)
    phase_started = time.perf_counter()
    git("commit", "-m", message)
    timings["commit"] = round(time.perf_counter() - phase_started, 3)
    phase_started = time.perf_counter()
    git("tag", "-a", tag, "-m", f"Sacha Orchestra {version}")
    timings["tag"] = round(time.perf_counter() - phase_started, 3)
    phase_started = time.perf_counter()
    run(current_python(), "-B", "tests/validate_release_coherence.py", "--version", version, "--phase", "release")
    timings["release_validation"] = round(time.perf_counter() - phase_started, 3)
    branch = git("branch", "--show-current").stdout.strip()
    if not branch:
        raise ReleaseError("detached HEAD 不能发布")
    phase_started = time.perf_counter()
    git("push", "--atomic", remote, branch, tag)
    timings["push"] = round(time.perf_counter() - phase_started, 3)
    phase_started = time.perf_counter()
    head = git("rev-parse", "HEAD").stdout.strip()
    if remote_commit(remote, f"refs/heads/{branch}") != head or remote_commit(remote, f"refs/tags/{tag}^{{}}") != head:
        raise ReleaseError("远端分支或解引用 Tag 未指向 HEAD")
    timings["remote_verification"] = round(time.perf_counter() - phase_started, 3)
    print(
        json.dumps(
            {
                "phase": "release",
                "version": version,
                "review": review,
                "tree": tree,
                "files": staged,
                "commit": head,
                "branch": branch,
                "tag": tag,
                "remote": remote,
                "remote_verified": True,
                "timings": timings,
                "duration_seconds": round(time.perf_counter() - started, 3),
                "status": "pass",
            }
        )
    )


def tree_hashes(root: Path) -> dict[str, str]:
    import hashlib

    hashes: dict[str, str] = {}
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        hashes[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def install(version: str) -> None:
    started = time.perf_counter()
    codex = codex_cli()
    marketplace_path = ROOT / ".agents" / "plugins" / "marketplace.json"
    try:
        marketplace_data = json.loads(marketplace_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReleaseError(f"无法读取市场清单：{marketplace_path}\n{exc}") from exc
    marketplace = marketplace_data.get("name") if isinstance(marketplace_data, dict) else None
    if not isinstance(marketplace, str) or re.fullmatch(r"[A-Za-z0-9_-]+", marketplace) is None:
        raise ReleaseError(f"市场清单 name 必须非空且仅含 ASCII 字母、数字、下划线或连字符：{marketplace_path}")
    try:
        result = run(codex, "plugin", "add", f"sacha-orchestra@{marketplace}", "--json")
    except ReleaseError as exc:
        if "拒绝访问" in str(exc) or "os error 5" in str(exc):
            raise ReleaseError(
                "安装被拒绝访问。确认并处理实际的权限或进程占用后，再运行 install。保留缓存现状。\n"
                f"{exc}"
            ) from exc
        raise
    payload = json.loads(result.stdout)
    installed_path = Path(payload.get("installedPath", ""))
    if payload.get("version") != version or not installed_path.is_dir():
        raise ReleaseError("安装版本或 path 与目标 release 不一致")
    listing = run(codex, "plugin", "list").stdout
    expected = re.compile(rf"^sacha-orchestra@{re.escape(marketplace)}\s+installed, enabled\s+{re.escape(version)}\s+", re.MULTILINE)
    if not expected.search(listing):
        raise ReleaseError("插件列表未显示目标安装版本")
    source_hashes = tree_hashes(PLUGIN)
    cache_hashes = tree_hashes(installed_path)
    if source_hashes != cache_hashes:
        raise ReleaseError("安装 cache 与插件源码不一致")
    print(
        json.dumps(
            {
                "phase": "install",
                "version": version,
                "path": str(installed_path),
                "files": len(source_hashes),
                "duration_seconds": round(time.perf_counter() - started, 3),
                "status": "pass",
            }
        )
    )


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="执行 Sacha Orchestra 已批准的机械发布步骤")
    commands = root.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser("prepare")
    prepare_parser.add_argument("--version", required=True)
    prepare_parser.add_argument("--candidate-path", action="append", required=True)
    publish_parser = commands.add_parser("publish")
    publish_parser.add_argument("--version", required=True)
    publish_parser.add_argument("--review", choices=("reused", "accepted", "not-required"), required=True)
    publish_parser.add_argument("--message", required=True)
    publish_parser.add_argument("--remote", default="origin")
    publish_parser.add_argument("--candidate-path", action="append", required=True)
    install_parser = commands.add_parser("install")
    install_parser.add_argument("--version", required=True)
    return root


def main() -> int:
    args = parser().parse_args()
    try:
        if args.command == "prepare":
            prepare(args.version, args.candidate_path)
        elif args.command == "publish":
            publish(args.version, args.review, args.message, args.remote, args.candidate_path)
        else:
            install(args.version)
    except (ReleaseError, json.JSONDecodeError) as exc:
        print(f"release_status=fail\n{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
