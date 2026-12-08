#!/usr/bin/env python3
"""Terminal Studio: local, token-authenticated multi-session terminal."""
import argparse
import base64
import codecs
import hmac
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
import uuid
import webbrowser

BASE = Path(__file__).resolve().parent
WEB = BASE.parent / "dist"
SITE_ORIGIN = "https://terminal-studio-carlos.sproutingpear2.chatgpt.site"
MAX_BODY = 32 * 1024 * 1024
MAX_BUFFER = 2 * 1024 * 1024
SESSIONS = {}
SESSION_LOCK = threading.RLock()
ROOT = Path(os.environ.get("WORKSPACE_DIR", str(BASE / "workspace")))
TOKEN = ""
CLOUD = bool(os.environ.get("PORT"))


def safe_path(value):
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ValueError("Nome de arquivo inválido.")
    value = value.replace("\\", "/")
    if value.startswith("/") or ":" in value or ".." in value.split("/"):
        raise ValueError("O arquivo deve estar dentro do workspace.")
    path = (ROOT / value).resolve()
    if not path.is_relative_to(ROOT.resolve()) or path == ROOT.resolve():
        raise ValueError("Caminho fora do workspace.")
    return path


class Session:
    def __init__(self, name, shell, rows=30, cols=110):
        self.id = uuid.uuid4().hex
        self.name = str(name or "Terminal")[:64]
        self.shell = shell
        self.created = time.time()
        self.lock = threading.RLock()
        self.write_lock = threading.Lock()
        self.buffer = ""
        self.cursor = 0
        self.alive = True
        self.closed = False
        self.exit_code = None
        env = dict(os.environ, TERM="xterm-256color", PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        if os.name == "nt":
            try:
                from winpty import PtyProcess
            except ImportError as exc:
                raise ValueError("Instale o terminal Windows com: python -m pip install pywinpty") from exc
            command = "powershell.exe -NoLogo" if shell == "powershell" else "cmd.exe /Q /K chcp 65001 >nul"
            self.process = PtyProcess.spawn(command, cwd=str(ROOT), env=env, dimensions=(rows, cols))
            self.pid = self.process.pid
        else:
            import pty
            shell_path = shutil.which("bash") or "/bin/sh"
            self.shell = "bash" if shell_path.endswith("bash") else "sh"
            self.fd, slave = pty.openpty()
            env["PS1"] = "\\[\\033[38;5;114m\\]\\w\\[\\033[0m\\] $ "
            try:
                self.process = subprocess.Popen(
                    [sys.executable, str(Path(__file__).resolve()), "--shell-child", shell_path],
                    stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                    cwd=ROOT, env=env, close_fds=True)
            finally:
                os.close(slave)
            self.pid = self.process.pid
            self.resize(rows, cols)
        threading.Thread(target=self.reader, daemon=True).start()

    def info(self):
        return {"id": self.id, "name": self.name, "shell": self.shell, "alive": self.alive,
                "created": self.created, "exit_code": self.exit_code}

    def append(self, value):
        with self.lock:
            self.buffer = (self.buffer + value)[-MAX_BUFFER:]
            self.cursor += len(value)

    def reader(self):
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        try:
            while not self.closed:
                if os.name == "nt":
                    data = self.process.read()
                    if not data and not self.process.isalive():
                        break
                    if not data:
                        time.sleep(.01)
                        continue
                else:
                    chunk = os.read(self.fd, 32768)
                    if not chunk:
                        break
                    data = decoder.decode(chunk)
                self.append(data)
        except (EOFError, OSError):
            pass
        finally:
            self.alive = False
            if os.name != "nt":
                try:
                    self.exit_code = self.process.wait()
                except (OSError, ChildProcessError):
                    pass
                try:
                    os.close(self.fd)
                except OSError:
                    pass

    def output(self, after):
        with self.lock:
            start = self.cursor - len(self.buffer)
            index = max(0, after - start)
            return {"data": self.buffer[index:], "cursor": self.cursor, "alive": self.alive,
                    "truncated": after < start, "exit_code": self.exit_code}

    def write(self, data):
        if not self.alive:
            raise ValueError("Esta sessão foi encerrada. Abra uma nova sessão.")
        with self.write_lock:
            if os.name == "nt":
                self.process.write(data)
            else:
                encoded = data.encode("utf-8")
                while encoded:
                    encoded = encoded[os.write(self.fd, encoded):]

    def resize(self, rows, cols):
        rows, cols = max(5, min(200, int(rows))), max(20, min(400, int(cols)))
        if os.name == "nt":
            self.process.setwinsize(rows, cols)
        else:
            import fcntl
            import termios
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def close(self):
        self.closed = True
        if self.alive:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(self.pid), "/T", "/F"], capture_output=True)
            else:
                try:
                    os.killpg(self.pid, signal.SIGHUP)
                except ProcessLookupError:
                    pass
        self.alive = False


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    def log_message(self, *_):
        pass

    def allowed(self):
        origin = self.headers.get("Origin", "")
        host = self.headers.get("Host", "").split(":")[0]
        if CLOUD:
            return not origin or origin in ("https://" + self.headers.get("Host", ""),
                                            "http://" + self.headers.get("Host", ""), SITE_ORIGIN)
        if host not in ("localhost", "127.0.0.1"):
            return False
        return not origin or origin == SITE_ORIGIN or origin in (
            f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}")

    def end_headers(self):
        origin = self.headers.get("Origin", "")
        if self.allowed() and origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def reply(self, data, status=200):
        encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        try:
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def authorized(self):
        supplied = self.headers.get("Authorization", "")
        if not self.allowed() or not hmac.compare_digest(supplied, "Bearer " + TOKEN):
            self.reply({"error": "Conexão não autorizada. Confira a chave do iniciador."}, 401)
            return False
        return True

    def do_OPTIONS(self):
        self.send_response(204 if self.allowed() else 403)
        self.end_headers()

    def do_GET(self):
        route = urlsplit(self.path)
        if route.path == "/health":
            return self.reply({"status": "ok"})
        if not route.path.startswith("/api/"):
            if not self.allowed():
                return self.reply({"error": "Origem não permitida."}, 403)
            return super().do_GET()
        if not self.authorized():
            return
        try:
            query = parse_qs(route.query)
            if route.path == "/api/state":
                files = []
                for path in sorted(ROOT.rglob("*")):
                    if len(files) >= 1000:
                        break
                    if path.is_file() and not path.is_symlink() and not any(part in (".git", "node_modules", "__pycache__", ".venv") for part in path.relative_to(ROOT).parts):
                        files.append({"path": path.relative_to(ROOT).as_posix(), "size": path.stat().st_size})
                with SESSION_LOCK:
                    sessions = [s.info() for s in SESSIONS.values()]
                return self.reply({"platform": "Windows" if os.name == "nt" else "Linux / macOS", "root": str(ROOT),
                                   "python": sys.executable, "shell": "cmd" if os.name == "nt" else "bash", "sessions": sessions, "files": files})
            if route.path == "/api/output":
                session = SESSIONS[query["id"][0]]
                return self.reply(session.output(max(0, int(query.get("after", [0])[0]))))
            if route.path == "/api/file":
                path = safe_path(query["path"][0])
                if path.stat().st_size > 16 * 1024 * 1024:
                    raise ValueError("O download suporta arquivos de até 16 MB.")
                return self.reply({"content": base64.b64encode(path.read_bytes()).decode("ascii")})
            self.reply({"error": "Rota não encontrada."}, 404)
        except (ValueError, KeyError, OSError) as exc:
            self.reply({"error": str(exc)}, 400)

    def do_POST(self):
        if not self.authorized():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("Envie até 32 MB por lote.")
            body = json.loads(self.rfile.read(length))
            route = urlsplit(self.path).path
            if route == "/api/session":
                with SESSION_LOCK:
                    if sum(s.alive for s in SESSIONS.values()) >= 20:
                        raise ValueError("Limite de 20 sessões simultâneas atingido.")
                    if len(SESSIONS) > 40:
                        for old_id in [k for k, s in SESSIONS.items() if not s.alive][:20]:
                            SESSIONS.pop(old_id, None)
                    shell = body.get("shell", "cmd" if os.name == "nt" else "bash")
                    if shell not in ("cmd", "powershell", "bash", "sh"):
                        raise ValueError("Shell inválido.")
                    session = Session(body.get("name"), shell, body.get("rows", 30), body.get("cols", 110))
                    SESSIONS[session.id] = session
                return self.reply(session.info())
            if route in ("/api/input", "/api/resize", "/api/close", "/api/run"):
                session = SESSIONS[body["id"]]
                if route == "/api/input":
                    data = str(body.get("data", ""))
                    if len(data) > 65536:
                        raise ValueError("Entrada muito grande.")
                    session.write(data)
                elif route == "/api/resize":
                    session.resize(body["rows"], body["cols"])
                elif route == "/api/close":
                    session.close()
                    with SESSION_LOCK:
                        SESSIONS.pop(session.id, None)
                else:
                    path = safe_path(body["path"])
                    if not path.is_file():
                        raise ValueError("Salve o script antes de executar.")
                    args = body.get("args", [])
                    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
                        raise ValueError("Argumentos inválidos.")
                    suffix = path.suffix.lower()
                    if suffix == ".py":
                        command = [sys.executable, "-u", str(path)]
                    elif suffix in (".js", ".mjs", ".cjs"):
                        command = ["node", str(path)]
                    elif suffix in (".bat", ".cmd") and os.name == "nt":
                        command = [str(path)]
                    elif suffix == ".ps1" and os.name == "nt":
                        command = ["powershell.exe", "-NoProfile", "-File", str(path)]
                    elif suffix == ".sh" and os.name != "nt":
                        command = ["bash", str(path)]
                    else:
                        raise ValueError("Execute arquivos .py, .js, .mjs, .cjs, .bat, .cmd, .ps1 ou .sh compatíveis com seu sistema.")
                    if os.name == "nt":
                        # Shell syntax is rejected for generated commands; free typing remains a real terminal.
                        values = [str(path.parent)] + command + args
                        if any(any(c in x for c in '\r\n\x00%!&|<>^"') for x in values):
                            raise ValueError("Para este caminho ou argumento, digite o comando diretamente no terminal.")
                        quote = lambda x: '"' + x + '"'
                        if session.shell == "powershell":
                            psq = lambda x: "'" + x.replace("'", "''") + "'"
                            line = "Set-Location -LiteralPath " + psq(str(path.parent)) + "; & " + " ".join(psq(x) for x in command + args)
                        else:
                            line = "cd /d " + quote(str(path.parent)) + " && " + " ".join(quote(x) for x in command + args)
                    else:
                        import shlex
                        line = "cd " + shlex.quote(str(path.parent)) + " && " + shlex.join(command + args)
                    session.write(line + "\r")
                return self.reply({"ok": True})
            if route in ("/api/upload", "/api/save"):
                files = body.get("files", []) if route == "/api/upload" else [body]
                if not isinstance(files, list) or not 0 < len(files) <= 100:
                    raise ValueError("Selecione de 1 a 100 arquivos por lote.")
                prepared = []
                for file in files:
                    path = safe_path(file["path"])
                    content = base64.b64decode(file["content"], validate=True)
                    if len(content) > 16 * 1024 * 1024:
                        raise ValueError("Cada arquivo pode ter até 16 MB.")
                    prepared.append((path, content))
                for path, content in prepared:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    temp = path.with_name(path.name + "." + secrets.token_hex(6) + ".tmp")
                    temp.write_bytes(content)
                    temp.replace(path)
                return self.reply({"ok": True, "count": len(prepared)})
            self.reply({"error": "Rota não encontrada."}, 404)
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self.reply({"error": str(exc)}, 400)
        except Exception:
            self.reply({"error": "Não foi possível concluir a operação no terminal local."}, 500)


