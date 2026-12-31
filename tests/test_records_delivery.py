"""Handoff protocol, evidence, ledger transitions and verify/land on real git."""
import json
import pytest
from dte import delivery
from dte.records import Records
from dte.store import Store, InvalidTransition
from test_core import git, make_repo, PASS


def test_a_repeated_handoff_event_is_recorded_once_with_all_fields(tmp_path):
    r = Records(tmp_path)
    one = dict(source="WORKER", target="PRINCIPAL_ENGINEER", task="T1", state="VERIFIED", candidate="a" * 40,
               evidence="evidence/T1/001.json", next_action="review")
    first = r.handoff(**one)
    assert first and r.handoff(**one) is None and Records(tmp_path).handoff(**one) is None
    assert r.handoff(**{**one, "state": "INTEGRATED"}) != first
    rows = r.handoffs("T1")
    assert len(rows) == 2 and set(rows[0]) >= {"source", "target", "task", "event_id", "state", "candidate",
                                               "evidence", "next_action", "blocking"}
    (tmp_path / "handoffs.jsonl").open("a").write('{"torn')
    assert len(r.handoffs()) == 2 and r.handoff(**{**one, "task": "T2"})


def test_evidence_is_append_only_and_idempotent(tmp_path):
    r = Records(tmp_path)
    a = r.evidence("T1", "verification", {"sha": "1"})
    assert r.evidence("T1", "verification", {"sha": "1"}) == a
    b = r.evidence("T1", "review", {"decision": "ACCEPTED"})
    assert a != b and json.loads((tmp_path / a).read_text())["kind"] == "verification"


def test_invalid_state_transitions_are_refused(tmp_path):
    s = Store(tmp_path); s.add("T1", "p", [], ["a"], "d", priority=2, mission="m", sprint="s1")
    t = s.load()["tasks"]["T1"]
    assert (t["priority"], t["mission"], t["sprint"], t["review"]) == (2, "m", "s1", "")
    for bad in ({"task": "DONE"}, {"delivery": "INTEGRATED"}, {"review": "ACCEPTED"}):
        with pytest.raises(InvalidTransition):
            s.update("T1", **bad)
    s.update("T1", task="RUNNING"); s.update("T1", delivery="SUBMITTED"); s.update("T1", delivery="VERIFIED", review="PENDING")
    with pytest.raises(InvalidTransition):
        s.update("T1", delivery="INTEGRATED")                       # not accepted by a review
    s.update("T1", review="ACCEPTED"); s.update("T1", delivery="INTEGRATED"); s.update("T1", task="DONE")
    for bad in ({"task": "RUNNING"}, {"delivery": "NONE"}):
        with pytest.raises(InvalidTransition):
            s.update("T1", **bad)


@pytest.fixture
def two(tmp_path):
    repo = make_repo(tmp_path / "r"); base = git(repo, "rev-parse", "HEAD"); out = {}
    for tid, name in (("T1", "one.txt"), ("T2", "two.txt")):
        tree = tmp_path / tid
        git(repo, "worktree", "add", "-q", str(tree), "-b", f"dte/{tid}")
        (tree / name).write_text(tid); git(tree, "add", "-A"); git(tree, "commit", "-qm", tid)
        crit = tmp_path / f"c-{tid}"
        digest = delivery.freeze_criteria(crit, f"test -f {name} && {PASS}", [])
        out[tid] = dict(tree=tree, sha=git(tree, "rev-parse", "HEAD"), crit=crit, digest=digest, name=name)
    return dict(repo=repo, base=base, verify=tmp_path / "v", **out)


def check(d, tid, head, **kw):
    t = d[tid]
    return delivery.verify(d["repo"], t["tree"], f"dte/{tid}", t["sha"], [t["name"]], t["crit"], t["digest"],
                           d["verify"], head, **kw)


def land(d, tid, head, reviewed, verified_head, **kw):
    t = d[tid]
    return delivery.land(d["repo"], t["tree"], f"dte/{tid}", t["sha"], [t["name"]], t["crit"], t["digest"],
                         d["verify"], head, reviewed, verified_head, **kw)


def test_verification_does_not_merge_and_landing_takes_the_reviewed_sha(two):
    candidate, proof = check(two, "T1", two["base"])
    assert git(two["repo"], "rev-parse", "HEAD") == two["base"] and proof["sha"] == candidate
    merged, proof = land(two, "T1", two["base"], candidate, two["base"])
    assert merged == candidate == git(two["repo"], "rev-parse", "HEAD")


def test_moved_base_lands_the_same_patch_and_reruns_integrated_criteria(two):
    c2, _ = check(two, "T2", two["base"])
    c1, _ = check(two, "T1", two["base"])
    head, _ = land(two, "T1", two["base"], c1, two["base"])
    merged, proof = land(two, "T2", head, c2, two["base"],
                         regressions=[("T1", two["T1"]["crit"], two["T1"]["digest"])])
    assert merged != c2 and proof["regressions"] == ["T1"] and (two["repo"] / "one.txt").exists()


def test_regression_of_an_integrated_task_refuses_the_candidate(two, tmp_path):
    broken = tmp_path / "broken"
    digest = delivery.freeze_criteria(broken, "false", [])
    c1, _ = check(two, "T1", two["base"])
    with pytest.raises(delivery.Refused, match="regression.*T9"):
        land(two, "T1", two["base"], c1, two["base"], regressions=[("T9", broken, digest)])
    assert git(two["repo"], "rev-parse", "HEAD") == two["base"]


def test_a_patch_that_changes_on_rebase_needs_a_new_review(two):
    c1, _ = check(two, "T1", two["base"])
    (two["repo"] / "one.txt").write_text("T1")                       # part of the change got in by another road
    git(two["repo"], "add", "-A"); git(two["repo"], "commit", "-qm", "moved")
    head = git(two["repo"], "rev-parse", "HEAD")
    with pytest.raises(delivery.Changed, match="not the reviewed"):
        land(two, "T1", head, c1, two["base"])
    assert git(two["repo"], "rev-parse", "HEAD") == head


def test_a_branch_changed_after_review_is_not_landed(two):
    c1, _ = check(two, "T1", two["base"])
    tree = two["T1"]["tree"]; git(tree, "commit", "-q", "--allow-empty", "-m", "sneaky")
    with pytest.raises(delivery.Changed, match="tip"):
        land(two, "T1", two["base"], c1, two["base"])


def test_events_handoffs_and_evidence_are_on_disk_when_the_call_returns(tmp_path, monkeypatch):
    """A power cut once left them empty while the ledger already said DONE."""
    from dte import store as module
    from dte.records import Records
    synced = []
    real = module.os.fsync
    monkeypatch.setattr(module.os, "fsync", lambda fd: (synced.append(module.os.readlink(f"/proc/self/fd/{fd}")), real(fd)))
    module.Store(tmp_path).event("T1", "started")
    records = Records(tmp_path)
    ref = records.evidence("T1", "k", {"a": 1})
    records.handoff("A", "B", "T1", "DONE")
    names = " ".join(synced)
    assert "events.jsonl" in names and "handoffs.jsonl" in names and ref.rsplit("/", 1)[1] in names
    assert records.intact(ref)
