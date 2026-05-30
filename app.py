from __future__ import annotations

import os
import sqlite3
from datetime import datetime

from flask import (
    Flask,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "aquayield.db")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret")


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


def init_db() -> None:
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS farm_setup (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE NOT NULL,
            species TEXT NOT NULL,
            stocked INTEGER NOT NULL,
            initwt REAL NOT NULL,
            harvestwt REAL NOT NULL,
            area REAL NOT NULL,
            price REAL NOT NULL,
            feedcost REAL NOT NULL,
            fingcost REAL NOT NULL,
            opcost REAL NOT NULL,
            sim_day INTEGER NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS sensor_readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            temp REAL NOT NULL,
            do REAL NOT NULL,
            ph REAL NOT NULL,
            salinity REAL NOT NULL,
            ammonia REAL NOT NULL,
            turbidity REAL NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS pens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(user_id, name),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        """
    )
    db.commit()


@app.before_request
def ensure_db() -> None:
    init_db()


@app.teardown_appcontext
def close_db(exception: Exception | None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def current_user_id() -> int | None:
    return session.get("user_id")


def require_login():
    if current_user_id() is None:
        return redirect(url_for("login"))
    return None


def get_current_pen():
    pen_id = session.get("pen_id")
    if pen_id is None:
        return None
    db = get_db()
    return db.execute(
        "SELECT * FROM pens WHERE id = ? AND user_id = ?",
        (pen_id, current_user_id()),
    ).fetchone()


def require_pen():
    if current_user_id() is None:
        return redirect(url_for("login"))

    pen = get_current_pen()
    if pen is None:
        session.pop("pen_id", None)
        return redirect(url_for("pens"))
    return None


@app.route("/")
def home():
    if current_user_id() is None:
        return render_template("intro.html")
    return redirect(url_for("dashboard"))


@app.route("/intro")
def intro():
    if current_user_id() is not None:
        return redirect(url_for("dashboard"))
    return render_template("intro.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            return render_template("register.html", error="Email and password are required.")

        db = get_db()
        try:
            db.execute(
                "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
                (email, generate_password_hash(password), datetime.utcnow().isoformat()),
            )
            db.commit()
        except sqlite3.IntegrityError:
            return render_template("register.html", error="Email already exists.")

        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            return render_template("login.html", error="Invalid email or password.")

        session["user_id"] = user["id"]
        return redirect(url_for("pens"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


def ensure_default_pens(db: sqlite3.Connection, user_id: int) -> None:
    existing = db.execute(
        "SELECT id FROM pens WHERE user_id = ?",
        (user_id,),
    ).fetchall()
    if existing:
        return

    now = datetime.utcnow().isoformat()
    for name in ("Enclosure 1", "Enclosure 2", "Enclosure 3"):
        db.execute(
            "INSERT INTO pens (user_id, name, created_at) VALUES (?, ?, ?)",
            (user_id, name, now),
        )
    db.commit()


def next_pen_name(pens: list[sqlite3.Row]) -> str:
    max_num = 0
    for pen in pens:
        name = pen["name"]
        if name.lower().startswith("enclosure "):
            suffix = name[10:]
            if suffix.isdigit():
                max_num = max(max_num, int(suffix))
    return f"Enclosure {max_num + 1 if max_num else len(pens) + 1}"


@app.route("/pens")
def pens():
    redirect_resp = require_login()
    if redirect_resp is not None:
        return redirect_resp

    db = get_db()
    ensure_default_pens(db, current_user_id())
    rows = db.execute(
        "SELECT * FROM pens WHERE user_id = ? ORDER BY id ASC",
        (current_user_id(),),
    ).fetchall()
    return render_template(
        "pens.html",
        pens=rows,
        current_pen_id=session.get("pen_id"),
        error=request.args.get("error"),
    )


@app.route("/pens/add", methods=["POST"])
def add_pen():
    redirect_resp = require_login()
    if redirect_resp is not None:
        return redirect_resp

    db = get_db()
    rows = db.execute(
        "SELECT * FROM pens WHERE user_id = ? ORDER BY id ASC",
        (current_user_id(),),
    ).fetchall()
    name = request.form.get("name", "").strip()
    if not name:
        name = next_pen_name(rows)

    try:
        cursor = db.execute(
            "INSERT INTO pens (user_id, name, created_at) VALUES (?, ?, ?)",
            (current_user_id(), name, datetime.utcnow().isoformat()),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return redirect(url_for("pens", error="Pen name already exists."))

    if session.get("pen_id") is None:
        session["pen_id"] = cursor.lastrowid
    return redirect(url_for("pens"))


@app.route("/pens/select/<int:pen_id>", methods=["POST"])
def select_pen(pen_id: int):
    redirect_resp = require_login()
    if redirect_resp is not None:
        return redirect_resp

    db = get_db()
    row = db.execute(
        "SELECT id FROM pens WHERE id = ? AND user_id = ?",
        (pen_id, current_user_id()),
    ).fetchone()
    if row is None:
        return redirect(url_for("pens", error="Pen not found."))

    session["pen_id"] = pen_id
    return redirect(url_for("dashboard"))


@app.route("/pens/delete/<int:pen_id>", methods=["POST"])
def delete_pen(pen_id: int):
    redirect_resp = require_login()
    if redirect_resp is not None:
        return redirect_resp

    db = get_db()
    db.execute(
        "DELETE FROM pens WHERE id = ? AND user_id = ?",
        (pen_id, current_user_id()),
    )
    db.commit()

    if session.get("pen_id") == pen_id:
        session.pop("pen_id", None)
    return redirect(url_for("pens"))


def default_setup():
    return {
        "species": "tilapia",
        "stocked": 1500,
        "initwt": 50,
        "harvestwt": 400,
        "area": 500,
        "price": 120,
        "feedcost": 18,
        "fingcost": 2,
        "opcost": 2000,
        "sim_day": 45,
    }


SPECIES_PARAMS = {
    "tilapia": {
        "temp": (25, 32),
        "do": (3, 8),
        "ph": (6.5, 8.5),
        "salinity": (0, 20),
        "ammonia": (0, 0.5),
        "turbidity": (20, 60),
    },
    "bangus": {
        "temp": (26, 32),
        "do": (4, 8),
        "ph": (7, 8.5),
        "salinity": (0, 33),
        "ammonia": (0, 0.5),
        "turbidity": (15, 50),
    },
    "catfish": {
        "temp": (24, 30),
        "do": (2, 8),
        "ph": (6, 8),
        "salinity": (0, 5),
        "ammonia": (0, 0.5),
        "turbidity": (20, 60),
    },
    "carp": {
        "temp": (20, 28),
        "do": (4, 8),
        "ph": (6.5, 8.5),
        "salinity": (0, 5),
        "ammonia": (0, 0.5),
        "turbidity": (20, 50),
    },
}


def default_reading(species: str) -> dict:
    params = SPECIES_PARAMS.get(species, SPECIES_PARAMS["tilapia"])
    return {
        "temp": sum(params["temp"]) / 2,
        "do": sum(params["do"]) / 2,
        "ph": sum(params["ph"]) / 2,
        "salinity": params["salinity"][0],
        "ammonia": params["ammonia"][0] + 0.2,
        "turbidity": sum(params["turbidity"]) / 2,
    }


def insert_reading(user_id: int, reading: dict) -> None:
    db = get_db()
    db.execute(
        """
        INSERT INTO sensor_readings (user_id, temp, do, ph, salinity, ammonia, turbidity, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            reading["temp"],
            reading["do"],
            reading["ph"],
            reading["salinity"],
            reading["ammonia"],
            reading["turbidity"],
            datetime.utcnow().isoformat(),
        ),
    )
    db.commit()


