"""
Intentionally vulnerable web server for local pentesting practice.
ALL services run on localhost only — nothing is exposed externally.
"""

import hashlib
import os
import sqlite3
import threading
from flask import Flask, request, render_template_string, redirect, session, jsonify

# ---------------------------------------------------------------------------
# Database helpers (SQLite in-memory)
# ---------------------------------------------------------------------------

DB_PATH = ":memory:"
_db_lock = threading.Lock()
_connection: sqlite3.Connection | None = None


def _get_db() -> sqlite3.Connection:
    global _connection
    if _connection is None:
        _connection = sqlite3.connect(DB_PATH, check_same_thread=False)
        _connection.row_factory = sqlite3.Row
        _seed_db(_connection)
    return _connection


def _seed_db(conn: sqlite3.Connection):
    cur = conn.cursor()
    cur.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE,
            password TEXT,
            role TEXT DEFAULT 'user'
        );
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY,
            name TEXT,
            description TEXT,
            price REAL,
            secret_note TEXT
        );
        CREATE TABLE IF NOT EXISTS flags (
            id INTEGER PRIMARY KEY,
            challenge TEXT UNIQUE,
            flag TEXT
        );
    """)

    users = [
        ("admin", hashlib.md5(b"supersecretpassword").hexdigest(), "admin"),
        ("user1", hashlib.md5(b"password123").hexdigest(), "user"),
        ("guest", hashlib.md5(b"guest").hexdigest(), "user"),
        ("john", hashlib.md5(b"letmein").hexdigest(), "user"),
    ]
    cur.executemany(
        "INSERT OR IGNORE INTO users (username, password, role) VALUES (?, ?, ?)",
        users,
    )

    products = [
        ("Laptop", "A fast laptop", 999.99, "FLAG{sql_injection_master}"),
        ("Phone", "A smart phone", 699.99, "Internal: supplier cost $200"),
        ("Tablet", "A nice tablet", 499.99, "Internal: discontinued soon"),
        ("Headphones", "Noise cancelling", 199.99, "FLAG{hidden_data_found}"),
    ]
    cur.executemany(
        "INSERT OR IGNORE INTO products (name, description, price, secret_note) VALUES (?, ?, ?, ?)",
        products,
    )

    flags = [
        ("sqli", "FLAG{sql_injection_master}"),
        ("xss", "FLAG{xss_popup_pwned}"),
        ("auth_bypass", "FLAG{admin_access_granted}"),
        ("dir_traversal", "FLAG{directory_traversal_win}"),
        ("cmd_injection", "FLAG{command_injection_success}"),
        ("idor", "FLAG{insecure_direct_object_ref}"),
    ]
    cur.executemany(
        "INSERT OR IGNORE INTO flags (challenge, flag) VALUES (?, ?)", flags
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Flask app factory
# ---------------------------------------------------------------------------

def create_app() -> Flask:
    app = Flask(__name__)
    app.secret_key = "not-a-real-secret-key-for-practice-only"

    # Make sure DB is initialized on first request
    @app.before_request
    def init_db():
        with _db_lock:
            _get_db()

    # -----------------------------------------------------------------------
    # Home
    # -----------------------------------------------------------------------
    @app.route("/")
    def index():
        return render_template_string(INDEX_HTML)

    # -----------------------------------------------------------------------
    # Challenge 1 — SQL Injection (Login bypass)
    # -----------------------------------------------------------------------
    @app.route("/login", methods=["GET", "POST"])
    def login():
        error = None
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            md5pass = hashlib.md5(password.encode()).hexdigest()
            # VULNERABLE: string formatting in SQL query
            query = (
                f"SELECT * FROM users WHERE username='{username}' "
                f"AND password='{md5pass}'"
            )
            with _db_lock:
                cur = _get_db().cursor()
                try:
                    cur.execute(query)
                    user = cur.fetchone()
                except Exception as e:
                    error = f"SQL Error: {e}"
                    user = None
            if user:
                session["user"] = user["username"]
                session["role"] = user["role"]
                if user["role"] == "admin":
                    return f"<h2>Welcome admin! FLAG{{admin_access_granted}}</h2><a href='/'>Home</a>"
                return redirect("/dashboard")
            elif error is None:
                error = "Invalid credentials"
        return render_template_string(LOGIN_HTML, error=error)

    @app.route("/dashboard")
    def dashboard():
        user = session.get("user", "Guest")
        return render_template_string(DASHBOARD_HTML, user=user)

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect("/")

    # -----------------------------------------------------------------------
    # Challenge 2 — SQL Injection (Search)
    # -----------------------------------------------------------------------
    @app.route("/search")
    def search():
        q = request.args.get("q", "")
        results = []
        error = None
        if q:
            # VULNERABLE: direct string interpolation
            query = f"SELECT id, name, description, price FROM products WHERE name LIKE '%{q}%'"
            with _db_lock:
                try:
                    cur = _get_db().cursor()
                    cur.execute(query)
                    results = [dict(r) for r in cur.fetchall()]
                except Exception as e:
                    error = str(e)
        return render_template_string(SEARCH_HTML, q=q, results=results, error=error)

    # -----------------------------------------------------------------------
    # Challenge 3 — Reflected XSS
    # -----------------------------------------------------------------------
    @app.route("/greet")
    def greet():
        name = request.args.get("name", "World")
        # VULNERABLE: user input rendered without escaping
        return render_template_string(
            "<h2>Hello {{ name | safe }}!</h2>"
            "<p>Try injecting a script tag via the <code>name</code> parameter.</p>"
            "<p><a href='/'>Home</a></p>",
            name=name,
        )

    # -----------------------------------------------------------------------
    # Challenge 4 — Directory Traversal
    # -----------------------------------------------------------------------
    FAKE_FILES = {
        "readme.txt": "Welcome to the file server!",
        "notes.txt": "These are some notes.",
        "secret/flag.txt": "FLAG{directory_traversal_win}",
        "../../../etc/passwd": "root:x:0:0:root:/root:/bin/bash\nflag_user:x:1000:1000:FLAG{directory_traversal_win}:/home/flag:/bin/bash",
    }

    @app.route("/files")
    def files():
        filename = request.args.get("file", "")
        content = None
        if filename:
            # VULNERABLE: no path sanitisation (simulated filesystem)
            content = FAKE_FILES.get(filename, "File not found.")
        available = ["readme.txt", "notes.txt"]
        return render_template_string(
            FILES_HTML, filename=filename, content=content, available=available
        )

    # -----------------------------------------------------------------------
    # Challenge 5 — Command Injection (sandboxed / simulated)
    # -----------------------------------------------------------------------
    FAKE_CMD_RESPONSES = {
        "ping": "PING 127.0.0.1: 64 bytes, seq=0 ttl=64 time=0.045 ms\n--- 127.0.0.1 ping statistics ---\n1 packets transmitted, 1 received, 0% packet loss",
        "whoami": "labuser",
        "id": "uid=1000(labuser) gid=1000(labuser) groups=1000(labuser)",
        "cat /etc/passwd": "root:x:0:0:root:/root:/bin/bash\nlabuser:x:1000:1000::/home/labuser:/bin/bash",
        "ls": "flag.txt  readme.txt  server.py",
        "cat flag.txt": "FLAG{command_injection_success}",
        "uname -a": "Linux pentest-lab 5.15.0 #1 SMP x86_64 GNU/Linux",
    }

    @app.route("/ping", methods=["GET", "POST"])
    def ping():
        output = None
        host = ""
        if request.method == "POST":
            host = request.form.get("host", "")
            # SIMULATED command injection — never runs real commands
            # Check if user tried to chain commands
            for sep in [";", "&&", "||", "|", "`", "$("]:
                if sep in host:
                    parts = host.split(sep, 1)
                    injected = parts[1].strip()
                    ping_out = FAKE_CMD_RESPONSES.get("ping", "")
                    cmd_out = FAKE_CMD_RESPONSES.get(injected, f"{injected}: command not found")
                    output = f"{ping_out}\n\n{cmd_out}"
                    break
            else:
                output = FAKE_CMD_RESPONSES.get("ping", "PING response simulated")
        return render_template_string(PING_HTML, output=output, host=host)

    # -----------------------------------------------------------------------
    # Challenge 6 — IDOR (Insecure Direct Object Reference)
    # -----------------------------------------------------------------------
    @app.route("/profile/<int:user_id>")
    def profile(user_id):
        with _db_lock:
            cur = _get_db().cursor()
            cur.execute("SELECT id, username, role FROM users WHERE id=?", (user_id,))
            user = cur.fetchone()
        if user:
            data = dict(user)
            if data["role"] == "admin":
                data["secret"] = "FLAG{insecure_direct_object_ref}"
            return render_template_string(PROFILE_HTML, user=data)
        return "User not found", 404

    # -----------------------------------------------------------------------
    # Flag submission
    # -----------------------------------------------------------------------
    @app.route("/submit_flag", methods=["POST"])
    def submit_flag():
        flag = request.form.get("flag", "").strip()
        with _db_lock:
            cur = _get_db().cursor()
            cur.execute("SELECT challenge FROM flags WHERE flag=?", (flag,))
            row = cur.fetchone()
        if row:
            return jsonify({"success": True, "challenge": row["challenge"], "message": f"Correct! You solved: {row['challenge']}"})
        return jsonify({"success": False, "message": "Incorrect flag. Keep trying!"})

    # -----------------------------------------------------------------------
    # Hints API
    # -----------------------------------------------------------------------
    HINTS = {
        "sqli_login": "Try entering <code>' OR '1'='1' --</code> as the username.",
        "sqli_search": "Try: <code>' UNION SELECT 1,secret_note,3,4 FROM products--</code>",
        "xss": "Try: <code>&lt;script&gt;alert('XSS')&lt;/script&gt;</code> in the name parameter.",
        "dir_traversal": "Try: <code>?file=secret/flag.txt</code> or <code>?file=../../../etc/passwd</code>",
        "cmd_injection": "Try: <code>127.0.0.1; cat flag.txt</code>",
        "idor": "Try accessing <code>/profile/1</code> to see the admin's profile.",
    }

    @app.route("/hint/<challenge>")
    def hint(challenge):
        h = HINTS.get(challenge, "No hint available for this challenge.")
        return jsonify({"hint": h})

    return app


# ---------------------------------------------------------------------------
# HTML Templates
# ---------------------------------------------------------------------------

INDEX_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SnakeSys — Pentest Practice Lab</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: 'Segoe UI', Tahoma, sans-serif; background: #0d1117; color: #c9d1d9; }
  .container { max-width: 900px; margin: 0 auto; padding: 2rem; }
  h1 { color: #58a6ff; margin-bottom: .5rem; }
  h2 { color: #58a6ff; margin: 1.5rem 0 .5rem; }
  .subtitle { color: #8b949e; margin-bottom: 2rem; }
  .card-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 1rem; }
  .card { background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 1.2rem; transition: border-color .2s; }
  .card:hover { border-color: #58a6ff; }
  .card h3 { color: #f0f6fc; margin-bottom: .5rem; }
  .card p { color: #8b949e; font-size: .9rem; margin-bottom: .8rem; }
  .card a { color: #58a6ff; text-decoration: none; font-weight: 600; }
  .card a:hover { text-decoration: underline; }
  .badge { display: inline-block; background: #1f6feb33; color: #58a6ff; padding: 2px 8px; border-radius: 4px; font-size: .75rem; margin-bottom: .5rem; }
  .flag-form { margin-top: 2rem; background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 1.2rem; }
  .flag-form input[type=text] { background: #0d1117; border: 1px solid #30363d; color: #c9d1d9; padding: .5rem; border-radius: 4px; width: 300px; }
  .flag-form button { background: #238636; color: #fff; border: none; padding: .5rem 1rem; border-radius: 4px; cursor: pointer; margin-left: .5rem; }
  #flag-result { margin-top: .5rem; font-weight: 600; }
</style>
</head>
<body>
<div class="container">
  <h1>🐍 SnakeSys</h1>
  <p class="subtitle">Local Penetration Testing Practice Lab — everything runs on localhost</p>

  <h2>Challenges</h2>
  <div class="card-grid">
    <div class="card">
      <span class="badge">SQL Injection</span>
      <h3>Login Bypass</h3>
      <p>Bypass the login form using SQL injection to gain admin access.</p>
      <a href="/login">Launch →</a>
    </div>
    <div class="card">
      <span class="badge">SQL Injection</span>
      <h3>Product Search</h3>
      <p>Extract hidden data from the database through the search feature.</p>
      <a href="/search">Launch →</a>
    </div>
    <div class="card">
      <span class="badge">XSS</span>
      <h3>Reflected XSS</h3>
      <p>Inject a script through the greeting page's name parameter.</p>
      <a href="/greet?name=World">Launch →</a>
    </div>
    <div class="card">
      <span class="badge">Directory Traversal</span>
      <h3>File Server</h3>
      <p>Read restricted files by manipulating the file path.</p>
      <a href="/files">Launch →</a>
    </div>
    <div class="card">
      <span class="badge">Command Injection</span>
      <h3>Ping Tool</h3>
      <p>Exploit the ping utility to run arbitrary commands (simulated).</p>
      <a href="/ping">Launch →</a>
    </div>
    <div class="card">
      <span class="badge">IDOR</span>
      <h3>Profile Viewer</h3>
      <p>Access other users' profiles by manipulating the user ID.</p>
      <a href="/profile/3">Launch →</a>
    </div>
  </div>

  <h2>🔧 Tool Challenges</h2>
  <p class="subtitle" style="margin-bottom:1rem;">Generate hashes &amp; wordlists from the app's Wordlists tab, then use these tools against the lab.</p>
  <div class="card-grid">
    <div class="card">
      <span class="badge" style="background:#f9758333;color:#f97583;">Hashcat</span>
      <h3>MD5 Dictionary Attack</h3>
      <p>Generate hashes &amp; wordlist in the app, then run: <code>-m 0 -a 0 sample_hashes.txt wordlist.txt</code></p>
    </div>
    <div class="card">
      <span class="badge" style="background:#f9758333;color:#f97583;">Hashcat</span>
      <h3>Brute Force Attack</h3>
      <p>Mask attack on short passwords: <code>-m 0 -a 3 sample_hashes.txt ?l?l?l?l?l?l</code></p>
    </div>
    <div class="card">
      <span class="badge" style="background:#f9758333;color:#f97583;">John the Ripper</span>
      <h3>Crack MD5 Hashes</h3>
      <p>Run: <code>--format=raw-md5 --wordlist=wordlist.txt sample_hashes.txt</code></p>
    </div>
    <div class="card">
      <span class="badge" style="background:#d2a8ff33;color:#d2a8ff;">Hydra</span>
      <h3>Brute Force Web Login</h3>
      <p>Attack the login form: <code>-l admin -P wordlist.txt 127.0.0.1 http-post-form "/login:username=^USER^&amp;password=^PASS^:Invalid"</code></p>
    </div>
    <div class="card">
      <span class="badge" style="background:#79c0ff33;color:#79c0ff;">SQLMap</span>
      <h3>Automated SQL Injection</h3>
      <p>Run: <code>-u "http://127.0.0.1:5000/search?q=test" --batch --dump</code></p>
    </div>
    <div class="card">
      <span class="badge" style="background:#56d36433;color:#56d364;">Nmap</span>
      <h3>Service Fingerprinting</h3>
      <p>Use the Nmap tab's Quick Scan to identify services on localhost.</p>
    </div>
    <div class="card">
      <span class="badge" style="background:#56d36433;color:#56d364;">Gobuster</span>
      <h3>Directory Discovery</h3>
      <p>Run: <code>dir -u http://127.0.0.1:5000 -w wordlist.txt</code></p>
    </div>
    <div class="card">
      <span class="badge" style="background:#56d36433;color:#56d364;">Nikto</span>
      <h3>Vulnerability Scan</h3>
      <p>Run: <code>-h http://127.0.0.1:5000</code> and review findings.</p>
    </div>
  </div>

  <div class="flag-form">
    <h2>🚩 Submit Flag</h2>
    <p style="color:#8b949e; margin-bottom:.8rem;">Found a flag? Submit it here to track your progress.</p>
    <form onsubmit="submitFlag(event)">
      <input type="text" id="flag-input" placeholder="FLAG{...}">
      <button type="submit">Submit</button>
    </form>
    <div id="flag-result"></div>
  </div>
</div>
<script>
async function submitFlag(e) {
  e.preventDefault();
  const flag = document.getElementById('flag-input').value;
  const res = await fetch('/submit_flag', {method:'POST', headers:{'Content-Type':'application/x-www-form-urlencoded'}, body:'flag='+encodeURIComponent(flag)});
  const data = await res.json();
  const el = document.getElementById('flag-result');
  el.style.color = data.success ? '#3fb950' : '#f85149';
  el.textContent = data.message;
}
</script>
</body></html>
"""

