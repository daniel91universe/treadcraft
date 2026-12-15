# TreadCraft v0.5.1 — Fixed-speed workouts in QZ

Windows x64 portable and source distribution.

## Changes

- Fixed unintended QZ heart-rate control for fixed-speed workouts. TreadCraft now omits the implicit heart-rate target from XML exports and WebSocket sends.
- Preserved programmed speed, incline, duration and distance targets. Re-export or resend programs previously saved with an implicit heart-rate target to apply the fix.
- Improved Linux control sizing and QZ device details, stored the last verified QZ endpoint in XDG configuration and blocked workout sends to unverified endpoints.

## Windows distribution

Extract the complete `TreadCraft-v0.5.1-windows-x64.zip` and run `TreadCraft/TreadCraft.exe`. Keep `_internal` beside the executable. No Python installation is required for the portable build. Compare the archive's SHA-256 with the accompanying checksum. See the README for source setup and build instructions.

## Validation and known limitations

- Timed workouts passed physical validation on a NordicTrack Commercial LE with QZ beta 2.22, both through the diagnostic transfer (TC-BETA-08) and through the TreadCraft GUI (TC-BETA-09). The reported Garmin activity `25403595006` recorded all four laps and differed from the programmed total duration by one second.
- Automated regression tests cover XML exports and WebSocket payloads for timed and distance segments, including mixed workouts. The full Linux suite passed all 196 tests.
- QZ still has a preview issue for distance segments sent over WebSocket. Physical execution of those segments after TC-FIX-01 remains unverified.
- The treadmill startup procedure remains an operating workaround. The treadmill driver is outside the scope of this release.
