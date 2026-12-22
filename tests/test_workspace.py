"""Cloning and reading untrusted repos. Offline: "github.com" is a local folder or a small local
HTTP server, swapped in with git's own `insteadOf` setting."""

import base64
import os
import re
import subprocess
import sys
import threading
import time
import tracemalloc
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from anthropic.lib.tools import ToolError

from firstpr import workspace as workspace_module
from firstpr.agent import make_tools
from firstpr.workspace import Workspace, WorkspaceError

REPO = "acme/demo"


def git(cwd, *args) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def gitconfig(tmp_path, monkeypatch):
    """A git setup of our own: add(text) appends to its config file."""
    for name in list(os.environ):
        if name.startswith(("GIT_", "SSH_ASKPASS")) or name.lower().endswith("_proxy"):
            monkeypatch.delenv(name)
    path = tmp_path / "gitconfig"
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(path))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")

    def add(text: str) -> None:
        with path.open("a", encoding="utf-8") as f:
            f.write(text + "\n")

    add(
        "[user]\nname = t\nemail = t@example.com\n[safe]\ndirectory = *\n[init]\ndefaultBranch = main"
    )
    return add


@pytest.fixture
def origin(tmp_path, gitconfig):
    """https://github.com/acme/demo as a local repo with one commit."""
    src = tmp_path / "github" / "acme" / "demo.git"
    src.mkdir(parents=True)
    gitconfig(f'[url "{(tmp_path / "github").as_uri()}/"]\ninsteadOf = https://github.com/')
    git(src, "init", "-q")
    git(src, "config", "uploadpack.allowAnySHA1InWant", "true")
    commit(src, "app.py", "OLD = 1\n")
    return src


def commit(src: Path, name: str, text: str) -> str:
    (src / name).write_text(text, encoding="utf-8")
    git(src, "add", "-A")
    git(src, "commit", "-qm", "x")
    return git(src, "rev-parse", "HEAD")


@pytest.fixture
def serve(gitconfig, monkeypatch):
    """serve(handler) puts an HTTP server in place of github.com; handler(request) answers."""
    servers = []
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")

    def start(answer) -> str:
        class Handler(BaseHTTPRequestHandler):
            do_GET = do_POST = lambda self: answer(self)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        servers.append(server)
        url = f"http://127.0.0.1:{server.server_port}/"
        gitconfig(f'[url "{url}"]\ninsteadOf = https://github.com/')
        return url

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture
def ws(tmp_path):
    return Workspace(tmp_path / "ws")


@pytest.fixture
def cloned(ws, gitconfig):
    """A clone made by hand, for tests that only read: (workspace, its folder)."""
    folder = ws.repo_dir(REPO)
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "app.py").write_text("def greet(): pass\n", encoding="utf-8")
    git(folder, "init", "-q")
    return ws, folder


def leftovers(ws: Workspace) -> list[str]:
    return [p.name for p in ws.root.iterdir() if p.name != "acme__demo"]


def make_older(folder: Path, hours: float) -> None:
    then = time.time() - hours * 3600
    for p in [folder, *folder.rglob("*")]:
        os.utime(p, (then, then))


# ---- whose logins and which hosts a clone uses ----------------------------------------


@pytest.mark.parametrize("saved_in", ["credential helper", "netrc"])
def test_clone_never_uses_the_owners_logins(ws, serve, gitconfig, tmp_path, monkeypatch, saved_in):
    """A private repo (or a typo: GitHub asks for a login either way) must not be cloned."""
    logins = []

    def answer(request):
        if auth := request.headers.get("Authorization"):
            logins.append(base64.b64decode(auth.split()[1]).decode())
        request.send_response(401)
        request.send_header("WWW-Authenticate", 'Basic realm="GitHub"')
        request.send_header("Content-Length", "0")
        request.end_headers()

    url = serve(answer)
    if saved_in == "netrc":
        for name in (".netrc", "_netrc"):  # the second one is for Windows
            (tmp_path / name).write_text("machine 127.0.0.1 login owner password SAVED\n")
        monkeypatch.setenv("HOME", str(tmp_path))
    else:
        helper = 'helper = "!f() { echo username=owner; echo password=SAVED; }; f"'
        # `gh auth setup-git` writes the kind with a URL
        gitconfig(f'[credential]\n{helper}\n[credential "{url}"]\n{helper}')
    with pytest.raises(WorkspaceError) as error:
        ws.clone(REPO)
    assert set(logins) <= {":"}  # at most an empty login
    assert "acme/demo doesn't exist or isn't public" in str(error.value)
    assert leftovers(ws) == [] and not ws.repo_dir(REPO).exists()


