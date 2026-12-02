import os
import sqlite3
import threading
from datetime import datetime, timedelta, time, timezone
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, jsonify
import requests

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-in-prod")

ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "pam2026")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

# Orchestration BrainBot
BRAINBOT_URL = os.environ.get("BRAINBOT_URL", "").strip().rstrip("/")
ORCHESTRATOR_SECRET = os.environ.get("ORCHESTRATOR_SECRET", "").strip()
BRAINBOT_BOT_KEY = os.environ.get("BRAINBOT_BOT_KEY", "nailsbypam").strip()

BUFFER_MINUTES = 5

# 0 = Lundi ... 6 = Dimanche
OPENING_HOURS = {
    0: (time(9, 0), time(19, 0)),
    1: (time(8, 0), time(19, 0)),
    2: (time(8, 0), time(19, 0)),
    3: (time(8, 0), time(19, 0)),
    4: (time(8, 0), time(19, 0)),
}

SERVICES = [
    # Épilation
    {"id": "ep_sourcils", "category": "Épilation", "name": "Épilation sourcils", "price": 10, "duration": 15},
    {"id": "ep_levres", "category": "Épilation", "name": "Épilation lèvres", "price": 5, "duration": 10},
    {"id": "ep_aisselles", "category": "Épilation", "name": "Épilation aisselles", "price": 10, "duration": 15},
    {"id": "ep_maillot_semi", "category": "Épilation", "name": "Épilation maillot semi-intégral", "price": 15, "duration": 25},
    {"id": "ep_maillot_int", "category": "Épilation", "name": "Épilation maillot intégral", "price": 20, "duration": 35},
    {"id": "ep_jambes_ent", "category": "Épilation", "name": "Épilation jambes entières", "price": 20, "duration": 40},
    {"id": "ep_demi_jambes", "category": "Épilation", "name": "Épilation demi-jambes", "price": 15, "duration": 25},
    {"id": "ep_demi_bras", "category": "Épilation", "name": "Épilation demi-bras", "price": 10, "duration": 20},
    {"id": "ep_complet", "category": "Épilation", "name": "Complet : visage / aisseles / maillot integral / jambes entieres", "price": 50, "duration": 60},
    # Onglerie
    {"id": "ong_pose_gel_ext", "category": "Onglerie", "name": "Pose complète rallongement gel", "price": 50, "duration": 75},
    {"id": "ong_pose_gel", "category": "Onglerie", "name": "Pose gel sans extension", "price": 35, "duration": 60},
    {"id": "ong_remplissage_gel", "category": "Onglerie", "name": "Remplissage gel", "price": 40, "duration": 60},
    {"id": "ong_semi_perm", "category": "Onglerie", "name": "Pose semi-permanent", "price": 30, "duration": 45},
    {"id": "ong_depose", "category": "Onglerie", "name": "Dépose", "price": 15, "duration": 20},
    {"id": "ong_oncle_casse", "category": "Onglerie", "name": "Ongle cassé", "price": 2, "duration": 15},
    # Cils
    {"id": "cils_cil_a_cil", "category": "Cils", "name": "Cils à cils", "price": 50, "duration": 60},
    {"id": "cils_vol_mixte", "category": "Cils", "name": "Pose mixte", "price": 60, "duration": 60},
    {"id": "cils_vol_russe", "category": "Cils", "name": "Volume russe", "price": 70, "duration": 90},
    {"id": "cils_depose", "category": "Cils", "name": "Dépose extensions", "price": 20, "duration": 30},
    # Blanchiment dentaire
    {"id": "blanch_am", "category": "Blanchiment", "name": "Blanchiment dentaire américain", "price": 60, "duration": 60},
    {"id": "blanch_retouche", "category": "Blanchiment", "name": "Retouche blanchiment dentaire américain", "price": 50, "duration": 45},
]

SERVICES_BY_ID = {s["id"]: s for s in SERVICES}
_DB_INIT_LOCK = threading.Lock()
_DB_INITIALIZED = False


def use_postgres():
    return bool(DATABASE_URL)


