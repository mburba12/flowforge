"""Krov Document Control for Windows: starts the database, server and web app on this
computer and opens the browser. Nothing is reachable from other computers (127.0.0.1).

    python launcher.py            start (or, if already running, open the browser)
    python launcher.py validate   run the automated validation and open the report
    python launcher.py stop       stop a running copy

Data lives in %LOCALAPPDATA%\\KrovDocumentControl (database, logs, config with the random
passwords created on first start). Uninstalling the program keeps it.
"""

import ctypes
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent  # {install}\launcher
ROOT = HERE.parent
PYTHON = ROOT / "python" / "python.exe"
PG_BIN = ROOT / "pgsql" / "bin"
NODE = ROOT / "node" / "node.exe"
APP = ROOT / "app"
WEB = ROOT / "web"
DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "KrovDocumentControl"
PGDATA = DATA / "pgdata"
LOGS = DATA / "logs"
CONFIG = DATA / "config.json"
OWNER = "flowforge_owner"
NO_WINDOW = 0x08000000


def say(msg: str) -> None:
    print(msg, flush=True)


def free_port(preferred: int) -> int:
    for port in [preferred, *range(preferred + 1, preferred + 50)]:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit(f"No free port near {preferred}")


def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def load_config() -> dict:
    DATA.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(exist_ok=True)
    if CONFIG.exists():
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    cfg = {
        "owner_password": secrets.token_hex(24),
        "app_password": secrets.token_hex(24),
        "jwt_secret": secrets.token_hex(48),
        "pg_port": free_port(55432),
        "api_port": free_port(8200),
        "web_port": free_port(3200),
        "created": datetime.now().isoformat(timespec="seconds"),
    }
    CONFIG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg


def run(args: list, env: dict | None = None, cwd: Path | None = None, log: str = "setup") -> None:
    with open(LOGS / f"{log}.log", "a", encoding="utf-8") as out:
        out.write(f"\n--- {datetime.now():%Y-%m-%d %H:%M:%S} {' '.join(map(str, args[:3]))}\n")
        out.flush()
        result = subprocess.run([str(a) for a in args], env=env, cwd=cwd, stdout=out, stderr=subprocess.STDOUT,
                                creationflags=NO_WINDOW)
    if result.returncode:
        raise SystemExit(f"Step failed: {' '.join(map(str, args[:2]))}. See {LOGS / (log + '.log')}")


def pg_env(cfg: dict) -> dict:
    env = dict(os.environ)
    env["PGPASSWORD"] = cfg["owner_password"]
    env["PATH"] = f"{PG_BIN};{env.get('PATH', '')}"
    return env


def psql(cfg: dict, sql: str, db: str = "postgres") -> None:
    run([PG_BIN / "psql.exe", "-h", "127.0.0.1", "-p", cfg["pg_port"], "-U", OWNER, "-d", db,
         "-v", "ON_ERROR_STOP=1", "-q", "-c", sql], env=pg_env(cfg), log="postgres-setup")


def start_database(cfg: dict) -> None:
    first = not (PGDATA / "PG_VERSION").exists()
    if first:
        say("First start: creating your private database (one minute)...")
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".txt") as f:
            f.write(cfg["owner_password"])
            pwfile = f.name
        try:
            run([PG_BIN / "initdb.exe", "-D", PGDATA, "-U", OWNER, "--pwfile", pwfile, "-A", "scram-sha-256",
                 "-E", "UTF8", "--locale=C", "--no-instructions"], env=pg_env(cfg), log="postgres-setup")
        finally:
            os.remove(pwfile)
    if not port_open(cfg["pg_port"]):
        run([PG_BIN / "pg_ctl.exe", "-D", PGDATA, "-l", LOGS / "postgres.log", "-w", "-t", "120",
             "-o", f"-p {cfg['pg_port']} -c listen_addresses=127.0.0.1", "start"], env=pg_env(cfg), log="postgres-setup")
    if first:
        psql(cfg, "CREATE DATABASE flowforge")
        psql(cfg, "CREATE ROLE flowforge_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
                  f" PASSWORD '{cfg['app_password']}'")
        psql(cfg, "GRANT CONNECT ON DATABASE flowforge TO flowforge_app; GRANT USAGE ON SCHEMA public TO flowforge_app;"
                  " ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO flowforge_app;"
                  " ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, USAGE, UPDATE ON SEQUENCES TO flowforge_app;",
             db="flowforge")


