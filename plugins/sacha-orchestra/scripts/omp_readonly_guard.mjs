// Enforce Sacha's read-only tool and directory boundary inside OMP ACP sessions.
import fs from "node:fs";
import path from "node:path";

const ALLOWED_TOOLS = new Set(["read", "grep", "glob"]);
const IS_WIN = process.platform === "win32";
const REALPATH = typeof fs.realpathSync.native === "function"
  ? fs.realpathSync.native
  : fs.realpathSync;

function canonicalExisting(rawPath) {
  const real = REALPATH(rawPath);
  if (IS_WIN && /^[a-z]:[\\/]/.test(real)) {
    return real[0].toUpperCase() + real.slice(1);
  }
  return real;
}

export function pathSegments(canonicalPath, isWin = IS_WIN) {
  if (typeof canonicalPath !== "string" || !canonicalPath) {
    return null;
  }
  if (isWin) {
    const normalized = canonicalPath.replace(/\//g, "\\").replace(/\\+$/, "");
    const match = /^([A-Za-z]:)(?:\\(.*))?$/.exec(normalized);
    if (!match) {
      return null;
    }
    const drive = match[1].toUpperCase();
    const rest = match[2] ? match[2].split("\\").filter(Boolean) : [];
    return [drive, ...rest];
  }
  const normalized = canonicalPath.replace(/\/+$/, "") || "/";
  if (!normalized.startsWith("/")) {
    return null;
  }
  return ["/", ...normalized.split("/").filter(Boolean)];
}

export function isInsideRoot(targetReal, rootReal, isWin = IS_WIN) {
  const targetSegs = pathSegments(targetReal, isWin);
  const rootSegs = pathSegments(rootReal, isWin);
  if (!targetSegs || !rootSegs || targetSegs.length < rootSegs.length) {
    return false;
  }
  for (let i = 0; i < rootSegs.length; i += 1) {
    if (targetSegs[i] !== rootSegs[i]) {
      return false;
    }
  }
  return true;
}

function loadAllowedRoots() {
  const raw = process.env.SACHA_OMP_ALLOWED_ROOTS;
  if (!raw) {
    return [];
  }
  let parsed;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return [];
  }
  if (!Array.isArray(parsed) || parsed.length === 0) {
    return [];
  }
  const roots = [];
  for (const item of parsed) {
    if (typeof item !== "string" || !item.trim()) {
      return [];
    }
    try {
      const real = canonicalExisting(item);
      if (!fs.statSync(real).isDirectory()) {
        return [];
      }
      roots.push(real);
    } catch {
      return [];
    }
  }
  return roots;
}

const ALLOWED_ROOTS = loadAllowedRoots();

export function checkBasePathSyntax(rawValue, label, isWin = IS_WIN) {
  if (typeof rawValue !== "string" || !rawValue) {
    return `${label} must be a non-empty string`;
  }
  if (rawValue !== rawValue.trim()) {
    return `${label} must not have leading or trailing whitespace`;
  }
  // Reject NUL, control characters, and any whitespace other than plain ASCII space
  // so OMP path normalization (Unicode space replacement) cannot reinterpret the target.
  if (/[\0\x00-\x1f\x7f]|[^\S ]/.test(rawValue)) {
    return `${label} contains forbidden control or non-ASCII whitespace characters`;
  }
  // Reject ASCII double quotes, outer single quotes, and curly quotes that OMP path normalization can strip or rewrite.
  if (/["\u2018\u2019\u201C\u201D]|^'|'$/.test(rawValue)) {
    return `${label} contains quote characters that cannot be normalized safely`;
  }
  const trimmed = rawValue;
  // On POSIX, reject backslashes so OMP's '\\' -> '/' normalization cannot diverge from realpath.
  if (!isWin && trimmed.includes("\\")) {
    return `Backslashes are not allowed in POSIX paths in Sacha read-only mode: ${trimmed}`;
  }
  // Reject UNC, device, and (on Windows) leading '/' or '\' root-relative/drive-alias paths (/c/..., /mnt/c/...)
  // before any filesystem call.
  if (/^(\\\\|\/\/)/.test(trimmed) || (isWin && /^[/\\]/.test(trimmed))) {
    return `UNC, device, or root-relative/drive-alias paths are not allowed in Sacha read-only mode: ${trimmed}`;
  }
  if (trimmed === "~" || trimmed.startsWith("~/") || trimmed.startsWith("~\\")) {
    return `Home-relative paths are not allowed in Sacha read-only mode: ${trimmed}`;
  }
  if (trimmed.startsWith("@")) {
    return `Prefixed path syntax is not allowed in Sacha read-only mode: ${trimmed}`;
  }
  if (/^[a-zA-Z]:(?![\\/])/.test(trimmed)) {
    return `Drive-relative paths are not allowed in Sacha read-only mode: ${trimmed}`;
  }
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed) && !/^[a-zA-Z]:[\\/]/.test(trimmed)) {
    return `URI/URL schemes are not allowed in Sacha read-only mode: ${trimmed}`;
  }
  if (/[#;]/.test(trimmed)) {
    return `Ambiguous path syntax is not allowed in Sacha read-only mode: ${trimmed}`;
  }
  if (/(^|[\\/])\.\.([\\/]|$)/.test(trimmed)) {
    return `${label} must not traverse parent directories: ${trimmed}`;
  }
  const colonTail = isWin && /^[a-zA-Z]:[\\/]/.test(trimmed) ? trimmed.slice(2) : trimmed;
  if (colonTail.includes(":")) {
    return `Archive or alternate-stream selectors are not allowed in Sacha read-only mode: ${trimmed}`;
  }
  return null;
}

