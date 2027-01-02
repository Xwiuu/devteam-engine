"""Delivery integrity: what gets merged is the exact commit that passed criteria the worker cannot edit."""
import hashlib, json, os, platform, re, shutil, signal, stat, subprocess, sys, tempfile
import xml.etree.ElementTree as xml
from fnmatch import fnmatch
from pathlib import Path
from fnmatch import fnmatchcase
from . import procs, quality
from .gitio import git, pinned, reset, drop_worktree, GitError


class Refused(Exception):
    """With the gate results reached so far and the defects the worker has to fix."""
    def __init__(self, message, defects=(), gates=None):
        super().__init__(message)
        self.defects, self.gates = list(defects), gates


class Changed(Refused): pass
class Blocked(Refused):
    """The integration side is not ready (operator moved the branch): not the worker's fault."""


def _digest(criteria, skip=()):
    h = hashlib.sha256()
    for f in sorted(f for f in criteria.iterdir() if f.name not in skip):
        h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


REPORT_LIMIT = 4 * 1024 * 1024


def read_report(path, min_tests):
    """Test evidence from a JUnit XML report. It was produced next to candidate code, so it is read as hostile
    input, and it proves only that a runner claimed these counts: code under test can forge it."""
    try:
        if not stat.S_ISREG(path.lstat().st_mode):          # a fifo or link would block or redirect the read
            raise OSError
        raw = path.read_bytes() if path.stat().st_size <= REPORT_LIMIT else b""
    except OSError:
        raise Refused("no test report: exit 0 alone is not evidence (write JUnit XML to $DTE_REPORT)") from None
    try:
        if not raw or b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
            raise ValueError
        root = xml.fromstring(raw)
        suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
        total = {k: sum(int(s.get(k, 0)) for s in suites) for k in ("tests", "failures", "errors", "skipped")}
    except (xml.ParseError, ValueError):
        raise Refused("unreadable test report") from None
    if total["failures"] or total["errors"]:
        raise Refused(f"test report has {total['failures']} failure(s) and {total['errors']} error(s)")
    ran = total["tests"] - total["skipped"]
    if ran < min_tests:
        raise Refused(f"test report shows {ran} tests executed, at least {min_tests} required")
    return {"tests": ran, "skipped": total["skipped"], "report_sha256": hashlib.sha256(raw).hexdigest()}


def freeze_criteria(criteria, command, files, min_tests=1, contract=None):
    criteria.mkdir(parents=True)
    for f in files:
        shutil.copyfile(f, criteria / Path(f).name)
    (criteria / "criteria.json").write_text(json.dumps({"command": command, "min_tests": max(1, min_tests)}))
    if contract:
        (criteria / "contract.json").write_text(json.dumps(contract, indent=1, ensure_ascii=False))
    return _digest(criteria)


def clean(repo, tree, wrap=None):
    return not git(tree, "status", "--porcelain", "--ignore-submodules=all", env=pinned(repo, tree), wrap=wrap)


def snapshot_work(repo, tree, label, wrap=None):
    """Commit the worktree as it is (untracked included) under refs/dte/, using a throwaway index."""
    with tempfile.TemporaryDirectory() as tmp:
        env = {**pinned(repo, tree), "GIT_INDEX_FILE": os.path.join(tmp, "index"), "GIT_AUTHOR_NAME": "dte",
               "GIT_AUTHOR_EMAIL": "dte@localhost"}
        inside = lambda *a: git(tree, *a, env=env, wrap=wrap and (lambda argv, rw: wrap(argv, [*rw, tmp])))
        inside("read-tree", "HEAD")
        inside("add", "-A")
        commit = inside("commit-tree", inside("write-tree"), "-p", "HEAD", "-m", f"snapshot {label}")
    if bring := getattr(wrap, "bring", None):          # a sandbox writes its objects in its own store
        bring(Path(tree).name, commit)
    ref = f"refs/dte/snapshots/{label}"
    git(repo, "update-ref", ref, commit)
    return ref


def contract_of(criteria):
    try:
        return json.loads((criteria / "contract.json").read_text())
    except FileNotFoundError:
        return None


