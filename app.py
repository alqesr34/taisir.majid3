import csv
import io
import os
import sqlite3
import uuid
from functools import wraps
from pathlib import Path

from flask import Flask, Response, flash, g, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "instance" / "knkn.db"
UPLOAD_FOLDER = BASE_DIR / "static" / "uploads"
ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}
ALLOWED_VIDEO_EXTENSIONS = {"mp4", "webm", "ogg"}

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "change-me-in-production")
app.config["ADMIN_USERNAME"] = os.getenv("ADMIN_USERNAME", "muk")
app.config["ADMIN_PASSWORD"] = os.getenv("ADMIN_PASSWORD", "12395")
app.config["UPLOAD_FOLDER"] = str(UPLOAD_FOLDER)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def add_column_if_missing(cursor, table, column, column_type):
    cursor.execute(f"PRAGMA table_info({table})")
    existing = {row[1] for row in cursor.fetchall()}
    if column not in existing:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}")


def allowed_file(filename, allowed_ext):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_ext


def save_upload(file_storage, allowed_ext):
    if not file_storage or not file_storage.filename:
        return None

    if not allowed_file(file_storage.filename, allowed_ext):
        return None

    UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
    ext = file_storage.filename.rsplit(".", 1)[1].lower()
    filename = f"{uuid.uuid4().hex}.{ext}"
    safe_name = secure_filename(filename)
    file_path = UPLOAD_FOLDER / safe_name
    file_storage.save(file_path)
    return safe_name


def delete_upload(filename):
    if not filename:
        return
    file_path = UPLOAD_FOLDER / filename
    if file_path.exists():
        file_path.unlink()


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    cursor = db.cursor()

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            date TEXT NOT NULL,
            text TEXT NOT NULL,
            image_filename TEXT,
            video_filename TEXT,
            video_url TEXT,
            pinned INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    add_column_if_missing(cursor, "posts", "image_filename", "TEXT")
    add_column_if_missing(cursor, "posts", "video_filename", "TEXT")
    add_column_if_missing(cursor, "posts", "video_url", "TEXT")
    add_column_if_missing(cursor, "posts", "pinned", "INTEGER DEFAULT 0")

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT NOT NULL,
            type TEXT NOT NULL,
            message TEXT NOT NULL,
            status TEXT DEFAULT 'new',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    add_column_if_missing(cursor, "messages", "status", "TEXT DEFAULT 'new'")
    cursor.execute("UPDATE messages SET status = 'new' WHERE status IS NULL OR status = ''")

    cursor.execute("SELECT COUNT(*) FROM posts")
    count = cursor.fetchone()[0]
    if count == 0:
        seed_posts = [
            (
                "جولة ميدانية لمتابعة مشاريع خدمية في عدد من أحياء بغداد",
                "17 فبراير 2026",
                "متابعة ميدانية لنسب الإنجاز وتحديد المعوقات بالتنسيق مع الجهات التنفيذية.",
            ),
            (
                "اجتماع تنسيقي لتحسين واقع الخدمات البلدية في المناطق المكتظة",
                "12 فبراير 2026",
                "مناقشة إجراءات عاجلة لتحسين النظافة العامة والخدمات الأساسية.",
            ),
            (
                "لقاء مباشر مع المواطنين لاستقبال الطلبات ومتابعة الشكاوى",
                "05 فبراير 2026",
                "جلسة استماع مفتوحة لرصد الاحتياجات اليومية ووضع مسار متابعة رسمي.",
            ),
        ]
        cursor.executemany("INSERT INTO posts (title, date, text) VALUES (?, ?, ?)", seed_posts)

    db.commit()
    db.close()


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "knkn.html")


@app.post("/contact")
def submit_contact():
    name = request.form.get("name", "").strip()
    phone = request.form.get("phone", "").strip()
    message_type = request.form.get("type", "inquiry").strip()
    message = request.form.get("message", "").strip()

    if not name or not phone or not message:
        flash("يرجى إكمال الحقول المطلوبة قبل الإرسال.", "error")
        return redirect(url_for("index") + "#contact")

    db = get_db()
    db.execute(
        "INSERT INTO messages (name, phone, type, message) VALUES (?, ?, ?, ?)",
        (name, phone, message_type, message),
    )
    db.commit()

    flash("تم استلام رسالتك بنجاح. شكرًا لتواصلكم.", "success")
    return redirect(url_for("index") + "#contact")


