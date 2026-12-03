"""(fork) How gh runs: through the proxy git uses for github.com, and never longer than GH_TIMEOUT.

A scheduler started by launchd or systemd has no proxy variables of its own, so gh behind a corporate proxy never
reached GitHub; and one gh that hangs held the whole tick. github.gh() runs gh through run() here."""

import os
import signal
import subprocess

from .base import guard

GH_TIMEOUT = float(os.environ.get("SHEPHERDR_TASK_GH_TIMEOUT") or 45)
TIMED_OUT = 124


def proxy(cwd=None):
    """The HTTPS proxy git uses for https://github.com/ (http.<url>.proxy, then http.proxy), else None."""
    try:
        r = subprocess.run(["git", "config", "--get-urlmatch", "http.proxy", "https://github.com/"],
                           cwd=cwd if cwd and os.path.isdir(cwd) else None, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    p = r.stdout.strip() if r.returncode == 0 else ""
    if not p:
        return None
    return p if "://" in p else "http://" + p


def env(cwd=None):
    """gh's environment: the caller's, plus HTTPS_PROXY when git has a proxy for GitHub; None (inherit) without one."""
    p = proxy(cwd)
    return {**os.environ, "HTTPS_PROXY": p, "https_proxy": p} if p else None


def run(args, cwd=None):
    """Runs gh like base.run(), killed with everything it started after GH_TIMEOUT: then a failure (exit 124) whose
    stderr says so, which callers take as GitHub not answering this pass."""
    guard(args)
    p = subprocess.Popen(args, cwd=cwd, env=env(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, universal_newlines=True, start_new_session=True)
    try:
        out, err = p.communicate(timeout=GH_TIMEOUT)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            p.kill()
        p.communicate()
        return subprocess.CompletedProcess(args, TIMED_OUT, "",
                                           f"gh timed out after {GH_TIMEOUT:g}s (GitHub didn't answer); tried again next pass")
    return subprocess.CompletedProcess(args, p.returncode, out, err)