def run_acceptance(command, cwd, env, wrap, timeout, owner, writable=(), stdout_only=False):
    """Output goes to a file (a background child cannot hold us on a pipe) and nothing outlives the check."""
    mark = {"DTE_OWNER": owner, "DTE_UNIT": "verify"} if owner else {}
    with tempfile.TemporaryFile(mode="w+", errors="replace") as out:
        child = subprocess.Popen(wrap(["sh", "-c", command], [cwd, *writable]), cwd=cwd, stdout=out,
                                 stderr=subprocess.DEVNULL if stdout_only else out,
                                 stdin=subprocess.DEVNULL, start_new_session=True, env={**os.environ, **env, **mark})
        try:
            code = child.wait(timeout)
        except subprocess.TimeoutExpired:
            code = None
        finally:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
            if owner:
                procs.terminate(procs.snapshot().unit(owner, "verify"), grace=1)
        out.seek(0)
        return code, quality.redact(out.read())[-4000:]     # before the cut: half a credential is not recognised


def _patch(repo, base, tip):
    """The change itself, without blob ids and line numbers: equal patches review the same."""
    text = git(repo, "diff", "--no-renames", "--full-index", "--binary", base, tip)
    return [re.sub(r"^@@ .*", "@@", line) for line in text.split("\n") if not line.startswith("index ")]


def _admit(repo, tree, branch, sha, scope, criteria, digest, head, wrap):
    """Everything that must hold before candidate code is run."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
        raise Refused("handoff does not name a full commit sha")
    if git(repo, "rev-parse", "HEAD") != head:
        raise Blocked("integration branch moved outside the controller (run `dte sync` after checking it)")
    if git(repo, "rev-parse", "--verify", f"refs/heads/{branch}") != sha:
        raise Refused(f"commit is not the tip of {branch}")
    if not clean(repo, tree, wrap):
        raise Refused("uncommitted files in the worktree")
    changed = [n for n in git(repo, "diff", "--no-renames", "--name-only", "-z", f"{head}...{sha}").split("\0") if n]
    if not changed:
        raise Refused("no new commit to integrate")
    if outside := [p for p in changed if not any(fnmatch(p, s) for s in scope)]:
        raise Refused(f"outside scope: {' '.join(outside)}")
    # commit by commit: a credential removed by a later commit is still published with the history
    if exposed := quality.leaks(git(repo, "log", "-p", "-m", "--format=", "--no-renames", "--unified=0", "--text", f"{head}..{sha}")):
        raise Refused(f"something that looks like a credential was committed in {', '.join(exposed)}: take it out of the commits "
                      "themselves (amend), not only in a new one; a test can build a fake one from parts")
    if not criteria.is_dir() or _digest(criteria) != digest:
        raise Refused("acceptance criteria changed since the task was admitted")


def environment(wrap):
    """What a cached result also depends on: interpreter, kernel, PATH, installed packages (directory times),
    and whether the check was confined. Changes it cannot see (a service, a file elsewhere) are not detected."""
    places = os.environ.get("PATH", "").split(os.pathsep) + [p for p in sys.path if p.endswith("-packages")]
    times = []
    for place in places:
        try:
            times.append(f"{place}:{os.stat(place).st_mtime_ns}")
        except OSError:
            times.append(place)
    policy = {k: v for k, v in (getattr(wrap, "policy", None) or {}).items() if k != "trusted" and not k.startswith("api_")}
    seen = [sys.version, platform.release(), type(wrap).__name__, json.dumps(policy, sort_keys=True), *times, *getattr(wrap, "installed", lambda: [])()]
    return hashlib.sha256("\0".join(seen).encode()).hexdigest()


CACHE_ENTRIES = 300


def _sum(key, value):
    return hashlib.sha256(json.dumps([key, value], sort_keys=True).encode()).hexdigest()


def recall(cache, key):
    """A copy of what was kept under `key`, or None: an entry that is not exactly as it was written proves nothing."""
    entry = (cache or {}).get(key)
    if isinstance(entry, dict) and entry.get("sha256") == _sum(key, entry.get("value")):
        return json.loads(json.dumps(entry["value"]))
    return None


def remember(cache, key, value):
    if cache is not None:
        cache.pop(key, None)
        cache[key] = {"value": value, "sha256": _sum(key, value)}
        for old in list(cache)[:-CACHE_ENTRIES]:
            del cache[old]


def suite_key(candidate, command, files, wrap):
    """Everything a run of the project's tests depends on: the commit, the command, the frozen files and the environment."""
    held = [[f.name, hashlib.sha256(f.read_bytes()).hexdigest()] for f in sorted(files)]
    return f"suite {candidate} {hashlib.sha256(json.dumps([command, held]).encode()).hexdigest()} {environment(wrap)}"


