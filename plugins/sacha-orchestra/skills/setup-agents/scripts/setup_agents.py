"""Safely plan and install Sacha-owned custom Agents."""

from __future__ import annotations

import argparse
import difflib
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping


sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from atomic_file import AtomicWriteConflict, change_file
finally:
    del sys.path[0]


OWNER_MARKER = "# managed-by: sacha-orchestra/setup-agents"
RESEARCHER_TARGET_RELATIVE = Path("agents") / "sacha-researcher.toml"
RESEARCHER_TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "sacha-researcher.toml"
REVIEWER_TARGET_RELATIVE = Path("agents") / "sacha-reviewer.toml"
REVIEWER_TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "sacha-reviewer.toml"
EXECUTOR_TARGET_RELATIVE = Path("agents") / "sacha-executor.toml"
EXECUTOR_TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "sacha-executor.toml"
LEGACY_CODEX_AGENTS = (
    (Path("agents") / "sacha-readonly-worker.toml", "sacha_readonly_worker"),
    (Path("agents") / "sacha-executer.toml", "sacha_executer"),
)
CORE_REQUIRED_FIELDS = ("name", "description", "developer_instructions")
MODEL_FIELDS = ("model", "model_reasoning_effort")
AGY_AUTH_METHODS = ("cached-login",)
LEGACY_AGY_AUTH_METHODS = ("gemini-api-key",)
AGY_OWNER = "sacha-orchestra/setup-agents"


class SetupAgentsError(RuntimeError):
    pass


@dataclass(frozen=True)
class AgentDefinition:
    name: str
    target_relative: Path
    template_path: Path | None
    disabled_features: tuple[str, ...] = ()
    disable_automatic_skills: bool = False


AGENT_DEFINITIONS = (
    AgentDefinition(
        "sacha_researcher",
        RESEARCHER_TARGET_RELATIVE,
        RESEARCHER_TEMPLATE,
        disabled_features=("shell_tool", "apps", "memories", "request_permissions_tool"),
        disable_automatic_skills=True,
    ),
    AgentDefinition(
        "sacha_executor",
        EXECUTOR_TARGET_RELATIVE,
        EXECUTOR_TEMPLATE,
        disabled_features=("memories", "request_permissions_tool"),
        disable_automatic_skills=True,
    ),
    AgentDefinition(
        "sacha_reviewer",
        REVIEWER_TARGET_RELATIVE,
        REVIEWER_TEMPLATE,
        disabled_features=("memories", "request_permissions_tool"),
        disable_automatic_skills=True,
    ),
)

AGY_DEFINITIONS = tuple(
    AgentDefinition(
        name,
        Path("agents") / name / "agent.md",
        RESEARCHER_TEMPLATE.parent / "agy" / name / "agent.md",
    )
    for name in ("sacha-explorer", "sacha-reviewer")
)
AGY_CONNECTION = AgentDefinition("sacha-acp", Path("agy.json"), None)


@dataclass(frozen=True)
class AgentPlan:
    definition: AgentDefinition
    home: Path
    target: Path
    template: bytes
    current: bytes | None
    action: str
    delta: str
    current_parse_error: str | None


@dataclass(frozen=True)
class RetiredAgentPlan:
    name: str
    target_relative: Path
    target: Path
    current: bytes | None
    action: str
    delta: str
    current_parse_error: str | None


@dataclass(frozen=True)
class Plan:
    codex_home: Path | None
    agents: tuple[AgentPlan, ...]
    retired_agents: tuple[RetiredAgentPlan, ...]


def resolve_codex_home(
    explicit: str | Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    user_home: Path | None = None,
) -> Path:
    env = os.environ if environ is None else environ
    raw = explicit or env.get("CODEX_HOME")
    home = Path(raw).expanduser() if raw else (user_home or Path.home()) / ".codex"
    home = home.resolve(strict=False)
    if home == Path(home.anchor):
        raise SetupAgentsError("Codex home cannot be a filesystem root")
    return home


def resolve_target(codex_home: Path, target_relative: Path = EXECUTOR_TARGET_RELATIVE) -> Path:
    home = codex_home.resolve(strict=False)
    target = (home / target_relative).resolve(strict=False)
    try:
        target.relative_to(home)
    except ValueError as exc:
        raise SetupAgentsError("Agent target escapes Codex home") from exc
    return target


