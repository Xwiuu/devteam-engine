import json
from pathlib import Path
import pytest
from dte import identity, skills

FIELDS = ("mission", "responsibilities", "authority", "limitations", "delivery", "skills", "context")


def test_every_role_is_fully_defined_and_names_no_model_or_vendor():
    assert set(identity.ROLES) == {"CTO", "PRINCIPAL_ENGINEER", "WORKER", "DEVOPS", "QA", "SECURITY", "RELEASE",
                                   "RESEARCH_LEAD"}
    for name, role in identity.ROLES.items():
        assert all(getattr(role, f) for f in FIELDS), name
        text = identity.render(name).lower()
        for word in ("claude", "sonnet", "opus", "haiku", "gpt", "gemini", "anthropic", "openai"):
            assert word not in text, (name, word)


def test_principal_engineer_leads_workers_and_answers_for_integration():
    text = identity.render("PE")                                  # pane label resolves to the identity
    assert "PRINCIPAL_ENGINEER" in text and "worker" in text.lower() and "integrat" in text.lower()
    assert identity.render("w-T1").startswith("# Identity: WORKER")


def test_research_lead_plans_and_does_not_build():
    text = identity.render("RESEARCH_LEAD")
    assert "fewest lines" in text and "Builds nothing" in text


def make_skill(root, name, description, extra=""):
    d = root / "skills" / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {description}\n---\nBODY-SECRET-{name}\n{extra}")
    return d


def test_catalog_records_origin_version_location_without_copying_or_running(tmp_path):
    plugin = tmp_path / "plugins/cache/mk/superpowers/7.0.1"
    d = make_skill(plugin, "test-driven-development", "write tests first")
    (d / "setup.sh").write_text(f"touch {tmp_path}/ran\n")
    make_skill(tmp_path, "mine", "a user skill")
    found = skills.catalog(tmp_path)
    tdd = found["superpowers:test-driven-development"]
    assert tdd["version"] == "7.0.1" and tdd["origin"] == "mk" and tdd["path"].endswith("SKILL.md")
    assert len(tdd["sha256"]) == 64 and "BODY-SECRET" not in json.dumps(found)
    assert found["mine"]["origin"] == "user" and not (tmp_path / "ran").exists()


def test_resolution_separates_available_from_unavailable_and_loaded(tmp_path):
    make_skill(tmp_path / "plugins/cache/mk/superpowers/7.0.1", "test-driven-development", "x")
    got = skills.resolve("WORKER", skills.catalog(tmp_path), loaded=[])
    by = {s["name"]: s for s in got}
    assert by["superpowers:test-driven-development"]["status"] == "available"
    assert by["superpowers:systematic-debugging"]["status"] == "unavailable"
    got = skills.resolve("WORKER", skills.catalog(tmp_path), loaded=["superpowers:test-driven-development"])
    assert {s["name"]: s["status"] for s in got}["superpowers:test-driven-development"] == "loaded"


def test_loaded_skills_come_from_the_transcript_not_from_the_catalog(tmp_path, monkeypatch):
    from dte.claude import Claude
    monkeypatch.setenv("HOME", str(tmp_path))
    f = tmp_path / ".claude/projects/p/s1.jsonl"
    f.parent.mkdir(parents=True)
    call = {"message": {"content": [{"type": "tool_use", "name": "Skill", "input": {"skill": "a:b"}}]}}
    f.write_text("garbage\n" + json.dumps(call) + "\n" + json.dumps({"message": {"content": "Skill a:c"}}) + "\n")
    assert Claude().loaded_skills("s1") == ["a:b"]