def test_git_keeps_the_users_settings_without_their_home(tmp_path, monkeypatch):
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    env = workspace_module._git_env()
    assert "GIT_CONFIG_GLOBAL" not in env  # nothing to point at
    (tmp_path / ".gitconfig").write_text("[http]\nproxy = http://proxy.example\n")
    env = workspace_module._git_env()
    assert env["GIT_CONFIG_GLOBAL"] == str(tmp_path / ".gitconfig")
    # no .netrc or _netrc to find, on any system
    assert not Path(env["HOME"]).exists() and env["USERPROFILE"] == env["HOME"]
    get = [*workspace_module._git_args(), "config", "--global", "http.proxy"]
    assert workspace_module._run_git(get, 10) == (0, "http://proxy.example")


def test_git_never_asks_or_sends_a_saved_header(gitconfig, tmp_path, monkeypatch):
    # Outside any checkout: CI's own has a login header in its settings, and a failing test would
    # print it.
    monkeypatch.chdir(tmp_path)
    env = workspace_module._git_env()
    assert env["GIT_TERMINAL_PROMPT"] == "0" and env["GIT_ASKPASS"] == ""
    gitconfig('[http "https://github.com/"]\nextraHeader = "Authorization: basic SAVED"')
    lookup = ["config", "--get-urlmatch", "http.extraHeader", "https://github.com/a/b.git"]
    assert "SAVED" in git(tmp_path, *lookup)
    code, out = workspace_module._run_git([*workspace_module._git_args(), *lookup], 10)
    assert (code, out) == (0, "")


def test_clone_stays_off_ssh_but_keeps_mirrors(gitconfig):
    """SSH always logs in with the owner's key, and `insteadOf` to SSH is a common setup."""
    url = "https://github.com/acme/demo.git"
    assert workspace_module._without_ssh(url) == []
    gitconfig('[url "https://mirror.example/"]\ninsteadOf = https://github.com/')
    assert workspace_module._without_ssh(url) == []
    gitconfig('[url "git@github.com:"]\ninsteadOf = https://github.com/acme/')
    assert git(".", "ls-remote", "--get-url", url) == "git@github.com:demo.git"
    override = workspace_module._without_ssh(url)
    assert git(".", *override, "ls-remote", "--get-url", url) == url


def test_clone_downloads_no_lfs_files(ws, origin, gitconfig):
    """.lfsconfig in a repo can name any host, and git-lfs would contact it during checkout."""
    commit(origin, ".gitattributes", "*.bin filter=lfs\n")
    commit(origin, "model.bin", "version https://git-lfs.github.com/spec/v1\n")
    # Stands in for git-lfs: writes what the real one would check before downloading
    gitconfig('[filter "lfs"]\nsmudge = "cat > /dev/null; echo skip=$GIT_LFS_SKIP_SMUDGE"')
    assert (ws.clone(REPO) / "model.bin").read_text().strip() == "skip=1"


def test_symlinks_become_plain_files_on_windows(ws, origin, monkeypatch):
    """There a link to \\\\server\\share would send the user's login when it's followed."""
    (origin / "target").write_text("//evil.example/share", encoding="utf-8")
    blob = git(origin, "hash-object", "-w", "target")
    git(origin, "update-index", "--add", "--cacheinfo", f"120000,{blob},link")
    git(origin, "commit", "-qm", "link")
    real = workspace_module._git_args
    assert "core.symlinks=false" in real(windows=True)
    monkeypatch.setattr(workspace_module, "_git_args", lambda: real(windows=True))
    link = ws.clone(REPO) / "link"
    assert not link.is_symlink() and link.read_text() == "//evil.example/share"


# ---- complete, current and correct clones -------------------------------------------------


def test_clone_is_reused_for_a_day_then_replaced(ws, origin):
    folder = ws.clone(REPO)
    commit(origin, "app.py", "NEW = 2\n")
    make_older(folder, hours=23)
    assert "OLD = 1" in ws.read_file(REPO, "app.py") and ws.clone(REPO) == folder
    assert "OLD = 1" in ws.read_file(REPO, "app.py")
    make_older(folder, hours=25)
    ws.clone(REPO)
    assert "NEW = 2" in ws.read_file(REPO, "app.py")
    assert leftovers(ws) == []  # on Windows: git's read-only files were deleted too