def resolve_agent_target(home: Path, definition: AgentDefinition) -> Path:
    target = resolve_target(home, definition.target_relative)
    if definition in (*AGY_DEFINITIONS, AGY_CONNECTION):
        if target != home / definition.target_relative:
            raise SetupAgentsError(f"Antigravity Agent target must not redirect: {definition.name}")
    if definition in AGY_DEFINITIONS:
        # Antigravity also discovers flat files of the same name.
        flat = home / "agents" / f"{definition.name}.md"
        if flat.exists() or flat.is_symlink():
            raise SetupAgentsError(f"conflicting Antigravity Agent: {flat}")
    return target


def agy_frontmatter(data: bytes) -> list[str]:
    try:
        lines = data.decode("utf-8").splitlines()
        if lines[:2] == ["---", OWNER_MARKER]:
            end = lines.index("---", 2)
            if any(line.strip() for line in lines[end + 1:]):
                return lines[2:end]
    except (UnicodeDecodeError, ValueError):
        pass
    raise SetupAgentsError("missing managed Antigravity frontmatter or instructions")


AGY_ROLE_POLICIES = {
    "sacha-explorer": ("[view_file, grep_search]", "off"),
    "sacha-reviewer": ("[view_file, grep_search, run_command]", "auto"),
}


def validate_agy_definition(data: bytes, definition: AgentDefinition) -> None:
    # The shipped templates use flat keys and YAML flow lists. Only these
    # controlled fields participate in ownership and verification.
    lines = agy_frontmatter(data)
    fields = dict(line.split(": ", 1) for line in lines if ": " in line)
    tools, policy = AGY_ROLE_POLICIES[definition.name]
    expected = {
        "name": definition.name,
        "mainAgent": "true",
        "subagent": "false",
        "tools": tools,
        "commandExecutionPolicy": policy,
        "mcpServers": "[]",
        "skills": "[]",
        "plugins": "[]",
    }
    if (
        len(lines) != len(fields)
        or not fields.pop("description", "").strip()
        or fields != expected
    ):
        raise SetupAgentsError(f"unexpected Antigravity Agent configuration: {definition.name}")


def parse_toml(data: bytes) -> dict[str, object]:
    try:
        parsed = tomllib.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise SetupAgentsError(f"TOML parse failed: {exc}") from exc
    if not isinstance(parsed, dict):
        raise SetupAgentsError("TOML root must be a table")
    return parsed


def validate_agent(
    data: bytes,
    expected_identity: Mapping[str, object] | None = None,
) -> dict[str, object]:
    parsed = parse_toml(data)
    missing = [field for field in CORE_REQUIRED_FIELDS if not isinstance(parsed.get(field), str)]
    if missing:
        raise SetupAgentsError("missing string fields: " + ", ".join(missing))
    mismatched = [
        key for key, value in (expected_identity or {}).items() if parsed.get(key) != value
    ]
    if mismatched:
        raise SetupAgentsError("unexpected Agent identity: " + ", ".join(mismatched))
    return parsed


def expected_identity(definition: AgentDefinition) -> dict[str, object]:
    return {"name": definition.name}


def validate_definition(
    data: bytes,
    definition: AgentDefinition,
    *,
    allow_legacy_auth: bool = False,
) -> dict[str, object]:
    if definition == AGY_CONNECTION:
        allowed_auth = (None, *AGY_AUTH_METHODS, *LEGACY_AGY_AUTH_METHODS) if allow_legacy_auth else (None, *AGY_AUTH_METHODS)
        try:
            saved = json.loads(data)
            if (isinstance(saved, dict) and set(saved) == {"managed_by", "executable", "auth"}
                    and saved["managed_by"] == AGY_OWNER
                    and Path(saved["executable"]).is_absolute()
                    and saved["auth"] in allowed_auth):
                return saved
        except (ValueError, TypeError):
            pass
        raise SetupAgentsError("Invalid managed Antigravity connection")
    if definition in AGY_DEFINITIONS:
        validate_agy_definition(data, definition)
        return {"name": definition.name}
    parsed = validate_agent(data, expected_identity(definition))
    fixed_model_fields = [field for field in MODEL_FIELDS if field in parsed]
    if fixed_model_fields:
        raise SetupAgentsError(
            "capability-only Agent must omit fixed model fields: "
            + ", ".join(fixed_model_fields)
        )
    if "sandbox_mode" in parsed:
        raise SetupAgentsError(
            "capability-only Agent must omit sandbox_mode"
        )
    if definition.disabled_features:
        expected_features = {feature: False for feature in definition.disabled_features}
        if parsed.get("features") != expected_features:
            raise SetupAgentsError(
                f"unexpected feature reductions for {definition.name}"
            )
    if definition.disable_automatic_skills:
        expected_skills = {
            "include_instructions": False,
            "bundled": {"enabled": False},
        }
        if parsed.get("skills") != expected_skills:
            raise SetupAgentsError(
                f"unexpected Skill reductions for {definition.name}"
            )
    return parsed