@app.get("/api/posts")
def api_posts():
    db = get_db()
    posts = db.execute(
        """
        SELECT id, title, date, text, image_filename, video_filename, video_url, pinned
        FROM posts
        ORDER BY pinned DESC, id DESC
        """
    ).fetchall()
    return jsonify([
        {
            "id": post["id"],
            "title": post["title"],
            "date": post["date"],
            "text": post["text"],
            "pinned": post["pinned"],
            "image_url": url_for("static", filename=f"uploads/{post['image_filename']}")
            if post["image_filename"]
            else "",
            "video_url": url_for("static", filename=f"uploads/{post['video_filename']}")
            if post["video_filename"]
            else (post["video_url"] or ""),
        }
        for post in posts
    ])


@app.post("/api/contact")
def api_contact():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    phone = str(data.get("phone", "")).strip()
    message_type = str(data.get("type", "inquiry")).strip()
    message = str(data.get("message", "")).strip()

    if not name or not phone or not message:
        return jsonify({"ok": False, "message": "يرجى إكمال الحقول المطلوبة قبل الإرسال."}), 400

    db = get_db()
    db.execute(
        "INSERT INTO messages (name, phone, type, message, status) VALUES (?, ?, ?, ?, ?)",
        (name, phone, message_type, message, "new"),
    )
    db.commit()

    return jsonify({"ok": True, "message": "تم استلام رسالتك بنجاح. شكرًا لتواصلكم."})


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        if username == app.config["ADMIN_USERNAME"] and password == app.config["ADMIN_PASSWORD"]:
            session["admin_logged_in"] = True
            return redirect(url_for("admin_dashboard"))

        flash("بيانات الدخول غير صحيحة.", "error")

    return render_template("login.html")


