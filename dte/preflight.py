"""Can this plan be carried out at all? Asked before any worker is paid (docs/dte-s16/plan.md). It refuses only what is
certain: a check with no target, a RED that cannot be seen, a criterion that already holds. What only the work can
show comes back later as a blocked task (mission.py)."""
import itertools, os, re, shlex, subprocess, tomllib
from fnmatch import fnmatchcase
from pathlib import Path

from . import delivery, quality, scheduler
from .gitio import git, reset, drop_worktree

KEYWORDS = ("if", "then", "else", "elif", "while", "until", "do", "!", "{")


QUOTED = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*"|\\.""", re.S)
BEYOND = re.compile(r"\$\(|`|<<|\(\s*\)|\bcase\b")       # needs a real shell to be read


def commands(text):
    """The simple commands of a shell line, as lists of words, without leading assignments and keywords. Nothing when
    this small reader could be wrong: it is used to refuse plans."""
    text = QUOTED.sub(lambda m: re.sub(r"[;&|()<>`\n]", "_", m[0].replace("$(", "__")), text)
    if BEYOND.search(text):
        return []
    words = shlex.shlex(text, posix=True, punctuation_chars=True)
    words.whitespace_split = True
    found, start = [], True
    for word in words:
        if word and set(word) <= set(";&|()"):
            start = True
        elif start and re.match(r"[A-Za-z_]\w*=", word):
            continue
        elif start:
            found.append([word])
            start = word in KEYWORDS
        else:
            found[-1].append(word)
    return found


def _tools(text):
    """The programs and `python -m` modules a shell command certainly starts."""
    try:
        found = commands(text)
    except ValueError:
        found = []
    modules = []
    for c in found if not re.search(r"\bPYTHONPATH=|\bcd\b|\bactivate\b", text) else ():       # those change where modules are found
        options = list(itertools.takewhile(lambda w: w.startswith("-") and w != "-m", c[1:]))
        if re.fullmatch(r"python[\d.]*", c[0]) and c[len(options) + 1:len(options) + 2] == ["-m"]:
            modules += [w.split(".")[0] for w in c[len(options) + 2:len(options) + 3] if "$" not in w]
    return [c[0] for c in found if "/" not in c[0] and "$" not in c[0]], modules


def _checks(item):
    return [c for c in item["contract"].get("criteria", []) if (c.get("check") or {}).get("run")]


def _values(words, flag):
    return [b for a, b in zip(words, words[1:]) if a == flag] + [w.split("=", 1)[1] for w in words if w.startswith(flag + "=")]


class Tree:
    """The files of one commit plus those the plan may create."""
    def __init__(self, repo, sha, items):
        self.files = set(git(repo, "ls-tree", "-r", "--name-only", sha).split("\n"))
        self.planned = [s for i in items for s in i["scope"]]
        self.cargo = None
        if "Cargo.toml" in self.files:
            try:
                self.cargo = tomllib.loads(git(repo, "show", f"{sha}:Cargo.toml"))
            except ValueError:
                pass

    def has(self, path):
        path = os.path.normpath(path)
        return path in self.files or any(f.startswith(path + "/") for f in self.files) \
            or any(fnmatchcase(path, s) or s.startswith(path + "/") for s in self.planned)

    def missing_targets(self, words):
        """What a cargo or pytest command names and this project will not have. Unsure means no answer."""
        if words[0] == "cargo":
            if not self.cargo or "workspace" in self.cargo or self._planned("Cargo.toml") \
                    or any(w in ("-p", "--package", "--manifest-path") or w.startswith(("--package=", "--manifest-path=")) for w in words):
                return []
            words = words[:words.index("--")] if "--" in words else words
            named = lambda kind: {t.get("name") for t in self.cargo.get(kind, [])}
            out = []
            if "--lib" in words and "lib" not in self.cargo and not self.has("src/lib.rs"):
                out.append("`--lib`: the project has no library target")
            for flag, kind, places in (("--test", "test", ("tests/{}.rs", "tests/{}/main.rs")),
                                       ("--bin", "bin", ("src/bin/{}.rs", "src/bin/{}/main.rs"))):
                for name in _values(words, flag):
                    default = kind == "bin" and name == self.cargo.get("package", {}).get("name") and self.has("src/main.rs")
                    if not re.search(r"[*?\[$]", name) and name not in named(kind) and not default \
                            and not any(self.has(p.format(name)) for p in places):
                        out.append(f"`{flag} {name}`: no such target")
            return out
        if "pytest" in words[:3]:
            paths = [w.split("::")[0] for w in words[1:] if w.split("::")[0].endswith(".py") and not w.startswith("-")]
            return [f"`{p}`: no such file, now or in the plan" for p in paths
                    if not re.search(r"[*?\[$]", p) and not p.startswith(("/", "~", "..")) and not self.has(p)]
        return []

    def _planned(self, path):
        return any(fnmatchcase(path, s) for s in self.planned)


