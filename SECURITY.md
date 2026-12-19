# Security Policy

## Supported versions

Only the latest release on the
[Releases page](https://github.com/alexmit880-ops/EngineX-Player/releases)
is supported with security fixes. Older versions are not patched — please
update before reporting.

| Version | Supported |
| ------- | --------- |
| Latest release (1.2.x) | ✅ |
| Older | ❌ |

## Reporting a vulnerability

Please **do not** open a public issue for security problems.

Report privately by email: **alexmit880@gmail.com**

Please include:

- the affected version and install method (installer or from source),
- a description of the problem and its impact,
- steps to reproduce, logs or a proof of concept if you have them.

What to avoid: API tokens (ListenBrainz, Last.fm, scrobbler keys),
browser cookies and other users' personal data. This is a
single-maintainer project; reports are handled on a best-effort basis,
usually within a few days.

## Scope notes

Areas of particular interest:

- the installer (`installer.iss`, Inno Setup) and update path,
- invocation of external tools (mpv, ffmpeg, yt-dlp) — argument handling
  with user-supplied URLs,
- local data in `%LOCALAPPDATA%\SubQ\YouTubeMusicWidget\`
  (event journal, caches, logs),
- parsing of user-supplied playlists (M3U/IPTV) and URLs,
- the shared favorites file used for OneDrive sync between devices.

The installer is not code-signed; SHA-256 hashes are published with each
release so users can verify the file they downloaded. The app contains
no ads and no third-party trackers, and does not require accounts.
