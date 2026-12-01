# EZVIZ for Home Assistant (pyezvizapi 2.x)

A custom version of the Home Assistant EZVIZ integration. It uses
[pyezvizapi](https://github.com/RenierM26/pyEzvizApi) 2.x instead of the 1.0.5.0
the built-in integration pins, and adds a service that saves a camera's
recordings, which the built-in integration can't reach.

It replaces the built-in EZVIZ integration (same `ezviz` domain), so your existing
EZVIZ config entry, devices and entities keep working.

## What's different from the built-in integration

- **pyezvizapi 2.6.0 or newer**, the version Home Assistant's own EZVIZ integration moved to in its development branch, with its fixes since 1.0.5.0.
- **`ezviz.save_clip`**: saves the recording of an event from the camera's own
  storage (an SD card, or built in on battery cameras) as an MP4. EZVIZ keeps an
  event's video on the camera, not in its cloud (unless you have CloudPlay); the
  EZVIZ app plays it back through EZVIZ's relay, and so does this service.

## Saving a clip

```yaml
action: ezviz.save_clip
target:
  entity_id: camera.garden
data:
  filename: /media/rewind/garden/2026-11-30/101449-motion.mp4
  since: "2026-11-30 10:14:49"   # when the event happened; default five minutes ago
  wait: 60                       # seconds to wait for the recording to finish
response_variable: clip
```

The answer holds `file`, `begin`, `end`, `duration`, `bytes` and `woken`.

- The first finished recording from `since` on (or that began up to a minute
  before) is saved. A recording is listed by the camera once it has finished,
  so the service waits up to `wait` seconds for it.
- **Battery cameras** sleep. Right after an alarm the camera is still awake; if
  it has gone back to sleep, the service wakes it **once**, never more. A clip
  takes about a minute to come through the relay, and the camera stays awake for
  that time, so save the clips you want, not every motion.
- The clip is the camera's own video, for example 4K HEVC. Browsers often can't
  play HEVC; the [Rewind app](https://github.com/cyberjunky/home-assistant-apps/tree/main/app-rewind)
  converts it for playback.
- The file must be in a folder Home Assistant may write to: under `/media`, or
  one added to `allowlist_external_dirs`.
- The camera's clock is taken to be Home Assistant's time zone.

## Install

1. In HACS, add `https://github.com/cyberjunky/home-assistant-ezviz` as a custom
   repository of type Integration.
2. Install "EZVIZ (custom)" and restart Home Assistant.

Requires Home Assistant 2026.11 or newer.

To go back to the built-in integration, remove it from HACS and restart.

## Development

Tests use `pytest-homeassistant` and need Linux or macOS, and ffmpeg:

```
uv sync --group test
uv run pytest
```

## License

Apache-2.0, see [LICENSE](LICENSE). Based on the EZVIZ integration from
[Home Assistant Core](https://github.com/home-assistant/core) 2026.11.2,
copyright the Home Assistant authors.