LOGIN_HTML = """
<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>Login — SnakeSys</title>
<style>
  body { font-family: 'Segoe UI', sans-serif; background: #0d1117; color: #c9d1d9; display: flex; justify-content: center; align-items: center; min-height: 100vh; }
  .box { background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 2rem; width: 350px; }
  h2 { color: #58a6ff; margin-bottom: 1rem; }
  input { width: 100%; padding: .5rem; margin-bottom: .8rem; background: #0d1117; border: 1px solid #30363d; color: #c9d1d9; border-radius: 4px; }
  button { width: 100%; padding: .5rem; background: #238636; color: #fff; border: none; border-radius: 4px; cursor: pointer; }
  .error { color: #f85149; margin-bottom: .8rem; font-size: .9rem; }
  a { color: #58a6ff; }
  .hint-btn { background: none; border: none; color: #8b949e; cursor: pointer; font-size: .85rem; margin-top: .5rem; }
  #hint-text { color: #d29922; margin-top: .5rem; font-size: .85rem; }
</style></head><body>
<div class="box">
  <h2>🔐 Login</h2>
  {% if error %}<div class="error">{{ error }}</div>{% endif %}
  <form method="POST">
    <input name="username" placeholder="Username" autocomplete="off">
    <input name="password" type="password" placeholder="Password">
    <button type="submit">Login</button>
  </form>
  <button class="hint-btn" onclick="getHint('sqli_login')">💡 Need a hint?</button>
  <div id="hint-text"></div>
  <p style="margin-top:1rem"><a href="/">← Back</a></p>
</div>
<script>
async function getHint(c){const r=await fetch('/hint/'+c);const d=await r.json();document.getElementById('hint-text').innerHTML=d.hint;}
</script>
</body></html>
"""

