"""Запуск отдельного локального PostgreSQL без изменения службы и баз пользователя."""
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

from sqlalchemy import URL, create_engine, text


class StartupError(Exception):
    pass


PORT = 55432


def app_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    source = Path(__file__).resolve().parent
    if (source.parent / "CoffeeNet.exe").is_file():
        return source.parent
    return source


def find_pg(version):
    candidates = []
    if os.getenv("COFFEE_PG_BIN"):
        candidates.append(Path(os.environ["COFFEE_PG_BIN"]))
    root = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PostgreSQL"
    for major in ([version] if version else ["16", "17", "18", "15", "14"]):
        candidates.append(root / major / "bin")
    on_path = shutil.which("pg_ctl")
    if on_path:
        candidates.append(Path(on_path).parent)
    for folder in candidates:
        exe = folder / ("pg_ctl.exe" if os.name == "nt" else "pg_ctl")
        if exe.is_file():
            if version and folder.parent.name.isdigit() and folder.parent.name != version:
                continue
            return folder
    raise StartupError(f"Не найден PostgreSQL {version or '16'}. Установите сервер PostgreSQL "
                       "или укажите путь к папке bin в COFFEE_PG_BIN.")


def engine_for(url):
    return create_engine(url, pool_pre_ping=True, hide_parameters=True,
                         connect_args={"connect_timeout": 5, "options": "-c timezone=Europe/Moscow"})


class Database:
    """Один экземпляр приложения управляет только собственным кластером."""
    def __init__(self, folder=None, port=PORT):
        self.home = Path(folder).resolve() if folder else app_dir()
        self.port = port
        self.data = self.home / "data"
        self.engine = self.lock = None
        self.managed = False

    def _run(self, program, *args, check=True):
        exe = self.bin / (program + (".exe" if os.name == "nt" else ""))
        options = dict(cwd=self.home, stdin=subprocess.DEVNULL,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
        with (self.home / "startup.log").open("ab") as log:
            frozen = getattr(sys, "frozen", False) and os.name == "nt"
            if frozen:
                # PostgreSQL использует DLL из своей папки bin, а не из сборки Qt.
                import ctypes
                ctypes.windll.kernel32.SetDllDirectoryW(None)
            try:
                proc = subprocess.Popen([exe, *args], stdout=log, stderr=log, env=env, **options)
            finally:
                if frozen:
                    ctypes.windll.kernel32.SetDllDirectoryW(sys._MEIPASS)
            result = proc.wait()
        if result and check:
            raise StartupError(f"Не удалось запустить PostgreSQL. Проверьте журнал в папке\n{self.home}")
        return result

    def _lock_home(self):
        self.home.mkdir(parents=True, exist_ok=True)
        self.lock = (self.home / "app.lock").open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                self.lock.seek(0)
                msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.lock.close()
            raise StartupError("Приложение уже открыто. Перейдите в его окно.") from None

    def _start_local(self):
        self._lock_home()
        version_file = self.data / "PG_VERSION"
        self.bin = find_pg(version_file.read_text().strip() if version_file.exists() else None)
        key = self.home / "local.key"
        if not self.data.exists():
            if not key.exists():
                with key.open("x", encoding="ascii") as f:
                    f.write(secrets.token_hex(32))
                key.chmod(0o600)
            # Публикуем каталог только после успешной инициализации.
            stage = Path(tempfile.mkdtemp(prefix="new-", dir=self.home))
            self._run("initdb", "-D", stage, "-U", "coffee_owner", "-E", "UTF8",
                      "-A", "scram-sha-256", "--locale=C", "--no-instructions",
                      "--pwfile", key)
            with (stage / "postgresql.conf").open("a", encoding="ascii") as f:
                f.write("\nlisten_addresses = '127.0.0.1'\nshared_buffers = '32MB'\n"
                        "max_connections = 24\ntimezone = 'Europe/Moscow'\n")
            stage.rename(self.data)
        if not key.exists() or not version_file.exists():
            raise StartupError("Файлы локальной базы неполны. Восстановите папку CoffeeNet из копии.")
        # После сбоя подсоединяемся к уже работающему экземпляру нашей базы.
        if self._run("pg_ctl", "status", "-D", self.data, check=False) == 0:
            port = int((self.data / "postmaster.pid").read_bytes().splitlines()[3])
        else:
            port = self.port
            try:
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", port))
            except OSError:
                raise StartupError(f"Порт {port} занят. Закройте другую копию приложения и запустите снова.") from None
            self._run("pg_ctl", "start", "-D", self.data, "-l", self.home / "postgres.log",
                      "-o", f"-h 127.0.0.1 -p {port}", "-w", "-t", "60")
        self.managed = True
        owner = URL.create("postgresql+psycopg2", "coffee_owner", key.read_text().strip(),
                           "127.0.0.1", port, "postgres")
        admin = engine_for(owner)
        try:
            with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                if not conn.scalar(text("SELECT 1 FROM pg_database WHERE datname='coffee_net'")):
                    conn.exec_driver_sql("CREATE DATABASE coffee_net")
        finally:
            admin.dispose()
        return owner.set(database="coffee_net")

    def start(self):
        url = self._start_local()
        self.engine = engine_for(url)
        from service import initialize
        initialize(self.engine)
        return self.engine

    def close(self):
        if self.engine is not None:
            self.engine.dispose()
        try:
            if self.managed:
                self._run("pg_ctl", "stop", "-D", self.data, "-m", "fast", "-w", "-t", "45")
                self.managed = False
        finally:
            if self.lock:
                self.lock.close()