function literalPathExists(rawValue, cwd) {
  try {
    fs.lstatSync(path.resolve(cwd, rawValue));
    return true;
  } catch (err) {
    // Only ENOENT/ENOTDIR proves no literal file, symlink, or NTFS stream shadows the path.
    return err?.code !== "ENOENT" && err?.code !== "ENOTDIR";
  }
}

export function stripReadLineRange(
  rawValue,
  cwd,
  existsCheck = (value) => literalPathExists(value, cwd),
  isWin = IS_WIN,
) {
  if (typeof rawValue !== "string") {
    return rawValue;
  }
  // OMP's read tool accepts a trailing numeric line selector like path:300, path:300-536, or path:500-.
  // Strip at most one trailing numeric range so checkBasePathSyntax still rejects
  // non-numeric archive/ADS selectors (file:inner.txt) and extra colons (file:1-2:3).
  const match = /^(.+?):([1-9]\d*(?:-(?:[1-9]\d*)?)?)$/.exec(rawValue);
  if (!match || /^[a-zA-Z]$/.test(match[1])) {
    return rawValue;
  }
  const base = match[1];
  // Validate base syntax before probing the filesystem so UNC/device/traversal paths never hit lstat.
  if (checkBasePathSyntax(base, "Path", isWin)) {
    return rawValue;
  }
  // OMP 19.4.1 readPathCandidates() resolves relative paths against cwd first, then tries
  // alternate spellings (Unicode NFD, curly apostrophe, narrow NBSP before AM/PM, and
  // shell-unescaped mixed separators) before parsing ":line". Instead of mirroring OMP's
  // fuzzy candidate generator, only allow ":line" stripping when both raw input and the
  // cwd-resolved base have zero variant ambiguity and the literal path itself is absent.
  const resolvedBase = path.resolve(cwd, base);
  if (
    /\s/.test(base)
    || /\s/.test(resolvedBase)
    || base.includes("'")
    || resolvedBase.includes("'")
    || base !== base.normalize("NFD")
    || resolvedBase !== resolvedBase.normalize("NFD")
    || (base.includes("/") && base.includes("\\"))
  ) {
    return rawValue;
  }
  if (existsCheck(rawValue)) {
    return rawValue;
  }
  return base;
}

function checkExistingLocalPath(rawValue, cwd, { allowLineRange = false } = {}) {
  if (typeof rawValue !== "string" || !rawValue) {
    return { error: "Path must be a non-empty string inside approved Sacha directories" };
  }
  const candidate = allowLineRange ? stripReadLineRange(rawValue, cwd) : rawValue;
  const syntaxErr = checkBasePathSyntax(candidate, "Path");
  if (syntaxErr) {
    return { error: syntaxErr };
  }
  const trimmed = candidate;
  // Reject bare "[]" which OMP 19.4.1 grep parses as an empty JSON list (falling back to cwd).
  if (trimmed === "[]") {
    return { error: `Ambiguous empty bracket path is not allowed in Sacha read-only mode: ${trimmed}` };
  }
  // Reject multi-target separators, brace/wildcard expansion, and query selectors.
  // Literal '[' / ']' are permitted for existing paths (e.g. Next.js app/[id]/page.tsx);
  // non-existent character-class globs still fail canonicalExisting() below.
  if (/[?,{}*]/.test(trimmed)) {
    return { error: `Ambiguous or multi-target path syntax is not allowed in Sacha read-only mode: ${trimmed}` };
  }
  const abs = path.resolve(cwd, trimmed);
  let real;
  try {
    real = canonicalExisting(abs);
  } catch {
    return { error: `Target path does not exist or cannot be resolved inside approved Sacha directories: ${trimmed}` };
  }
  if (!ALLOWED_ROOTS.some((root) => isInsideRoot(real, root))) {
    return { error: `Path is outside approved Sacha read directories: ${trimmed}` };
  }
  return { real };
}