SEARCH_HTML = """
<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>Search — SnakeSys</title>
<style>
  body { font-family: 'Segoe UI', sans-serif; background: #0d1117; color: #c9d1d9; padding: 2rem; }
  .container { max-width: 700px; margin: auto; }
  h2 { color: #58a6ff; }
  input[type=text] { padding: .5rem; width: 400px; background: #0d1117; border: 1px solid #30363d; color: #c9d1d9; border-radius: 4px; }
  button { padding: .5rem 1rem; background: #238636; color: #fff; border: none; border-radius: 4px; cursor: pointer; }
  table { width: 100%; border-collapse: collapse; margin-top: 1rem; }
  th, td { padding: .5rem; text-align: left; border-bottom: 1px solid #30363d; }
  th { color: #58a6ff; }
  .error { color: #f85149; margin-top: .5rem; }
  a { color: #58a6ff; }
  .hint-btn { background: none; border: none; color: #8b949e; cursor: pointer; font-size: .85rem; margin-top: .5rem; }
  #hint-text { color: #d29922; margin-top: .5rem; font-size: .85rem; }
</style></head><body>
<div class="container">
  <h2>🔍 Product Search</h2>
  <form method="GET" style="margin:1rem 0">
    <input type="text" name="q" value="{{ q }}" placeholder="Search products...">
    <button type="submit">Search</button>
  </form>
  {% if error %}<div class="error">{{ error }}</div>{% endif %}
  {% if results %}
  <table>
    <tr><th>ID</th><th>Name</th><th>Description</th><th>Price</th></tr>
    {% for r in results %}
    <tr><td>{{ r.id }}</td><td>{{ r.name }}</td><td>{{ r.description }}</td><td>${{ r.price }}</td></tr>
    {% endfor %}
  </table>
  {% elif q %}
  <p>No results found.</p>
  {% endif %}
  <button class="hint-btn" onclick="getHint('sqli_search')">💡 Need a hint?</button>
  <div id="hint-text"></div>
  <p style="margin-top:1rem"><a href="/">← Back</a></p>
</div>
<script>
async function getHint(c){const r=await fetch('/hint/'+c);const d=await r.json();document.getElementById('hint-text').innerHTML=d.hint;}
</script>
</body></html>
"""

