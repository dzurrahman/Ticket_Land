import concurrent.futures
import os
import sys
import threading
import time

sys.path.insert(0, "/opt/ticketland-exp/scripts")
import requests
from harness import (
    BASE_URL, CACHE_FILE, save_result, reset_db, write_env, summarize,
)


def run_once(cache_on, n_workers, duration_s, rep):
    write_env({
        "HOLD_MODE": "reservation", "EMAIL_MODE": "sync", "EMAIL_DELAY_MS": "0",
        "CATALOG_CACHE": "1" if cache_on else "0", "CATALOG_TTL": "60",
        "CATALOG_CACHE_FILE": CACHE_FILE,
    })
    if os.path.exists(CACHE_FILE):
        os.remove(CACHE_FILE)

    barrier = threading.Barrier(n_workers)
    results = []
    lock = threading.Lock()
    start_measure = [None]

    def worker(idx):
        s = requests.Session()
        local = []
        barrier.wait(timeout=60)
        deadline = time.time() + duration_s
        while time.time() < deadline:
            t0 = time.perf_counter()
            try:
                r = s.get(BASE_URL + "/api/events", timeout=30)
                elapsed = time.perf_counter() - t0
                local.append((elapsed, r.status_code, r.headers.get("X-Catalog-Cache", "")))
            except Exception:
                elapsed = time.perf_counter() - t0
                local.append((elapsed, 0, "ERROR"))
        s.close()
        with lock:
            results.extend(local)

    t0 = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as ex:
        list(ex.map(worker, range(n_workers)))
    wall = time.perf_counter() - t0

    total = len(results)
    ok = sum(1 for r in results if r[1] == 200)
    errors = sum(1 for r in results if r[1] != 200)
    hits = sum(1 for r in results if r[2] == "HIT")
    misses = sum(1 for r in results if r[2] == "MISS")
    return {
        "cache_on": bool(cache_on),
        "workers": n_workers,
        "duration_s": duration_s,
        "rep": rep,
        "total_requests": total,
        "ok": ok,
        "errors": errors,
        "hits": hits,
        "misses": misses,
        "hit_rate": round(hits / total, 4) if total else 0,
        "throughput_rps": round(total / wall, 2) if wall > 0 else 0,
        "wall_s": round(wall, 3),
        "latency": summarize([r[0] for r in results]),
    }


def main():
    reset_db(stock=200)
    n_workers = 24
    duration_s = 10
    reps = 3
    all_results = []
    for cache_on in [False, True]:
        for rep in range(1, reps + 1):
            print("E3 cache=%s workers=%d duration=%ds rep=%d" % (cache_on, n_workers, duration_s, rep), flush=True)
            res = run_once(cache_on, n_workers, duration_s, rep)
            all_results.append(res)
            print("  rps=%.1f p50=%.1fms p95=%.1fms p99=%.1fms hits=%d misses=%d errors=%d" % (
                res["throughput_rps"], res["latency"].get("p50_ms", -1), res["latency"].get("p95_ms", -1),
                res["latency"].get("p99_ms", -1), res["hits"], res["misses"], res["errors"]
            ), flush=True)
            save_result("e3_cache.json", all_results)


if __name__ == "__main__":
    main()