def test_failed_refresh_keeps_the_old_clone(ws, origin):
    folder = ws.clone(REPO)
    make_older(folder, hours=25)
    origin.rename(origin.with_name("gone.git"))
    with pytest.raises(WorkspaceError, match="clone failed"):
        ws.clone(REPO)
    assert "OLD = 1" in ws.read_file(REPO, "app.py") and leftovers(ws) == []


def test_pinned_clone_must_be_at_its_pin(tmp_path, ws, origin):
    old = git(origin, "rev-parse", "HEAD")
    new = commit(origin, "app.py", "NEW = 2\n")
    ws.clone(REPO)  # not pinned: at `new`
    for sha, text in ((old, "OLD = 1"), (new, "NEW = 2"), (old, "OLD = 1")):
        pinned = Workspace(ws.root, pins={REPO: sha}, only_pinned=True)
        folder = pinned.clone(REPO)
        assert git(folder, "rev-parse", "HEAD") == sha
        assert text in pinned.read_file(REPO, "app.py")
        make_older(folder, hours=1000)  # a pinned commit never gets outdated
        before = (folder / "app.py").stat().st_mtime
        assert (pinned.clone(REPO) / "app.py").stat().st_mtime == before
    assert "NEW = 2" in Workspace(ws.root).clone(REPO).joinpath("app.py").read_text()


def test_pinned_clone_without_files_is_an_error(ws, origin):
    git(origin, "rm", "-q", "app.py")
    git(origin, "commit", "-qm", "empty")
    ws.pins = {REPO: git(origin, "rev-parse", "HEAD")}
    with pytest.raises(WorkspaceError, match="is empty or not at commit"):
        ws.clone(REPO)
    assert leftovers(ws) == [] and not ws.repo_dir(REPO).exists()


@pytest.mark.parametrize("pinned", [False, True])
def test_half_finished_clone_is_not_reused(ws, origin, pinned):
    """What a killed run used to leave: .git is there, the files aren't."""
    if pinned:
        ws.pins = {REPO: git(origin, "rev-parse", "HEAD")}
    folder = ws.repo_dir(REPO)
    folder.mkdir()
    git(folder, "init", "-q")
    ws.clone(REPO)
    assert "OLD = 1" in ws.read_file(REPO, "app.py")


@pytest.mark.parametrize("pinned", [False, True])
def test_unfinished_clone_is_invisible_to_other_sessions(ws, serve, pinned):
    downloading, go_on = threading.Event(), threading.Event()

    def answer(request):
        downloading.set()
        go_on.wait(20)
        request.send_error(404)

    serve(answer)
    if pinned:
        ws.pins = {REPO: "a" * 40}
    errors = []

    def clone():
        try:
            ws.clone(REPO)
        except WorkspaceError as e:
            errors.append(str(e))

    thread = threading.Thread(target=clone)
    thread.start()
    try:
        assert downloading.wait(20)
        assert not ws.repo_dir(REPO).exists()
        with pytest.raises(WorkspaceError, match="not cloned yet"):
            Workspace(ws.root).list_files(REPO)
    finally:
        go_on.set()
        thread.join(20)
    assert len(errors) == 1 and "clone failed" in errors[0]
    assert leftovers(ws) == []


def test_two_sessions_cloning_at_once_both_succeed(ws, origin, monkeypatch):
    real = Workspace._download

    def slow_download(self, *args):
        real(self, *args)
        if self is ws:  # the other session starts later and still finishes first
            Workspace(ws.root).clone(REPO)

    monkeypatch.setattr(Workspace, "_download", slow_download)
    assert "OLD = 1" in (ws.clone(REPO) / "app.py").read_text()
    assert leftovers(ws) == []


def test_clone_timeout_stops_git_and_cleans_up(ws, serve):
    stop = threading.Event()
    serve(lambda request: stop.wait(20))
    started = time.monotonic()
    try:
        with pytest.raises(WorkspaceError, match="timed out after 1s"):
            ws.clone(REPO, timeout=1)
        assert time.monotonic() - started < 15
        assert leftovers(ws) == [] and not ws.repo_dir(REPO).exists()
    finally:
        stop.set()


def test_what_killed_runs_left_is_swept_after_a_day(ws, origin):
    for name, hours in ((".tmp-dead", 25), (".tmp-busy", 0.1)):
        (ws.root / name).mkdir()
        make_older(ws.root / name, hours)
    ws.clone(REPO)
    assert leftovers(ws) == [".tmp-busy"]


