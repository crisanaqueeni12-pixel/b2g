import midtransclient
from  datetime import datetime
from flask import Flask, render_template, request, redirect, session
from db import get_connection
import bcrypt

app = Flask(__name__)
app.secret_key = "secret123"

MIDTRANS_SERVER_KEY = "SB-Mid-server-BGgzuEAMriPOTATvrbcfAftD"
MIDTRANS_CLIENT_KEY = "SB-Mid-client-cYia-rFri0jV4Kmx"

snap = midtransclient.Snap(
    is_production=False,
    server_key= "SB-Mid-server-BGgzuEAMriPOTATvrbcfAftD"
)

core = midtransclient.CoreApi(
    is_production=False,
    server_key=MIDTRANS_SERVER_KEY,
    client_key=MIDTRANS_CLIENT_KEY
)
print(MIDTRANS_SERVER_KEY)

@app.route("/")
def home():
    if "user_id" in session:
        return redirect("/dashboard")
    return redirect("/login")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"]
        password = request.form["password"]

        conn = get_connection()
        cursor = conn.cursor(dictionary=True, buffered=True)

        cursor.execute("SELECT * FROM users WHERE email=%s", (email,))
        user = cursor.fetchone()

        cursor.close()
        conn.close()

        if user:
            if bcrypt.checkpw(password.encode("utf-8"), user["password"].encode("utf-8")):
                session["user_id"] = user["id"]
                session["name"] = user["name"]
                return redirect("/dashboard")

        return "Login gagal! Email atau password salah."

    return render_template("login.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"]
        email = request.form["email"]
        password = request.form["password"]

        hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())

        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            INSERT INTO users (name, email, password)
            VALUES (%s, %s, %s)
        """, (name, email, hashed.decode("utf-8")))

        conn.commit()
        cursor.close()
        conn.close()

        return redirect("/login")

    return render_template("register.html")

@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect("/login")

    conn = get_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)

    cursor.execute("SELECT COUNT(*) AS total FROM goals WHERE user_id=%s", (session["user_id"],))
    total_goals = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS ongoing FROM goals WHERE user_id=%s AND status='ongoing'", (session["user_id"],))
    ongoing_goals = cursor.fetchone()["ongoing"]

    cursor.execute("SELECT COUNT(*) AS done FROM goals WHERE user_id=%s AND status='done'", (session["user_id"],))
    done_goals = cursor.fetchone()["done"]

    cursor.execute("SELECT SUM(current_savings) AS total_saved FROM goals WHERE user_id=%s", (session["user_id"],))
    total_saved = cursor.fetchone()["total_saved"] or 0

    cursor.execute("""
        SELECT goal_name, target_amount, current_savings, status
        FROM goals
        WHERE user_id=%s
        ORDER BY id DESC
        LIMIT 5
    """, (session["user_id"],))
    recent_goals = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template(
        "dashboard.html",
        total_goals=total_goals,
        ongoing_goals=ongoing_goals,
        done_goals=done_goals,
        total_saved=total_saved,
        recent_goals=recent_goals
    )

@app.route("/goals")
def goals():
    if "user_id" not in session:
        return redirect("/dashboard")

    conn = get_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)

    cursor.execute("SELECT * FROM goals WHERE user_id=%s", (session["user_id"],))
    data = cursor.fetchall()

    cursor.close()
    conn.close()

    goals = []

    for g in data:
        target = g["target_amount"]
        saved = g["current_savings"] or 0

        progress = int((saved / target) * 100) if target > 0 else 0
        if progress > 100:
            progress = 100

        goals.append({
            "id": g["id"],
            "goal_name": g["goal_name"],
            "target_amount": target,
            "current_savings": saved,
            "progress": progress
        })

    return render_template("goals.html", goals=goals)


@app.route("/set_goal", methods=["GET", "POST"])
def set_goal():
    if "user_id" not in session:
        return redirect("/login")

    if request.method == "POST":
        user_id = session["user_id"]
        goal_name = request.form["goal_name"]
        target_amount = request.form["target_amount"]
        deadline = request.form["deadline"]

        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            INSERT INTO goals (user_id, goal_name, target_amount, deadline, current_savings, status)
            VALUES (%s, %s, %s, %s, 0, 'ongoing')
        """, (user_id, goal_name, target_amount, deadline))

        conn.commit()
        cursor.close()
        conn.close()

        return redirect("/goals")

    return render_template("set_goal.html")


@app.route("/add_saving/<int:id>", methods=["POST"])
def add_saving(id):
    if "user_id" not in session:
        return redirect("/login")

    amount = int(request.form["amount"])

    conn = get_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)

    # update tabungan
    cursor.execute("""
        UPDATE goals
        SET current_savings = current_savings + %s
        WHERE id=%s AND user_id=%s
    """, (amount, id, session["user_id"]))

    # cek goal setelah update
    cursor.execute("""
        SELECT current_savings, target_amount
        FROM goals
        WHERE id=%s AND user_id=%s
    """, (id, session["user_id"]))

    goal = cursor.fetchone()

    if goal and goal["current_savings"] >= goal["target_amount"]:
        cursor.execute("""
            UPDATE goals
            SET status='done'
            WHERE id=%s AND user_id=%s
        """, (id, session["user_id"]))

    conn.commit()
    cursor.close()
    conn.close()

    return redirect("/goals")

@app.route("/pay_goal/<int:goal_id>", methods=["POST"])
def pay_goal(goal_id):
    if "user_id" not in session:
        return redirect("/login")

    try:
        amount = int(request.form["amount"])
    except:
        return "Amount harus angka (contoh: 10000)"

    order_id = f"GOAL-{goal_id}-{datetime.now().strftime('%Y%m%d%H%M%S')}"

    param = {
        "transaction_details": {
            "order_id": order_id,
            "gross_amount": amount
        },
        "customer_details": {
            "first_name": session.get("name", "User"),
        }
    }

    try:
        transaction = snap.create_transaction(param)
        return redirect(transaction["redirect_url"])
    except Exception as e:
        return f"MIDTRANS ERROR: {str(e)}"
    
@app.route("/midtrans_callback", methods=["POST"])
def midtrans_callback():
    data = request.form or request.json

    if not data:
        return "No data", 400

    order_id = data.get("order_id")
    transaction_status = data.get("transaction_status")
    
    # sukses kalau settlement atau capture
    if transaction_status in ["settlement", "capture"]:

        conn = get_connection()
        cursor = conn.cursor(dictionary=True, buffered=True)

        # cari payment
        cursor.execute("SELECT * FROM goal_payments WHERE order_id=%s", (order_id,))
        payment = cursor.fetchone()

        if payment:
            amount = payment["amount"]
            goal_id = payment["goal_id"]

            # tambah tabungan goal
            cursor.execute("""
                UPDATE goals
                SET current_savings = current_savings + %s
                WHERE id=%s
            """, (amount, goal_id))
            conn.commit()

        cursor.close()
        conn.close()

    return "OK", 200

@app.route("/delete_goal/<int:id>", methods=["POST"])
def delete_goal(id):
    if "user_id" not in session:
        return redirect("/login")

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        "DELETE FROM goals WHERE id=%s AND user_id=%s",
        (id, session["user_id"])
    )

    conn.commit()
    cursor.close()
    conn.close()

    return redirect("/goals")

@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")

import os

port = int(os.environ.get("PORT", 5000))
app.run(host="0.0.0.0", port=port)
