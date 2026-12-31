"""Which skills exist on this host and which a role should use. Reads SKILL.md frontmatter; runs nothing and
copies no skill body."""
import hashlib, re
from pathlib import Path
from . import identity


def _entry(path, origin, version):
    raw = path.read_bytes()
    head = re.match(r"---\n(.*?)\n---", raw.decode(errors="replace"), re.S)
    found = head and re.search(r"^description:\s*(.+)$", head.group(1), re.M)
    return {"origin": origin, "version": version, "path": str(path), "sha256": hashlib.sha256(raw).hexdigest(),
            "description": found.group(1).strip().strip('"')[:160] if found else ""}


def catalog(claude_dir=None):
    root = Path(claude_dir or Path.home() / ".claude")
    out = {}
    for path in sorted(root.glob("plugins/cache/*/*/*/skills/*/SKILL.md")):
        origin, plugin, version = path.relative_to(root / "plugins/cache").parts[:3]
        out[f"{plugin}:{path.parent.name}"] = _entry(path, origin, version)
    for path in sorted(root.glob("skills/*/SKILL.md")):
        out[path.parent.name] = _entry(path, "user", "unversioned")
    return out


def resolve(unit, found, loaded=()):
    """Skills of the role: loaded (seen in use), available (installed) or unavailable."""
    out = []
    for name in identity.ROLES[identity.canonical(unit)].skills:
        status = "loaded" if name in loaded else "available" if name in found else "unavailable"
        out.append({"name": name, "status": status, **found.get(name, {})})
    return out
