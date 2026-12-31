"""Lab container only. The simulated agents use no memory, so the reserve meant for real ones is lowered to keep
the scenarios independent of how busy the host is. The real reserve is covered by the unit tests."""
from dte import resources

resources.admit.__defaults__ = (resources.PER_WORKER_MIB, 256, None, 0, False)
resources.LOAD_LIMIT = 1000.0
