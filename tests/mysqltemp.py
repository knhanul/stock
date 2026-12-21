"""시험용 임시 MySQL 호환 서버(MariaDB/MySQL 바이너리가 있을 때만). 임시 폴더·127.0.0.1·임의 포트, 끝나면 삭제.

운영 NAS는 MySQL 5.6.30 이다. 이 서버(대개 MariaDB 10.x)는 더 관대하므로 5.6 호환은 정적 검사(check_mysql56)와 함께 본다.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
import time


def find_server() -> str | None:
    for b in ("mariadbd", "mysqld"):
        p = shutil.which(b) or (f"/usr/sbin/{b}" if os.path.exists(f"/usr/sbin/{b}") else None)
        if p:
            return p
    return None


class TempMySQL:
    def __init__(self) -> None:
        self.bin = find_server()
        if not self.bin:
            raise RuntimeError("mysqld/mariadbd 없음")
        self.dir = tempfile.mkdtemp(prefix="stockapp-mysql-")
        self.port = _free_port()
        self.proc: subprocess.Popen | None = None
        self.password = "test-nas-pw-" + os.urandom(4).hex()

    def start(self) -> "TempMySQL":
        data = os.path.join(self.dir, "data")
        inst = shutil.which("mariadb-install-db") or shutil.which("mysql_install_db")
        user = ["--user=root"] if os.geteuid() == 0 else []
        subprocess.run([inst, f"--datadir={data}", "--auth-root-authentication-method=normal", "--skip-test-db", *user],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.proc = subprocess.Popen([self.bin, "--no-defaults", f"--datadir={data}", f"--port={self.port}", "--bind-address=127.0.0.1",
                                      f"--socket={self.dir}/s.sock", f"--pid-file={self.dir}/p.pid", "--skip-log-bin",
                                      "--character-set-server=utf8mb4", "--collation-server=utf8mb4_unicode_ci",
                                      "--sql-mode=STRICT_TRANS_TABLES,NO_ENGINE_SUBSTITUTION", *user],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        import pymysql

        for _ in range(100):
            try:
                c = pymysql.connect(unix_socket=f"{self.dir}/s.sock", user="root", password="")
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.2)
        else:
            raise RuntimeError("임시 MySQL 시작 실패")
        cur = c.cursor()
        cur.execute("CREATE DATABASE nuni_stock DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        cur.execute("CREATE USER 'nuni_stock'@'127.0.0.1' IDENTIFIED BY %s", (self.password,))
        cur.execute("GRANT ALL ON nuni_stock.* TO 'nuni_stock'@'127.0.0.1'")
        c.commit()
        c.close()
        return self

    def env(self) -> dict[str, str]:
        return {"NAS_STOCK_DB_HOST": "127.0.0.1", "NAS_STOCK_DB_PORT": str(self.port), "NAS_STOCK_DB_USER": "nuni_stock",
                "NAS_STOCK_DB_PASSWORD": self.password, "NAS_STOCK_DB_NAME": "nuni_stock"}

    def stop(self) -> None:
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        shutil.rmtree(self.dir, ignore_errors=True)


class ExternalMySQL:
    """STOCKAPP_TEST_MYSQL56="host:port:user:password" 로 지정한 시험 서버(예: docker mysql:5.6.51)에 임시 DB 를 만들고 끝나면 지운다.
    운영 NAS 주소를 넣지 않는다(시험이 표를 만들고 지움)."""

    def __init__(self, spec: str) -> None:
        self.host, port, self.user, self.password = spec.split(":", 3)
        self.port = int(port)
        self.db = "arch_t_" + os.urandom(5).hex()

    def start(self) -> "ExternalMySQL":
        import pymysql

        c = pymysql.connect(host=self.host, port=self.port, user=self.user, password=self.password)
        c.cursor().execute(f"CREATE DATABASE {self.db} DEFAULT CHARACTER SET utf8")
        c.close()
        return self

    def env(self) -> dict[str, str]:
        return {"NAS_STOCK_DB_HOST": self.host, "NAS_STOCK_DB_PORT": str(self.port), "NAS_STOCK_DB_USER": self.user,
                "NAS_STOCK_DB_PASSWORD": self.password, "NAS_STOCK_DB_NAME": self.db}

    def stop(self) -> None:
        import pymysql

        c = pymysql.connect(host=self.host, port=self.port, user=self.user, password=self.password)
        cur = c.cursor()
        # 시험이 닫지 않은 연결이 메타데이터 잠금을 잡고 있으면 DROP 이 멈춘다 → 이 시험 DB 연결만 끊는다.
        cur.execute("SELECT ID FROM information_schema.PROCESSLIST WHERE DB=%s AND ID<>CONNECTION_ID()", (self.db,))
        for (pid,) in cur.fetchall():
            try:
                cur.execute(f"KILL {int(pid)}")
            except Exception:  # noqa: BLE001
                pass
        cur.execute(f"DROP DATABASE IF EXISTS {self.db}")
        c.close()


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p