def app_env(cfg: dict, as_owner: bool = False) -> dict:
    env = dict(os.environ)
    user, pw = (OWNER, cfg["owner_password"]) if as_owner else ("flowforge_app", cfg["app_password"])
    url = f"postgresql+asyncpg://{user}:{pw}@127.0.0.1:{cfg['pg_port']}/flowforge"
    env.update({
        "ALEMBIC_DATABASE_URL": f"postgresql+asyncpg://{OWNER}:{cfg['owner_password']}@127.0.0.1:{cfg['pg_port']}/flowforge",
        "FLOWFORGE_DATABASE_URL": url,
        "DATABASE_URL": url,
        "FLOWFORGE_ENV": "production",
        "FLOWFORGE_JWT_SECRET": cfg["jwt_secret"],
        "FLOWFORGE_ACCESS_TOKEN_MINUTES": "30",
        "FLOWFORGE_PUBLIC_URL": f"http://localhost:{cfg['web_port']}",
        "FLOWFORGE_SUPPORT_OUTBOX": str(DATA / "support-outbox"),
        "FLOWFORGE_MAIL_OUTBOX": str(DATA / "mail-outbox"),
        "FLOWFORGE_BILLING": "off",
        "FLOWFORGE_REQUIRE_VERIFIED_EMAIL": "off",
        "FLOWFORGE_REQUIRE_OWNER_MFA": cfg.get("require_owner_mfa", "off"),
        "FLOWFORGE_ASSISTANT": "off",
        "FLOWFORGE_DEMO_POOL": "0",
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    return env


def wait_http(url: str, seconds: int) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status == 200:
                    return True
        except Exception:  # noqa: BLE001 - still starting
            pass
        time.sleep(1)
    return False


PROCS: list[subprocess.Popen] = []


def spawn(args: list, env: dict, cwd: Path, log: str) -> subprocess.Popen:
    out = open(LOGS / f"{log}.log", "a", encoding="utf-8")  # noqa: SIM115 - kept open for the child
    out.write(f"\n--- started {datetime.now():%Y-%m-%d %H:%M:%S}\n")
    out.flush()
    p = subprocess.Popen([str(a) for a in args], env=env, cwd=cwd, stdout=out, stderr=subprocess.STDOUT,
                         creationflags=NO_WINDOW)
    PROCS.append(p)
    return p


def stop_all(cfg: dict) -> None:
    for p in reversed(PROCS):
        if p.poll() is None:
            p.terminate()
    for p in PROCS:
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
    if (PGDATA / "postmaster.pid").exists():
        subprocess.run([str(PG_BIN / "pg_ctl.exe"), "-D", str(PGDATA), "-m", "fast", "-w", "stop"],
                       env=pg_env(cfg), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)


def web_server() -> Path:
    found = sorted(WEB.rglob("server.js"), key=lambda p: len(p.parts))
    found = [p for p in found if "node_modules" not in p.parts]
    if not found:
        raise SystemExit("The web app is missing from the installation; reinstall Krov Document Control.")
    return found[0]


def start(open_browser: bool = True, block: bool = True) -> dict:
    cfg = load_config()
    url = f"http://localhost:{cfg['web_port']}"
    if port_open(cfg["web_port"]) and wait_http(url + "/login", 5):
        say(f"Krov Document Control is already running at {url}")
        if open_browser:
            webbrowser.open(url)
        return cfg
    say("Starting Krov Document Control...")
    start_database(cfg)
    say("Updating the database structure...")
    run([PYTHON, "-m", "alembic", "upgrade", "head"], env=app_env(cfg, as_owner=True), cwd=APP, log="migrations")
    say("Starting the server...")
    spawn([PYTHON, "-m", "uvicorn", "flowforge.main:app", "--host", "127.0.0.1", "--port", cfg["api_port"],
           "--timeout-keep-alive", "75"], app_env(cfg), APP, "api")
    if not wait_http(f"http://127.0.0.1:{cfg['api_port']}/api/v1/health", 180):
        stop_all(cfg)
        raise SystemExit(f"The server did not start. See {LOGS / 'api.log'}")
    if "evaluation" not in cfg:
        say("First start: setting up the evaluation workspace with the example documents...")
        import evaluation  # noqa: PLC0415 - only needed once

        try:
            cfg["evaluation"] = evaluation.create(f"http://127.0.0.1:{cfg['api_port']}", ROOT / "samples")
        except Exception as exc:  # noqa: BLE001 - reported, then the program stops
            stop_all(cfg)
            raise SystemExit(f"Setting up the evaluation workspace failed: {exc}") from exc
        CONFIG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    server = web_server()
    web_env = dict(os.environ, PORT=str(cfg["web_port"]), HOSTNAME="127.0.0.1", NODE_ENV="production",
                   FLOWFORGE_API_BASE_URL=f"http://127.0.0.1:{cfg['api_port']}",
                   KDC_EVALUATION=json.dumps(cfg["evaluation"]))
    spawn([NODE, server], web_env, server.parent, "web")
    if not wait_http(url + "/login", 180):
        stop_all(cfg)
        raise SystemExit(f"The web app did not start. See {LOGS / 'web.log'}")
    say("")
    say(f"  Krov Document Control is running at {url}")
    say("  Choose who you are on the start page; no account is needed.")
    say("  Keep this window open while you work. Close it to stop Krov Document Control.")
    say(f"  Your data: {DATA}")
    say("")
    if open_browser:
        webbrowser.open(url)
    if block:
        keep_running(cfg)
    return cfg


def keep_running(cfg: dict) -> None:
    handler_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)

    def on_close(_event: int) -> bool:
        stop_all(cfg)
        return False

    handler = handler_type(on_close)
    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True)
    try:
        while True:
            for p in PROCS:
                if p.poll() is not None:
                    say("A part of Krov Document Control stopped unexpectedly; restarting is safest. See the logs in " + str(LOGS))
                    stop_all(cfg)
                    input("Press Enter to close.")
                    return
            time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        say("Stopping...")
        stop_all(cfg)


