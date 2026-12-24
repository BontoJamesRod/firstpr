"""Compare a brief's setup commands with the files in the clone.

Free models write the usual commands for a language (`npm install`, `pip install -e .[dev]`) whether
or not the project supports them. This finds the ones that can't be right: an install option, a
requirements file, a script or a make target that isn't there. It never runs anything, and when it
can't tell, it says nothing: a false alarm costs more than a miss.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path, PurePosixPath

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

MAX_BYTES = 1_000_000
_NAME = re.compile(r"[\w:.@/-]{1,60}")
_PIP = re.compile(r"\bpip3?\s+install\b(.*)")
_HERE = re.compile(r"""(?:^|[\s'"])\./?(?:\[([^\]]*)\])?(?=['"\s,]|$)""")
_REQUIREMENTS = re.compile(r"""(?:^|\s)(?:-r|--requirement)[\s=]*['"]?([\w./-]+)""")
_UV = re.compile(r"\buv\s+(?:sync|run)\b(.*)")
_UV_OPTION = re.compile(r"--(extra|group)[\s=]+([\w.-]+)")
_NODE_INSTALL = re.compile(r"\b(npm|pnpm|yarn|bun)\s+(?:install|i|ci)((?:\s+-[\w=-]+)*)\s*[.,:)]*$")
_NODE_SCRIPT = re.compile(r"\b(npm|pnpm)\s+(?:run(?:-script)?\s+([\w:.-]+)|(test)\b)(.*)")
_NODE_ELSEWHERE = re.compile(
    r"(^|\s)(-g|-C|-w|-r|--(global|prefix|dir|filter|workspaces?|recursive))\b"
)
_MAKE = re.compile(r"^make\s+([\w-]+)$")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def _names(names, like: str = "") -> str:
    """Names from the repository, those starting like `like` first, kept short and plain: they go
    into a message to the model."""
    good = [n for n in names if isinstance(n, str) and _NAME.fullmatch(n)]
    good.sort(key=lambda n: not (like and n.startswith(like[:4])))
    return ", ".join(good[:12]) or "none"


def wrong_setup_commands(find: Callable[[str], Path], repo: str, steps: list[str]) -> list[str]:
    """One sentence per command that can't work. `find` turns a path inside the clone into a real
    one and raises for anything outside it."""

    def text(path: str) -> str | None:
        try:
            p = find(path)
            if p.is_file() and p.stat().st_size <= MAX_BYTES:
                return p.read_text(encoding="utf-8", errors="replace")
        except Exception:  # outside the clone, or unreadable
            pass
        return None

    def exists(path: str) -> bool:
        try:
            return find(path).is_file()
        except Exception:
            return True  # not ours to judge

    cwd = ""
    wrong: list[str] = []

    def near(name: str) -> str | None:
        """The file in the current folder or, as steps don't always say `cd ..`, the top one."""
        return next((p for p in (_join(cwd, name), name) if p and exists(p)), None)

    def python(command: str, options: list[tuple[str, str]]) -> None:
        path = near("pyproject.toml")
        try:
            data = tomllib.loads(text(path) or "") if path else {}
        except (tomllib.TOMLDecodeError, RecursionError):
            return
        project = data.get("project")
        if not isinstance(project, dict) or "optional-dependencies" in project.get("dynamic", []):
            return  # declared elsewhere (setup.py, Poetry, ...)
        extras, groups = project.get("optional-dependencies"), data.get("dependency-groups")
        extras = list(extras) if isinstance(extras, dict) else []
        groups = list(groups) if isinstance(groups, dict) else []
        tool = data.get("tool")
        uv = tool.get("uv") if isinstance(tool, dict) else None
        if isinstance(uv, dict) and "dev-dependencies" in uv:
            groups.append("dev")
        for kind, name in options:
            if _norm(name) not in map(_norm, extras if kind == "extra" else groups):
                wrong.append(
                    f"`{command}`: {path} has no {kind} {name!r} (extras: {_names(extras)}; "
                    f"dependency groups: {_names(groups)})"
                )

    for step in steps:
        for part in re.split(r"&&|\|\||[;\n`]|\s#", step):
            part = part.strip()
            command = part[:100]
            if m := re.search(r"\bcd\s+(\S+)", part):
                target = m[1].strip("'\"").rstrip("/.,") or "."
                new = _join(cwd, target)
                try:
                    if new is not None and find(new).is_dir():
                        cwd = new
                        continue
                except Exception:
                    return wrong
                # Into the fresh clone; anywhere else we don't know what's there.
                if cwd or target.lower() != repo.rpartition("/")[2].lower():
                    return wrong
            elif m := _PIP.search(part):
                for name in _REQUIREMENTS.findall(m[1]):
                    if not near(name):
                        wrong.append(f"`{command}`: there is no file {name}")
                if here := _HERE.search(m[1]):
                    if not any(map(near, ("pyproject.toml", "setup.py", "setup.cfg"))):
                        wrong.append(f"`{command}`: no pyproject.toml or setup.py to install")
                    elif here[1]:
                        names = [n.strip() for n in here[1].split(",") if n.strip()]
                        python(command, [("extra", n) for n in names])
            elif m := _UV.search(part):
                python(command, _UV_OPTION.findall(m[1]))
            elif _NODE_ELSEWHERE.search(part):
                continue
            elif (m := _NODE_INSTALL.search(part)) or (m := _NODE_SCRIPT.search(part)):
                command = (
                    part[m.start() : m.end(2 if m[2] else 3)] if m.re is _NODE_SCRIPT else m[0]
                )
                path = near("package.json")
                if not path:
                    folders = _package_folders(find)
                    if any(f in step for f in folders):
                        continue  # "in web-app, run `npm install`"
                    where = f" in the top folder (there is one in: {_names(folders)})"
                    wrong.append(f"`{command}`: there is no package.json{where if folders else ''}")
                elif m.re is _NODE_SCRIPT:
                    name = (m[2] or m[3]).rstrip(".:")
                    try:
                        scripts = json.loads(text(path) or "").get("scripts", {})
                    except (ValueError, AttributeError, RecursionError):
                        continue
                    if isinstance(scripts, dict) and name not in scripts:
                        wrong.append(
                            f"`{command}`: {path} has no script {name!r} "
                            f"(it has: {_names(scripts, name)})"
                        )
            elif m := _MAKE.match(part):
                path = near("Makefile") or near("makefile") or near("GNUmakefile")
                rules = text(path) if path else ""
                if rules is None or re.search(r"^-?s?include\b|^[^\t#]*%[^\n]*:", rules, re.M):
                    continue
                targets = re.findall(r"^([\w.-][\w. -]*?)\s*::?(?!=)", rules, re.M)
                targets = [t for line in targets for t in line.split() if not t.startswith(".")]
                if m[1] not in targets:
                    where = f"{path} has no target {m[1]!r} (it has: {_names(targets, m[1])})"
                    wrong.append(f"`{command}`: {where if path else 'there is no Makefile'}")
    return list(dict.fromkeys(wrong))[:5]


def _join(cwd: str, path: str) -> str | None:
    """A path inside the clone, or None if it leaves it. '' is the top folder."""
    if path.startswith(("/", "~", "$", "<")):
        return None
    out: list[str] = []
    for part in PurePosixPath(cwd, path).parts:
        if part == "..":
            if not out:
                return None
            out.pop()
        elif part != ".":
            out.append(part)
    return "/".join(out)


def _package_folders(find: Callable[[str], Path]) -> list[str]:
    """Folders with a package.json, up to two levels down."""
    try:
        top = find("")
        found = [*top.glob("*/package.json"), *top.glob("*/*/package.json")]
        folders = [p.parent.relative_to(top).as_posix() for p in found]
    except Exception:
        return []
    return sorted(f for f in folders if "node_modules" not in f and not f.startswith("."))


# Commands that set up or test a checkout. Not `pip install <name>`: that installs the release.
_DOC_COMMAND = re.compile(
    r"(?:uv\s+(?:sync|venv|run\s+(?:pytest|ruff|tox|nox))\b"
    r"|(?:uv\s+)?(?:python3?\s+-m\s+)?pip3?\s+install\s(?:.*\s)?['\"]?(?:-e|-r|--editable|--group|\.)"
    r"|(?:poetry|pdm|hatch|pipenv)\s+(?:install|sync|run|test|shell)\b"
    r"|(?:python3?\s+-m\s+)?(?:pytest|tox|nox)(?=\s|$)|yarn$"
    r"|(?:npm|pnpm|yarn|bun)\s+(?:install|i|ci|test|run\s+[\w:.-]+)(?=\s|$)"
    r"|make\s+[\w-]+$|just\s+[\w-]+$|cargo\s+(?:build|test)\b|go\s+(?:build|test|mod)\b"
    r"|(?:\./)?(?:gradlew|mvnw)\b|mvn\s|bundle\s+(?:install|exec)\b|composer\s+(?:install|test)\b)"
)
_UNSAFE = re.compile(r"[|<>`$;]|https?:|\bsudo\b|\bcurl\b|\bwget\b|[^\x20-\x7e]")
_INSTALLS = re.compile(r"\b(install|sync|ci|venv|yarn)\b")
_CODE = re.compile(r"`([^`\n]+)`")


def documented_commands(find: Callable[[str], Path], repo: str, files: list[str]) -> list[str]:
    """Up to six commands from the project's own docs, word for word, installing before testing.

    Only lines that are marked as code count. Anything that pipes, downloads or needs sudo is left
    out, since these are shown as the project's advice.
    """
    found: list[str] = []
    name = repo.rpartition("/")[2].lower()
    for file in files:
        try:
            p = find(file)
            if not p.is_file() or p.stat().st_size > MAX_BYTES:
                continue
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:  # outside the clone, or unreadable
            continue
        fenced, folder = False, ""
        for line in lines:
            if line.lstrip().startswith(("```", "~~~")):
                fenced, folder = not fenced, ""
                continue
            code = fenced or line.startswith(("  ", "\t"))
            if not line.strip():
                folder = folder if fenced else ""
            for part in [line] if code and "`" not in line else _CODE.findall(line):
                command = re.sub(r"\s+#.*", "", part).strip().removeprefix("$ ").strip()
                if m := re.fullmatch(r"cd\s+([\w./-]+)", command):
                    target = m[1].rstrip("/")
                    folder = "" if target.lower() == name or not code else target
                elif (
                    len(command) <= 120
                    and _DOC_COMMAND.match(command)
                    and not _UNSAFE.search(command)
                ):
                    command = f"cd {folder} && {command}" if folder else command
                    if command not in found:
                        found.append(command)
    return sorted(found, key=lambda c: not _INSTALLS.search(c))[:6]
