# TDJ Championship Edition  🏁

**Tournament Edition — 2026 R01** | Organizer **v2.5.6** · Driver **v1.0**

![TDJ Championship concept cover](docs/images/github-cover.svg)

> **PRIVATE REPOSITORY.** The Organizer package is reserved for the tournament organizer. Do not distribute its source or installation package to competitors. This is a beta project, not a validated production release.

## Overview | نبذة عن المشروع

TDJ is an Assetto Corsa tournament-control toolkit with separate Content Manager packages for the organizer and drivers. The Organizer manages rounds, marshaling messages, start-light commands, camera views, recording, and results; drivers receive a compact in-game HUD. No additional authentication server is part of this distribution.

برنامج TDJ لإدارة بطولات الدرفت داخل Assetto Corsa، بنسختين: **Organizer** للمنظم و**Driver** للمتسابقين. يدعم الرسائل، إشارة الانطلاق، الأسماء، الجولات، النتائج والكاميرات.

### Organizer / نسخة المنظم

- TANDEM, SOLO, QUALIFYING round modes; driver selection and manually typed names
- Start-signal controls, recall, and event announcements
- Separate, hideable **Messages / Chat** window with 10 editable presets
- PUBLIC / DRIVER / ALL chat targets, with separate Game Chat and Driver HUD send options
- Winner and result selection, highlighting, optional **PUBLISH / HIDE**
- Score input with adjustable maximum for qualifying
- DRIFT / CHASE / ORBIT / FREE / COCKPIT cameras (mouse-wheel zoom support varies by context)
- Clip capture and experimental **Quick Replay** (library, timeline seek, zoom)

### Driver / نسخة المتسابق

- Small in-game HUD with driver names and round type
- Start lights, sound cues and announcements
- Results **only if published** by organizer
- OAA + Oman Digital Motorsports branding

## Images | الصور

The project archive contains six prepared screenshots and concept previews in `docs/images/`. These binary files are **not yet uploaded to GitHub**. After uploading, the full image gallery can be restored from the packaged README.

## Download and installation | التحميل والتثبيت

**Installer and source upload pending.** The complete archive is prepared separately; this repository currently contains the documentation and preview images. Once uploaded, installers will be under [`releases/`](releases/):

| Audience | File |
| --- | --- |
| Organizer only | `TDJ_Organizer_2026R01_v2.5.6_MESSAGES_SINGLE_HEADER_CM.zip` |
| Drivers | `TDJ_Driver_2026R01_v1.0_CHAT_HUD_CM.zip` |

1. Close Assetto Corsa completely.
2. Drag the appropriate ZIP file into **Content Manager** and install.
3. On the organizer PC, enable Python apps **TDJRaceControl** and **TDJMessages** as well as the bundled CSP Lua apps.
4. On competitor PCs, install **Driver only**, enable its CSP Lua app, and do not install the organizer package.
5. Test a two-PC online session before the tournament. Network HUD synchronization and replay stability are **not fully verified**.

## Upload status

- [x] Repository is private
- [x] README and core documentation uploaded
- [ ] Source files under `src/` pending upload
- [ ] Binary installers under `releases/` pending upload
- [ ] Preview images under `docs/images/` pending upload

The packaged project archive contains the complete directory structure. Do not treat this README as confirmation that installers are available from GitHub yet.

## Repository layout

- `src/apps/python/` — Organizer Race Control and Messages apps, plus replay helpers
- `src/apps/lua/` — CSP bridges, signals and Driver HUD
- `src/content/` — app icons and related assets
- `releases/` — complete Content Manager installation packages
- `docs/images/` — project previews and screenshots
- `SHA256SUMS.txt` — installer checksums

## Limitations and safety notes

- This project uses **separate ZIP distribution**, not secure role-based authentication. Protect the organizer installer.
- Chat mentions such as `@driver` are **public chat text**, not private DMs. Targeted HUD display requires compatible CSP synchronization.
- In-game replay / viewer and camera interaction remain **beta** and can differ by CSP version, car, and track.
- Source, audio, logo assets, and third-party binaries may be subject to separate rights. No open-source license is provided by this archive.
- Do not treat the SVG design previews as actual software screenshots.

## Changelog

| Component | Version | Main change |
| --- | --- | --- |
| Organizer | **2.5.6** | Removed duplicated internal Messages logo/title; keeps native window title |
| Organizer | 2.5.5 | Messenger icon path + readable selected-result button labels |
| Organizer | 2.5.2 | Independent Messages window and organizer layout integration |
| Driver | **1.0** | Compatible Driver HUD for targeted messages |

---

**Assetto Corsa / Content Manager / CSP are third-party software. This is an independent tournament tool.**