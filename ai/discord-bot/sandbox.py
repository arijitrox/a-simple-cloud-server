"""Python sandbox for the Discord bot's run_python tool.

Runs in its own container with network_mode: none, so model-written code
cannot reach anything (not even other homelab services). Listens on a Unix
socket in a volume shared with the bot. Protocol: client sends code bytes and
shuts down its write side; server replies with the output text.
"""
import os
import resource
import socket
import subprocess
import sys
import tempfile
import threading

SOCK = os.environ.get("SANDBOX_SOCKET", "/sock/run.sock")


def limits():
    resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
    resource.setrlimit(resource.RLIMIT_AS, (512 * 2**20, 512 * 2**20))
    resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
    resource.setrlimit(resource.RLIMIT_FSIZE, (10 * 2**20, 10 * 2**20))


def run(code):
    with tempfile.TemporaryDirectory() as d:
        try:
            p = subprocess.run([sys.executable, "-I", "-c", code], cwd=d, capture_output=True,
                               text=True, timeout=45, preexec_fn=limits,
                               env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": d,
                                    "MPLCONFIGDIR": d, "MPLBACKEND": "Agg",
                                    "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"})
        except subprocess.TimeoutExpired:
            return "Timed out after 45 s."
    out = (p.stdout or "") + (("\n[stderr]\n" + p.stderr) if p.stderr else "")
    return (out.strip() or "(no output)")[:4000] + f"\n[exit code {p.returncode}]"


def handle(conn):
    with conn:
        data = b""
        while chunk := conn.recv(65536):
            data += chunk
            if len(data) > 200_000:
                conn.sendall(b"Code too long."); return
        conn.sendall(run(data.decode("utf-8", "replace")).encode())


if os.path.exists(SOCK):
    os.unlink(SOCK)
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(SOCK)
os.chmod(SOCK, 0o666)
srv.listen(8)
print("sandbox listening on", SOCK, flush=True)
while True:
    c, _ = srv.accept()
    threading.Thread(target=handle, args=(c,), daemon=True).start()