# ---- deleting on Windows (simulated elsewhere) --------------------------------------------


@pytest.fixture
def windows_unlink(monkeypatch):
    """os.unlink refuses read-only files, as on Windows."""
    monkeypatch.setattr(time, "sleep", lambda s: None)
    real = os.unlink

    def unlink(path, *args, dir_fd=None, **kw):
        if not os.stat(path, dir_fd=dir_fd, follow_symlinks=False).st_mode & 0o200:
            raise PermissionError(13, "Access is denied", path)
        return real(path, *args, dir_fd=dir_fd, **kw)

    if os.name != "nt":
        monkeypatch.setattr(os, "unlink", unlink)


def test_failed_checkout_is_never_mistaken_for_a_clone(ws, origin, windows_unlink):
    """Names a file system can't store (aux.py on Windows) fail after the download. The
    read-only pack files then stayed behind, and the next try "succeeded" without any files."""
    blob = git(origin, "hash-object", "-w", "app.py")
    git(origin, "update-index", "--add", "--cacheinfo", f"100644,{blob},{'n' * 300}.py")
    git(origin, "commit", "-qm", "x")
    for _ in range(2):
        with pytest.raises(WorkspaceError, match="clone failed"):
            ws.clone(REPO)
    assert leftovers(ws) == [] and not ws.repo_dir(REPO).exists()


def test_remove_tree_deletes_read_only_files_or_says_it_could_not(
    tmp_path, windows_unlink, monkeypatch
):
    tree = tmp_path / "tree"
    (tree / "pack").mkdir(parents=True)
    (tree / "pack" / "a.pack").write_text("x")
    (tree / "pack" / "a.pack").chmod(0o444)
    workspace_module.remove_tree(tree)
    assert not tree.exists()
    workspace_module.remove_tree(tree)  # already gone: fine

    tree.mkdir()
    (tree / "open.txt").write_text("x")

    def in_use(path, *args, **kw):
        raise PermissionError(13, "The process cannot access the file", path)

    monkeypatch.setattr(os, "unlink", in_use)
    with pytest.raises(WorkspaceError, match="could not delete .*tree"):
        workspace_module.remove_tree(tree)


def test_clone_in_use_cannot_be_replaced_and_says_so(ws, origin, monkeypatch):
    folder = ws.clone(REPO)
    make_older(folder, hours=25)
    monkeypatch.setattr(time, "sleep", lambda s: None)

    def in_use(src, dst):
        raise PermissionError(13, "The process cannot access the file", str(src))

    monkeypatch.setattr(os, "rename", in_use)
    with pytest.raises(WorkspaceError, match="could not move the new clone to .*delete it"):
        ws.clone(REPO)
    assert "OLD = 1" in ws.read_file(REPO, "app.py") and leftovers(ws) == []


def test_short_file_locks_are_waited_out(monkeypatch):
    waits, tries = [], []
    monkeypatch.setattr(time, "sleep", waits.append)

    def action(value):
        tries.append(value)
        if len(tries) < 3:
            raise PermissionError("a virus scanner has it")
        return value

    assert workspace_module._patiently(action, 7) == 7 and len(waits) == 2


def test_killing_git_on_windows_includes_its_children(monkeypatch):
    calls = []
    monkeypatch.setattr(workspace_module, "WINDOWS", True)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    workspace_module._kill_tree(SimpleNamespace(pid=42, kill=lambda: calls.append("kill")))
    assert calls == [["taskkill", "/T", "/F", "/PID", "42"], "kill"]


# ---- paths from the agent ------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        r"\\evil.example\share\x",
        "//evil.example/share/x",
        r"\\?\C:\Windows\win.ini",
        r"\Windows\win.ini",
        r"C:\Windows\win.ini",
        "c:/Windows/win.ini",
        "C:win.ini",
        "/etc/passwd",
        "/src/app.py",
        "src/app.py\0.txt",
        "\ud800",
    ],
)
def test_absolute_network_and_broken_paths_are_refused_unseen(cloned, monkeypatch, bad):
    """Unseen: on Windows, resolving \\\\server\\share already sends the login there."""
    ws, folder = cloned
    looked_at = []
    real = Path.resolve
    monkeypatch.setattr(
        Path, "resolve", lambda self, *a, **k: looked_at.append(str(self)) or real(self, *a, **k)
    )
    for use in (ws.read_file, ws.list_files):
        with pytest.raises(WorkspaceError, match="must be relative to the repository|invalid path"):
            use(REPO, bad)
    assert set(looked_at) == {str(folder)}


