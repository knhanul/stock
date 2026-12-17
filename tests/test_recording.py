"""녹화 기본 OFF, 권한 미확인 시 차단, 합성 기록·재독출."""

import json
import os

import pytest

from stockp0.clock import FakeClock
from stockp0.models import MarketEvent
from stockp0.permissions import load_policy
from stockp0.recording import Recorder, RecordingBlocked, RecordingLimits, read_recording, verify_roundtrip
from stockp0.runner import recording_demo


def _limits(**kw):
    d = dict(allowed_symbols={"900001"}, max_duration_s=60, max_bytes=100_000, retention_days=1)
    d.update(kw)
    return RecordingLimits(**d)


def test_recording_is_off_by_default(tmp_path):
    with pytest.raises(RecordingBlocked, match="기본 OFF"):
        Recorder(enabled=False, provider="synthetic", origin="synthetic", policy=load_policy(), limits=_limits(),
                 out_path=str(tmp_path / "x.jsonl"), clock=FakeClock())
    assert not (tmp_path / "x.jsonl").exists()


@pytest.mark.parametrize("provider", ["kiwoom", "kis", "unknown_provider"])
def test_unclear_permission_blocks_recording_and_writes_nothing(tmp_path, provider):
    with pytest.raises(RecordingBlocked):
        Recorder(enabled=True, provider=provider, origin="live", policy=load_policy(), limits=_limits(),
                 out_path=str(tmp_path / "r.jsonl"), clock=FakeClock())
    assert list(tmp_path.iterdir()) == []


def test_permission_file_requires_basis(tmp_path, monkeypatch):
    p = tmp_path / "perm.json"
    p.write_text(json.dumps({"kiwoom": {"short_term_recording": {"status": "allowed"}}}), encoding="utf-8")
    with pytest.raises(ValueError, match="근거"):
        load_policy(str(p))


def test_allowed_with_basis_and_retention_limit(tmp_path):
    p = tmp_path / "perm.json"
    p.write_text(json.dumps({"kiwoom": {
        "short_term_recording": {"status": "conditional", "basis": "가상의 회신(테스트)", "retention_days": 1},
        "replay": {"status": "conditional", "basis": "가상의 회신(테스트)"}}}), encoding="utf-8")
    pol = load_policy(str(p))
    with pytest.raises(RecordingBlocked, match="보존기한"):
        Recorder(enabled=True, provider="kiwoom", origin="live", policy=pol, limits=_limits(retention_days=7),
                 out_path=str(tmp_path / "r.jsonl"), clock=FakeClock())
    rec = Recorder(enabled=True, provider="kiwoom", origin="live", policy=pol, limits=_limits(), out_path=str(tmp_path / "r.jsonl"), clock=FakeClock())
    ev = MarketEvent("kiwoom", "KRX", "900002", "trade", "090001", "s", 1, 1, 1)
    assert rec.record(ev) is False and rec.dropped_not_allowed == 1  # 허용 종목 외 차단


def test_size_and_time_limits(tmp_path):
    clock = FakeClock()
    rec = Recorder(enabled=True, provider="synthetic", origin="synthetic", policy=load_policy(), limits=_limits(max_bytes=600),
                   out_path=str(tmp_path / "r.jsonl"), clock=clock)
    n = 0
    for i in range(20):
        if rec.record(MarketEvent("synthetic", "KRX", "900001", "trade", "090001", "s", 1, 1, i + 1, price=1, qty=1)):
            n += 1
    assert rec.stopped_reason == "용량 한도 도달" and n < 20
    assert os.path.getsize(tmp_path / "r.jsonl") <= 600
    rec2 = Recorder(enabled=True, provider="synthetic", origin="synthetic", policy=load_policy(), limits=_limits(max_duration_s=1),
                    out_path=str(tmp_path / "r2.jsonl"), clock=clock)
    clock.advance(2)
    assert rec2.record(MarketEvent("synthetic", "KRX", "900001", "trade", "090001", "s", 1, 1, 1)) is False
    assert rec2.stopped_reason == "시간 한도 도달"


def test_synthetic_roundtrip_preserves_count_order_and_fields(tmp_path):
    out = recording_demo(str(tmp_path))
    assert out["kiwoom_blocked"] is True and out["kiwoom_file_created"] is False
    rt = out["synthetic_roundtrip"]
    assert rt["count_match"] and rt["order_match"] and rt["written"] > 0
    header, events, gaps = read_recording(str(tmp_path / "synthetic_recording.jsonl"))
    assert header["origin"] == "synthetic" and header["retention_days"] == 1
    required = {"provider", "exchange", "symbol", "event_type", "source_time", "source_time_precision", "recv_wall_ns",
                "local_seq", "available_wall_ns", "payload_version"}
    assert required <= set(events[0])


def test_gap_is_recorded(tmp_path):
    clock = FakeClock()
    rec = Recorder(enabled=True, provider="synthetic", origin="synthetic", policy=load_policy(), limits=_limits(),
                   out_path=str(tmp_path / "g.jsonl"), clock=clock)
    rec.note_gap(1, 2, "연결 끊김")
    rec.close()
    _, ev, gaps = read_recording(str(tmp_path / "g.jsonl"))
    assert len(gaps) == 1 and gaps[0]["reason"] == "연결 끊김"
    assert verify_roundtrip(str(tmp_path / "g.jsonl"), [])["gaps"] == 1
