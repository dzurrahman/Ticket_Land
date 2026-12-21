import json
import os
import re
import subprocess
import time
import math

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:18080")
APP_DIR = "/opt/ticketland-exp/app"
PHP_BIN = "/opt/php-8.6/bin/php"
MYSQL_DB = "db_ticketland_exp"
RESULTS_DIR = "/opt/ticketland-exp/results"
CACHE_FILE = "/opt/ticketland-exp/cache/events_api.json"

BASE_ENV = {
    "APP_NAME": "Ticket Land",
    "APP_ENV": "experiment",
    "APP_URL": BASE_URL,
    "DB_HOST": "127.0.0.1",
    "DB_PORT": "3306",
    "DB_NAME": MYSQL_DB,
    "DB_USER": "tl_exp",
    "DB_PASS": "",
    "SMTP_HOST": "smtp.gmail.com",
    "SMTP_PORT": "587",
    "SMTP_SECURE": "tls",
    "SMTP_USER": "",
    "SMTP_PASS": "",
    "SMTP_FROM": "",
    "SMTP_FROM_NAME": "Ticket Land",
    "HOLD_MODE": "reservation",
    "EMAIL_MODE": "sync",
    "EMAIL_DELAY_MS": "0",
    "CATALOG_CACHE": "0",
    "CATALOG_TTL": "60",
    "CATALOG_CACHE_FILE": CACHE_FILE,
}


def write_env(overrides=None):
    env = dict(BASE_ENV)
    with open("/opt/ticketland-exp/.dbpass") as fh:
        env["DB_PASS"] = fh.read().strip()
    if overrides:
        env.update({k: str(v) for k, v in overrides.items()})
    lines = []
    for k, v in env.items():
        lines.append(f"{k}={json.dumps(v)}")
    with open(os.path.join(APP_DIR, ".env"), "w") as fh:
        fh.write("\n".join(lines) + "\n")


def mysql_exec(sql, db=None, raw=False):
    cmd = ["mysql", "-uroot"]
    if db:
        cmd.append(db)
    if raw:
        cmd += ["-N", "-B"]
    p = subprocess.run(cmd, input=sql, text=True, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError("mysql error: " + p.stderr.strip())
    return p.stdout.strip()


def sql_scalar(query):
    out = mysql_exec(query, db=MYSQL_DB, raw=True)
    return out.splitlines()[0] if out else ""


def sql_rows(query):
    out = mysql_exec(query, db=MYSQL_DB, raw=True)
    if not out:
        return []
    return [line.split("\t") for line in out.splitlines()]


def reset_db(stock=50):
    mysql_exec(
        f"DROP DATABASE IF EXISTS {MYSQL_DB}; "
        f"CREATE DATABASE {MYSQL_DB} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
    )
    with open(os.path.join(APP_DIR, "database/schema.sql")) as fh:
        schema = fh.read().replace("db_ticketland", MYSQL_DB)
    mysql_exec(schema)
    with open(os.path.join(APP_DIR, "database/migrations/20261221_experiment_load_eval.sql")) as fh:
        migration = fh.read()
    mysql_exec(migration, db=MYSQL_DB)
    subprocess.run(
        [PHP_BIN, os.path.join(APP_DIR, "database/seed.php")],
        cwd=APP_DIR,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    cleanup = f"""
SET FOREIGN_KEY_CHECKS=0;
DELETE FROM stock_transactions;
DELETE FROM payments;
DELETE FROM tickets;
DELETE FROM orders;
DELETE FROM checkin_logs;
DELETE FROM activity_logs;
DELETE FROM email_outbox;
SET FOREIGN_KEY_CHECKS=1;
UPDATE ticket_categories
SET stok_sisa={int(stock)}, kuota_awal={int(stock)}, status='On Sale', version=0
WHERE id=1;
"""
    mysql_exec(cleanup, db=MYSQL_DB)


def get_csrf(session):
    r = session.get(BASE_URL + "/", timeout=30)
    if r.status_code != 200:
        raise RuntimeError("GET / failed: %s" % r.status_code)
    m = re.search(r'"csrfToken":"([0-9a-f]+)"', r.text)
    if not m:
        raise RuntimeError("csrfToken not found")
    return m.group(1)


def start_checkout(session, csrf, qty=1, tc_id=1):
    payload = {"csrf_token": csrf, "ticket_category_id": tc_id, "jumlah": qty}
    t0 = time.perf_counter()
    try:
        r = session.post(
            BASE_URL + "/api/checkout/start",
            json=payload,
            headers={"Accept": "application/json"},
            timeout=60,
        )
        elapsed = time.perf_counter() - t0
        try:
            body = r.json()
        except Exception:
            body = {"ok": False, "message": r.text[:200]}
        return elapsed, r.status_code, body
    except Exception as exc:
        return time.perf_counter() - t0, 0, {"ok": False, "message": str(exc)}


def person(counter, prefix="U"):
    counter = int(counter)
    nik = "3171" + ("%012d" % counter)
    return {
        "nama": "%s %06d" % (prefix, counter),
        "tipe_identitas": "KTP",
        "nomor_identitas": nik,
        "email": "%s%06d@gmail.com" % (prefix.lower(), counter),
        "wa": "08" + ("%010d" % counter),
        "jenis_kelamin": "Laki-laki" if counter % 2 == 0 else "Perempuan",
    }


def pay_checkout(session, csrf, token, counter, qty=1, tc_id=1):
    buyer = person(counter, "B")
    attendees = [person(counter * 10 + i, "A") for i in range(1, qty + 1)]
    payload = {
        "csrf_token": csrf,
        "ticket_category_id": tc_id,
        "jumlah": qty,
        "metode": "QRIS",
        "checkout_token": token,
        "buyer": buyer,
        "attendees": attendees,
    }
    t0 = time.perf_counter()
    try:
        r = session.post(
            BASE_URL + "/api/checkout/pay",
            json=payload,
            headers={"Accept": "application/json"},
            timeout=120,
        )
        elapsed = time.perf_counter() - t0
        try:
            body = r.json()
        except Exception:
            body = {"ok": False, "message": r.text[:200]}
        return elapsed, r.status_code, body
    except Exception as exc:
        return time.perf_counter() - t0, 0, {"ok": False, "message": str(exc)}


def summarize(values):
    values = sorted(float(v) for v in values if v is not None)
    if not values:
        return {"n": 0}
    n = len(values)

    def pct(q):
        idx = int(math.ceil(q * n)) - 1
        idx = max(0, min(n - 1, idx))
        return values[idx]

    return {
        "n": n,
        "mean_ms": round(sum(values) / n * 1000, 3),
        "min_ms": round(values[0] * 1000, 3),
        "p50_ms": round(pct(0.50) * 1000, 3),
        "p90_ms": round(pct(0.90) * 1000, 3),
        "p95_ms": round(pct(0.95) * 1000, 3),
        "p99_ms": round(pct(0.99) * 1000, 3),
        "max_ms": round(values[-1] * 1000, 3),
    }


def save_result(name, payload):
    os.makedirs(RESULTS_DIR, exist_ok=True)
    path = os.path.join(RESULTS_DIR, name)
    with open(path, "w") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    return path