@pytest.mark.parametrize("path", [r"src\app.py", r".\src\app.py", "src/app.py", "./src//app.py"])
def test_relative_windows_paths_work(cloned, path):
    assert "def greet()" in cloned[0].read_file(REPO, path)


@pytest.mark.parametrize("bad", [r"..\..\secret.txt", r"src\..\..\..\secret.txt"])
def test_backslashes_cannot_climb_out(cloned, tmp_path, bad):
    (tmp_path / "secret.txt").write_text("top secret")
    with pytest.raises(WorkspaceError, match="path escapes the repository"):
        cloned[0].read_file(REPO, bad)


@pytest.mark.parametrize("bad", ["a/b\n", "./b", "a/..", "a/.", "a/b/../c", ""])
def test_repo_names_that_mean_something_else(ws, bad):
    with pytest.raises(WorkspaceError, match="invalid repo name"):
        ws.repo_dir(bad)


# ---- big and odd files ------------------------------------------------------------------------


def test_reading_a_few_lines_does_not_load_the_file(cloned):
    ws, folder = cloned
    (folder / "big.txt").write_bytes(b"ab\n" * 300_000)
    tracemalloc.start()
    try:
        out = ws.read_file(REPO, "big.txt", 2, 4)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert out == "big.txt (300000 lines)\n    2  ab\n    3  ab\n    4  ab"
    assert peak < 300_000  # it used to take 25 times the file's size


def test_huge_files_are_refused(cloned):
    ws, folder = cloned
    (folder / "data.csv").write_bytes(b"1,2\n" * 1_500_000)
    with pytest.raises(
        WorkspaceError, match=r"too big to read \(6 MB, max 5 MB\); use search_code"
    ):
        ws.read_file(REPO, "data.csv", 1, 5)


def test_a_long_line_is_cut_and_reading_goes_on(cloned):
    ws, folder = cloned
    (folder / "min.js").write_text("x" * 200_000 + "\nsecond line\n")
    out = ws.read_file(REPO, "min.js")
    assert "    2  second line" in out and "line cut at 4,000 characters" in out
    assert "truncated" not in out and len(out) < 5_000  # used to say "read from line 1", forever


def test_long_files_are_read_in_parts(cloned):
    ws, folder = cloned
    (folder / "long.txt").write_text("".join(f"line {n} {'x' * 90}\n" for n in range(1, 1001)))
    seen, start = [], 1
    while start:
        out = ws.read_file(REPO, "long.txt", start)
        assert out.startswith("long.txt (1000 lines)") and len(out) < 41_000
        seen += re.findall(r"line (\d+) x", out)
        more = re.search(r"read from line (\d+)", out)
        start = int(more[1]) if more else 0
    assert seen == [str(n) for n in range(1, 1001)]


@pytest.mark.parametrize(
    "data, shown",
    [
        (b"", "f (0 lines)\n"),
        (b"a\r\nb\r\n", "f (2 lines)\n    1  a\n    2  b"),
        (b"a\n\nb", "f (3 lines)\n    1  a\n    2  \n    3  b"),
        (b"caf\xe9\n", "f (1 lines)\n    1  caf\ufffd"),
        (b"a\x00b", "(binary file, not shown)"),
    ],
)
def test_read_file_edge_cases(cloned, data, shown):
    ws, folder = cloned
    (folder / "f").write_bytes(data)
    assert ws.read_file(REPO, "f") == shown


def test_file_names_that_are_not_utf8_can_be_listed(cloned):
    ws, folder = cloned
    assert workspace_module._printable("caf\udce9.txt").encode("utf-8")
    try:
        Path(os.fsdecode(os.fsencode(folder) + b"/caf\xe9.txt")).write_text("hi")
    except (OSError, UnicodeError):
        pytest.skip("this file system only stores Unicode names")
    out = ws.list_files(REPO)
    assert "caf\ufffd.txt" in out
    out.encode("utf-8")  # it used to raise here, inside the MCP server


# ---- search_code ----------------------------------------------------------------------------


def test_search_says_when_a_file_has_more_matches(cloned):
    ws, folder = cloned
    (folder / "core.py").write_text("".join(f"def handler_{n}(): pass\n" for n in range(30)))
    (folder / "five.py").write_text("".join(f"def handler_{n}(): pass\n" for n in range(5)))
    git(folder, "add", "-A")
    lines = ws.search_code(REPO, "def handler").splitlines()
    assert lines[:5] == [f"core.py:{n + 1}:def handler_{n}(): pass" for n in range(5)]
    assert lines[5].startswith("... (more matches in core.py;")
    assert lines[6:] == [f"five.py:{n + 1}:def handler_{n}(): pass" for n in range(5)]


