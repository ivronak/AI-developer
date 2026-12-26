"""What in a project's folder would run by itself inside the owner's Root terminal (owner 2026-12-25). A developer's sandbox can write the
project folder, and Root Claude is started in that same folder, so the project page says it BEFORE the owner opens a terminal there.
A notice only: nothing is blocked, changed or run. Names of files and settings are shown, never their values."""
import json
import os
import re
import stat

from app import workspace

# Claude Code project settings that run a command or change where / how Claude connects (plain permissions are not listed)
SETTINGS_KEYS = ("hooks", "env", "apiKeyHelper", "statusLine", "awsAuthRefresh", "awsCredentialExport", "otelHeadersHelper",
                 "enableAllProjectMcpServers", "enabledMcpjsonServers")
# git config keys whose value git runs as a program (or that pull in another config file)
GIT_KEYS = re.compile(r"^\s*(fsmonitor|hookspath|sshcommand|askpass|pager|editor|external|textconv|clean|smudge|process|helper|program|path)\s*=\s*(.*)$", re.I)
LIMIT = 200_000
# a command / skill / agent file that runs something without being asked: inline shell, or its own hooks
RUNS = re.compile(r"(?m)(^|\s)!`[^`\n]+`|^\s*```!|\A---\n(?:(?!---\n).*\n)*?hooks\s*:")


def _read(path):
    """(text, problem). No file: ("", ""). A link or anything odd is reported, never followed."""
    try:
        st = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return "", ""
    except OSError:
        return "", "cannot be checked"
    if stat.S_ISLNK(st.st_mode):
        return "", "is a link"
    if not stat.S_ISREG(st.st_mode) or st.st_size > LIMIT:
        return "", "cannot be checked"
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(), ""
    except OSError:
        return "", "cannot be checked"


def _json(path):
    text, problem = _read(path)
    if problem or not text.strip():
        return {}, problem
    try:
        data = json.loads(text)
    except ValueError:
        return {}, "cannot be checked"
    return (data, "") if isinstance(data, dict) else ({}, "cannot be checked")


def _git_config(text):
    found, section = [], ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            section = line.strip("[]").split()[0].split('"')[0].lower() if line.strip("[] ") else ""
            continue
        m = GIT_KEYS.match(line)
        if m and (m.group(1).lower() != "path" or section.startswith("include")):
            found.append(f"{section}.{m.group(1)}")
        elif section == "alias" and re.match(r"^[\w-]+\s*=\s*\"?!", line):
            found.append("alias." + line.split("=", 1)[0].strip())
    return found


def _claude_files(root):
    found = []
    for folder in (".claude/agents", ".claude/skills", ".claude/commands"):
        top = os.path.join(root, folder)
        if os.path.islink(top):
            found.append(f"{folder} is a link")
            continue
        for d, _dirs, names in os.walk(top):
            for n in sorted(names):
                if n.endswith(".md") and RUNS.search(_read(os.path.join(d, n))[0]):
                    found.append(os.path.relpath(os.path.join(d, n), root))
    return found


def _inner_repos(root):
    """A git repo inside the project has its own settings, and git run in that folder follows them."""
    found = []
    for d, dirs, _names in os.walk(root):
        depth = 0 if d == root else os.path.relpath(d, root).count(os.sep) + 1
        if d != root and ".git" in dirs:
            g = os.path.join(d, ".git")
            try:
                hooks = any(not n.endswith(".sample") for n in os.listdir(os.path.join(g, "hooks")))
            except OSError:
                hooks = False
            if hooks or _git_config(_read(os.path.join(g, "config"))[0]):
                found.append(os.path.relpath(g, root))
        dirs[:] = [] if depth >= 3 else [x for x in dirs if x not in (".git", "node_modules", "vendor", "venv")]
    return found


def findings(project):
    """Short sentences, empty when there is nothing to say."""
    root = str(workspace.root_for(project))
    out = []
    for folder in (".claude", ".git", ".git/hooks"):
        if os.path.islink(os.path.join(root, folder)):
            out.append(f"{folder} is a link")
    for name in (".claude/settings.json", ".claude/settings.local.json"):
        data, problem = _json(os.path.join(root, name))
        keys = [k for k in SETTINGS_KEYS if data.get(k)]
        if problem:
            out.append(f"{name} {problem}")
        elif keys:
            out.append(f"{name} sets {', '.join(keys)}")
    data, problem = _json(os.path.join(root, ".mcp.json"))
    if problem:
        out.append(f".mcp.json {problem}")
    elif data.get("mcpServers"):
        out.append(".mcp.json adds MCP servers")
    try:
        hooks = sorted(n for n in os.listdir(os.path.join(root, ".git", "hooks")) if not n.endswith(".sample"))
    except (FileNotFoundError, NotADirectoryError):
        hooks = []
    except OSError:
        hooks = []
        out.append(".git/hooks cannot be checked")
    if hooks:
        out.append("git hooks: " + ", ".join(hooks[:6]))
    text, problem = _read(os.path.join(root, ".git", "config"))
    keys = _git_config(text)
    if problem:
        out.append(f".git/config {problem}")
    elif keys:
        out.append(".git/config sets " + ", ".join(keys[:6]))
    files = _claude_files(root)
    if files:
        out.append("these run commands by themselves: " + ", ".join(files[:4]) + (f" and {len(files) - 4} more" if len(files) > 4 else ""))
    inner = _inner_repos(root)
    if inner:
        out.append("a git repo inside has programs in its settings: " + ", ".join(inner[:4]))
    return out