def accept(checkout, criteria, candidate, wrap, timeout, owner, cache=None, restore=lambda: None, suites=None, untouched=None):
    """Run the frozen criteria, unless this exact commit already passed these exact criteria in this environment."""
    key = f"{candidate} {_digest(criteria)} {environment(wrap)}" if cache is not None else ""
    if (kept := recall(cache, key)) is not None:
        return kept
    evidence = _run_criteria(checkout, criteria, candidate, wrap, timeout, owner, restore, suites, cache, untouched)
    remember(cache, key, evidence)
    return dict(evidence)


def _run_command(checkout, criteria, wrap, timeout, owner, given=None):
    """The frozen command once: (exit code, output, report bytes, counts or why the report is refused).
    `given`: the directory it is told about, when that is not the task's own."""
    frozen = json.loads((criteria / "criteria.json").read_text())
    with tempfile.TemporaryDirectory(prefix="dte-report-") as out:               # fresh: nothing to pre-plant
        report = Path(out) / "report.xml"
        env = {"DTE_CRITERIA": str(given or criteria), "DTE_REPORT": str(report), "PYTHONDONTWRITEBYTECODE": "1"}
        code, output = run_acceptance(frozen["command"], checkout, env, wrap, timeout, owner, [out])
        try:
            counts, raw = read_report(report, frozen.get("min_tests", 1)), report.read_bytes()
        except Refused as e:
            counts, raw = e, b""
            try:
                if stat.S_ISREG(report.lstat().st_mode) and report.stat().st_size <= REPORT_LIMIT:
                    raw = report.read_bytes()
            except OSError:
                pass
        return code, output, raw, counts


def count_tests(p, sha, profile, wrap, timeout=900):
    """(exit code, tests executed) of the project's own test command on a fresh checkout of `sha`; no report counts none."""
    checkout = p.state / "verify" / "count"
    drop_worktree(p.repo, checkout)
    checkout.parent.mkdir(parents=True, exist_ok=True)
    git(p.repo, "worktree", "add", "-q", "--detach", str(checkout), sha)
    try:
        with tempfile.TemporaryDirectory(prefix="dte-report-") as out:
            report = Path(out) / "report.xml"
            env = {"DTE_CRITERIA": str(Path(__file__).parent), "DTE_REPORT": str(report), "PYTHONDONTWRITEBYTECODE": "1"}
            code, _ = run_acceptance(profile["test"], checkout, env, wrap, timeout, p.id, [out])
            try:
                return code, read_report(report, 0)["tests"]
            except Refused:
                return code, 0
    finally:
        drop_worktree(p.repo, checkout)


def _listed(raw):
    try:
        return quality.cases(raw) if raw and b"<!DOCTYPE" not in raw and b"<!ENTITY" not in raw else {}
    except xml.ParseError:
        return {}


def _checker(checkout, criteria, wrap, timeout, owner):
    env = {"DTE_CRITERIA": str(criteria), "PYTHONDONTWRITEBYTECODE": "1"}       # no report path: nothing to write
    return lambda command: run_acceptance(command, checkout, env, wrap, timeout, owner, stdout_only=True)


