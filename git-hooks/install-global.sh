#!/bin/sh
# Protect main, master and develop in every repository on this machine: copy the reference-transaction
# hook to ~/.config/git/protect-branches and the pre-push hook to ~/.config/git/protect-push, and define
# both in ~/.gitconfig as config-defined hooks. The first keeps the local branches merge-only; the second
# lets a push update the remote branches only with a fast-forward from the local branch of the same name.
#
#   git-hooks/install-global.sh            install or update, then prove it runs
#   git-hooks/install-global.sh --check    only prove it runs; exit 1 if it does not
#
# Config-defined hooks run alongside each repository's own .git/hooks (Git LFS keeps working) and need
# no per-repository step. They need a git that supports them: Homebrew's 2.56 does, Apple's /usr/bin/git
# 2.50 ignores them (git-hooks/protect-branches.sh installs a per-repository copy for such a git).
# The hook acts only in the user's own repositories; it reads every remote's URL to tell. Both files written here sit
# outside the Claude Code sandbox's writable paths, so a sandboxed session cannot alter them; for the same
# reason run this script outside the sandbox. Re-running it updates the copy.
set -eu

here="$(cd "$(dirname "$0")" && pwd)"
source_hook="$here/reference-transaction"
config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
# Git Bash rewrites /c/Users/... to C:/Users/... in what it passes to git, a Windows program, so git stores that
# form. Use it from the start, or the check below compares two spellings of one path.
case "$(uname -s)" in MINGW* | MSYS*) config_home=$(cygpath -m "$config_home") ;; esac
target="$config_home/git/protect-branches"
source_push="$here/pre-push"
target_push="$config_home/git/protect-push"
install_hook() {  # source, target, hook name, git event
    mkdir -p "$(dirname "$2")"
    cp "$1" "$2.tmp"
    chmod +x "$2.tmp"
    mv "$2.tmp" "$2"
    git config --global --replace-all "hook.$3.event" "$4"
    git config --global "hook.$3.command" "$2"
}
if [ "${1:-}" != --check ]; then
    install_hook "$source_hook" "$target" protect-branches reference-transaction
    install_hook "$source_push" "$target_push" protect-push pre-push
fi

# Prove it is set up and runs with the git on PATH. Configured: the command is this copy, unchanged,
# executable and not disabled. Running: a direct commit on develop in a scratch repository is refused with this hook's own
# message. The probe's commits skip signing and --no-verify skips commit hooks, which a machine's global
# setup may have, so neither can fail the probe; reference-transaction is not a commit hook and still runs.
configured() {  # source, target, hook name, git event
    [ "$(git config --global --get "hook.$3.command" || true)" = "$2" ] &&
        [ "$(git config --global --get-all "hook.$3.event" || true)" = "$4" ] &&
        cmp -s "$1" "$2" && [ -x "$2" ] &&
        [ "$(git config --global --type=bool --get "hook.$3.enabled" || echo true)" = true ]
}
configured "$source_hook" "$target" protect-branches reference-transaction ||
    { echo "protect-branches: not configured as installed; run $0 without --check" >&2; exit 1; }
configured "$source_push" "$target_push" protect-push pre-push ||
    { echo "protect-push: not configured as installed; run $0 without --check" >&2; exit 1; }
scratch=$(mktemp -d "${TMPDIR:-/tmp}/protect-branches.XXXXXX")
(
    cd "$scratch" || exit 1
    git init -q -b develop probe && cd probe || exit 1
    git -c user.name=p -c user.email=p@p -c commit.gpgSign=false commit -q --no-verify --allow-empty -m root
    before=$(git rev-parse develop)
    git -c user.name=p -c user.email=p@p -c commit.gpgSign=false commit -q --no-verify --allow-empty -m direct 2> refused.txt || true
    [ "$(git rev-parse develop)" = "$before" ] && grep -q "protect-branches: refusing" refused.txt || exit 1
    # The push probe: a bare repository beside it as the remote, which counts as the user's own. develop goes
    # up as itself, then a feature branch sent to develop must be refused with this hook's message.
    # Push signing is switched off for the probe, as commit signing is above; a seed push that fails anyway
    # prints why and fails the probe, rather than letting the refusal below be someone else's.
    # Inherited push options are cleared too: a bare receiver that does not advertise them refuses the push.
    # A setup step that fails exits 2, so it is not reported as a git that ignores config-defined hooks.
    git init -q --bare ../remote.git && git remote add origin ../remote.git || exit 2
    git -c push.gpgSign=false -c push.pushOption= push -q origin develop 2> seeded.txt ||
        { cat seeded.txt >&2; exit 2; }
    git switch -q -c feature &&
        git -c user.name=p -c user.email=p@p -c commit.gpgSign=false commit -q --no-verify --allow-empty -m feature &&
        [ "$(git rev-parse feature)" != "$before" ] || exit 2
    git -c push.gpgSign=false -c push.pushOption= push -q origin feature:develop 2> pushed.txt || true
    [ "$(git --git-dir=../remote.git rev-parse develop)" = "$before" ] && grep -q "protect-push: refusing to send refs/heads/feature to develop" pushed.txt
) && probe=0 || probe=$?  # tested, not run bare: under set -e a failing probe would end the script here
rm -rf "$scratch"
if [ "$probe" -eq 2 ]; then
    echo "protect-push: the probe could not set up its scratch push (see above); the hooks were not tested" >&2
    exit 1
elif [ "$probe" -eq 0 ]; then
    echo "protect-branches and protect-push: active for $(command -v git) ($(git --version))"
else
    echo "protect-branches, protect-push: installed, but $(command -v git) ($(git --version)) did not run them; they need a git with config-defined hooks" >&2
    exit 1
fi
