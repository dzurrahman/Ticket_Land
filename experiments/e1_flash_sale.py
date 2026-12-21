import concurrent.futures
import os
import sys
import threading
import time

sys.path.insert(0, "/opt/ticketland-exp/scripts")
import requests
from harness import (
    BASE_URL, save_result, reset_db, write_env, get_csrf,
    start_checkout, pay_checkout, summarize, sql_scalar,
)


def run_once(mode, n_users, stock, rep):
    write_env({"HOLD_MODE": mode, "EMAIL_MODE": "sync", "EMAIL_DELAY_MS": "0", "CATALOG_CACHE": "0"})
    reset_db(stock=stock)

    sessions = [None] * n_users
    csrfs = [None] * n_users
    prep_errors = []
    lock = threading.Lock()

    def prepare(idx):
        s = requests.Session()
        try:
            csrf = get_csrf(s)
            with lock:
                sessions[idx] = s
                csrfs[idx] = csrf
        except Exception as exc:
            with lock:
                prep_errors.append(str(exc))

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(n_users, 64)) as ex:
        list(ex.map(prepare, range(n_users)))
    valid_indices = [i for i in range(n_users) if sessions[i] is not None]

    barrier = threading.Barrier(len(valid_indices))
    start_rows = [None] * n_users

    def do_start(idx):
        barrier.wait(timeout=180)
        elapsed, status, body = start_checkout(sessions[idx], csrfs[idx], qty=1)
        start_rows[idx] = {
            "latency": elapsed,
            "status": status,
            "ok": bool(body.get("ok")),
            "message": str(body.get("message", ""))[:120],
            "retry_exhausted": bool(body.get("retry_exhausted")),
            "token": body.get("checkout_token"),
            "occ_attempts": body.get("occ_attempts"),
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(valid_indices)) as ex:
        list(ex.map(do_start, valid_indices))

    accepted = [i for i in valid_indices if start_rows[i] and start_rows[i]["ok"]]
    rejected = [i for i in valid_indices if start_rows[i] and not start_rows[i]["ok"]]
    busy = [i for i in rejected if start_rows[i]["retry_exhausted"]]

    pay_rows = []
    if accepted:
        pay_barrier = threading.Barrier(len(accepted))

        def do_pay(idx):
            pay_barrier.wait(timeout=180)
            elapsed, status, body = pay_checkout(
                sessions[idx], csrfs[idx], start_rows[idx]["token"], 100000 + rep * 1000 + idx, qty=1
            )
            return {
                "latency": elapsed,
                "status": status,
                "ok": bool(body.get("ok")),
                "message": str(body.get("message", ""))[:120],
            }

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(accepted)) as ex:
            pay_rows = list(ex.map(do_pay, accepted))

    stock_final = int(sql_scalar("SELECT stok_sisa FROM ticket_categories WHERE id=1;"))
    hold_groups = sql_scalar(
        "SELECT CONCAT(COALESCE(SUM(CASE WHEN status_hold='HOLD' THEN jumlah ELSE 0 END),0),'|',"
        "COALESCE(SUM(CASE WHEN status_hold='PAID' THEN jumlah ELSE 0 END),0),'|',"
        "COALESCE(SUM(CASE WHEN status_hold='RELEASED' THEN jumlah ELSE 0 END),0)) "
        "FROM stock_transactions WHERE ticket_category_id=1;"
    )
    hold_qty = [int(x) for x in hold_groups.split("|")]
    order_qty = int(sql_scalar("SELECT COALESCE(SUM(jumlah),0) FROM orders WHERE ticket_category_id=1 AND status='Lunas';"))
    ticket_count = int(sql_scalar("SELECT COUNT(*) FROM tickets WHERE ticket_category_id=1;"))

    return {
        "mode": mode,
        "users": n_users,
        "stock": stock,
        "rep": rep,
        "prep_errors": prep_errors,
        "start": summarize([r["latency"] for r in start_rows if r]),
        "pay": summarize([r["latency"] for r in pay_rows]),
        "start_ok": len(accepted),
        "start_rejected": len(rejected),
        "start_busy_retry_exhausted": len(busy),
        "start_http_errors": sum(1 for r in start_rows if r and r["status"] == 0),
        "pay_ok": sum(1 for r in pay_rows if r["ok"]),
        "pay_failed": sum(1 for r in pay_rows if not r["ok"]),
        "stock_final": stock_final,
        "holds": {"HOLD": hold_qty[0], "PAID": hold_qty[1], "RELEASED": hold_qty[2]},
        "orders_qty": order_qty,
        "tickets": ticket_count,
        "invariant_ok": (stock_final >= 0 and stock_final + hold_qty[0] + hold_qty[1] == stock and order_qty <= stock),
        "start_messages": [start_rows[i]["message"] for i in rejected[:5]],
    }


def main():
    scenarios = [(50, 25), (100, 50), (200, 100)]
    reps = 3
    all_results = []
    for mode in ["reservation", "optimistic"]:
        for n_users, stock in scenarios:
            for rep in range(1, reps + 1):
                print("E1 mode=%s N=%d stock=%d rep=%d" % (mode, n_users, stock, rep), flush=True)
                res = run_once(mode, n_users, stock, rep)
                all_results.append(res)
                print("  start_ok=%d rejected=%d busy=%d p95=%.1fms pay_ok=%d invariant=%s stock=%d" % (
                    res["start_ok"], res["start_rejected"], res["start_busy_retry_exhausted"],
                    res["start"].get("p95_ms", -1), res["pay_ok"], res["invariant_ok"], res["stock_final"]
                ), flush=True)
                save_result("e1_flash_sale.json", all_results)


if __name__ == "__main__":
    main()