def _run_suite(checkout, criteria, wrap, timeout, owner, suites, candidate="", cache=None, untouched=None):
    """The frozen command, once per verification: every task of a project freezes the same one, and an integration checks
    all of them again. `suites` lives as long as one checkout of one commit, so what the run built is there for the
    checks that follow. Only a run that passed is shared, and never one that could tell one task's contract from another's.
    `cache` outlives the checkout: it keeps a run that began in a clean checkout and left the commit's files as they were (`untouched`),
    under everything it depends on. Its build is gone, so the caller does not believe a failed check without a real run."""
    frozen = json.loads((criteria / "criteria.json").read_text())
    command, own = frozen["command"], ("criteria.json", "contract.json")
    files = [f for f in criteria.iterdir() if f.name not in own]
    named = re.sub(r'DTE_CRITERIA\}?"?/(%s)(?![\w.])' % "|".join([re.escape(f.name) for f in files] or ["(?!)"]), "", command)
    reads = re.compile(rb"contract|criteria\.json|DTE_CRITERIA")          # the directory itself, or a pattern, may reach them too
    shared = suites is not None and not any(reads.search(x) for x in (named.encode(), *(f.read_bytes() for f in files)))
    key = (command, _digest(criteria, own))
    if shared and key in suites and suites[key][1]["tests"] >= frozen.get("min_tests", 1):
        cases, counts = suites[key]
        return 0, "", dict(cases), dict(counts), ""
    lasting = suite_key(candidate, command, files, wrap) if shared and cache is not None and untouched else ""
    if lasting and (kept := recall(cache, lasting)) and kept[1]["tests"] >= frozen.get("min_tests", 1):
        return 0, "", *kept, lasting
    clean_start = bool(lasting) and untouched(True)
    if shared:      # code of the repository may look for the contract too: it gets the frozen files alone, in a place that names no task
        with tempfile.TemporaryDirectory(prefix=".suite-", dir=criteria.parent) as given:       # there: read-only in the sandbox
            for f in files:
                shutil.copyfile(f, Path(given) / f.name)
            code, output, raw, counts = _run_command(checkout, criteria, wrap, timeout, owner, given)
    else:
        code, output, raw, counts = _run_command(checkout, criteria, wrap, timeout, owner)
    if shared and code == 0 and not isinstance(counts, Refused):
        suites[key] = (_listed(raw), counts)
        if clean_start and untouched(False):
            remember(cache, lasting, [_listed(raw), counts])
    return code, output, _listed(raw), counts, ""


def _run_criteria(checkout, criteria, candidate, wrap, timeout, owner, restore, suites=None, cache=None, untouched=None):
    """`restore` puts the committed files back: what ran before may have rewritten them."""
    contract, results = contract_of(criteria), []
    for kept in (cache, None):
        restore()
        code, output, listed, counts, earlier = _run_suite(checkout, criteria, wrap, timeout, owner, suites, candidate, kept, untouched)
        if contract:
            restore()
            results = quality.judge(contract, listed, _checker(checkout, criteria, wrap, timeout, owner))
        if not earlier or not quality.criterion_defects(results):       # a check may need what the suite builds: then it really runs
            break
        cache.pop(earlier, None)                    # and what that run says is what counts from now on
    defects = quality.criterion_defects(results)
    command = json.loads((criteria / "criteria.json").read_text())["command"]
    problem = ("acceptance timed out" if code is None else f"acceptance failed ({code}): {output[-300:]}" if code
               else str(counts) if isinstance(counts, Refused) else "")
    if problem:
        failed = [n for n, ok in listed.items() if not ok and "." not in n]
        if failed:
            problem += f" [failing tests: {', '.join(failed)[:300]}]"
        defects.insert(0, quality.defect("acceptance", problem, "blocker", command))
    elif defects:
        problem = "criteria not met: " + ", ".join(d["criterion"] for d in defects)
    if problem:
        raise Refused(f"{problem}\n{quality.render(defects)}", defects, {
            "ACCEPTANCE": quality.gate(quality.FAIL, candidate, commands=[command], defects=defects),
            "QA": quality.qa(results, candidate)})
    return {**counts, "sha": candidate, **({"criteria": results} if results else {})}