def main():
    global ROOT, TOKEN
    parser = argparse.ArgumentParser(description="Terminal Studio — iniciador local")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 4318)))
    parser.add_argument("--host", default="0.0.0.0" if CLOUD else "127.0.0.1")
    parser.add_argument("--workspace", type=Path, default=ROOT)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    ROOT = args.workspace.resolve()
    ROOT.mkdir(parents=True, exist_ok=True)
    TOKEN = os.environ.get("TERMINAL_PASSWORD", "")
    if CLOUD and len(TOKEN) < 20:
        raise SystemExit("Configure TERMINAL_PASSWORD com pelo menos 20 caracteres antes de publicar.")
    if not TOKEN:
        TOKEN = secrets.token_urlsafe(32)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    url = f"http://127.0.0.1:{args.port}"
    print("\n  TERMINAL STUDIO — servidor de terminais\n", flush=True)
    if CLOUD:
        print(f"  Servidor pronto na porta {args.port}. Workspace: {ROOT}", flush=True)
    else:
        print(f"  Endereço:  {url}\n  Chave:     {TOKEN}\n  Pasta:     {ROOT}\n", flush=True)
    print("  Mantenha esta janela aberta. Ctrl+C encerra todas as sessões.\n", flush=True)
    if not args.no_browser and not CLOUD:
        webbrowser.open(url + "/#token=" + TOKEN)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for session in list(SESSIONS.values()):
            session.close()
        server.server_close()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--shell-child" and os.name != "nt":
        import fcntl
        import termios
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
        shell = sys.argv[2]
        os.execvpe(shell, [shell, "--noprofile", "--norc", "-i"] if shell.endswith("bash") else [shell, "-i"], os.environ)
    else:
        main()
