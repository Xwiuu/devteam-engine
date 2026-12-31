"""`DTE_SHARD=i/n` runs every n-th test of what was collected: tests/run.sh splits the slow files with it."""
import os


def pytest_collection_modifyitems(config, items):
    if shard := os.environ.get("DTE_SHARD"):
        index, count = map(int, shard.split("/"))
        items[:] = items[index::count]