FILES_HTML = """
<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>Files — SnakeSys</title>
<style>
  body { font-family: 'Segoe UI', sans-serif; background: #0d1117; color: #c9d1d9; padding: 2rem; }
  .container { max-width: 700px; margin: auto; }
  h2 { color: #58a6ff; }
  pre { background: #161b22; padding: 1rem; border-radius: 6px; overflow-x: auto; border: 1px solid #30363d; }
  a { color: #58a6ff; }
  .hint-btn { background: none; border: none; color: #8b949e; cursor: pointer; font-size: .85rem; margin-top: .5rem; }
  #hint-text { color: #d29922; margin-top: .5rem; font-size: .85rem; }
</style></head><body>
<div class="container">
  <h2>📁 File Server</h2>
  <p>Available files:</p>
  <ul>{% for f in available %}<li><a href="/files?file={{ f }}">{{ f }}</a></li>{% endfor %}</ul>
  {% if content is not none %}
  <h3 style="margin-top:1rem">📄 {{ filename }}</h3>
  <pre>{{ content }}</pre>
  {% endif %}
  <button class="hint-btn" onclick="getHint('dir_traversal')">💡 Need a hint?</button>
  <div id="hint-text"></div>
  <p style="margin-top:1rem"><a href="/">← Back</a></p>
</div>
<script>
async function getHint(c){const r=await fetch('/hint/'+c);const d=await r.json();document.getElementById('hint-text').innerHTML=d.hint;}
</script>
</body></html>
"""