def _static(tree, item):
    out = []
    for c in _checks(item):
        run = c["check"]["run"]
        syntax = subprocess.run(["sh", "-n", "-c", run], capture_output=True, text=True)       # -n: read, never run
        try:
            found = commands(run)
        except ValueError:                                      # the shell is the judge of its own syntax
            found = []
        if syntax.returncode:
            out.append(f"{c['id']}: not a valid shell command: {syntax.stderr.strip()[:150]}")
        elif not any(words[0] in ("cd", "pushd") for words in found):
            out += [f"{c['id']}: {why}" for words in found for why in tree.missing_targets(words)]
    tdd = item["contract"].get("tdd") or {}
    if beyond := [t for t in tdd.get("changes_tests") or [] if not scheduler.conflicts([t], item["scope"])]:
        out.append(f"changes_tests names files outside its scope: {', '.join(map(str, beyond))}")
    if tdd.get("required"):
        globs = tdd["tests"]
        covered = lambda s: any(fnmatchcase(s, g) for g in globs)
        if not scheduler.conflicts(globs, item["scope"]):
            out.append(f"TDD is required but its scope holds no test file matching {globs}")
        elif all(covered(s) or quality.is_document(s) for s in item["scope"]):
            out.append(f"TDD can never be shown: everything in its scope matches the test globs {globs}, and the tests must "
                       "fail without the rest of the change. Put the tests in a file of their own, or use "
                       '"required": false with an exception and a check')
    return out


class _Checkout:
    """One checkout for every command of a plan; committed files are put back before each."""
    def __init__(self, ctl, sha):
        self.ctl, self.sha, self.path = ctl, sha, ctl.p.state / "verify" / "preflight"

    def __enter__(self):
        drop_worktree(self.ctl.p.repo, self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        git(self.ctl.p.repo, "worktree", "add", "-q", "--detach", str(self.path), self.sha)
        return self

    def __exit__(self, *_):
        drop_worktree(self.ctl.p.repo, self.path)

    def run(self, command):
        reset(self.ctl.p.repo, self.path, self.sha)             # ignored files (build outputs) stay
        return delivery.run_acceptance(command, self.path, {"PYTHONDONTWRITEBYTECODE": "1"}, self.ctl.wrap, 900,
                                       self.ctl.p.id, stdout_only=True)


def _unavailable(checkout, items):
    """What the plan's checks need and neither the sandbox nor the repository (now or planned) provides."""
    planned = {Path(s).parts[0].removesuffix(".py") for i in items for s in i["scope"]}
    wanted = {}
    for command in (c["check"]["run"] for i in items for c in _checks(i)):
        programs, modules = _tools(command)
        for w in programs:
            wanted[w] = f"command -v {shlex.quote(w)} >/dev/null"
        for name in set(modules) - planned:
            code = f"import importlib.util, sys; sys.exit(not importlib.util.find_spec({name!r}))"
            wanted[name] = f"python3 -c {shlex.quote(code)}"
    return [name for name, probe in sorted(wanted.items()) if checkout.run(probe)[0] != 0]


def _vacuous(checkout, item):
    """A task nothing would tell apart from not having done it."""
    contract = item["contract"]
    if (contract.get("tdd") or {}).get("required") or any(c.get("tests") for c in contract["criteria"]):
        return False                                            # RED is demanded later, on the delivery itself
    return all(r["state"] == quality.PASS for c in _checks(item)
               for r in quality.judge({"criteria": [c]}, {}, checkout.run))


def problems(ctl, sha, items):
    """Everything wrong at once: whoever plans has few attempts."""
    tree = Tree(ctl.p.repo, sha, items)
    out = [f"task {i['id'].split('-', 1)[-1]}: {why}" for i in items for why in _static(tree, i)]
    if any("not a valid shell command" in why for why in out):
        return out
    with _Checkout(ctl, sha) as checkout:
        if absent := _unavailable(checkout, items):
            return [*out, f"the checks need what is not available here: {', '.join(absent)}. Use only the standard "
                          "library and the project's own test command"]
        out += [f"task {i['id'].split('-', 1)[-1]}: every check already passes before the work: they prove nothing. "
                "Give one that fails until it is done" for i in items if _vacuous(checkout, i)]
    return out