def has_owner_marker(data: bytes) -> bool:
    try:
        lines = data.decode("utf-8").splitlines()
        return bool(lines) and lines[0] == OWNER_MARKER
    except UnicodeDecodeError:
        return False


def render_delta(target: Path, current: bytes | None, generated: bytes) -> str:
    before = [] if current is None else current.decode("utf-8", errors="replace").splitlines(keepends=True)
    after = generated.decode("utf-8").splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(
            before,
            after,
            fromfile=str(target) if current is not None else "/dev/null",
            tofile=str(target),
        )
    )


def render_removal_delta(target: Path, current: bytes) -> str:
    before = current.decode("utf-8", errors="replace").splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(
            before,
            [],
            fromfile=str(target),
            tofile="/dev/null",
        )
    )


_UNSET = object()


def build_agent_plan(
    home: Path,
    definition: AgentDefinition,
    *,
    _template_path: Path | None = None,
    generated: bytes | None = None,
    current_bytes: object = _UNSET,
) -> AgentPlan:
    target = resolve_agent_target(home, definition)
    template = (generated if generated is not None else
                (_template_path or definition.template_path).read_bytes())
    agy = definition in (*AGY_DEFINITIONS, AGY_CONNECTION)
    if not agy and not has_owner_marker(template):
        raise SetupAgentsError("template owner marker is missing")
    validate_definition(template, definition)

    current = (target.read_bytes() if target.is_file() else None) if current_bytes is _UNSET else current_bytes
    current_parse_error: str | None = None
    if current is None:
        action = "create"
    else:
        try:
            if definition == AGY_CONNECTION:
                owned = bool(validate_definition(current, definition, allow_legacy_auth=True))
            elif agy:
                names = [line for line in agy_frontmatter(current) if line.startswith("name:")]
                owned = names == [f"name: {definition.name}"]
            else:
                owned = parse_toml(current).get("name") == definition.name and has_owner_marker(current)
        except SetupAgentsError as exc:
            owned = False
            current_parse_error = str(exc)
        if current == template:
            action = "no-op"
        elif owned:
            action = "update"
        else:
            action = "conflict"

    delta = "" if action == "no-op" or (agy and action == "conflict") else render_delta(target, current, template)
    return AgentPlan(
        definition,
        home,
        target,
        template,
        current,
        action,
        delta,
        current_parse_error,
    )


def resolve_retired_target(home: Path, target_relative: Path) -> Path:
    # A legacy filename must not cause removal of another file through a symlink.
    legacy_path = home / target_relative
    if legacy_path.is_symlink():
        raise SetupAgentsError(f"retired Agent target must not redirect: {target_relative}")
    target = resolve_target(home, target_relative)
    if target != legacy_path.parent.resolve() / legacy_path.name:
        raise SetupAgentsError(f"retired Agent target must not redirect: {target_relative}")
    return target


def build_retired_agent_plan(home: Path, target_relative: Path, name: str) -> RetiredAgentPlan:
    target = resolve_retired_target(home, target_relative)
    current = target.read_bytes() if target.is_file() else None
    current_parse_error: str | None = None
    if current is None:
        action = "no-op"
    else:
        try:
            current_semantics = parse_toml(current)
        except SetupAgentsError as exc:
            current_semantics = None
            current_parse_error = str(exc)
        if (
            has_owner_marker(current)
            and current_semantics is not None
            and current_semantics.get("name") == name
        ):
            action = "remove"
        else:
            action = "conflict"
    delta = render_removal_delta(target, current) if action == "remove" and current else ""
    return RetiredAgentPlan(
        name,
        target_relative,
        target,
        current,
        action,
        delta,
        current_parse_error,
    )


