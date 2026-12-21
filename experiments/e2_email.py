import concurrent.futures
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, "/opt/ticketland-exp/scripts")
import requests
from harness import (
    APP_DIR, PHP_BIN, RESULTS_DIR, BASE_URL, save_result, reset_db, write_env,
    get_csrf, start_checkout, pay_checkout, summarize, sql_scalar, sql_rows, mysql_exec, MYSQL_DB,
)


def run_once(mode, n_users, delay_ms, rep):
    write_env({"HOLD_MODE": "reservation", "EMAIL_MODE": mode, "EMAIL_DELAY_MS": str(delay_ms), "CATALOG_CACHE": "0"})
    reset_db(stock=200)

    sessions = []
    csrfs = []
    tokens = []
    prep_times = []
    for i in range(n_users):
        s = requests.Session()
        csrf = get_csrf(s)
        elapsed, status, body = start_checkout(s, csrf, qty=1)
        if not body.get("ok"):
            raise RuntimeError("prep hold failed: %s" % body.get("message"))
        sessions.append(s)
        csrfs.append(csrf)
        tokens.append(body["checkout_token"])
        prep_times.append(elapsed)

    worker = None
    if mode == "outbox":
        log_path = os.path.join(RESULTS_DIR, "e2_worker_rep%d.log" % rep)
        worker = subprocess.Popen(
            [PHP_BIN, os.path.join(APP_DIR, "tools/outbox_worker.php")],
            cwd=APP_DIR,
            stdout=open(log_path, "w"),
            stderr=subprocess.STDOUT,
        )
        time.sleep(0.5)

    barrier = threading.Barrier(n_users)

    def do_pay(idx):
        barrier.wait(timeout=120)
        elapsed, status, body = pay_checkout(
            sessions[idx], csrfs[idx], tokens[idx], 200000 + rep * 1000 + idx, qty=1
        )
        return {
            "latency": elapsed,
            "status": status,
            "ok": bool(body.get("ok")),
            "message": str(body.get("message", ""))[:160],
        }

    t_all = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=n_users) as ex:
        pay_rows = list(ex.map(do_pay, range(n_users)))
    wall = time.perf_counter() - t_all

    outbox_lag_ms = []
    if mode == "outbox":
        deadline = time.time() + 90
        while time.time() < deadline:
            pending = int(sql_scalar("SELECT COUNT(*) FROM email_outbox WHERE status='PENDING';"))
            sent = int(sql_scalar("SELECT COUNT(*) FROM email_outbox WHERE status='SENT';"))
            if pending == 0 and sent == n_users:
                break
            time.sleep(0.2)
        if worker is not None:
            worker.terminate()
            try:
                worker.wait(timeout=5)
            except subprocess.TimeoutExpired:
                worker.kill()
        lag_rows = sql_rows(
            "SELECT TIMESTAMPDIFF(MICROSECOND, created_at, processed_at)/1000.0 "
            "FROM email_outbox WHERE status='SENT' ORDER BY id;"
        )
        outbox_lag_ms = [float(r[0]) for r in lag_rows if r and r[0] not in ("NULL", "")]
        outbox_sent = int(sql_scalar("SELECT COUNT(*) FROM email_outbox WHERE status='SENT';"))
        outbox_pending = int(sql_scalar("SELECT COUNT(*) FROM email_outbox WHERE status='PENDING';"))
    else:
        outbox_sent = 0
        outbox_pending = 0

    stock_final = int(sql_scalar("SELECT stok_sisa FROM ticket_categories WHERE id=1;"))
    orders = int(sql_scalar("SELECT COUNT(*) FROM orders WHERE ticket_category_id=1 AND status='Lunas';"))
    payments = int(sql_scalar("SELECT COUNT(*) FROM payments p JOIN orders o ON o.id=p.order_id WHERE o.ticket_category_id=1;"))
    activity = int(sql_scalar("SELECT COUNT(*) FROM activity_logs WHERE entitas='orders' AND aksi='create';"))

    return {
        "mode": mode,
        "users": n_users,
        "delay_ms": delay_ms,
        "rep": rep,
        "prep_hold": summarize(prep_times),
        "pay": summarize([r["latency"] for r in pay_rows]),
        "wall_s": round(wall, 3),
        "pay_ok": sum(1 for r in pay_rows if r["ok"]),
        "pay_failed": sum(1 for r in pay_rows if not r["ok"]),
        "pay_errors": [r["message"] for r in pay_rows if not r["ok"]][:5],
        "outbox_sent": outbox_sent,
        "outbox_pending": outbox_pending,
        "outbox_lag": summarize([x / 1000.0 for x in outbox_lag_ms]),
        "stock_final": stock_final,
        "orders": orders,
        "payments": payments,
        "activity_logs": activity,
        "invariant_ok": (stock_final == 200 - orders and orders <= n_users and payments == orders),
    }


def main():
    n_users = 20
    delay_ms = 500
    reps = 3
    all_results = []
    for mode in ["sync", "outbox"]:
        for rep in range(1, reps + 1):
            print("E2 mode=%s N=%d delay=%dms rep=%d" % (mode, n_users, delay_ms, rep), flush=True)
            res = run_once(mode, n_users, delay_ms, rep)
            all_results.append(res)
            print("  pay_ok=%d p50=%.1fms p95=%.1fms p99=%.1fms outbox_sent=%d lag_p95=%.1fms invariant=%s" % (
                res["pay_ok"], res["pay"].get("p50_ms", -1), res["pay"].get("p95_ms", -1),
                res["pay"].get("p99_ms", -1), res["outbox_sent"], res["outbox_lag"].get("p95_ms", -1),
                res["invariant_ok"]
            ), flush=True)
            save_result("e2_email.json", all_results)


if __name__ == "__main__":
    main()
