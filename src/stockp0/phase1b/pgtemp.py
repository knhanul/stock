"""격리된 임시 PostgreSQL 클러스터. 시험 전용.

- 새 임시 디렉터리에 initdb → 유닉스 소켓만 열고(TCP 미개방) 무작위 포트로 기동 → 끝나면 중지·삭제.
- 운영 DB·기존 클러스터·환경 설정을 건드리지 않는다. 바이너리가 없으면 None을 돌려 시험을 건너뛴다.
- root로 실행 중이면(컨테이너) initdb가 거부하므로 비특권 계정(postgres 등)으로 실행한다.
"""

from __future__ import annotations

import glob
import os
import pwd
import random
import shutil
import subprocess
import tempfile
import time


def find_bin_dir() -> str | None:
    env = os.environ.get("STOCK_PG_BIN")
    cands = ([env] if env else []) + sorted(glob.glob("/usr/lib/postgresql/*/bin"), reverse=True) + ["/usr/local/pgsql/bin", "/opt/homebrew/bin"]
    for d in cands:
        if d and os.path.exists(os.path.join(d, "initdb")) and os.path.exists(os.path.join(d, "pg_ctl")):
            return d
    w = shutil.which("initdb")
    return os.path.dirname(w) if w else None


class TempPostgres:
    def __init__(self) -> None:
        self.bin = find_bin_dir()
        self.dir: str | None = None
        self.port = random.randint(20000, 40000)
        self.user: str | None = None

    @property
    def available(self) -> bool:
        return self.bin is not None and os.name == "posix"

    def _run(self, args: list[str]) -> subprocess.CompletedProcess:
        cmd = args
        if self.user:
            cmd = ["runuser", "-u", self.user, "--"] + args
        return subprocess.run(cmd, capture_output=True, text=True, timeout=120)

    def start(self) -> str:
        if not self.available:
            raise RuntimeError("PostgreSQL 바이너리 없음")
        self.dir = tempfile.mkdtemp(prefix="stock_pgtmp_")
        data, sock = os.path.join(self.dir, "data"), os.path.join(self.dir, "sock")
        os.makedirs(sock)
        if os.geteuid() == 0:
            self.user = next((u for u in ("postgres", "nobody") if _user_exists(u)), None)
            pw = pwd.getpwnam(self.user)
            for p in (self.dir, sock):
                os.chown(p, pw.pw_uid, pw.pw_gid)
        r = self._run([os.path.join(self.bin, "initdb"), "-D", data, "-A", "trust", "-U", "stock", "-E", "UTF8", "--no-locale"])
        if r.returncode:
            raise RuntimeError("initdb 실패: " + r.stderr[-400:])
        opts = f"-c listen_addresses='' -c unix_socket_directories={sock} -p {self.port} -c fsync=off -c max_connections=30"
        r = self._run([os.path.join(self.bin, "pg_ctl"), "-D", data, "-o", opts, "-w", "-l", os.path.join(self.dir, "log"), "start"])
        if r.returncode:
            raise RuntimeError("pg_ctl start 실패: " + (r.stderr or r.stdout)[-400:])
        self.dsn = f"host={sock} port={self.port} user=stock dbname=postgres"
        for _ in range(50):
            try:
                import psycopg

                psycopg.connect(self.dsn).close()
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        return self.dsn

    def stop(self) -> None:
        if self.dir:
            self._run([os.path.join(self.bin, "pg_ctl"), "-D", os.path.join(self.dir, "data"), "-m", "immediate", "stop"])
            shutil.rmtree(self.dir, ignore_errors=True)
            self.dir = None

    def __enter__(self) -> "TempPostgres":
        self.start()
        return self

    def __exit__(self, *a) -> None:
        self.stop()


def _user_exists(u: str) -> bool:
    try:
        pwd.getpwnam(u)
        return True
    except KeyError:
        return False
