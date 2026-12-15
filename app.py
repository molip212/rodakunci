# RodaKunci - aplikasi sewa motor (Flask + SQLite)

# ===== 1. LIBRARY YANG DIPAKAI =====
import os, secrets, sqlite3, time
from datetime import date, datetime, timezone, timedelta
from functools import wraps
from flask import Flask, g, render_template, request, redirect, url_for, session, flash, abort
from werkzeug.security import generate_password_hash, check_password_hash


# ===== 2. PENGATURAN APLIKASI =====
app = Flask(__name__)
# Secret TIDAK ditulis di kode: wajib datang dari environment variable.
app.config.update(SECRET_KEY=os.environ["SECRET_KEY"],
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")
DB = os.environ.get("DB_PATH", "rental.db")

# ===== 3. DATABASE =====
# Membuka koneksi database (satu koneksi per permintaan)
def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB); g.db.row_factory = sqlite3.Row
    return g.db

# Menutup koneksi setelah permintaan selesai
@app.teardown_appcontext
def close(_):
    d = g.pop("db", None)
    if d: d.close()

# Menyiapkan tabel dan data awal saat aplikasi pertama kali jalan
def init_db():
    c = sqlite3.connect(DB)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, pw TEXT, role TEXT);
    CREATE TABLE IF NOT EXISTS motors(id INTEGER PRIMARY KEY, nama TEXT, plat TEXT, tarif INTEGER, status TEXT DEFAULT 'tersedia');
    CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts TEXT, username TEXT, role TEXT, event TEXT, detail TEXT, ip TEXT);
    CREATE TABLE IF NOT EXISTS rentals(id INTEGER PRIMARY KEY, user_id INTEGER, motor_id INTEGER, hari INTEGER, mulai TEXT);""")
    try: c.execute("ALTER TABLE rentals ADD COLUMN selesai TEXT")   # migrasi DB lama
    except sqlite3.OperationalError: pass
    # sewa yang motornya sudah tersedia dianggap selesai
    c.execute("UPDATE rentals SET selesai=date('now') WHERE selesai IS NULL AND motor_id IN (SELECT id FROM motors WHERE status='tersedia')")
    try:   # migrasi DB lama: status pembayaran (sewa yang sudah selesai dianggap lunas)
        c.execute("ALTER TABLE rentals ADD COLUMN lunas INTEGER DEFAULT 0")
        c.execute("UPDATE rentals SET lunas=1 WHERE selesai IS NOT NULL")
    except sqlite3.OperationalError: pass
    # Kalau belum ada user: buat akun admin & rina, contoh motor, dan 1 contoh sewa
    # Password disimpan sebagai HASH, bukan teks asli
    if not c.execute("SELECT 1 FROM users").fetchone():
        c.executemany("INSERT INTO users(username,pw,role) VALUES(?,?,?)", [
            ("admin", generate_password_hash(os.environ["ADMIN_PASSWORD"]), "ADMIN"),
            ("rina", generate_password_hash(os.environ["USER_PASSWORD"]), "USER")])
        c.executemany("INSERT INTO motors(nama,plat,tarif) VALUES(?,?,?)", [
            ("Honda Vario 160","D 3412 FKA",90000),("Yamaha NMAX","D 5120 QZ",130000),
            ("Honda Beat","D 2287 ABD",70000),("Honda PCX 160","D 6609 KTE",140000),
            ("Yamaha Aerox 155","D 1843 NHF",110000),("Vespa Sprint","D 4471 VSP",200000),
            ("Honda Scoopy","D 7015 CLR",80000),("Kawasaki KLX 150","D 9302 KLX",150000)])
        c.execute("UPDATE motors SET status='disewa' WHERE id=3")
        c.execute("INSERT INTO rentals(user_id,motor_id,hari,mulai) VALUES(2,3,5,?)", (date.today().isoformat(),))
    c.commit(); c.close()

# ===== 4. LOG AKTIVITAS (monitoring) =====
WIB = timezone(timedelta(hours=7))
def audit(event, detail="", user=None, role=None):
    # Catat ke tabel audit (tampil di /admin) sekaligus ke stdout (docker logs).
    user, role = user or session.get("user", "-"), role or session.get("role", "-")
    db().execute("INSERT INTO audit(ts,username,role,event,detail,ip) VALUES(?,?,?,?,?,?)",
                 (datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S"), user[:30], role, event, detail[:120], request.remote_addr))
    db().commit()
    app.logger.warning("%s user=%s role=%s detail=%s", event, user[:30], role, detail[:120])

# ---------- keamanan: CSRF, authN, authZ ----------
# Token CSRF: kode rahasia di setiap form, supaya form tidak bisa dipalsukan situs lain
def csrf():
    session.setdefault("t", secrets.token_hex(16)); return session["t"]
app.jinja_env.globals["csrf"] = csrf

# Setiap kirim form (POST), tokennya dicek. Kalau salah, ditolak (400)
@app.before_request
def check_csrf():
    if request.method == "POST" and not secrets.compare_digest(request.form.get("t", ""), session.get("t", "x")):
        abort(400)

# AUTHENTICATION: halaman hanya untuk yang sudah login
def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if "user" not in session: return redirect(url_for("login"))
        return f(*a, **k)
    return w

# AUTHORIZATION (RBAC): halaman hanya untuk ADMIN, selain itu 403
def admin_required(f):
    @wraps(f)
    @login_required
    def w(*a, **k):
        if session.get("role") != "ADMIN":
            audit("AKSES_DITOLAK", request.path)
            return render_template("denied.html"), 403
        return f(*a, **k)
    return w

# Header keamanan yang ditambahkan ke setiap respons
@app.after_request
def security_headers(r):
    r.headers["X-Frame-Options"] = "DENY"            # anti clickjacking
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "same-origin"
    if "user" in session: r.headers["Cache-Control"] = "no-store"
    return r

# batas percobaan login: 5x gagal = tunggu 5 menit (disimpan di memori, cukup untuk 1 worker)
GAGAL, MAKS, JEDA = {}, 5, 300

# ===== 5. LOGIN DAN LOGOUT =====
@app.route("/login", methods=["GET", "POST"])
def login():
    err = None
    if request.method == "POST":
        name = request.form.get("username", "").strip().lower()
        # Hitung kegagalan dalam 5 menit terakhir (per alamat IP + username)
        key = (request.remote_addr, name)
        recent = [t for t in GAGAL.get(key, []) if time.time() - t < JEDA]
        # Sudah 5 kali gagal: tolak
        if len(recent) >= MAKS:
            audit("LOGIN_DIBLOKIR", "username=" + name, user="-", role="-")
            csrf()
            return render_template("login.html", err="Terlalu banyak percobaan. Coba lagi 5 menit."), 429
        # Cari user, lalu cocokkan password dengan hash-nya
        u = db().execute("SELECT * FROM users WHERE username=?", (name,)).fetchone()
        if u and check_password_hash(u["pw"], request.form.get("password", "")):
            # Login berhasil: hapus hitungan gagal, buat session baru
            GAGAL.pop(key, None)
            t = session.get("t"); session.clear(); session["t"] = t
            session.update(user=u["username"], uid=u["id"], role=u["role"])
            audit("LOGIN_OK", user=u["username"], role=u["role"])
            return redirect(url_for("dashboard"))
        # Login gagal: catat percobaannya
        GAGAL[key] = recent + [time.time()]
        audit("LOGIN_GAGAL", "username=" + request.form.get("username", ""), user="-", role="-")
        err = "Username atau password salah."
    csrf()
    return render_template("login.html", err=err)

# Keluar: session dihapus
@app.post("/logout")
def logout():
    if "user" in session: audit("LOGOUT")
    session.clear(); return redirect(url_for("login"))

# ===== 6. FITUR UNTUK USER DAN ADMIN =====
# DASHBOARD: ADMIN melihat semua sewa, USER hanya miliknya sendiri
@app.route("/")
@login_required
def dashboard():
    adm = session["role"] == "ADMIN"
    q = "SELECT r.*, m.nama, m.plat, m.tarif, u.username FROM rentals r JOIN motors m ON m.id=r.motor_id JOIN users u ON u.id=r.user_id"
    rows = db().execute(q + ("" if adm else " WHERE r.user_id=?") + " ORDER BY r.id DESC", () if adm else (session["uid"],)).fetchall()
    # lalu = sudah hari ke berapa, telat = lewat jatuh tempo
    allr = [dict(r, lalu=min(r["hari"], (date.today() - date.fromisoformat(r["mulai"])).days + 1),
                 telat=(date.today() - date.fromisoformat(r["mulai"])).days + 1 > r["hari"]) for r in rows]
    rentals = [r for r in allr if r["selesai"] is None]   # sewa yang masih berjalan
    history = [r for r in allr if r["selesai"]][:20]      # riwayat: sewa yang sudah selesai
    tot = db().execute("SELECT COUNT(*) FROM motors").fetchone()[0]
    out = db().execute("SELECT COUNT(*) FROM motors WHERE status='disewa'").fetchone()[0]
    # Biaya = lama sewa x tarif per hari
    biaya = lambda rs: sum(r["hari"] * r["tarif"] for r in rs)
    return render_template("dashboard.html", rentals=rentals, history=history, tot=tot, out=out,
                           pct=round(out / tot * 100) if tot else 0,
                           berjalan=biaya(rentals),
                           belum=biaya([r for r in allr if not r["lunas"]]),
                           dibayar=biaya([r for r in allr if r["lunas"]]))

# PAPAN KUNCI: daftar motor, bisa disaring (semua / tersedia / disewa)
@app.route("/armada")
@login_required
def armada():
    f = request.args.get("f", "all")
    sql = "SELECT m.*, (SELECT u.username FROM rentals r JOIN users u ON u.id=r.user_id WHERE r.motor_id=m.id ORDER BY r.id DESC LIMIT 1) AS pemakai FROM motors m"
    args = ()
    if f in ("tersedia", "disewa"): sql, args = sql + " WHERE m.status=?", (f,)
    return render_template("armada.html", motors=db().execute(sql, args).fetchall(), f=f)

# SEWA MOTOR: lama sewa 1 sampai 14 hari
@app.post("/sewa/<int:mid>")
@login_required
def sewa(mid):
    hari = request.form.get("hari", type=int)
    m = db().execute("SELECT * FROM motors WHERE id=? AND status='tersedia'", (mid,)).fetchone()
    if not m or not hari or not 1 <= hari <= 14: abort(400)
    # atomik: kalau dua orang klik bersamaan, hanya satu yang berhasil
    if db().execute("UPDATE motors SET status='disewa' WHERE id=? AND status='tersedia'", (mid,)).rowcount != 1: abort(400)
    db().execute("INSERT INTO rentals(user_id,motor_id,hari,mulai) VALUES(?,?,?,?)", (session["uid"], mid, hari, date.today().isoformat()))
    db().commit(); audit("SEWA", "%s, %d hari" % (m["nama"], hari)); flash("Kunci %s sudah di tanganmu" % m["nama"])
    return redirect(url_for("armada"))

# ===== 7. FITUR KHUSUS ADMIN =====
# Halaman admin: daftar motor dan 50 log terbaru
@app.route("/admin")
@admin_required
def admin():
    e = request.args.get("edit", type=int)
    lf = request.args.get("log", "all")
    warn = "event IN ('LOGIN_GAGAL','LOGIN_DIBLOKIR','AKSES_DITOLAK')"
    logs = db().execute("SELECT * FROM audit" + (" WHERE " + warn if lf == "warn" else "") + " ORDER BY id DESC LIMIT 50").fetchall()
    nwarn = db().execute("SELECT COUNT(*) FROM audit WHERE " + warn).fetchone()[0]
    return render_template("admin.html", logs=logs, lf=lf, nwarn=nwarn, motors=db().execute("SELECT * FROM motors").fetchall(),
                           edit=db().execute("SELECT * FROM motors WHERE id=?", (e,)).fetchone() if e else None)

# Tambah motor baru, atau ubah motor kalau ada id
@app.post("/admin/save")
@admin_required
def save():
    f = request.form; nama, plat = f.get("nama", "").strip(), f.get("plat", "").strip().upper()
    tarif, status, mid = f.get("tarif", type=int), f.get("status"), f.get("id", type=int)
    if not nama or not plat or not tarif or tarif < 10000 or status not in ("tersedia", "disewa"): abort(400)
    if mid:
        db().execute("UPDATE motors SET nama=?,plat=?,tarif=?,status=? WHERE id=?", (nama, plat, tarif, status, mid))
        if status == "tersedia":   # motor dikembalikan: tutup sewa yang masih berjalan
            db().execute("UPDATE rentals SET selesai=date('now') WHERE motor_id=? AND selesai IS NULL", (mid,))
    else: db().execute("INSERT INTO motors(nama,plat,tarif,status) VALUES(?,?,?,?)", (nama, plat, tarif, status))
    db().commit(); audit("MOTOR_SIMPAN", "%s (%s)" % (nama, plat)); flash("Motor disimpan"); return redirect(url_for("admin"))

# Konfirmasi motor sudah kembali
@app.post("/admin/kembali/<int:rid>")
@admin_required
def kembali(rid):
    r = db().execute("SELECT * FROM rentals WHERE id=? AND selesai IS NULL", (rid,)).fetchone()
    if not r: abort(400)
    db().execute("UPDATE rentals SET selesai=date('now') WHERE id=?", (rid,))
    db().execute("UPDATE motors SET status='tersedia' WHERE id=?", (r["motor_id"],))
    db().commit(); audit("SEWA_SELESAI", "motor_id=%d" % r["motor_id"]); flash("Motor dikembalikan")
    return redirect(url_for("dashboard"))

# Tandai pembayaran lunas
@app.post("/admin/lunas/<int:rid>")
@admin_required
def lunas(rid):
    r = db().execute("SELECT r.*, m.tarif FROM rentals r JOIN motors m ON m.id=r.motor_id WHERE r.id=? AND r.lunas=0", (rid,)).fetchone()
    if not r: abort(400)
    db().execute("UPDATE rentals SET lunas=1 WHERE id=?", (rid,)); db().commit()
    audit("PEMBAYARAN_LUNAS", "sewa_id=%d, Rp %d" % (rid, r["hari"] * r["tarif"])); flash("Pembayaran ditandai lunas")
    return redirect(url_for("dashboard"))

# Hapus motor (ditolak kalau masih disewa atau belum lunas)
@app.post("/admin/hapus/<int:mid>")
@admin_required
def hapus(mid):
    if db().execute("SELECT 1 FROM rentals WHERE motor_id=? AND (selesai IS NULL OR lunas=0)", (mid,)).fetchone():
        flash("Motor masih disewa atau ada tagihan belum lunas"); return redirect(url_for("admin"))
    audit("MOTOR_HAPUS", "id=%d" % mid)
    db().execute("DELETE FROM rentals WHERE motor_id=?", (mid,)); db().execute("DELETE FROM motors WHERE id=?", (mid,))
    db().commit(); flash("Motor dihapus"); return redirect(url_for("admin"))

# ===== 8. MENJALANKAN APLIKASI =====
init_db()
if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)