def get_db_connection():
    if use_postgres():
        import psycopg2
        from psycopg2.extras import RealDictCursor
        conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
        return conn
    conn = sqlite3.connect("nailsbypam.db")
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    global _DB_INITIALIZED
    with _DB_INIT_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        if use_postgres():
            cur.execute("""
                CREATE TABLE IF NOT EXISTS appointments (
                    id SERIAL PRIMARY KEY,
                    client_name TEXT NOT NULL,
                    client_phone TEXT NOT NULL,
                    client_email TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    service_id TEXT NOT NULL,
                    service_name TEXT NOT NULL,
                    price INTEGER NOT NULL,
                    duration INTEGER NOT NULL,
                    appt_date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'confirmed',
                    source TEXT NOT NULL DEFAULT 'web',
                    created_at TEXT NOT NULL
                );
            """)
            cur.execute("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS notes TEXT DEFAULT '';")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS blocked_slots (
                    id SERIAL PRIMARY KEY,
                    block_date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    reason TEXT DEFAULT 'Indisponible'
                );
            """)
        else:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS appointments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_name TEXT NOT NULL,
                    client_phone TEXT NOT NULL,
                    client_email TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    service_id TEXT NOT NULL,
                    service_name TEXT NOT NULL,
                    price INTEGER NOT NULL,
                    duration INTEGER NOT NULL,
                    appt_date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'confirmed',
                    source TEXT NOT NULL DEFAULT 'web',
                    created_at TEXT NOT NULL
                );
            """)
            cur.execute("PRAGMA table_info(appointments)")
            cols = [row["name"] for row in cur.fetchall()]
            if "notes" not in cols:
                cur.execute("ALTER TABLE appointments ADD COLUMN notes TEXT DEFAULT '';")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS blocked_slots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    block_date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    reason TEXT DEFAULT 'Indisponible'
                );
            """)
        conn.commit()
        cur.close()
        conn.close()
        _DB_INITIALIZED = True


def _brainbot_headers() -> dict:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if ORCHESTRATOR_SECRET:
        headers["Authorization"] = f"Bearer {ORCHESTRATOR_SECRET}"
        headers["X-Orchestrator-Secret"] = ORCHESTRATOR_SECRET
    return headers


def _check_orchestrator_secret() -> bool:
    if not ORCHESTRATOR_SECRET:
        return True
    auth = request.headers.get("Authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if not token:
        token = request.headers.get("X-Orchestrator-Secret", "").strip()
    return token == ORCHESTRATOR_SECRET


def report_to_brainbot(event_type: str, summary: str, status: str = "ok", details: dict | None = None):
    """Envoie un événement en arrière-plan vers BrainBot sans bloquer l'utilisateur."""
    if not BRAINBOT_URL:
        return

    payload = {
        "bot": BRAINBOT_BOT_KEY,
        "status": status,
        "type": event_type,
        "summary": summary,
        "message": summary,
        "details": details or {},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    def _send():
        try:
            requests.post(
                f"{BRAINBOT_URL}/api/bots/{BRAINBOT_BOT_KEY}/event",
                json=payload,
                headers=_brainbot_headers(),
                timeout=8,
            )
        except Exception:
            pass

    threading.Thread(target=_send, daemon=True).start()


def send_telegram_alert(message: str):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": message},
            timeout=5,
        )
    except Exception:
        pass


def parse_hm(hm_str: str) -> time:
    parts = str(hm_str).strip().split(":")
    return time(int(parts[0]), int(parts[1]))


def overlaps(start_a: time, end_a: time, start_b: time, end_b: time) -> bool:
    return start_a < end_b and end_a > start_b


def get_available_slots(date_str: str, duration_min: int):
    try:
        target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return []

    weekday = target_date.weekday()
    if weekday not in OPENING_HOURS:
        return []

    open_t, close_t = OPENING_HOURS[weekday]
    open_dt = datetime.combine(target_date, open_t)
    close_dt = datetime.combine(target_date, close_t)

    conn = get_db_connection()
    cur = conn.cursor()
    ph = "%s" if use_postgres() else "?"

    cur.execute(
        f"SELECT start_time, end_time FROM appointments WHERE appt_date = {ph} AND status = 'confirmed'",
        (date_str,),
    )
    booked_rows = cur.fetchall()

    cur.execute(
        f"SELECT start_time, end_time FROM blocked_slots WHERE block_date = {ph}",
        (date_str,),
    )
    blocked_rows = cur.fetchall()

    cur.close()
    conn.close()

    busy_intervals = []
    for r in booked_rows:
        b_start = parse_hm(r["start_time"])
        b_end_dt = datetime.combine(target_date, parse_hm(r["end_time"])) + timedelta(minutes=BUFFER_MINUTES)
        busy_intervals.append((b_start, b_end_dt.time()))

    for r in blocked_rows:
        busy_intervals.append((parse_hm(r["start_time"]), parse_hm(r["end_time"])))

    slots = []
    candidate_dt = open_dt
    step = timedelta(minutes=15)

    while True:
        finish_with_buffer_dt = candidate_dt + timedelta(minutes=duration_min + BUFFER_MINUTES)
        service_end_dt = candidate_dt + timedelta(minutes=duration_min)

        if finish_with_buffer_dt > close_dt:
            break

        cand_start = candidate_dt.time()
        cand_end = finish_with_buffer_dt.time()

        is_free = True
        for b_start, b_end in busy_intervals:
            if overlaps(cand_start, cand_end, b_start, b_end):
                is_free = False
                break

        if is_free:
            slots.append({
                "start": candidate_dt.strftime("%H:%M"),
                "end": service_end_dt.strftime("%H:%M"),
            })

        candidate_dt += step

    return slots


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return decorated


