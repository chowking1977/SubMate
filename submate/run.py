"""启动入口：单实例锁 + 动态端口 + 自动打开浏览器。

用法：
    python run.py                # 默认 127.0.0.1 随机端口
    python run.py --no-browser   # 不自动开浏览器
    python run.py --port 8765    # 指定端口（调试用）
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

from submate.app import create_app
from submate.config import APP_NAME, VERSION, lock_path, state_path
from submate.core.pipeline import JobManager
from submate.core import db


class SingleInstance:
    """跨平台单实例锁：Windows 用 msvcrt，类 Unix 用 fcntl。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.handle = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except (OSError, IOError):
            return False

    def release(self) -> None:
        if not self.handle:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        except (OSError, IOError):
            pass
        finally:
            self.handle.close()
            self.handle = None


def pick_port(preferred: int = 0) -> int:
    """动态端口：0 表示由系统分配空闲端口。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", preferred))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def read_state() -> dict:
    try:
        return json.loads(state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_state(port: int) -> None:
    state_path().write_text(
        json.dumps({"port": port, "url": "http://127.0.0.1:%d/" % port,
                    "pid": os.getpid(), "version": VERSION,
                    "started_at": time.time()}, ensure_ascii=False),
        encoding="utf-8",
    )


def clear_state() -> None:
    try:
        state_path().unlink()
    except OSError:
        pass


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="SubMate 本地双语字幕生成器")
    parser.add_argument("--port", type=int, default=0, help="固定端口（默认随机）")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--host", default="127.0.0.1", help="绑定地址")
    args = parser.parse_args(argv)

    lock = SingleInstance(lock_path())
    if not lock.acquire():
        state = read_state()
        url = state.get("url") or "http://127.0.0.1:%s/" % state.get("port", "")
        print("%s 已在运行：%s" % (APP_NAME, url))
        if not args.no_browser and url:
            webbrowser.open(url)
        return 0

    try:
        db.init_db()
        db.fail_stale_jobs()
        port = pick_port(args.port)
        app = create_app()
        app.config["SUBMATE_PORT"] = port
        app.config["SUBMATE_STARTED_AT"] = time.time()
        manager = JobManager.instance()
        manager.start()
        write_state(port)

        from werkzeug.serving import make_server

        server = make_server(args.host, port, app, threaded=True)
        url = "http://%s:%d/" % (args.host, port)
        print("%s v%s 已启动：%s" % (APP_NAME, VERSION, url))
        print("数据目录：%s" % db.get_conn().execute("PRAGMA database_list").fetchone()[2])
        if not args.no_browser:
            threading.Thread(
                target=lambda: (time.sleep(0.6), webbrowser.open(url)), daemon=True
            ).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\n收到中断，正在退出…")
        finally:
            manager.stop()
            clear_state()
        return 0
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