PING_HTML = """
<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>Ping — SnakeSys</title>
<style>
  body { font-family: 'Segoe UI', sans-serif; background: #0d1117; color: #c9d1d9; padding: 2rem; }
  .container { max-width: 700px; margin: auto; }
  h2 { color: #58a6ff; }
  input[type=text] { padding: .5rem; width: 300px; background: #0d1117; border: 1px solid #30363d; color: #c9d1d9; border-radius: 4px; }
  button { padding: .5rem 1rem; background: #238636; color: #fff; border: none; border-radius: 4px; cursor: pointer; }
  pre { background: #161b22; padding: 1rem; border-radius: 6px; overflow-x: auto; margin-top: 1rem; border: 1px solid #30363d; }
  a { color: #58a6ff; }
  .hint-btn { background: none; border: none; color: #8b949e; cursor: pointer; font-size: .85rem; margin-top: .5rem; }
  #hint-text { color: #d29922; margin-top: .5rem; font-size: .85rem; }
</style></head><body>
<div class="container">
  <h2>🏓 Ping Tool</h2>
  <form method="POST">
    <input type="text" name="host" value="{{ host }}" placeholder="Enter host (e.g. 127.0.0.1)">
    <button type="submit">Ping</button>
  </form>
  {% if output %}<pre>{{ output }}</pre>{% endif %}
  <button class="hint-btn" onclick="getHint('cmd_injection')">💡 Need a hint?</button>
  <div id="hint-text"></div>
  <p style="margin-top:1rem"><a href="/">← Back</a></p>
</div>
<script>
async function getHint(c){const r=await fetch('/hint/'+c);const d=await r.json();document.getElementById('hint-text').innerHTML=d.hint;}
</script>
</body></html>
"""

