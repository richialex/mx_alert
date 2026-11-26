#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"
VENV_DIR = BACKEND_DIR / ".venv"


def get_venv_python() -> Path:
    if os.name == "nt":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def get_npm_cmd() -> str:
    return "npm.cmd" if os.name == "nt" else "npm"


def ensure_env_file() -> None:
    env_file = ROOT_DIR / ".env"
    env_example = ROOT_DIR / ".env.example"
    if not env_file.exists() and env_example.exists():
        shutil.copyfile(env_example, env_file)
        print("[start] Создан .env из .env.example")


def ensure_backend_venv() -> Path:
    venv_py = get_venv_python()
    if not venv_py.exists():
        print("[start] Создаю виртуальное окружение backend/.venv ...")
        subprocess.run([sys.executable, "-m", "venv", str(VENV_DIR)], check=True)
        print("[start] Устанавливаю зависимости backend/requirements.txt ...")
        subprocess.run(
            [str(venv_py), "-m", "pip", "install", "-r", str(BACKEND_DIR / "requirements.txt")],
            check=True,
        )
    return venv_py


def ensure_frontend_deps() -> None:
    node_modules = FRONTEND_DIR / "node_modules"
    if not node_modules.exists():
        print("[start] Устанавливаю зависимости frontend (npm install) ...")
        subprocess.run([get_npm_cmd(), "install"], cwd=str(FRONTEND_DIR), check=True)


def ensure_frontend_built(force_rebuild: bool) -> None:
    dist_index = FRONTEND_DIR / "dist" / "index.html"
    if force_rebuild or not dist_index.exists():
        ensure_frontend_deps()
        print("[start] Собираю frontend (npm run build) ...")
        subprocess.run([get_npm_cmd(), "run", "build"], cwd=str(FRONTEND_DIR), check=True)


def run_docker() -> int:
    print("[start] Запускаю Docker Compose (docker compose up --build) ...")
    return subprocess.call(["docker", "compose", "up", "--build"], cwd=str(ROOT_DIR))


def run_dev(venv_py: Path, host: str, port: int) -> int:
    ensure_frontend_deps()
    print(f"[start] DEV режим:")
    print(f"        Backend : http://{host}:{port}")
    print(f"        Frontend: http://127.0.0.1:5173 (Vite HMR)")

    backend_proc = subprocess.Popen(
        [
            str(venv_py),
            "-m",
            "uvicorn",
            "app.main:app",
            "--app-dir",
            str(BACKEND_DIR),
            "--host",
            host,
            "--port",
            str(port),
            "--reload",
        ],
        cwd=str(ROOT_DIR),
    )
    frontend_proc = subprocess.Popen(
        [get_npm_cmd(), "run", "dev"],
        cwd=str(FRONTEND_DIR),
    )

    def _terminate_all() -> None:
        for proc in (frontend_proc, backend_proc):
            if proc.poll() is None:
                proc.terminate()
        deadline = time.time() + 5.0
        for proc in (frontend_proc, backend_proc):
            while proc.poll() is None and time.time() < deadline:
                time.sleep(0.1)
            if proc.poll() is None:
                proc.kill()

    try:
        while True:
            b_rc = backend_proc.poll()
            f_rc = frontend_proc.poll()
            if b_rc is not None or f_rc is not None:
                _terminate_all()
                return b_rc if b_rc is not None else (f_rc or 0)
            time.sleep(0.3)
    except KeyboardInterrupt:
        print("\n[start] Останавливаю dev-серверы...")
        _terminate_all()
        return 0


def run_prod(venv_py: Path, host: str, port: int, rebuild: bool) -> int:
    ensure_frontend_built(force_rebuild=rebuild)
    print("=" * 56)
    print("  Spread MTF Terminal запущен")
    print(f"  Откройте в браузере: http://{host}:{port}")
    print("  Остановка: Ctrl+C")
    print("=" * 56)
    cmd = [
        str(venv_py),
        "-m",
        "uvicorn",
        "app.main:app",
        "--app-dir",
        str(BACKEND_DIR),
        "--host",
        host,
        "--port",
        str(port),
    ]
    try:
        return subprocess.call(cmd, cwd=str(ROOT_DIR))
    except KeyboardInterrupt:
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Единая точка запуска Spread MTF Terminal (backend + frontend)."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Хост сервера (по умолчанию 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Порт сервера (по умолчанию 8000)")
    parser.add_argument("--rebuild", action="store_true", help="Принудительно пересобрать frontend/dist")
    parser.add_argument("--dev", action="store_true", help="Запуск в dev-режиме (uvicorn --reload + Vite)")
    parser.add_argument("--docker", action="store_true", help="Собрать и запустить через docker compose")
    args = parser.parse_args()

    # Ignore SIGINT in parent if handled gracefully in subprocesses on POSIX
    if os.name != "nt":
        signal.signal(signal.SIGINT, signal.default_int_handler)

    ensure_env_file()

    if args.docker:
        return run_docker()

    venv_py = ensure_backend_venv()
    if args.dev:
        return run_dev(venv_py, args.host, args.port)
    return run_prod(venv_py, args.host, args.port, args.rebuild)


if __name__ == "__main__":
    raise SystemExit(main())