def build_plan(
    codex_home: str | Path | None = None,
    *,
    target: str = "codex",
    agy_config: str | Path | None = None,
    agy_executable: str | Path | None = None,
    agy_auth: str | None = None,
    environ: Mapping[str, str] | None = None,
    user_home: Path | None = None,
    _template_paths: Mapping[str, Path] | None = None,
) -> Plan:
    overrides = dict(_template_paths or {})
    home = None
    agents: list[AgentPlan] = []
    retired_agents = ()
    if target in {"codex", "both"}:
        home = resolve_codex_home(codex_home, environ=environ, user_home=user_home)
        if not home.is_dir():
            raise SetupAgentsError("Codex home must already exist and be a directory")
        agents.extend(
            build_agent_plan(home, definition, _template_path=overrides.get(definition.name))
            for definition in AGENT_DEFINITIONS
        )
        retired_agents = tuple(
            build_retired_agent_plan(home, relative, name)
            for relative, name in LEGACY_CODEX_AGENTS
        )
    if target in {"agy", "both"}:
        if agy_config is not None and (agy_executable is not None or agy_auth is not None):
            raise SetupAgentsError("An isolated --agy-config only prepares templates")
        config = (Path(agy_config).expanduser() if agy_config else
                  (user_home or Path.home()) / ".gemini" / "config").resolve()
        if config == Path(config.anchor):
            raise SetupAgentsError("Antigravity config cannot be a filesystem root")
        agents.extend(
            build_agent_plan(config, definition, _template_path=overrides.get(definition.name))
            for definition in AGY_DEFINITIONS
        )
        if agy_config is None:
            sacha_home = ((user_home or Path.home()) / ".sacha").resolve()
            connection_path = resolve_agent_target(sacha_home, AGY_CONNECTION)
            current = {}
            saved_bytes: bytes | None = None
            if connection_path.is_file():
                saved_bytes = connection_path.read_bytes()
                try:
                    current = validate_definition(saved_bytes, AGY_CONNECTION, allow_legacy_auth=True)
                except SetupAgentsError as exc:
                    agents.append(AgentPlan(
                        AGY_CONNECTION, sacha_home, connection_path, b"", saved_bytes, "conflict", "", str(exc),
                    ))
                    return Plan(home, tuple(agents), retired_agents)
            env = os.environ if environ is None else environ
            if agy_executable is not None:
                executable = Path(agy_executable).expanduser()
            elif "executable" in current:
                executable = Path(current["executable"])
            elif os.name == "nt" and env.get("LOCALAPPDATA"):
                executable = Path(env["LOCALAPPDATA"]) / "agy" / "bin" / "agy.exe"
            elif os.name != "nt":
                executable = (user_home or Path.home()) / ".local" / "bin" / "agy"
            else:
                raise SetupAgentsError("Specify the official Antigravity CLI with --agy-executable")
            if not executable.is_absolute():
                raise SetupAgentsError("The official Antigravity CLI path must be absolute")
            executable = executable.resolve(strict=True)
            if not executable.is_file() or (os.name == "nt" and executable.suffix.lower() != ".exe"):
                raise SetupAgentsError("Specify the official Antigravity CLI executable")
            if agy_auth is None:
                saved_auth = current.get("auth")
                agy_auth = saved_auth if saved_auth in (None, *AGY_AUTH_METHODS) else None
            saved = {"managed_by": AGY_OWNER, "executable": str(executable), "auth": agy_auth}
            agents.append(build_agent_plan(
                sacha_home,
                AGY_CONNECTION,
                generated=(json.dumps(saved, indent=2) + "\n").encode("utf-8"),
                current_bytes=saved_bytes,
            ))
    if not agents:
        raise SetupAgentsError(f"unknown setup target: {target}")
    return Plan(home, tuple(agents), retired_agents)