def _tdd(repo, checkout, head, candidate, criteria, wrap, timeout, owner):
    """TDD gate of a candidate already checked out. RED: the delivered tests, without the rest of the change, must
    fail. An existing test that was changed or removed must, as it was, still pass on the candidate."""
    contract = contract_of(criteria)
    if contract is None:
        return quality.gate(quality.NOT_APPLICABLE, candidate, limits=["the task has no specification contract"])
    tdd = contract.get("tdd") or {}
    globs, allowed = tdd.get("tests", []), tdd.get("changes_tests", [])
    matching = lambda name, patterns: any(fnmatchcase(name, g) for g in patterns)
    listed = git(repo, "diff", "--no-renames", "--name-status", "-z", head, candidate).split("\0")
    changed = list(zip(listed[::2], listed[1::2]))
    delivered = [n for s, n in changed if s != "D" and matching(n, globs)]
    existing = [n for s, n in changed if s in ("M", "D") and matching(n, [*globs, *tdd.get("guard", [])])]
    before = [n for n in existing if not matching(n, allowed)]
    command = json.loads((criteria / "criteria.json").read_text())["command"]
    named = [n for c in contract["criteria"] for n in c.get("tests", [])]

    def passes():
        code, _, raw, counts = _run_command(checkout, criteria, wrap, timeout, owner)
        found = _listed(raw)
        return code == 0 and not isinstance(counts, Refused) and all(found.get(n) for n in named), raw

    def fail(why, evidence):
        d = [quality.defect("tdd", why, "blocker", command, scope=", ".join(globs) or "the tests")]
        raise Refused(f"{why}\n{quality.render(d)}", d,
                      {"TDD": quality.gate(quality.FAIL, candidate, commands=[command], evidence=evidence, defects=d)})

    proven, limits = [], []
    try:
        if before:
            reset(repo, checkout, candidate)
            git(checkout, "checkout", "-q", head, "--", *before, env=pinned(repo, checkout))
            if not passes()[0]:
                fail(f"existing tests, as they were, fail on the candidate (weakened or broken): {', '.join(before)}",
                     "old tests on new code")
            proven.append(f"unchanged behaviour of {', '.join(before)}")
            reset(repo, checkout, candidate, ignored=True)
        if tdd.get("required"):
            if not delivered:
                fail(f"TDD is required and no test file matching {globs} was delivered", "no test in the diff")
            reset(repo, checkout, head)
            git(checkout, "checkout", "-q", candidate, "--", *delivered, env=pinned(repo, checkout))
            green, raw = passes()
            if green:
                fail(f"the delivered tests pass without the implementation: {', '.join(delivered)} detect nothing",
                     "RED not observed")
            by_assertion = quality.asserted(raw)
            proven += ["RED: delivered tests fail on the base" + (f", by assertion: {', '.join(by_assertion)[:300]}" if by_assertion
                                                                 else ""), "GREEN: the candidate passes"]
            if not by_assertion:
                limits.append("RED is only the absence of the new code (import or build error), not a behaviour assertion")
    finally:
        # always: whatever ran in the checkout may have replaced its .git. What the suite built stays if nothing ran here
        reset(repo, checkout, candidate, ignored=bool(before or tdd.get("required")))
    if purposely := [n for n in existing if n not in before]:
        limits.append(f"expectations of existing tests were changed as the plan allows: {', '.join(purposely)}: read them")
    if not tdd.get("required"):
        why = tdd.get("exception") or "the contract does not require TDD"
        limits.append(f"TDD not required: {why}")
    return quality.gate(quality.PASS if proven else quality.NOT_APPLICABLE, candidate, commands=[command],
                        evidence="; ".join(proven), limits=limits)