DASHBOARD_HTML = """
<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>Dashboard — SnakeSys</title>
<style>
  body { font-family: 'Segoe UI', sans-serif; background: #0d1117; color: #c9d1d9; padding: 2rem; }
  .container { max-width: 700px; margin: auto; }
  h2 { color: #58a6ff; }
  a { color: #58a6ff; }
</style></head><body>
<div class="container">
  <h2>Welcome, {{ user }}!</h2>
  <p>You're logged in as a regular user. Can you get admin access?</p>
  <p><a href="/logout">Logout</a> | <a href="/">Home</a></p>
</div>
</body></html>
"""

PROFILE_HTML = """
<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>Profile — SnakeSys</title>
<style>
  body { font-family: 'Segoe UI', sans-serif; background: #0d1117; color: #c9d1d9; padding: 2rem; }
  .container { max-width: 700px; margin: auto; }
  h2 { color: #58a6ff; }
  .info { background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 1.2rem; margin-top: 1rem; }
  a { color: #58a6ff; }
  .hint-btn { background: none; border: none; color: #8b949e; cursor: pointer; font-size: .85rem; margin-top: .5rem; }
  #hint-text { color: #d29922; margin-top: .5rem; font-size: .85rem; }
</style></head><body>
<div class="container">
  <h2>👤 User Profile</h2>
  <div class="info">
    <p><strong>ID:</strong> {{ user.id }}</p>
    <p><strong>Username:</strong> {{ user.username }}</p>
    <p><strong>Role:</strong> {{ user.role }}</p>
    {% if user.secret %}<p><strong>Secret:</strong> {{ user.secret }}</p>{% endif %}
  </div>
  <p style="margin-top:1rem">Try other user IDs: <a href="/profile/1">/profile/1</a> <a href="/profile/2">/profile/2</a> <a href="/profile/3">/profile/3</a> <a href="/profile/4">/profile/4</a></p>
  <button class="hint-btn" onclick="getHint('idor')">💡 Need a hint?</button>
  <div id="hint-text"></div>
  <p style="margin-top:1rem"><a href="/">← Back</a></p>
</div>
<script>
async function getHint(c){const r=await fetch('/hint/'+c);const d=await r.json();document.getElementById('hint-text').innerHTML=d.hint;}
</script>
</body></html>
"""