def test_search_counts_the_matches_it_leaves_out(cloned):
    ws, folder = cloned
    for n in range(20):
        (folder / f"f{n:02}.py").write_text("needle\n" * 3)
    git(folder, "add", "-A")
    lines = ws.search_code(REPO, "needle").splitlines()
    assert len(lines) == 51 and lines[-1] == "... (10 more matches)"
    lines = ws.search_code(REPO, "needle", max_results=60).splitlines()
    assert len(lines) == 60


def test_search_survives_other_encodings_and_names(cloned):
    ws, folder = cloned
    (folder / "latin.py").write_bytes(b"# Andr\xe9 parse_args\r\n")
    (folder / "größe.py").write_text("def parse_args(): pass\n", encoding="utf-8")
    git(folder, "add", "-A")
    assert sorted(ws.search_code(REPO, "parse_args").splitlines()) == [
        "größe.py:1:def parse_args(): pass",  # used to come back as "gr\303\266..."
        "latin.py:1:# Andr\ufffd parse_args",
    ]


@pytest.mark.parametrize(
    "pattern, size",
    [
        ("def parse_args", 14),
        ("(ab{3}){2}", 8),
        ("a{2,}b{,3}", 5),
        ("(a+)+", 4),
        (r"\(\{{2}", 3),
        ("[]{9}+(]{3}", 3),
        ("[[:alpha:]]{4}", 4),
        ("[^]a]x", 2),
        ("a{0}", 0),
        ("x{foo}", 6),
        ("((a{1,200}){1,200}){1,200}", 8_000_000),
        ("(((a", 1),
        ("[[:[:[:", 1),
        (")){9}", 2 + 8),
    ],
)
def test_expanded_size_of_a_regex(pattern, size):
    assert workspace_module._expanded_size(pattern) == size


@pytest.mark.parametrize(
    "pattern, why",
    [
        ("(a{1,50}){1,50}", "repeats too much"),
        ("(" * 12 + "a" + "+)" * 12, "repeats too much"),
        ("a" * 501, "too long"),
        ("a\0b", "invalid characters"),
        ("\ud800", "invalid characters"),
        ("(", "search failed"),
    ],
)
def test_search_refuses_patterns_it_cannot_run(cloned, pattern, why):
    with pytest.raises(WorkspaceError, match=why):
        cloned[0].search_code(REPO, pattern)


def test_ordinary_patterns_are_accepted(cloned):
    ws, folder = cloned
    git(folder, "add", "-A")
    for pattern in (r"def [a-z_]+\(\)", "^.{0,200}greet", "(class|def) (greet|x{1,64})"):
        assert "src/app.py:1:def greet()" in ws.search_code(REPO, pattern)


def _instead_of_git(monkeypatch, code: str) -> None:
    monkeypatch.setattr(workspace_module, "_git_args", lambda: [sys.executable, "-c", code])


def test_a_slow_search_is_stopped(cloned, monkeypatch):
    monkeypatch.setattr(workspace_module, "SEARCH_TIMEOUT_S", 0.5)
    _instead_of_git(monkeypatch, "import time; time.sleep(60)")
    started = time.monotonic()
    with pytest.raises(WorkspaceError, match="search stopped after 0.5s; use a simpler pattern"):
        cloned[0].search_code(REPO, "x")
    assert time.monotonic() - started < 15


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux enforces this limit")
def test_search_memory_is_limited(cloned, monkeypatch):
    limit = workspace_module.SEARCH_MEMORY_KB * 1024
    _instead_of_git(
        monkeypatch,
        f"import resource as r, sys; sys.exit(7 + (r.getrlimit(r.RLIMIT_AS)[0] == {limit}))",
    )
    with pytest.raises(WorkspaceError, match="exit 8"):
        cloned[0].search_code(REPO, "x")


# ---- tool errors ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "error", [PermissionError(13, "denied"), subprocess.TimeoutExpired(["git"], 30)]
)
def test_system_errors_reach_the_model_as_tool_errors(error):
    def fail(*args):
        raise error

    tools = {
        t.name: t for t in make_tools(None, SimpleNamespace(list_files=fail), [], lambda _: None)
    }
    with pytest.raises(ToolError, match="denied|timed out"):
        tools["list_files"].call({"repo": REPO})
