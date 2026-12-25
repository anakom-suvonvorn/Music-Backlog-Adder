"""Restart helper for Settings' "Restart the app" button. Not run by hand.

The app starts this hidden (pythonw, its own process) and then exits. This waits until the app's
port is free again, then starts the app with the same command it was started with, so the real
app (run_server.py, 8077) and the preview copy (8079) each restart as themselves.

    pythonw scripts/restart_app.py <port> <log file> <python> <script> [args...]
"""
import socket
import subprocess
import sys
import time


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def main() -> None:
    port, log_path, cmd = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
    with open(log_path, "a", buffering=1, encoding="utf-8") as log:
        log.write(f"\n[restart] waiting for port {port} to free…\n")
        for _ in range(120):  # 60 s
            if port_free(port):
                break
            time.sleep(0.5)
        else:
            log.write("[restart] the old app never let go of the port; not starting a second one\n")
            return
        time.sleep(0.3)
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                         creationflags=flags, close_fds=True)
        log.write(f"[restart] started: {' '.join(cmd)}\n")


if __name__ == "__main__":
    main()
