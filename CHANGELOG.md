# Changelog

## Unreleased

### Added
- Report to warden's heartbeat: one https `POST` per cycle with a bearer token and a status JSON
  (`heartbeat_json.h`). Off unless `warden_heartbeat_url` and `warden_heartbeat_token` are set.
  Plain-http URLs are refused. warden needs a push endpoint to accept it (not in warden yet).
- CI (`.github/workflows/ci.yml`): hardening checks, host unit tests, `esphome config` and `esphome compile`
  with dummy secrets. Actions pinned by commit hash; ESPHome pinned to 2026.9.1.
- README: states that the firmware has no wake function; CI fails if wake code appears.

### Changed
- Status page: digest auth instead of basic, assets from flash (`local: true`), browser OTA explicitly off
  (`ota: false`), Restart button hidden from the page (`internal: true`).

### Unchanged
- ESP32-P4 and IP101 Ethernet settings (CI checks they don't drift).
