"""Metadata-only benchmark: temporary SQLite, no model calls or media downloads."""
import argparse
import json
import platform
from pathlib import Path
import statistics
import sys
import tempfile
import time
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from batch_store import BatchStore


def benchmark(items=1000, rounds=5):
    records = []
    for _ in range(rounds):
        with tempfile.TemporaryDirectory(prefix="lgypainter-bench-") as directory:
            store = BatchStore(str(Path(directory) / "tasks.sqlite3"))
            store.initialize()
            prompts = [{"prompt": f"benchmark scene {i}"} for i in range(items)]
            tracemalloc.start()
            started = time.perf_counter()
            batch = store.create_batch("prompt_batch", "benchmark", "gpt-image-2",
                "1024x1024", directory, prompts)
            created = time.perf_counter()
            store.get_batch_page(batch, page=1, page_size=24)
            paged = time.perf_counter()
            store.usage_statistics()
            finished = time.perf_counter()
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            records.append({"create_ms": (created-started)*1000,
                "page_24_ms": (paged-created)*1000, "stats_ms": (finished-paged)*1000,
                "python_peak_kib": peak/1024})
    return {"platform": platform.platform(), "machine": platform.machine(),
        "python": platform.python_version(), "items": items, "rounds": rounds,
        "median": {key: round(statistics.median(row[key] for row in records), 3) for key in records[0]},
        "scope": "metadata only; excludes WebView, RSS, network and generated media"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--items", type=int, default=1000, choices=range(1, 1001), metavar="1..1000")
    parser.add_argument("--rounds", type=int, default=5, choices=range(1, 11), metavar="1..10")
    args = parser.parse_args()
    print(json.dumps(benchmark(args.items, args.rounds), ensure_ascii=False, indent=2))
