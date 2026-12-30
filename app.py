import os, json, sqlite3, secrets
from functools import wraps
from flask import Flask, request, jsonify, session, g
from werkzeug.security import generate_password_hash as hp, check_password_hash as cp
import ai

app = Flask(__name__, static_folder="static")
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)
app.config.update(MAX_CONTENT_LENGTH=2*1024*1024, SESSION_COOKIE_SAMESITE="Lax")
DB = os.getenv("DB", "career.db")
SCHEMA = """
create table if not exists users(id integer primary key,name text,email text unique,pw text,mentor int);
create table if not exists plans(user int primary key,data text);
create table if not exists progress(user int,skill text,done int,rating int,primary key(user,skill));
create table if not exists reviews(id integer primary key,user int,note text,reply text);
"""
def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB); g.db.row_factory = sqlite3.Row; g.db.executescript(SCHEMA)
    return g.db
@app.teardown_appcontext
def close(_):
    if "db" in g: g.db.close()
def q(sql, *a):
    cur = db().execute(sql, a); rows = cur.fetchall(); db().commit(); return rows
def fail(msg, code=400): return jsonify(error=msg), code
def body(): return request.get_json(silent=True) or {}
def login(f):
    @wraps(f)
    def w(*a, **k):
        u = q("select * from users where id=?", session.get("uid"))
        if not u: return fail("Please sign in first.", 401)
        g.user = u[0]; return f(*a, **k)
    return w

@app.get("/")
def home(): return app.send_static_file("index.html")
@app.get("/api/roles")
def roles(): return jsonify(ai.ROLES)

@app.post("/api/register")
def register():
    d = body()
    name, email, pw = str(d.get("name","")).strip(), str(d.get("email","")).strip().lower(), str(d.get("password",""))
    if not d.get("consent"): return fail("Tick the consent box to create an account.")
    if not name or "@" not in email or len(pw) < 8: return fail("Enter a name, an email and 8+ character password.")
    code = os.getenv("MENTOR_CODE")
    try: q("insert into users(name,email,pw,mentor) values(?,?,?,?)", name, email, hp(pw), int(bool(code) and d.get("code")==code))
    except sqlite3.IntegrityError: return fail("That email is already registered.")
    return signin()

@app.post("/api/login")
def signin():
    d = body()
    u = q("select * from users where email=?", str(d.get("email","")).strip().lower())
    if not u or not cp(u[0]["pw"], str(d.get("password",""))): return fail("Wrong email or password.", 401)
    session["uid"] = u[0]["id"]
    return jsonify(name=u[0]["name"], mentor=u[0]["mentor"])

@app.post("/api/logout")
def logout(): session.clear(); return jsonify(ok=True)

@app.post("/api/resume")
def resume():
    f = request.files.get("file")
    if not f: return fail("Choose a PDF or TXT file.")
    try:
        if f.filename.lower().endswith(".pdf"):
            from pypdf import PdfReader
            text = " ".join(p.extract_text() or "" for p in PdfReader(f.stream).pages)
        else: text = f.read().decode("utf-8", "ignore")
    except Exception: return fail("Could not read that file.")
    return jsonify(skills=ai.extract(text))

def peer_likes(uid, gaps):
    """Collaborative filtering: ratings from users who share at least one gap."""
    out = {}
    for s in gaps:
        for r in q("select skill,count(*) n from progress where rating>=4 and user!=? and user in (select user from progress where skill=?) group by skill", uid, s):
            out[r["skill"]] = max(out.get(r["skill"],0), r["n"])
    return out

@app.post("/api/match")
def match():
    text = str(body().get("text",""))[:5000]
    if not text.strip(): return fail("Enter your skills first.")
    return jsonify(ai.match(text))

@app.post("/api/analyse")
def analyse():
    d = body(); role = d.get("role"); text = str(d.get("text",""))[:5000]
    if role not in ai.ROLES or not text.strip(): return fail("Pick a role and describe your skills.")
    uid = session.get("uid", 0)
    done = [r["skill"] for r in q("select skill from progress where user=? and done=1", uid)]
    res = ai.analyse(", ".join([text]+done), role)
    recs = ai.recommend(res, peer_likes(uid, res["gaps"]))
    out = {**res, "recs":recs, "roadmap":ai.roadmap(res, recs), "people":ai.PEOPLE[role]}
    if uid: q("insert or replace into plans values(?,?)", uid, json.dumps({**out,"text":text,"edu":d.get("edu",{})}))
    return jsonify(out)

@app.get("/api/me")
@login
def me():
    plan = q("select data from plans where user=?", g.user["id"])
    sql = "select r.id,r.note,r.reply,u.name,p.data from reviews r join users u on u.id=r.user left join plans p on p.user=r.user"
    rows = q(sql) if g.user["mentor"] else q(sql+" where r.user=?", g.user["id"])
    return jsonify(name=g.user["name"], mentor=g.user["mentor"],
        plan=json.loads(plan[0]["data"]) if plan else None,
        progress={r["skill"]:dict(r) for r in q("select * from progress where user=?", g.user["id"])},
        reviews=[dict(r) for r in rows])

@app.post("/api/progress")
@login
def progress():
    d = body(); rating = d.get("rating", 0)
    if d.get("skill") not in ai.SKILLS or rating not in range(6): return fail("Invalid progress.")
    q("insert or replace into progress values(?,?,?,?)", g.user["id"], d["skill"], int(bool(d.get("done"))), rating)
    return jsonify(ok=True)

@app.post("/api/review")
@login
def review():
    d = body(); text = str(d.get("text","")).strip()[:1000]
    if not text: return fail("Write a message first.")
    if d.get("id"):
        if not g.user["mentor"]: return fail("Mentors only.", 403)
        q("update reviews set reply=? where id=?", text, d["id"])
    else: q("insert into reviews(user,note) values(?,?)", g.user["id"], text)
    return jsonify(ok=True)

@app.post("/api/delete")
@login
def delete():
    if not request.is_json: return fail("Invalid request.")
    for t in ("plans","progress","reviews"): q(f"delete from {t} where user=?", g.user["id"])
    q("delete from users where id=?", g.user["id"]); session.clear()
    return jsonify(ok=True)

if __name__ == "__main__": app.run(debug=False)