function checkSafeGlobTail(tail, label, isWin = IS_WIN) {
  if (!tail) {
    return null;
  }
  if (/[\0\x00-\x1f\x7f\s]|["\u2018\u2019\u201C\u201D]|^'|'$/.test(tail)) {
    return `${label} must not contain whitespace, control, or quote characters`;
  }
  if (!isWin && tail.includes("\\")) {
    return `${label} must not contain backslashes on POSIX`;
  }
  if (tail.startsWith("~") || tail.startsWith("@") || /^[a-zA-Z]:/.test(tail) || /^[\\/]/.test(tail)) {
    return `${label} must stay relative inside approved Sacha directories: ${tail}`;
  }
  if (/[#;:]/.test(tail)) {
    return `${label} contains forbidden selector or separator syntax: ${tail}`;
  }
  if (/(^|[\\/,{}])\.\.([\\/,{}]|$)/.test(tail)) {
    return `${label} must not traverse parent directories: ${tail}`;
  }
  // Allow brace alternation only for pure filename fragments (no path separators, nested braces, ~, :, or ..);
  // forbid top-level commas which OMP splits into multiple targets.
  let depth = 0;
  for (let i = 0; i < tail.length; i += 1) {
    const ch = tail[i];
    if (ch === "{") {
      depth += 1;
      if (depth > 1) {
        return `${label} nested braces are not allowed: ${tail}`;
      }
    } else if (ch === "}") {
      depth -= 1;
      if (depth < 0) {
        return `${label} has unbalanced braces: ${tail}`;
      }
    } else if (ch === "," && depth === 0) {
      return `${label} must not contain multi-target commas: ${tail}`;
    } else if (depth > 0 && (ch === "/" || ch === "\\" || ch === "~" || ch === "@" || ch === ":")) {
      return `${label} brace expansion must only match basename fragments: ${tail}`;
    }
  }
  if (depth !== 0) {
    return `${label} has unbalanced braces: ${tail}`;
  }
  return null;
}

function splitGlobPrefixAndTail(value) {
  const wildcardIdx = value.search(/[*?\[{]/);
  if (wildcardIdx === -1) {
    return { prefix: value, tail: "" };
  }
  const before = value.slice(0, wildcardIdx);
  const lastSep = Math.max(before.lastIndexOf("/"), before.lastIndexOf("\\"));
  if (lastSep === -1) {
    return { prefix: "", tail: value };
  }
  const prefix = before.slice(0, lastSep + 1);
  const tail = value.slice(lastSep + 1);
  return { prefix, tail };
}

function checkGlobTarget(rawValue, baseDir, label, { allowAbsoluteRoot }) {
  if (typeof rawValue !== "string" || !rawValue) {
    return { error: `${label} must be a non-empty string` };
  }
  const syntaxErr = checkBasePathSyntax(rawValue, label);
  if (syntaxErr) {
    return { error: syntaxErr };
  }
  const trimmed = rawValue;
  if (!allowAbsoluteRoot && (path.isAbsolute(trimmed) || /^[a-zA-Z]:/.test(trimmed) || /^[\\/]/.test(trimmed))) {
    return { error: `${label} must stay relative inside approved Sacha directories: ${trimmed}` };
  }
  const { prefix, tail } = splitGlobPrefixAndTail(trimmed);
  if (tail && /\s/.test(trimmed)) {
    return {
      error: `${label} with wildcards must not contain whitespace (pass literal directory in path and space-free wildcard in pattern): ${trimmed}`,
    };
  }
  if (prefix) {
    if (/[?,{}*\[\]]/.test(prefix)) {
      return { error: `${label} prefix contains ambiguous syntax: ${trimmed}` };
    }
    const resolved = checkExistingLocalPath(prefix, baseDir);
    if (resolved.error) {
      return { error: resolved.error };
    }
    const tailErr = checkSafeGlobTail(tail, label);
    if (tailErr) {
      return { error: tailErr };
    }
    return { real: resolved.real };
  }
  const tailErr = checkSafeGlobTail(tail, label);
  if (tailErr) {
    return { error: tailErr };
  }
  return { real: baseDir };
}

export default function sachaReadOnlyGuard(pi) {
  pi.on("tool_call", async (event, ctx) => {
    if (ALLOWED_ROOTS.length === 0) {
      return { block: true, reason: "Sacha read-only guard has no valid approved directories" };
    }
    const tool = event?.toolName;
    if (!ALLOWED_TOOLS.has(tool)) {
      return { block: true, reason: `Tool ${String(tool)} is not permitted in Sacha read-only mode` };
    }
    const input = event?.input && typeof event.input === "object" ? event.input : {};
    const cwd = ctx?.cwd || process.cwd();
    const cwdCheck = checkExistingLocalPath(cwd, cwd);
    if (cwdCheck.error) {
      return { block: true, reason: cwdCheck.error };
    }

    if (tool === "glob") {
      const extraPathKeys = ["file", "filePath", "dir", "directory", "target", "paths"];
      for (const key of extraPathKeys) {
        if (input[key] !== undefined && input[key] !== null) {
          return { block: true, reason: `Unsupported ${key} argument for glob in Sacha read-only mode` };
        }
      }
      let searchBase = cwdCheck.real;
      if (input.path !== undefined && input.path !== null) {
        const res = checkGlobTarget(input.path, cwdCheck.real, "glob path", { allowAbsoluteRoot: true });
        if (res.error) {
          return { block: true, reason: res.error };
        }
        searchBase = res.real;
      }
      if (input.pattern !== undefined && input.pattern !== null) {
        const res = checkGlobTarget(input.pattern, searchBase, "glob pattern", { allowAbsoluteRoot: true });
        if (res.error) {
          return { block: true, reason: res.error };
        }
      }
      const combinedGlob = [input.path, input.pattern]
        .filter((part) => typeof part === "string" && part.length > 0)
        .join("/");
      if (/[*?\[{]/.test(combinedGlob) && /\s/.test(combinedGlob)) {
        return {
          block: true,
          reason: `glob combining whitespace with wildcards is not allowed in Sacha read-only mode (pass literal directory without wildcards, or use read/grep): ${combinedGlob}`,
        };
      }
      if (input.path && input.pattern) {
        // Also validate the raw concatenated expression from cwd (matching OMP's details/glob.ts merge order).
        const mergedTarget = path.isAbsolute(input.pattern)
          ? input.pattern
          : combinedGlob;
        const mergedRes = checkGlobTarget(mergedTarget, cwdCheck.real, "glob target", { allowAbsoluteRoot: true });
        if (mergedRes.error) {
          return { block: true, reason: mergedRes.error };
        }
      }
      return;
    }

    const pathKeys = ["path", "file", "filePath", "dir", "directory", "target", "paths"];
    const allowLineRange = tool === "read";
    let sawPath = false;
    for (const key of pathKeys) {
      const value = input[key];
      if (value === undefined || value === null) {
        continue;
      }
      if (typeof value === "string") {
        sawPath = true;
        const res = checkExistingLocalPath(value, cwdCheck.real, { allowLineRange });
        if (res.error) {
          return { block: true, reason: res.error };
        }
      } else if (Array.isArray(value)) {
        if (value.length === 0) {
          return { block: true, reason: `${tool} ${key} must not be empty` };
        }
        for (const item of value) {
          sawPath = true;
          const res = checkExistingLocalPath(item, cwdCheck.real, { allowLineRange });
          if (res.error) {
            return { block: true, reason: res.error };
          }
        }
      } else {
        return { block: true, reason: `Unsupported ${key} argument type for ${tool}` };
      }
    }

    if (tool === "read" && !sawPath) {
      return { block: true, reason: "read requires an explicit existing local path inside approved Sacha directories" };
    }
    if (tool === "grep" && input.glob !== undefined && input.glob !== null) {
      if (typeof input.glob !== "string") {
        return { block: true, reason: "grep glob must be a string" };
      }
      const err = checkSafeGlobTail(input.glob.trim(), "grep glob");
      if (err) {
        return { block: true, reason: err };
      }
    }
  });
}
