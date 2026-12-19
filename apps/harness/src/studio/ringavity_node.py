"""RingAvity companion for a single user's compute host. Python 3.10+, stdlib."""
import argparse
import concurrent.futures
import json
import os
import secrets
import shutil
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

IMAGE = "ghcr.io/ringavity/runtime:1.0.0-cu124"


def run_check(worker, image, task):
    if task == 'host':
        return {"ok": True, "system": os.name, "cpu_count": os.cpu_count(),
                "free_gib": round(shutil.disk_usage(".").free / 2**30, 2),
                "docker": bool(shutil.which("docker")), "worker": bool(shutil.which("ringavity-worker"))}
    if worker == "native":
        command = ["ringavity-worker", "doctor"]
    else:
        command = ["docker", "run", "--pull=never", "--rm", "--network=none",
                   "--gpus", "all", image, "ringavity-worker", "doctor"]
    proc = subprocess.run(command, capture_output=True, timeout=180, text=True, errors="replace")
    try:
        report = json.loads(proc.stdout)
    except ValueError:
        raise RuntimeError("Runtime could not start. Check the installed image and GPU driver.")
    checks = report.get("checks", {})
    gpu = report.get("gpu", {})
    return {"ok": bool(proc.returncode == 0 and report.get("ok") and gpu.get("ok") and checks),
            "runtime_version": report.get("runtime_version"), "gpu": gpu,
            "checks": {k: bool(v.get('ok')) for k, v in checks.items()}}


class Controller:
    def __init__(self, mode, image):
        self.mode, self.image = mode, image
        self.lock = threading.Lock()
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self.paused = False
        self.job = None
        self.future = None

    def handle(self, action):
        with self.lock:
            if self.future and self.future.done():
                try:
                    result = self.future.result()
                    self.job.update(result=result, status="completed" if result["ok"] else "failed")
                except FileNotFoundError:
                    self.job.update(status="failed", error="Missing docker or ringavity-worker on node")
                except Exception as exc:
                    self.job.update(status="failed", error=str(exc) if type(exc) is RuntimeError else type(exc).__name__)
                self.job["elapsed_ms"] = int((time.monotonic() - self.started) * 1000)
                self.future = None
            if action in ("pause", "resume"):
                self.paused = action == "pause"
            elif action in ("host", "doctor"):
                if self.paused or self.future:
                    return 409, {"error": "Node paused or busy"}
                self.started = time.monotonic()
                self.job = {"id": secrets.token_hex(8), "kind": action, "status": "running"}
                self.future = self.pool.submit(run_check, self.mode, self.image, action)
            elif action != "status":
                return 404, {"error":"Unknown operation"}
            return 200, {"host": socket.gethostname(), "mode":self.mode, "image":self.image if self.mode=="docker" else None,
                         "paused":self.paused, "job":dict(self.job) if self.job else None}


def make_server(port, origins, key, control):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, status, result):
            body = json.dumps(result).encode()
            self.send_response(status)
            origin = self.headers.get('Origin')
            if origin in origins:
                self.send_header('Access-Control-Allow-Origin', origin)
                self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type')
                self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS')
                self.send_header('Access-Control-Allow-Private-Network','true')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Connection','close')
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()

        def do_OPTIONS(self):
            self.respond(200, {})

        def do_GET(self):
            if self.headers.get('Origin') and self.headers['Origin'] not in origins:
                return self.respond(403, {})
            if not secrets.compare_digest(self.headers.get("Authorization",""),"Bearer "+key):
                return self.respond(401, {"error":"Invalid pairing key"})
            action = self.path.removeprefix('/v1/')
            if not self.path.startswith('/v1/') or (self.command=='GET' and action!='status'):
                return self.respond(404,{})
            self.respond(*control.handle(action))

        do_POST = do_GET
    return ThreadingHTTPServer(("127.0.0.1", port),Handler)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port",type=int,default=8792)
    p.add_argument("--mode",choices=["docker","native"],default="docker")
    p.add_argument("--image",default=IMAGE)
    p.add_argument("--origin",action="append",default=[])
    args=p.parse_args()
    token=os.environ.get("RINGAVITY_NODE_TOKEN") or secrets.token_urlsafe(32)
    if len(token)<24 or not token.isascii() or args.image.startswith('-'):
        p.error('Use a random ASCII token of at least 24 characters and a valid image name.')
    service=make_server(args.port,{"https://ringavity.org","ringavity://app",*args.origin},token,Controller(args.mode,args.image))
    print("Loopback only. Use SSH forwarding for a remote host. Pairing key:",token,flush=True)
    service.serve_forever()
