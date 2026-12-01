"""Tests for saving a camera's recording (the save_clip service)."""

from datetime import datetime, timedelta
from pathlib import Path
import shutil
import subprocess
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pyezvizapi.exceptions import PyEzvizError
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.ezviz.clips import ClipError, find_recording, save_clip

from . import setup_integration
from .test_init import _mock_camera_data

ZONE = ZoneInfo("Europe/Amsterdam")
HAS_FFMPEG = shutil.which("ffmpeg") is not None


def _record(begin: datetime, seconds: int = 10) -> dict:
    return {
        "channelType": "D",
        "begin": begin.strftime("%Y-%m-%dT%H:%M:%S"),
        "end": (begin + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S"),
        "type": "ALARM",
    }


def test_find_recording() -> None:
    """The first finished recording around the event, not an older or unfinished one."""
    now = datetime(2026, 11, 30, 12, 0, 0, tzinfo=ZONE)
    since = now - timedelta(seconds=40)
    records = [
        _record(now - timedelta(hours=1)),  # long before
        _record(
            since - timedelta(seconds=5)
        ),  # began just before the alarm was noticed: this one
        _record(since + timedelta(seconds=20)),  # a later event
        _record(now - timedelta(seconds=3)),  # still recording
    ]
    found = find_recording(records, since, now, ZONE)
    assert found is not None
    assert found.begin == (since - timedelta(seconds=5)).replace(microsecond=0)
    assert find_recording(records[:1], since, now, ZONE) is None


@pytest.fixture
def fake_relay(tmp_path: Path):
    """The library's save_clip writes a short MPEG-PS, as the relay delivers."""

    def write(serial, output, **kwargs):
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x176:rate=25",
             "-t", "2", "-c:v", "mpeg2video", "-f", "vob", output],
            check=True,
        )  # fmt: skip
        return {"observed_pts_span_seconds": 2.0, "range_complete": True}

    return write


@pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")
def test_save_clip_wakes_once_when_asleep(tmp_path: Path, fake_relay) -> None:
    """Asleep at first: woken once, then the recording is found, saved and remuxed to MP4."""
    now = datetime.now(ZONE)
    client = MagicMock()
    client.search_records.side_effect = [
        PyEzvizError("Could not search records: Got {'meta': {'code': 2004}}"),
        {"records": [_record(now - timedelta(seconds=30))]},
    ]
    client.save_clip.side_effect = fake_relay
    target = tmp_path / "garden" / "clip.mp4"
    with patch("custom_components.ezviz.clips.time.sleep"):
        result = save_clip(
            client, "BC1", target, now - timedelta(seconds=25), 0, ZONE, "ffmpeg"
        )
    assert client.get_detection_sensibility.call_count == 1
    assert result["woken"] is True and result["bytes"] > 0
    assert target.exists() and not target.with_suffix(".ps").exists()
    kwargs = client.save_clip.call_args.kwargs
    assert (
        kwargs["source"] == "cloud-playback"
        and kwargs["cloud_playback_timezone"] == "Europe/Amsterdam"
    )
    assert kwargs["cloud_playback_begin_time"].endswith("Z")


def test_save_clip_does_not_wake_twice(tmp_path: Path) -> None:
    """A camera that stays asleep after one wake-up is left alone."""
    client = MagicMock()
    client.search_records.side_effect = PyEzvizError("Got {'meta': {'code': 2009}}")
    with (
        patch("custom_components.ezviz.clips.time.sleep"),
        pytest.raises(ClipError, match="does not answer"),
    ):
        save_clip(
            client, "BC1", tmp_path / "c.mp4", datetime.now(ZONE), 0, ZONE, "ffmpeg"
        )
    assert client.get_detection_sensibility.call_count == 1


def test_save_clip_without_recording(tmp_path: Path) -> None:
    """No finished recording within the wait: a clear error, no wake-up."""
    client = MagicMock()
    client.search_records.return_value = {"records": []}
    with pytest.raises(ClipError, match="no finished recording"):
        save_clip(
            client, "BC1", tmp_path / "c.mp4", datetime.now(ZONE), 0, ZONE, "ffmpeg"
        )
    client.get_detection_sensibility.assert_not_called()


async def test_save_clip_service(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_ezviz_client: AsyncMock,
    tmp_path: Path,
) -> None:
    """The service checks the file name and folder, and answers with the clip."""
    mock_ezviz_client.load_cameras.return_value = {"C666666": _mock_camera_data()}
    # The test fixtures mark ffmpeg as loaded without setting it up
    with patch(
        "custom_components.ezviz.camera.get_ffmpeg_manager",
        return_value=MagicMock(binary="ffmpeg"),
    ):
        await setup_integration(hass, mock_config_entry)
    hass.config.allowlist_external_dirs = {str(tmp_path)}
    answer = {
        "file": str(tmp_path / "a.mp4"),
        "begin": "x",
        "end": "y",
        "bytes": 1,
        "woken": False,
    }
    with patch(
        "custom_components.ezviz.camera.save_clip", return_value=answer
    ) as saved:
        result = await hass.services.async_call(
            "ezviz",
            "save_clip",
            {
                "entity_id": "camera.camera_1",
                "filename": str(tmp_path / "a.mp4"),
                "wait": 5,
            },
            blocking=True,
            return_response=True,
        )
    assert result == {"camera.camera_1": answer}
    assert saved.call_args.args[1] == "C666666"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "ezviz",
            "save_clip",
            {"entity_id": "camera.camera_1", "filename": "/config/secrets.mp4"},
            blocking=True,
            return_response=True,
        )
