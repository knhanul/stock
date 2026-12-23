"""ux-home.mjs 가 쓰는 합성 시장 해설: 시험용 임시 자료 폴더에 2026-12-17 장전·장후 이야기를 저장한다(실제 자료·NAS 없음).

    python web/e2e/ux_home_fixture.py <임시 자료 폴더>
"""

import os
import sqlite3
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "tests")]

from test_stock13_story import fill, make, store  # noqa: E402

from stockapp.archive import NasStore  # noqa: E402


def main(data_dir: str) -> None:
    nas = NasStore(sqlite3.connect(":memory:", check_same_thread=False), "sqlite")
    nas.migrate()
    fill(nas, 700)
    store.build(nas, margin_min=30, dry_run=False, now=5)
    svc = make(nas, data_dir)
    for phase in ("pre", "post"):
        print(svc.generate({"date": "2026-12-17", "phase": phase})["story_id"])


if __name__ == "__main__":
    main(sys.argv[1])