def plan_result(plan: Plan) -> dict[str, object]:
    warnings = [
        f"{agent.target}: {agent.current_parse_error}"
        for agent in plan.agents
        if agent.current_parse_error
    ]
    warnings.extend(
        f"{agent.target}: {agent.current_parse_error}"
        for agent in plan.retired_agents
        if agent.current_parse_error
    )
    actions = {agent.action for agent in plan.agents}
    actions.update(
        agent.action for agent in plan.retired_agents if agent.action != "no-op"
    )
    action = next(iter(actions)) if len(actions) == 1 else "mixed"
    return {
        "status": "planned",
        "transaction": "dry_run",
        "action": action,
        "target_paths": [str(agent.target) for agent in plan.agents],
        "delta": "\n".join(
            agent.delta
            for agent in (*plan.agents, *plan.retired_agents)
            if agent.delta
        ),
        "agents": [
            {
                "name": agent.definition.name,
                "action": agent.action,
                "target_path": str(agent.target),
                "delta": agent.delta,
                "current_parse_error": agent.current_parse_error,
            }
            for agent in plan.agents
        ],
        "retired_agents": [
            {
                "name": agent.name,
                "action": agent.action,
                "target_path": str(agent.target),
                "delta": agent.delta,
                "current_parse_error": agent.current_parse_error,
            }
            for agent in plan.retired_agents
        ],
        "warnings": warnings,
    }


def prepare_temp(
    target: Path,
    data: bytes,
    *,
    validate: bool = True,
    expected_identity: Mapping[str, object] | None = None,
) -> Path:
    descriptor, raw_path = tempfile.mkstemp(prefix=".sacha-agent-", suffix=".tmp", dir=target.parent)
    temp_path = Path(raw_path)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if validate:
            validate_agent(temp_path.read_bytes(), expected_identity)
        if temp_path.read_bytes() != data:
            raise SetupAgentsError("temporary file content mismatch")
        return temp_path
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def verify_installed(target: Path, expected: bytes, definition: AgentDefinition) -> None:
    actual = target.read_bytes()
    validate_definition(expected, definition)
    validate_definition(actual, definition)
    if actual != expected:
        raise SetupAgentsError("installed content mismatch")


def verify_agy_setup(connection: AgentPlan) -> dict[str, object]:
    saved = validate_definition(connection.template, AGY_CONNECTION)
    executable = saved["executable"]
    env = dict(os.environ)
    env.pop("GEMINI_API_KEY", None)
    launch = {
        "cwd": connection.home, "env": env, "capture_output": True,
        "encoding": "utf-8", "errors": "replace", "timeout": 40,
    }
    discovered = subprocess.run([executable, "agents"], **launch)
    if discovered.returncode:
        details = discovered.stderr.strip()[-2048:]
        message = f"agy agents exited with code {discovered.returncode}"
        raise SetupAgentsError(f"{message}: {details}" if details else message)
    names = {line.strip() for line in discovered.stdout.splitlines()}
    missing = [definition.name for definition in AGY_DEFINITIONS if definition.name not in names]
    if missing:
        raise SetupAgentsError(f"agy agents did not discover the managed roles: {', '.join(missing)}")
    client = Path(__file__).resolve().parents[3] / "adapters" / "codex" / "scripts" / "agy_acp.py"
    handshake = subprocess.run(
        [sys.executable, "-B", str(client), "--agy", executable, "--cwd", str(connection.home), "--probe"],
        **launch,
    )
    if handshake.returncode:
        details = handshake.stderr.strip()
        try:
            receipt = json.loads(handshake.stdout)
        except json.JSONDecodeError:
            receipt = None
        if isinstance(receipt, dict):
            details = "\n".join(part for part in (receipt.get("error"), receipt.get("stderr"), details) if part)
        message = f"Antigravity ACP initialization failed during setup (exit {handshake.returncode})"
        raise SetupAgentsError(f"{message}: {details[-4096:]}" if details else message)
    hello = json.loads(handshake.stdout)["initialize"]
    offered = {
        method["id"] for method in (hello.get("authMethods") or ())
        if method.get("type", "agent") == "agent"
    }
    expected_auth = "oauth-personal" if saved["auth"] == "cached-login" else saved["auth"]
    if expected_auth is not None and expected_auth not in offered:
        raise SetupAgentsError("Antigravity ACP does not offer the selected authentication method")
    return {
        "executable": executable, "auth": saved["auth"],
        "agents": [definition.name for definition in AGY_DEFINITIONS],
        "protocol_version": hello["protocolVersion"],
        "cli_version": hello.get("agentInfo", {}).get("version"),
    }


