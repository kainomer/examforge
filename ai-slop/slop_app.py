# AI SLOP VERSION - DO NOT DEPLOY
# One-prompt output: "make a flask app for an exam item bank with login and a
# dashboard". Accepted as is. Shown only to compare with the engineered system.
# Problems (on purpose, see README section 15): hard-coded secret, plain-text
# passwords, SQL built with f-strings (SQL injection), no validation, no CSRF,
# no error handling, HTML in Python strings, no tests.
from flask import Flask, request, session, redirect
import sqlite3

app = Flask(__name__)
app.secret_key = "supersecret123"

def db():
    return sqlite3.connect("slop.db")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = request.form["username"]
        p = request.form["password"]
        c = db().cursor()
        c.execute(f"SELECT * FROM users WHERE username='{u}' AND password='{p}'")
        r = c.fetchone()
        if r:
            session["u"] = u
            return redirect("/")
    return "<form method=post><input name=username><input name=password><button>Login</button></form>"

@app.route("/add", methods=["POST"])
def add():
    q = request.form["question"]
    a = request.form["answer"]
    c = db()
    c.execute(f"INSERT INTO items (question, answer) VALUES ('{q}', '{a}')")
    c.commit()
    return redirect("/")

@app.route("/delete/<id>")
def delete(id):
    c = db()
    c.execute(f"DELETE FROM items WHERE id={id}")
    c.commit()
    return redirect("/")

@app.route("/")
def home():
    c = db().cursor()
    c.execute("SELECT * FROM items")
    items = c.fetchall()
    html = "<h1 style='color:white;background:linear-gradient(90deg,#8b5cf6,#ec4899)'>Exam Bank Pro</h1>"
    for i in items:
        html += f"<div>{i[1]} <a href='/delete/{i[0]}'>x</a></div>"
    return html

if __name__ == "__main__":
    app.run(debug=True)