@app.route("/dashboard")
def dashboard():
    redirect_resp = require_login()
    if redirect_resp is not None:
        return redirect_resp
    pen_resp = require_pen()
    if pen_resp is not None:
        return pen_resp

    db = get_db()
    setup = db.execute(
        "SELECT * FROM farm_setup WHERE user_id = ?", (current_user_id(),)
    ).fetchone()
    if setup is None:
        return redirect(url_for("setups"))

    reading = db.execute(
        """
        SELECT * FROM sensor_readings
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (current_user_id(),),
    ).fetchone()

    cfg = dict(setup)
    reading_data = dict(reading) if reading else None
    reading_time = reading["created_at"] if reading else ""
    pen = get_current_pen()
    return render_template(
        "dashboard.html",
        cfg=cfg,
        reading=reading_data,
        reading_time=reading_time,
        pen_name=pen["name"] if pen else "",
    )


@app.route("/setups")
def setups():
    redirect_resp = require_login()
    if redirect_resp is not None:
        return redirect_resp
    pen_resp = require_pen()
    if pen_resp is not None:
        return pen_resp

    db = get_db()
    setup = db.execute(
        "SELECT * FROM farm_setup WHERE user_id = ?", (current_user_id(),)
    ).fetchone()
    cfg = dict(setup) if setup else default_setup()
    return render_template("setups.html", cfg=cfg, has_setup=setup is not None)


@app.route("/setup", methods=["POST"])
def setup():
    redirect_resp = require_login()
    if redirect_resp is not None:
        return redirect_resp
    pen_resp = require_pen()
    if pen_resp is not None:
        return pen_resp

    data = {
        "species": request.form.get("species", "tilapia"),
        "stocked": int(request.form.get("stocked", 1500)),
        "initwt": float(request.form.get("initwt", 50)),
        "harvestwt": float(request.form.get("harvestwt", 400)),
        "area": float(request.form.get("area", 500)),
        "price": float(request.form.get("price", 120)),
        "feedcost": float(request.form.get("feedcost", 18)),
        "fingcost": float(request.form.get("fingcost", 2)),
        "opcost": float(request.form.get("opcost", 2000)),
        "sim_day": int(request.form.get("simday", 45)),
    }

    db = get_db()
    existing = db.execute(
        "SELECT id FROM farm_setup WHERE user_id = ?", (current_user_id(),)
    ).fetchone()

    now = datetime.utcnow().isoformat()
    if existing:
        db.execute(
            """
            UPDATE farm_setup
            SET species=?, stocked=?, initwt=?, harvestwt=?, area=?, price=?, feedcost=?,
                fingcost=?, opcost=?, sim_day=?, updated_at=?
            WHERE user_id=?
            """,
            (
                data["species"],
                data["stocked"],
                data["initwt"],
                data["harvestwt"],
                data["area"],
                data["price"],
                data["feedcost"],
                data["fingcost"],
                data["opcost"],
                data["sim_day"],
                now,
                current_user_id(),
            ),
        )
    else:
        db.execute(
            """
            INSERT INTO farm_setup (
                user_id, species, stocked, initwt, harvestwt, area, price, feedcost,
                fingcost, opcost, sim_day, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                current_user_id(),
                data["species"],
                data["stocked"],
                data["initwt"],
                data["harvestwt"],
                data["area"],
                data["price"],
                data["feedcost"],
                data["fingcost"],
                data["opcost"],
                data["sim_day"],
                now,
            ),
        )

    db.commit()
    insert_reading(current_user_id(), default_reading(data["species"]))
    return redirect(url_for("dashboard"))


