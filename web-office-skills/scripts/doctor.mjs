#!/usr/bin/env node
import path from "node:path";
import net from "node:net";
import { spawnSync } from "node:child_process";
import { mkdir, realpath, open, rm, readdir, stat } from "node:fs/promises";
import { pathToFileURL } from "node:url";
import { managedPath, readManaged } from "./runtime-tools.mjs";

async function windowsExecutables() {
  const directories = (process.env.PATH ?? "").split(path.delimiter)
    .map((directory) => directory.replace(/^"|"$/g, ""))
    .filter(path.isAbsolute);
  const codex = directories.map((directory) => path.join(directory, "codex.exe"));
  const claude = directories.map((directory) => path.join(directory, "claude.exe"));
  const gitBash = [process.env.CLAUDE_CODE_GIT_BASH_PATH];
  const codexPlatform = { x64: "x86_64", arm64: "aarch64" }[process.arch];
  for (const directory of directories) {
    const npm = path.join(directory, "node_modules");
    if (codexPlatform) {
      const vendor = path.join("vendor", codexPlatform + "-pc-windows-msvc");
      for (const pkg of [
        path.join(npm, "@openai/codex"),
        path.join(npm, "@openai/codex-win32-" + process.arch),
        path.join(npm, "@openai/codex/node_modules/@openai/codex-win32-" + process.arch),
      ]) {
        codex.push(path.join(pkg, vendor, "codex/codex.exe"), path.join(pkg, vendor, "bin/codex.exe"));
      }
    }
    claude.push(path.join(npm, "@anthropic-ai/claude-code/bin/claude.exe"));
    if ((await stat(path.join(directory, "git.exe")).catch(() => null))?.isFile())
      gitBash.push(path.resolve(directory, "../bin/bash.exe"));
  }
  if (process.env.LOCALAPPDATA) {
    const desktop = path.join(process.env.LOCALAPPDATA, "OpenAI/Codex/bin");
    const versions = await readdir(desktop, { withFileTypes: true }).catch(() => []);
    const installed = await Promise.all(versions.filter((entry) => entry.isDirectory() && /^[a-f\d]{16}$/i.test(entry.name))
      .map(async ({ name }) => {
        const executable = path.join(desktop, name, "codex.exe");
        const info = await stat(executable).catch(() => null);
        return { executable, updated: info?.isFile() ? info.mtimeMs : 0 };
      }));
    codex.push(...installed.filter(({ updated }) => updated).sort((a, b) => b.updated - a.updated)
      .map(({ executable }) => executable));
    claude.push(path.join(process.env.LOCALAPPDATA, "Programs/claude-code/claude.exe"));
  }
  if (process.env.USERPROFILE) claude.push(path.join(process.env.USERPROFILE, ".local/bin/claude.exe"));
  for (const directory of [process.env.ProgramFiles, process.env["ProgramFiles(x86)"], process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, "Programs")])
    if (directory) gitBash.push(path.join(directory, "Git/bin/bash.exe"));
  return { codex, claude, gitBash };
}
export function parseOptions(argv, allowed) {
  const options = {};
  for (let i = 0; i < argv.length; i += 2) {
    const key = argv[i]?.replace(/^--/, "");
    if (
      !argv[i]?.startsWith("--") ||
      !allowed.includes(key) ||
      key in options ||
      !argv[i + 1] ||
      argv[i + 1].startsWith("--")
    )
      throw Error("invalid_options");
    options[key] = argv[i + 1];
  }
  if (!options.target)
    throw Error(
      "--target is required after explicitly choosing the workspace directory",
    );
  return options;
}
export async function doctor({ workspaceRoot, port = 18080 }) {
  if (!workspaceRoot) throw Error("workspace_root_required");
  const root = path.resolve(workspaceRoot);
  let ancestor = root;
  for (;;) {
    try {
      if ((await realpath(ancestor)) !== ancestor)
        throw Error("workspace_symlink_not_allowed");
      break;
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
      const parent = path.dirname(ancestor);
      if (parent === ancestor) throw error;
      ancestor = parent;
    }
  }
  await mkdir(root, { recursive: true, mode: 0o700 });
  const canonical = await realpath(root);
  if (canonical !== root) throw Error("workspace_symlink_not_allowed");
  const failures = [];
  if (Number(process.versions.node.split(".")[0]) < 22)
    failures.push("Node.js 22 or newer is required");
  try {
    await import("node:sqlite");
  } catch {
    failures.push("This Node.js build must provide node:sqlite");
  }
  if (!["linux", "darwin", "win32"].includes(process.platform))
    failures.push("Unsupported operating system");
  const windows = process.platform === "win32";
  const probe = path.join(root, `.doctor-${process.pid}`);
  try {
    const handle = await open(probe, "wx", 0o600);
    await handle.close();
    await rm(probe);
  } catch {
    failures.push("Workspace is not writable");
  }
  const inspection = path.join(root, "state", "doctor");
  for (const name of ["home", "codex", "claude", "tmp"])
    await managedPath(root, path.join(inspection, name), {
      createDirectory: true,
    });
  const toolEnv = {
    PATH: process.env.PATH,
    ...(windows ? {
      SystemRoot: process.env.SystemRoot,
      ComSpec: process.env.ComSpec,
      PATHEXT: process.env.PATHEXT,
      USERPROFILE: path.join(inspection, "home"),
    } : {}),
    LANG: process.env.LANG ?? "C.UTF-8",
    HOME: path.join(inspection, "home"),
    CODEX_HOME: path.join(inspection, "codex"),
    CLAUDE_CONFIG_DIR: path.join(inspection, "claude"),
    TMPDIR: path.join(inspection, "tmp"),
    TMP: path.join(inspection, "tmp"),
    TEMP: path.join(inspection, "tmp"),
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1",
    DISABLE_AUTOUPDATER: "1",
  };
  let configuredClaude;
  let configuredCodex;
  let configuredGitBash;
  try {
    const configuration = JSON.parse(await readManaged(root, "workspace.json"));
    if (typeof configuration.cliPaths?.["claude-code"] === "string")
      configuredClaude = configuration.cliPaths["claude-code"];
    if (typeof configuration.cliPaths?.codex === "string")
      configuredCodex = path.resolve(root, configuration.cliPaths.codex);
    if (typeof configuration.gitBash === "string")
      configuredGitBash = configuration.gitBash;
  } catch (error) {
    if (error.code !== "ENOENT" && error.message !== "managed_path_missing")
      throw Error("unsafe_or_invalid_workspace_configuration");
  }
  const native = windows ? await windowsExecutables() : { codex: ["codex"], claude: ["claude"], gitBash: [] };
  let gitBash = null;
  for (const candidate of [configuredGitBash, ...native.gitBash]) {
    if (candidate && path.isAbsolute(candidate) && (await stat(candidate).catch(() => null))?.isFile()) {
      gitBash = candidate;
      toolEnv.CLAUDE_CODE_GIT_BASH_PATH = gitBash;
      break;
    }
  }
  function probeCli(candidates) {
    for (const binary of new Set(candidates.filter(Boolean))) {
      if (windows && (!path.isAbsolute(binary) || !/\.exe$/i.test(binary))) continue;
      const result = spawnSync(binary, ["--version"], { encoding: "utf8", env: toolEnv, timeout: 10000, windowsHide: true });
      const version = result.stdout?.trim();
      if (result.status === 0 && version) return { binary, version };
    }
    return null;
  }
  const codex = probeCli([process.env.CODEX_CLI, configuredCodex, ...native.codex]);
  const claude = probeCli([process.env.CLAUDE_CLI, configuredClaude, ...native.claude]);
  if (windows && !codex && claude && !gitBash)
    failures.push("Install Git for Windows to run Claude Code");
  if (!codex && !claude)
    failures.push(
      "Install Codex CLI or Claude Code; the selected service requires its matching CLI (CLAUDE_CLI may select a private Claude binary)",
    );
  const portAvailable = await new Promise((resolve) => {
    if (!Number.isInteger(port) || port < 1 || port > 65535)
      return resolve(false);
    const server = net.createServer();
    server.once("error", () => resolve(false));
    server.listen(port, "127.0.0.1", () => server.close(() => resolve(true)));
  });
  if (!portAvailable)
    failures.push("Port is unavailable; choose a different port");
  return {
    ok: failures.length === 0,
    workspaceRoot: root,
    nodeVersion: process.version,
    codexVersion: codex?.version ?? null,
    codexBinary: codex?.binary ?? null,
    claudeVersion: claude?.version ?? null,
    claudeBinary: claude?.binary ?? null,
    gitBash,
    platform: process.platform,
    arch: process.arch,
    portAvailable,
    failures,
  };
}
if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href
) {
  try {
    const options = parseOptions(process.argv.slice(2), ["target", "port"]);
    const result = await doctor({
      workspaceRoot: options.target,
      port: Number(options.port ?? 18080),
    });
    process.stdout.write(JSON.stringify(result, null, 2) + "\n");
    if (!result.ok) process.exitCode = 1;
  } catch (error) {
    process.stderr.write(
      (/^[a-z0-9_]+$/.test(error.message)
        ? error.message
        : "environment_check_failed") + "\n",
    );
    process.exitCode = 1;
  }
}
