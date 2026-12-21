---
name: Bug report
about: Something in TunnelScout does not work as expected
title: ""
labels: bug
assignees: ""
---

## What happened

<!-- What you did, what you expected, what actually happened. -->

## Steps to reproduce

1.
2.
3.

## Environment

- **OS:** <!-- e.g. Windows 11 23H2, Ubuntu 24.04 -->
- **TunnelScout version:** <!-- the release tag, or the commit if you run from source -->
- **Windscribe client version:** <!-- Windscribe app -> About, or `windscribe-cli -v` -->
- **Protocol / port involved:** <!-- e.g. stealth:443, wireguard:53 - if the bug is route-specific -->
- **Server / city:** <!-- if it only happens on one location -->

## Log

Attach `tunnelscout.log` from your app data directory (`%LOCALAPPDATA%\TunnelScout` on Windows, `~/.local/share/tunnelscout` on Linux, `~/Library/Application Support/TunnelScout` on macOS, or next to `TunnelScout.exe` in portable mode). It is rotated at
2 MB, so the current file plus one `.1` copy is enough.

<!-- Drag the file here, or paste the last ~100 lines if it is large. -->

## Route summary

If the problem is about connecting or testing, paste the output of:

```bash
python tools/route_yield.py
```

It summarises which `protocol:port` combinations actually carried traffic, which is usually the
fastest way to tell a server problem from an app problem.

## Anything else

<!-- Screenshots, whether it worked before, antivirus involvement, unusual network (hotspot, CGNAT). -->
