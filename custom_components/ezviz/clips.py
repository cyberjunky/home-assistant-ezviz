"""Save a camera's recording from its own storage (SD card, or built in on battery cameras).

EZVIZ keeps an event's video on the camera; the EZVIZ app plays it back through EZVIZ's relay,
and so does this, with pyezvizapi's cloud playback. A battery camera is awake for a while after
an alarm; it is woken (once) only when it turns out to be asleep, to spare its battery.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from pathlib import Path
import subprocess
import time
from typing import Any
from zoneinfo import ZoneInfo

from pyezvizapi.client import EzvizClient
from pyezvizapi.exceptions import HTTPError, PyEzvizError

_LOGGER = logging.getLogger(__name__)

# The record search wants the camera's own clock in this form
SEARCH_FORMAT = "%Y-%m-%d %H:%M:%S"
# How far before `since` a recording may begin: the alarm is noticed after the camera started
EARLY_S = 60
# After a wake-up the camera needs a moment before it answers
WAKE_SETTLE_S = 6
RETRY_S = 5
TRANSFER_TIMEOUT_S = 180
# What the record search answers for a camera that is asleep or unreachable
ASLEEP_CODES = ("2004", "2009")


class ClipError(Exception):
    """The clip could not be saved; the message says why, for the person calling the service."""


@dataclass
class Recording:
    begin: datetime
    end: datetime


def _local(text: str, zone: ZoneInfo) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=zone)


def find_recording(
    records: list[dict], since: datetime, now: datetime, zone: ZoneInfo
) -> Recording | None:
    """The recording of the event at `since`: finished, and the first one that ends after `since`
    and began no more than EARLY_S before it."""
    found = []
    for record in records:
        try:
            begin, end = _local(record["begin"], zone), _local(record["end"], zone)
        except KeyError, TypeError, ValueError:
            continue
        if end > now or end < since or begin < since - timedelta(seconds=EARLY_S):
            continue
        found.append(Recording(begin, end))
    return min(found, key=lambda r: r.begin) if found else None


def _asleep(err: Exception) -> bool:
    return any(code in str(err) for code in ASLEEP_CODES)


def _search(
    client: EzvizClient, serial: str, since: datetime, now: datetime, zone: ZoneInfo
) -> list[dict]:
    start = (
        (since - timedelta(seconds=EARLY_S)).astimezone(zone).strftime(SEARCH_FORMAT)
    )
    stop = (now + timedelta(seconds=60)).astimezone(zone).strftime(SEARCH_FORMAT)
    answer = client.search_records(serial, 1, serial, start, stop)
    return answer.get("records") or []


def save_clip(
    client: EzvizClient,
    serial: str,
    filename: Path,
    since: datetime,
    wait: float,
    zone: ZoneInfo,
    ffmpeg: str,
) -> dict[str, Any]:
    """Find the recording of the event at `since`, waiting up to `wait` seconds for it to finish,
    and save it as an MP4 at `filename`. Blocking: run it in the executor."""
    deadline = time.monotonic() + wait
    woken = False
    recording = None
    while True:
        now = datetime.now(zone)
        try:
            recording = find_recording(
                _search(client, serial, since, now, zone), since, now, zone
            )
        except (HTTPError, PyEzvizError) as err:
            if not _asleep(err):
                raise ClipError(
                    f"Could not list the camera's recordings: {err}"
                ) from err
            if woken:
                raise ClipError(
                    "The camera does not answer: it may be asleep or offline"
                ) from err
            # Once, and only now: the camera went back to sleep after its alarm
            _LOGGER.debug(
                "Camera %s is asleep; waking it once for its recording", serial
            )
            client.get_detection_sensibility(serial)
            woken = True
            time.sleep(WAKE_SETTLE_S)
            continue
        if recording or time.monotonic() >= deadline:
            break
        time.sleep(RETRY_S)
    if recording is None:
        raise ClipError(
            f"The camera has no finished recording since {since.isoformat()}"
        )

    utc = ZoneInfo("UTC")
    raw = filename.with_suffix(".ps")
    filename.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = client.save_clip(
            serial,
            str(raw),
            source="cloud-playback",
            cloud_playback_begin_time=recording.begin.astimezone(utc).strftime(
                "%Y%m%dT%H%M%SZ"
            ),
            cloud_playback_end_time=recording.end.astimezone(utc).strftime(
                "%Y%m%dT%H%M%SZ"
            ),
            cloud_playback_timezone=str(zone),
            cloud_playback_transfer_timeout=TRANSFER_TIMEOUT_S,
            channel=1,
        )
        # The relay sends MPEG-PS; an MP4 with the same video plays and seeks everywhere it can
        remux = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-v",
                "error",
                "-i",
                str(raw),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(filename),
            ],
            capture_output=True,
            timeout=120,
            check=False,
        )
        if remux.returncode != 0 or not filename.exists():
            raise ClipError(
                f"ffmpeg could not make an MP4: {remux.stderr.decode(errors='replace')[-200:]}"
            )
    except (HTTPError, PyEzvizError, TimeoutError, OSError) as err:
        filename.unlink(missing_ok=True)
        raise ClipError(f"Could not download the recording: {err}") from err
    finally:
        raw.unlink(missing_ok=True)
    return {
        "file": str(filename),
        "begin": recording.begin.isoformat(),
        "end": recording.end.isoformat(),
        "duration": result.get("observed_pts_span_seconds"),
        "bytes": filename.stat().st_size,
        "woken": woken,
    }