def validate() -> None:
    cfg = load_config()
    started_here = False
    if not (port_open(cfg["api_port"]) and wait_http(f"http://127.0.0.1:{cfg['api_port']}/api/v1/health", 3)):
        start(open_browser=False, block=False)
        started_here = True
    out_dir = Path(os.environ.get("USERPROFILE", Path.home())) / "Documents" / "Krov Document Control Validation"
    out_dir.mkdir(parents=True, exist_ok=True)
    report = out_dir / f"KDC-SVR-001 validation report {datetime.now():%Y-%m-%d %H%M%S}.html"
    env = app_env(cfg)
    env["KDC_API_BASE"] = f"http://127.0.0.1:{cfg['api_port']}"
    say("Running the automated validation (KDC-SVP-001, test cases IQ-01 to OQ-16)...")
    with open(report, "w", encoding="utf-8") as out:
        result = subprocess.run([str(PYTHON), str(HERE / "run_validation.py")], env=env, cwd=APP, stdout=out)
    say("")
    say(f"Report saved: {report}")
    say("ALL TEST CASES PASSED" if result.returncode == 0 else "SOME TEST CASES FAILED: record them as deviations (protocol section 9).")
    os.startfile(report)  # noqa: S606 - opens the report in the browser
    if started_here:
        stop_all(cfg)
    input("\nPress Enter to close.")


def stop() -> None:
    cfg = load_config()
    for name in ("python.exe", "node.exe"):
        # only our own copies: their command line contains our install folder
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"Get-CimInstance Win32_Process -Filter \"Name='{name}'\" | Where-Object {{ $_.CommandLine -like '*{ROOT}*' -and $_.ProcessId -ne {os.getpid()} }} | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force }}"],
                       creationflags=NO_WINDOW)
    stop_all(cfg)
    say("Krov Document Control stopped.")


if __name__ == "__main__":
    os.system("title Krov Document Control")  # noqa: S605,S607
    command = sys.argv[1] if len(sys.argv) > 1 else "start"
    try:
        {"start": start, "validate": validate, "stop": stop}[command]()
    except SystemExit as exc:
        if exc.code not in (None, 0):
            say(f"\n  {exc.code}\n")
            input("Press Enter to close.")
        raise
