"""The only code that talks to GitHub. It reads public repos and nothing else.

Three independent walls keep private work out:
 1. Repos come from the public listing endpoint, and each one must say private=false and visibility=public.
 2. In Actions the token is the workflow's own GITHUB_TOKEN, which cannot see the owner's other private repos.
 3. Git history is cloned with no credentials at all, so a private repo cannot be cloned.
"""
import http.client
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


class NotPublic(RuntimeError):
    pass


class RepoUnreadable(RuntimeError):
    """One repo could not be read. The message never names it, because Actions logs are public."""


def require_public(repo):
    if repo.get("private") is not False or repo.get("visibility") != "public":
        raise NotPublic("a repo that is not public reached the collector; stopping without writing anything")
    if not NAME.match(repo.get("name", "")):
        raise ValueError("unexpected repo name")
    return repo


class _NoAuthOnRedirect(urllib.request.HTTPRedirectHandler):
    """Log downloads redirect to storage; never forward the token there."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            new.headers.pop("Authorization", None)
            new.unredirected_hdrs.pop("Authorization", None)
        return new


class Client:
    def __init__(self, token=None):
        self.token = token
        self.opener = urllib.request.build_opener(_NoAuthOnRedirect)
        self.waits = (2, 8)

    def raw(self, path):
        req = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json", "User-Agent": "build-pulse"})
        if self.token:
            req.add_unredirected_header("Authorization", f"Bearer {self.token}")
        for wait in (*self.waits, None):
            try:
                with self.opener.open(req, timeout=60) as r:
                    return r.read()
            except urllib.error.HTTPError as e:
                if e.code < 500 or wait is None:
                    raise
            except (OSError, http.client.HTTPException):
                if wait is None:
                    raise
            time.sleep(wait)

    def get(self, path):
        return json.loads(self.raw(path))

    def pages(self, path, key=None, limit=200):
        sep = "&" if "?" in path else "?"
        for page in range(1, limit + 1):
            got = self.get(f"{path}{sep}per_page=100&page={page}")
            rows = got[key] if key else got
            yield from rows
            if len(rows) < 100:
                return
        raise RepoUnreadable(f"more than {limit} pages; raise the limit rather than drop data")


def public_repos(client, owner):
    return [require_public(r) for r in client.pages(f"/users/{owner}/repos?type=owner&sort=full_name")]


def pr_subject(subject, body):
    """A merge commit hides its PR title in the body; put both in the squash form "title (#n)"."""
    m = re.match(r"Merge pull request #(\d+) from (\S+)", subject)
    if not m:
        return subject
    title = next((l.strip() for l in body.splitlines() if l.strip()), m[2])
    return f"{title} (#{m[1]})"


def git_env():
    env = {k: v for k, v in os.environ.items() if not re.search(r"TOKEN|SECRET|PASSWORD", k)}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1", LC_ALL="C.UTF-8")
    return env


def run_git(cmd):
    try:
        return subprocess.run(cmd, check=True, env=git_env(), timeout=600, capture_output=True, encoding="utf-8", errors="replace").stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise RepoUnreadable("git could not read a repo") from None


def git_log(owner, name, since, workdir):
    """Main-branch history as [{sha, at, author, subject, files}], cloned anonymously without file contents."""
    dest = os.path.join(workdir, name + ".git")
    url = f"https://github.com/{owner}/{name}.git"
    run_git(["git", "-c", "credential.helper=", "clone", "-q", "--bare", "--filter=blob:none", "--single-branch", url, dest])
    out = run_git(["git", "-C", dest, "log", "--first-parent", "-m", "--no-renames", "--name-only", f"--since={since}T00:00:00Z",
                          "--format=%x1e%H%x1f%cI%x1f%an%x1f%s%x1f%b%x1f"])
    commits = []
    for block in out.split("\x1e")[1:]:
        parts = block.split("\x1f", 5)
        if len(parts) != 6:
            raise RepoUnreadable("a commit message contains a separator character")
        sha, at, author, subject, body, files = parts
        subject = pr_subject(subject, body)
        commits.append({"sha": sha, "at": at, "author": author, "subject": subject, "files": [f for f in files.split("\n") if f]})
    return commits