def run_setup(
    *,
    codex_home: str | Path | None = None,
    target: str = "codex",
    agy_config: str | Path | None = None,
    agy_executable: str | Path | None = None,
    agy_auth: str | None = None,
    write: bool = False,
    environ: Mapping[str, str] | None = None,
    user_home: Path | None = None,
    _template_paths: Mapping[str, Path] | None = None,
    _test_hooks: Mapping[str, Callable[..., None]] | None = None,
) -> dict[str, object]:
    try:
        plan = build_plan(
            codex_home,
            target=target,
            agy_config=agy_config,
            agy_executable=agy_executable,
            agy_auth=agy_auth,
            environ=environ,
            user_home=user_home,
            _template_paths=_template_paths,
        )
    except (OSError, SetupAgentsError) as exc:
        return {"status": "refused", "transaction": "no_write", "errors": [str(exc)]}

    result = plan_result(plan)
    if not write:
        return result
    conflicts = [agent for agent in plan.agents if agent.action == "conflict"]
    retired_conflicts = [
        agent for agent in plan.retired_agents if agent.action == "conflict"
    ]
    if conflicts or retired_conflicts:
        result.update(
            status="refused",
            transaction="no_write",
            errors=[
                "non-Sacha or identity-conflicting Agent file cannot be overwritten or retired"
            ],
        )
        return result
    changed_agents = [
        agent for agent in plan.agents if agent.action in {"create", "update"}
    ]
    retired_agents = [
        agent for agent in plan.retired_agents if agent.action == "remove"
    ]
    connection = next((agent for agent in plan.agents if agent.definition == AGY_CONNECTION), None)
    if connection is not None:
        result["agy_connection"] = str(connection.target)
    if not changed_agents and not retired_agents:
        result.update(status="ok", transaction="no_changes")
        return result

    created_directories: list[Path] = []
    temp_paths: dict[Path, Path] = {}
    replaced_agents: list[AgentPlan] = []
    removed_retired_agents: list[RetiredAgentPlan] = []
    hooks = dict(_test_hooks or {})
    try:
        for agent in plan.agents:
            if resolve_agent_target(agent.home, agent.definition) != agent.target:
                raise SetupAgentsError(f"Agent target resolution changed before write: {agent.definition.name}")
        for agent in plan.retired_agents:
            if resolve_retired_target(plan.codex_home, agent.target_relative) != agent.target:
                raise SetupAgentsError(f"retired Agent target resolution changed before write: {agent.name}")
        if hook := hooks.get("before_preimage_check"):
            hook()
        for agent in plan.agents:
            current_now = agent.target.read_bytes() if agent.target.is_file() else None
            if current_now != agent.current:
                raise SetupAgentsError(f"target changed after planning: {agent.definition.name}")
        for agent in plan.retired_agents:
            current_now = agent.target.read_bytes() if agent.target.is_file() else None
            if current_now != agent.current:
                raise SetupAgentsError(f"target changed after planning: {agent.name}")
        for agent in changed_agents:
            missing_parents = []
            parent = agent.target.parent
            while not parent.is_dir():
                if parent == parent.parent:
                    raise SetupAgentsError(f"Agent target has no accessible parent directory: {agent.target}")
                missing_parents.append(parent)
                parent = parent.parent
            for parent in reversed(missing_parents):
                parent.mkdir()
                created_directories.append(parent)
            temp_paths[agent.target] = prepare_temp(
                agent.target,
                agent.template,
                validate=agent.definition not in (*AGY_DEFINITIONS, AGY_CONNECTION),
                expected_identity=expected_identity(agent.definition),
            )
        for agent in changed_agents:
            if agent.definition == AGY_CONNECTION:
                result["agy_setup"] = verify_agy_setup(agent)
            if resolve_agent_target(agent.home, agent.definition) != agent.target:
                raise SetupAgentsError(f"Agent target resolution changed before write: {agent.definition.name}")
            current_now = agent.target.read_bytes() if agent.target.is_file() else None
            if current_now != agent.current:
                raise SetupAgentsError(f"target changed after planning: {agent.definition.name}")
            change_file(
                agent.target, agent.current, agent.template, SetupAgentsError,
                prepared=temp_paths[agent.target], label="agent",
            )
            del temp_paths[agent.target]
            replaced_agents.append(agent)
            if hook := hooks.get("after_replace"):
                hook(agent.target)
        for agent in changed_agents:
            verify_installed(agent.target, agent.template, agent.definition)
        if (connection is not None and connection.action == "no-op"
                and any(agent.definition in AGY_DEFINITIONS for agent in changed_agents)):
            result["agy_setup"] = verify_agy_setup(connection)
        for agent in retired_agents:
            if resolve_retired_target(plan.codex_home, agent.target_relative) != agent.target:
                raise SetupAgentsError(f"retired Agent target resolution changed before removal: {agent.name}")
            current_now = agent.target.read_bytes() if agent.target.is_file() else None
            if current_now != agent.current:
                raise SetupAgentsError(f"retired Agent changed before removal: {agent.name}")
            change_file(agent.target, agent.current, None, SetupAgentsError, label="agent")
            removed_retired_agents.append(agent)
            if hook := hooks.get("after_retire"):
                hook(agent.target)
            if agent.target.exists():
                raise SetupAgentsError(f"retired Agent still exists after removal: {agent.name}")
    except (Exception, KeyboardInterrupt) as exc:
        for temp_path in temp_paths.values():
            temp_path.unlink(missing_ok=True)
        if not replaced_agents and not removed_retired_agents:
            for parent in reversed(created_directories):
                try:
                    parent.rmdir()
                except OSError:
                    pass
            transaction = exc.transaction if isinstance(exc, AtomicWriteConflict) else "no_write"
            result.update(status="error" if transaction == "partial_write" else "refused",
                          transaction=transaction, errors=[f"write failed: {type(exc).__name__}: {exc}"])
            return result
        try:
            for agent in reversed(removed_retired_agents):
                if (resolve_retired_target(plan.codex_home, agent.target_relative) != agent.target
                        or agent.target.exists() or agent.current is None):
                    raise SetupAgentsError(
                        f"retired Agent target changed before rollback: {agent.name}"
                    )
                change_file(agent.target, None, agent.current, SetupAgentsError, label="agent")
                if agent.target.read_bytes() != agent.current:
                    raise SetupAgentsError(
                        f"retired Agent rollback verification failed: {agent.name}"
                    )
            for agent in reversed(replaced_agents):
                if agent.target.read_bytes() != agent.template:
                    raise SetupAgentsError(f"generated file changed before rollback: {agent.definition.name}")
                change_file(agent.target, agent.template, agent.current, SetupAgentsError, label="agent")
                restored = agent.target.read_bytes() if agent.target.is_file() else None
                if restored != agent.current:
                    raise SetupAgentsError(f"rollback verification failed: {agent.definition.name}")
            for parent in reversed(created_directories):
                try:
                    parent.rmdir()
                except OSError as cleanup_error:
                    result["warnings"].append(f"Could not remove directory after rollback: {cleanup_error}")
            partial = isinstance(exc, AtomicWriteConflict) and exc.transaction == "partial_write"
            result.update(status="error" if partial else "refused",
                          transaction="partial_write" if partial else "rolled_back",
                          errors=[f"post-write verification failed: {type(exc).__name__}: {exc}"])
        except Exception as restore_exc:
            result.update(status="error", transaction="rollback_failed", errors=[str(exc), str(restore_exc)])
        return result

    result.update(
        status="ok",
        transaction="written",
        written_paths=[str(agent.target) for agent in changed_agents],
        retired_paths=[str(agent.target) for agent in retired_agents],
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--codex-home")
    parser.add_argument("--target", choices=("codex", "agy", "both"), default="codex")
    parser.add_argument("--agy-config")
    parser.add_argument("--agy-executable")
    parser.add_argument("--agy-auth", choices=AGY_AUTH_METHODS)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = run_setup(
        codex_home=args.codex_home,
        target=args.target,
        agy_config=args.agy_config,
        agy_executable=args.agy_executable,
        agy_auth=args.agy_auth,
        write=args.write,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] in {"planned", "ok"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
