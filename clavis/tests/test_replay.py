"""Harnais de rejeu (§10) : valide tout le pipeline P0 sans matériel HOTAS."""

import json

import pytest

from clavis.core.capture.replay import ReplayCaptureBackend
from clavis.core.normalize import normalize
from clavis.core.state import Debouncer


@pytest.fixture
def replay_file(tmp_path):
    events = [
        {
            "ts": 1757400000.000,
            "device_path": "hdevice-1",
            "vendor_id": 0x231D,
            "product_id": 0x0200,
            "usage_page": 1,
            "usage": 34,
            "kind": "button",
            "index": 34,
            "value": 1,
            "direction": None,
        },
        {
            "ts": 1757400000.050,
            "device_path": "hdevice-1",
            "vendor_id": 0x231D,
            "product_id": 0x0200,
            "usage_page": 1,
            "usage": 34,
            "kind": "button",
            "index": 34,
            "value": 0,
            "direction": None,
        },
    ]
    path = tmp_path / "replay.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
    return path


@pytest.mark.asyncio
async def test_replay_backend_reproduces_recorded_events(replay_file) -> None:
    backend = ReplayCaptureBackend(replay_file, speed=0)
    seen = []
    async for hid_event in backend.events():
        seen.append(hid_event)
    await backend.close()

    assert len(seen) == 2
    assert seen[0].value == 1
    assert seen[1].value == 0


@pytest.mark.asyncio
async def test_replay_through_normalize_and_debounce_matches_expected_codes(replay_file) -> None:
    backend = ReplayCaptureBackend(replay_file, speed=0)
    debouncer = Debouncer()
    emitted = []
    async for hid_event in backend.events():
        control_event = normalize(hid_event)
        if debouncer.should_emit(control_event):
            emitted.append(f"{control_event.device_key}:{control_event.code}")
    await backend.close()

    assert emitted == ["231d_0200:btn34", "231d_0200:btn34"]