@app.route("/")
def index():
    categories = ["Épilation", "Onglerie", "Cils", "Blanchiment"]
    return render_template("index.html", services=SERVICES, categories=categories)


@app.route("/api/brainbot/status")
def brainbot_status():
    """Endpoint interrogé en direct par le Cerveau de BrainBot ([FETCH_BOT: nailsbypam])."""
    if not _check_orchestrator_secret():
        return jsonify({"ok": False, "error": "Unauthorized"}), 401

    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM appointments ORDER BY appt_date ASC, start_time ASC")
        appointments = [dict(r) for r in cur.fetchall()]
        cur.execute("SELECT * FROM blocked_slots ORDER BY block_date ASC, start_time ASC")
        blocked = [dict(r) for r in cur.fetchall()]
        cur.close()
        conn.close()

        today_str = datetime.now().strftime("%Y-%m-%d")
        month_prefix = datetime.now().strftime("%Y-%m")

        confirmed = [a for a in appointments if a.get("status") == "confirmed"]
        today_appts = [a for a in confirmed if str(a.get("appt_date", "")) == today_str]
        upcoming_appts = [a for a in confirmed if str(a.get("appt_date", "")) >= today_str][:10]

        ca_today = sum(int(a.get("price", 0) or 0) for a in today_appts)
        ca_month = sum(
            int(a.get("price", 0) or 0) for a in confirmed
            if str(a.get("appt_date", "")).startswith(month_prefix)
        )

        executed_commands = []
        if BRAINBOT_URL:
            try:
                r = requests.get(
                    f"{BRAINBOT_URL}/api/bots/{BRAINBOT_BOT_KEY}/commands",
                    headers=_brainbot_headers(),
                    timeout=5,
                )
                if r.status_code == 200:
                    executed_commands = r.json().get("commands") or []
            except Exception:
                pass

        return jsonify({
            "ok": True,
            "status": "ok",
            "db_backend": "postgres" if use_postgres() else "sqlite",
            "today": today_str,
            "stats": {
                "confirmed_total": len(confirmed),
                "appointments_today": len(today_appts),
                "blocked_slots_count": len(blocked),
                "ca_today_eur": ca_today,
                "ca_month_eur": ca_month,
            },
            "upcoming_appointments": [
                {
                    "date": str(a.get("appt_date", "")),
                    "start": str(a.get("start_time", "")),
                    "end": str(a.get("end_time", "")),
                    "service": a.get("service_name"),
                    "price": a.get("price"),
                    "client": a.get("client_name"),
                    "notes": a.get("notes") or "",
                    "source": a.get("source"),
                }
                for a in upcoming_appts
            ],
            "executed_commands": executed_commands,
        })
    except Exception as exc:
        return jsonify({"ok": False, "status": "error", "error": str(exc)}), 500


@app.route("/api/slots")
def api_slots():
    date_str = request.args.get("date", "")
    service_id = request.args.get("service_id", "")
    service = SERVICES_BY_ID.get(service_id)
    if not service or not date_str:
        return jsonify({"slots": []})
    slots = get_available_slots(date_str, service["duration"])
    return jsonify({"slots": slots, "duration": service["duration"], "price": service["price"]})