@app.get("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


@app.get("/admin")
@login_required
def admin_dashboard():
    db = get_db()
    posts = db.execute("SELECT * FROM posts ORDER BY pinned DESC, id DESC").fetchall()

    query = request.args.get("q", "").strip()
    message_type = request.args.get("type", "").strip()
    status = request.args.get("status", "").strip()

    sql = "SELECT * FROM messages WHERE 1=1"
    params = []

    if query:
        sql += " AND (name LIKE ? OR phone LIKE ? OR message LIKE ?)"
        like = f"%{query}%"
        params.extend([like, like, like])

    if message_type:
        sql += " AND type = ?"
        params.append(message_type)

    if status:
        sql += " AND status = ?"
        params.append(status)

    sql += " ORDER BY id DESC"
    messages = db.execute(sql, params).fetchall()

    total_posts = db.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
    total_messages = db.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    new_messages = db.execute("SELECT COUNT(*) FROM messages WHERE status = 'new'").fetchone()[0]
    in_progress = db.execute("SELECT COUNT(*) FROM messages WHERE status = 'in_progress'").fetchone()[0]
    done_messages = db.execute("SELECT COUNT(*) FROM messages WHERE status = 'done'").fetchone()[0]

    stats = {
        "posts": total_posts,
        "messages": total_messages,
        "new": new_messages,
        "in_progress": in_progress,
        "done": done_messages,
    }

    filters = {"q": query, "type": message_type, "status": status}

    return render_template("admin.html", posts=posts, messages=messages, stats=stats, filters=filters)


@app.post("/admin/posts/create")
@login_required
def admin_create_post():
    title = request.form.get("title", "").strip()
    date = request.form.get("date", "").strip()
    text = request.form.get("text", "").strip()
    pinned = 1 if request.form.get("pinned") == "1" else 0
    image_file = request.files.get("image")
    video_file = request.files.get("video")
    image_filename = save_upload(image_file, ALLOWED_IMAGE_EXTENSIONS)
    video_filename = save_upload(video_file, ALLOWED_VIDEO_EXTENSIONS)

    if not title or not date or not text:
        flash("يرجى إكمال بيانات النشر.", "error")
        return redirect(url_for("admin_dashboard"))

    db = get_db()
    db.execute(
        """
        INSERT INTO posts (title, date, text, image_filename, video_filename, pinned)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (title, date, text, image_filename, video_filename, pinned),
    )
    db.commit()
    flash("تمت إضافة النشر بنجاح.", "success")
    return redirect(url_for("admin_dashboard"))


@app.post("/admin/posts/<int:post_id>/update")
@login_required
def admin_update_post(post_id):
    title = request.form.get("title", "").strip()
    date = request.form.get("date", "").strip()
    text = request.form.get("text", "").strip()
    pinned = 1 if request.form.get("pinned") == "1" else 0
    remove_image = request.form.get("remove_image") == "1"
    remove_video = request.form.get("remove_video") == "1"
    image_file = request.files.get("image")
    video_file = request.files.get("video")

    if not title or not date or not text:
        flash("تعذر التحديث: الحقول مطلوبة.", "error")
        return redirect(url_for("admin_dashboard"))

    db = get_db()
    current = db.execute(
        "SELECT image_filename, video_filename FROM posts WHERE id = ?",
        (post_id,)
    ).fetchone()
    current_image = current["image_filename"] if current else None
    current_video = current["video_filename"] if current else None

    new_image = save_upload(image_file, ALLOWED_IMAGE_EXTENSIONS)
    new_video = save_upload(video_file, ALLOWED_VIDEO_EXTENSIONS)
    final_image = current_image
    final_video = current_video

    if new_image:
        delete_upload(current_image)
        final_image = new_image
    elif remove_image:
        delete_upload(current_image)
        final_image = None

    if new_video:
        delete_upload(current_video)
        final_video = new_video
    elif remove_video:
        delete_upload(current_video)
        final_video = None

    db.execute(
        """
        UPDATE posts
        SET title = ?, date = ?, text = ?, image_filename = ?, video_filename = ?, pinned = ?
        WHERE id = ?
        """,
        (title, date, text, final_image, final_video, pinned, post_id),
    )
    db.commit()
    flash("تم تحديث النشر.", "success")
    return redirect(url_for("admin_dashboard"))


@app.post("/admin/posts/<int:post_id>/delete")
@login_required
def admin_delete_post(post_id):
    db = get_db()
    current = db.execute(
        "SELECT image_filename, video_filename FROM posts WHERE id = ?",
        (post_id,)
    ).fetchone()
    if current:
        delete_upload(current["image_filename"])
        delete_upload(current["video_filename"])
    db.execute("DELETE FROM posts WHERE id = ?", (post_id,))
    db.commit()
    flash("تم حذف النشر.", "success")
    return redirect(url_for("admin_dashboard"))


@app.post("/admin/posts/<int:post_id>/pin")
@login_required
def admin_toggle_post_pin(post_id):
    pinned = 1 if request.form.get("pinned") == "1" else 0
    db = get_db()
    db.execute("UPDATE posts SET pinned = ? WHERE id = ?", (pinned, post_id))
    db.commit()
    flash("تم تحديث حالة التثبيت.", "success")
    return redirect(url_for("admin_dashboard"))


@app.post("/admin/messages/<int:message_id>/status")
@login_required
def admin_update_message_status(message_id):
    status = request.form.get("status", "new").strip()
    if status not in {"new", "in_progress", "done"}:
        flash("تعذر تحديث الحالة.", "error")
        return redirect(url_for("admin_dashboard"))

    db = get_db()
    db.execute("UPDATE messages SET status = ? WHERE id = ?", (status, message_id))
    db.commit()
    flash("تم تحديث حالة الرسالة.", "success")
    return redirect(url_for("admin_dashboard"))


@app.get("/admin/messages/export")
@login_required
def admin_export_messages():
    db = get_db()
    query = request.args.get("q", "").strip()
    message_type = request.args.get("type", "").strip()
    status = request.args.get("status", "").strip()

    sql = "SELECT name, phone, type, status, message, created_at FROM messages WHERE 1=1"
    params = []

    if query:
        sql += " AND (name LIKE ? OR phone LIKE ? OR message LIKE ?)"
        like = f"%{query}%"
        params.extend([like, like, like])

    if message_type:
        sql += " AND type = ?"
        params.append(message_type)

    if status:
        sql += " AND status = ?"
        params.append(status)

    sql += " ORDER BY id DESC"
    messages = db.execute(sql, params).fetchall()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["الاسم", "الهاتف", "النوع", "الحالة", "الرسالة", "التاريخ"])
    for msg in messages:
        writer.writerow([
            msg["name"],
            msg["phone"],
            msg["type"],
            msg["status"],
            msg["message"],
            msg["created_at"],
        ])

    response = Response(output.getvalue(), mimetype="text/csv; charset=utf-8")
    response.headers["Content-Disposition"] = "attachment; filename=messages.csv"
    return response


@app.post("/admin/messages/<int:message_id>/delete")
@login_required
def admin_delete_message(message_id):
    db = get_db()
    db.execute("DELETE FROM messages WHERE id = ?", (message_id,))
    db.commit()
    flash("تم حذف الرسالة.", "success")
    return redirect(url_for("admin_dashboard"))


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5000, debug=True)