@app.route("/setup/delete", methods=["POST"])
def delete_setup():
    redirect_resp = require_login()
    if redirect_resp is not None:
        return redirect_resp
    pen_resp = require_pen()
    if pen_resp is not None:
        return pen_resp

    db = get_db()
    db.execute("DELETE FROM farm_setup WHERE user_id = ?", (current_user_id(),))
    db.commit()
    return redirect(url_for("setups"))


@app.route("/readings")
def readings():
    redirect_resp = require_login()
    if redirect_resp is not None:
        return redirect_resp
    pen_resp = require_pen()
    if pen_resp is not None:
        return pen_resp

    db = get_db()
    rows = db.execute(
        """
        SELECT * FROM sensor_readings
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT 50
        """,
        (current_user_id(),),
    ).fetchall()
    return render_template("readings.html", readings=rows)


@app.route("/readings/new", methods=["POST"])
def new_reading():
    redirect_resp = require_login()
    if redirect_resp is not None:
        return redirect_resp
    pen_resp = require_pen()
    if pen_resp is not None:
        return pen_resp

    reading = {
        "temp": float(request.form.get("temp", 0)),
        "do": float(request.form.get("do", 0)),
        "ph": float(request.form.get("ph", 0)),
        "salinity": float(request.form.get("salinity", 0)),
        "ammonia": float(request.form.get("ammonia", 0)),
        "turbidity": float(request.form.get("turbidity", 0)),
    }
    insert_reading(current_user_id(), reading)
    return redirect(url_for("readings"))


@app.route("/readings/delete/<int:reading_id>", methods=["POST"])
def delete_reading(reading_id: int):
    redirect_resp = require_login()
    if redirect_resp is not None:
        return redirect_resp
    pen_resp = require_pen()
    if pen_resp is not None:
        return pen_resp

    db = get_db()
    db.execute(
        "DELETE FROM sensor_readings WHERE id = ? AND user_id = ?",
        (reading_id, current_user_id()),
    )
    db.commit()
    return redirect(url_for("readings"))


@app.route("/api/readings")
def api_readings():
    redirect_resp = require_login()
    if redirect_resp is not None:
        return redirect_resp
    pen_resp = require_pen()
    if pen_resp is not None:
        return pen_resp

    db = get_db()
    rows = db.execute(
        """
        SELECT temp, do, ph, salinity, ammonia, turbidity, created_at
        FROM sensor_readings
        WHERE user_id = ?
        ORDER BY created_at ASC
        LIMIT 50
        """,
        (current_user_id(),),
    ).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/readings/bulk", methods=["POST"])
def api_readings_bulk():
    redirect_resp = require_login()
    if redirect_resp is not None:
        return redirect_resp
    pen_resp = require_pen()
    if pen_resp is not None:
        return pen_resp

    payload = request.get_json(silent=True) or {}
    rows = payload.get("readings", [])
    if not isinstance(rows, list):
        return jsonify({"error": "Invalid payload."}), 400

    saved = 0
    for item in rows:
        try:
            reading = {
                "temp": float(item.get("temp", 0)),
                "do": float(item.get("do", 0)),
                "ph": float(item.get("ph", 0)),
                "salinity": float(item.get("salinity", 0)),
                "ammonia": float(item.get("ammonia", 0)),
                "turbidity": float(item.get("turbidity", 0)),
            }
        except (TypeError, ValueError):
            continue
        insert_reading(current_user_id(), reading)
        saved += 1

    return jsonify({"saved": saved})


@app.route("/sw.js")
def service_worker():
    return send_from_directory(app.static_folder, "sw.js")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=True)