@app.route("/book", methods=["POST"])
def book():
    data = request.get_json(silent=True) or request.form
    service_id = (data.get("service_id") or "").strip()
    appt_date = (data.get("appt_date") or "").strip()
    start_time_str = (data.get("start_time") or "").strip()
    client_name = (data.get("client_name") or "").strip()
    client_phone = (data.get("client_phone") or "").strip()
    client_email = (data.get("client_email") or "").strip()
    notes = (data.get("notes") or data.get("client_notes") or "").strip()[:500]

    service = SERVICES_BY_ID.get(service_id)
    if not service or not appt_date or not start_time_str or not client_name or not client_phone:
        return jsonify({"ok": False, "error": "Merci de remplir tous les champs obligatoires."}), 400

    available = get_available_slots(appt_date, service["duration"])
    valid_starts = {s["start"]: s["end"] for s in available}
    if start_time_str not in valid_starts:
        return jsonify({"ok": False, "error": "Ce créneau n'est plus disponible, choisissez-en un autre."}), 409

    end_time_str = valid_starts[start_time_str]
    now_str = datetime.now().isoformat(timespec="seconds")

    conn = get_db_connection()
    cur = conn.cursor()
    ph = "%s" if use_postgres() else "?"

    cur.execute(
        f"""
        INSERT INTO appointments
        (client_name, client_phone, client_email, notes, service_id, service_name, price, duration, appt_date, start_time, end_time, status, source, created_at)
        VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, 'confirmed', 'web', {ph})
        """,
        (
            client_name,
            client_phone,
            client_email,
            notes,
            service["id"],
            service["name"],
            service["price"],
            service["duration"],
            appt_date,
            start_time_str,
            end_time_str,
            now_str,
        ),
    )
    conn.commit()
    cur.close()
    conn.close()

    telegram_msg = (
        f"Nouveau RDV Nailsbypam !\n"
        f"Prestation : {service['name']} ({service['price']}€)\n"
        f"Date : {appt_date} de {start_time_str} à {end_time_str}\n"
        f"Cliente : {client_name} ({client_phone})"
    )
    if notes:
        telegram_msg += f"\nNote : {notes}"
    send_telegram_alert(telegram_msg)

    report_to_brainbot(
        "appointment_created",
        f"Nouveau RDV web : {service['name']} ({service['price']}€) le {appt_date} à {start_time_str} pour {client_name}.",
        details={
            "source": "web",
            "service_name": service["name"],
            "price": service["price"],
            "duration": service["duration"],
            "appt_date": appt_date,
            "start_time": start_time_str,
            "end_time": end_time_str,
            "client_name": client_name,
            "notes": notes,
        },
    )

    return jsonify({
        "ok": True,
        "notes": notes,
        "message": f"Rendez-vous confirmé pour {service['name']} le {appt_date} à {start_time_str}."
    })


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    error = None
    if request.method == "POST":
        pwd = request.form.get("password", "")
        if pwd == ADMIN_PASSWORD:
            session["is_admin"] = True
            return redirect(url_for("admin_dashboard"))
        error = "Mot de passe incorrect."
    return render_template("admin_login.html", error=error)


@app.route("/admin/logout")
def admin_logout():
    session.pop("is_admin", None)
    return redirect(url_for("admin_login"))


@app.route("/admin")
@admin_required
def admin_dashboard():
    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("SELECT * FROM appointments ORDER BY appt_date ASC, start_time ASC")
    appointments = cur.fetchall()

    cur.execute("SELECT * FROM blocked_slots ORDER BY block_date ASC, start_time ASC")
    blocked = cur.fetchall()

    cur.close()
    conn.close()

    today_str = datetime.now().strftime("%Y-%m-%d")
    month_prefix = datetime.now().strftime("%Y-%m")

    ca_today = sum(
        a["price"] for a in appointments
        if a["status"] == "confirmed" and a["appt_date"] == today_str
    )
    ca_month = sum(
        a["price"] for a in appointments
        if a["status"] == "confirmed" and str(a["appt_date"]).startswith(month_prefix)
    )

    return render_template(
        "admin.html",
        services=SERVICES,
        appointments=appointments,
        blocked=blocked,
        ca_today=ca_today,
        ca_month=ca_month,
        today_str=today_str,
    )