def verify(repo, tree, branch, sha, scope, criteria, digest, verify, head, wrap=lambda argv, rw: argv, timeout=900,
           owner=None, start=None, regressions=(), cache=None):
    """Run the frozen criteria on the candidate (rebased onto `head`) without merging it.
    Returns (candidate sha, evidence, with one result per gate). `head` is where the controller left the branch."""
    gates, stage, candidate = quality.empty(sha or ""), "SCOPE", sha or ""
    created = False
    try:
        _admit(repo, tree, branch, sha, scope, criteria, digest, head, wrap)
        start = start or sha
        drop_worktree(repo, verify)
        git(repo, "worktree", "add", "--detach", str(verify), start)
        created = True
        if git(repo, "merge-base", "--is-ancestor", head, start, check=False).returncode:
            if git(verify, "rebase", head, check=False).returncode:
                raise Refused("rebase conflict with the integration branch")
        candidate = git(verify, "rev-parse", "HEAD")
        gates = quality.empty(candidate)
        gates["SCOPE"] = quality.gate(quality.PASS, candidate, commands=["git diff --name-only"],
                                      evidence=f"changed files within {' '.join(scope)}")
        def restore():                     # ignored files (build outputs) stay; everything else is the commit
            reset(repo, verify, candidate)
        def untouched(everything):         # `everything`: nor is there any file that the commit does not have
            seen = ("--ignored", "--untracked-files=all") if everything else ("--untracked-files=no",)
            return not git(verify, "status", "--porcelain", "--ignore-submodules=all", *seen, env=pinned(repo, verify))
        stage, suites = "ACCEPTANCE", {}
        evidence = accept(verify, criteria, candidate, wrap, timeout, owner, cache, restore, suites, untouched)
        command = json.loads((criteria / "criteria.json").read_text())["command"]
        results = evidence.get("criteria", [])
        gates["ACCEPTANCE"] = quality.gate(quality.PASS, candidate, commands=[command],
                                           evidence=f"{evidence['tests']} test(s), report {evidence['report_sha256']}",
                                           limits=[] if results else [quality.FORGEABLE])
        gates["QA"] = quality.qa(results, candidate)
        stage = "TDD"
        key = f"tdd {head} {candidate} {digest} {environment(wrap)}"       # the same change on the same base
        if (kept := recall(cache, key)) is None:
            kept = _tdd(repo, verify, head, candidate, criteria, wrap, timeout, owner)
            if kept["state"] == quality.PASS:               # it ran, and cleaned the build that the shared run had left
                suites.clear()
        gates["TDD"] = kept
        remember(cache, key, gates["TDD"])
        stage = "REGRESSION"
        for tid, other, frozen_digest in regressions:
            if not other.is_dir() or _digest(other) != frozen_digest:
                raise Refused(f"regression check of {tid}: its criteria changed")
            try:
                accept(verify, other, candidate, wrap, timeout, owner, cache, restore, suites, untouched)
            except Refused as e:
                raise Refused(f"regression of integrated task {tid}: {e}", e.defects) from None
        if regressions:
            evidence["regressions"] = [r[0] for r in regressions]
            gates["REGRESSION"] = quality.gate(quality.PASS, candidate, evidence=" ".join(evidence["regressions"]))
        else:
            gates["REGRESSION"] = quality.gate(quality.NOT_APPLICABLE, candidate,
                                               limits=["no integrated task to re-check at this point"])
        if git(repo, "rev-parse", "HEAD") != head:
            raise Refused("acceptance moved a branch")
        return candidate, {**evidence, "gates": gates}
    except Blocked:
        raise
    except (Refused, GitError) as e:
        if isinstance(e, GitError) and not created:
            raise
        reached = getattr(e, "gates", None) or {
            stage: quality.gate(quality.FAIL, candidate, defects=[quality.defect(stage.lower(), str(e), "blocker", "")])}
        defects = getattr(e, "defects", None) or [d for g in reached.values() for d in g["defects"]]
        raise Refused(str(e), defects, {**gates, **reached}) from None
    finally:
        if created:
            drop_worktree(repo, verify)


def merge(repo, candidate):
    if git(repo, "merge", "--ff-only", candidate, check=False).returncode:
        raise Blocked("fast-forward refused: check the operator's checkout")
    os.sync()                                           # git never flushes the files it checks out


def land(repo, tree, branch, sha, scope, criteria, digest, verify_dir, head, reviewed, verified_head,
         wrap=lambda argv, rw: argv, timeout=900, owner=None, regressions=(), merging=lambda candidate, evidence: None,
         cache=None):
    """Integrate a reviewed candidate. Raises Changed when what would be merged is not what was reviewed."""
    if git(repo, "rev-parse", "--verify", f"refs/heads/{branch}") != sha:
        raise Changed(f"commit is no longer the tip of {branch}")
    candidate, evidence = verify(repo, tree, branch, sha, scope, criteria, digest, verify_dir, head, wrap, timeout,
                                 owner, start=reviewed, regressions=regressions, cache=cache)
    if candidate != reviewed and _patch(repo, head, candidate) != _patch(repo, verified_head, reviewed):
        raise Changed("the patch is not the reviewed one after rebasing")
    merging(candidate, evidence)                        # written down before the merge: a crash is recoverable
    merge(repo, candidate)
    return candidate, evidence


def integrate(repo, tree, branch, sha, scope, criteria, digest, verify_dir, head, wrap=lambda argv, rw: argv,
              timeout=900, verified=lambda candidate, evidence: None, owner=None):
    """verify + merge in one step (no review in between); the controller does not use it."""
    candidate, evidence = verify(repo, tree, branch, sha, scope, criteria, digest, verify_dir, head, wrap, timeout, owner)
    verified(candidate, evidence)
    merge(repo, candidate)
    return candidate
