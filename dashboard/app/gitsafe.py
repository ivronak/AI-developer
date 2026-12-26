"""Before the dashboard runs git AS ROOT in a live folder, look at that folder's own git settings (owner 2026-12-25). Anyone who can write the
folder (a developer's sandbox) could put a setting there that makes git start a program, and it would start as root. So only ordinary settings
are accepted; anything else stops the run with its name. Nothing in the folder is changed. A login that is not root (a shared host, where the
login is the site's own user) is not checked: it gains nothing."""

# put right after `cd <live folder>`; safe under `set -euo pipefail`
GUARD = r'''if [ "$(id -u)" = 0 ] && [ -e .git ]; then
  gg=''
  if [ ! -d .git ] || [ -L .git ]; then gg='.git is not a normal folder'; else
    for o in modules config.worktree commondir; do if [ -e ".git/$o" ]; then gg="$gg .git/$o"; fi; done
    if [ -L .git/config ] || [ ! -f .git/config ]; then gg="$gg .git/config-is-not-a-normal-file"; else
      if ! keys=$(git config --file .git/config --no-includes --name-only --list); then gg="$gg .git/config-cannot-be-read"; keys=''; fi
      odd=$(printf '%s\n' "$keys" | grep -viE '^(core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|sharedrepository|symlinks)|remote\..+\.(url|fetch)|branch\..+\.(remote|merge|vscode-merge-base)|user\.(name|email)|pull\.(rebase|ff))$' | grep . | sort -u | tr '\n' ' ' || true)
      if [ -n "$odd" ]; then gg="$gg settings: $odd"; fi
      urls=$(git config --file .git/config --no-includes --get-regexp '^remote\..*url$' | cut -d' ' -f2- || true)
      if printf '%s\n' "$urls" | grep . | grep -qvE '^(https://([^/@ ]+@)?github\.com/|git@[A-Za-z0-9.-]+:|ssh://git@github\.com/)[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/?$'; then gg="$gg an-unusual-remote-address"; fi
    fi
    if [ -z "$gg" ]; then    # git also works inside a committed repo-in-repo, with that repo's settings. Untracked ones (a BetaVersion/ folder) are not entered.
      if ! idx=$(git -c core.fsmonitor=false ls-files -s); then gg="$gg the-git-index-cannot-be-read"
      elif [ "$(printf '%s\n' "$idx" | grep -c '^160000 ')" != 0 ]; then gg="$gg a-git-repo-inside-this-one"; fi    # -c reads it all: safe under pipefail
    fi
    hooks=$(ls -A .git/hooks 2>/dev/null | grep -v '\.sample$' | tr '\n' ' ' || true)
    if [ -n "$hooks" ]; then gg="$gg git-hooks: $hooks"; fi
  fi
  if [ -n "$gg" ]; then echo "GITGUARD: git was not run as root in this live folder, check its .git first: $gg" >&2; exit 97; fi
  export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0=false GIT_CONFIG_KEY_1=core.hooksPath GIT_CONFIG_VALUE_1=/dev/null
fi
'''


def message(out):
    """The guard's own sentence from a script's output, or "" when the guard did not stop it."""
    for line in (out or "").splitlines():
        if line.startswith("GITGUARD: "):
            return line[len("GITGUARD: "):].strip()[:400]
    return ""

# `git add -A` would record an untracked repo-in-repo as a submodule (and the guard would refuse the folder from then on): leave those out
ADD_ALL = r'''inner=()
while IFS= read -r p; do case "$p" in */) inner+=(":(exclude,literal)${p%/}");; esac; done < <(git ls-files --others --exclude-standard)
git add -A -- . ${inner[@]+"${inner[@]}"}
'''