@app.route("/admin/add-appointment", methods=["POST"])
@admin_required
def admin_add_appointment():
    service_id = request.form.get("service_id", "")
    service = SERVICES_BY_ID.get(service_id)
    appt_date = request.form.get("appt_date", "").strip()
    start_time_str = request.form.get("start_time", "").strip()
    client_name = request.form.get("client_name", "").strip()
    client_phone = request.form.get("client_phone", "").strip()
    notes = (request.form.get("notes") or request.form.get("client_notes") or "").strip()[:500]

    if service and appt_date and start_time_str and client_name:
        start_dt = datetime.combine(datetime.strptime(appt_date, "%Y-%m-%d").date(), parse_hm(start_time_str))
        end_time_str = (start_dt + timedelta(minutes=service["duration"])).strftime("%H:%M")
        now_str = datetime.now().isoformat(timespec="seconds")

        conn = get_db_connection()
        cur = conn.cursor()
        ph = "%s" if use_postgres() else "?"
        cur.execute(
            f"""
            INSERT INTO appointments
            (client_name, client_phone, client_email, notes, service_id, service_name, price, duration, appt_date, start_time, end_time, status, source, created_at)
            VALUES ({ph}, {ph}, '', {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, 'confirmed', 'admin', {ph})
            """,
            (
                client_name,
                client_phone or "N/A",
                notes,
                service["id"],
                service["name"],
                service["price"],
                service["duration"],
                appt_date,
                start_time_str,
                end_time_str,
                now_str,
            ),
        )
        conn.commit()
        cur.close()
        conn.close()

        report_to_brainbot(
            "appointment_created_admin",
            f"RDV ajouté via admin : {service['name']} ({service['price']}€) le {appt_date} à {start_time_str} pour {client_name}.",
            details={
                "source": "admin",
                "service_name": service["name"],
                "price": service["price"],
                "appt_date": appt_date,
                "start_time": start_time_str,
                "client_name": client_name,
                "notes": notes,
            },
        )

    return redirect(url_for("admin_dashboard"))


@app.route("/admin/cancel/<int:appt_id>", methods=["POST"])
@admin_required
def admin_cancel_appointment(appt_id):
    conn = get_db_connection()
    cur = conn.cursor()
    ph = "%s" if use_postgres() else "?"
    cur.execute(f"UPDATE appointments SET status = 'cancelled' WHERE id = {ph}", (appt_id,))
    conn.commit()
    cur.close()
    conn.close()

    report_to_brainbot(
        "appointment_cancelled",
        f"Rendez-vous #{appt_id} annulé depuis l'espace admin.",
        status="warning",
        details={"appointment_id": appt_id},
    )
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/block-slot", methods=["POST"])
@admin_required
def admin_block_slot():
    block_date = request.form.get("block_date", "").strip()
    start_time_str = request.form.get("start_time", "").strip()
    end_time_str = request.form.get("end_time", "").strip()
    reason = request.form.get("reason", "Indisponible").strip() or "Indisponible"

    if block_date and start_time_str and end_time_str:
        conn = get_db_connection()
        cur = conn.cursor()
        ph = "%s" if use_postgres() else "?"
        cur.execute(
            f"INSERT INTO blocked_slots (block_date, start_time, end_time, reason) VALUES ({ph}, {ph}, {ph}, {ph})",
            (block_date, start_time_str, end_time_str, reason),
        )
        conn.commit()
        cur.close()
        conn.close()

        report_to_brainbot(
            "slot_blocked",
            f"Créneau bloqué le {block_date} ({start_time_str}-{end_time_str}) : {reason}.",
            details={
                "block_date": block_date,
                "start_time": start_time_str,
                "end_time": end_time_str,
                "reason": reason,
            },
        )

    return redirect(url_for("admin_dashboard"))


@app.route("/admin/unblock/<int:block_id>", methods=["POST"])
@admin_required
def admin_unblock_slot(block_id):
    conn = get_db_connection()
    cur = conn.cursor()
    ph = "%s" if use_postgres() else "?"
    cur.execute(f"DELETE FROM blocked_slots WHERE id = {ph}", (block_id,))
    conn.commit()
    cur.close()
    conn.close()

    report_to_brainbot(
        "slot_unblocked",
        f"Créneau #{block_id} débloqué.",
        details={"block_id": block_id},
    )
    return redirect(url_for("admin_dashboard"))


@app.route("/debug-paths")
@admin_required
def debug_paths():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    tpl_dir = os.path.join(base_dir, "templates")
    return jsonify({
        "base_dir": base_dir,
        "exists_templates_dir": os.path.isdir(tpl_dir),
        "templates_files": os.listdir(tpl_dir) if os.path.isdir(tpl_dir) else [],
        "root_files": os.listdir(base_dir),
    })


try:
    init_db()
    if not os.environ.get("GUNICORN_WORKER_SKIP_STARTUP_REPORT"):
        report_to_brainbot("app_started", "Application web Nailsbypam démarrée et base initialisée.")
except Exception as exc:
    report_to_brainbot("app_init_error", f"Erreur initialisation DB Nailsbypam : {exc}", status="error")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
