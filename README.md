# TDJ Championship Edition  🏁

**Tournament Edition — 2026 R01** | Organizer **v2.5.18** · Driver **v1.2**

![TDJ Championship concept cover](docs/images/github-cover.jpg)

> **PUBLIC REPOSITORY:** The owner has approved public distribution of Organizer and Driver packages. Only install Organizer on the tournament administrator PC. This is a beta project, not a validated production release.

تحديث المنظّم فقط. يبقى المتسابقون على الإصدار 1.2. اختبر إشارات الانطلاق ونشر النتائج على السيرفر قبل البطولة.

The source under src matches the Organizer variant of the HUD. The Driver v1.2 installer is unchanged. Practice uses SOLO with a temporary announcement on Driver v1.2. Replay timing remains approximate.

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

The following pictures are a mixture of **approved design concepts** and **actual earlier-build screenshots**. They are not all captures from Organizer v2.5.18.

| Organizer design concept | Messages dock concept |
|:--:|:--:|
| ![Organizer layout](docs/images/organizer-layout-concept.jpg) | ![Messenger window](docs/images/messages-panel-concept.png) |

**Driver HUD concept**

![Driver HUD](docs/images/driver-hud-concept.png)

**Actual in-game screen (earlier build)**

![Actual earlier build](docs/images/organizer-actual-earlier-build.jpg)

**Quick Replay (earlier build)**

![Quick Replay screenshot](docs/images/quick-replay-actual-earlier-build.jpg)

## Download and installation | التحميل والتثبيت

The current installer archives are under [`releases/`](releases/). Install Organizer only on the race control PC. Drivers keep v1.2.

| Audience | File |
| --- | --- |
| Organizer only | [Organizer v2.5.18](releases/TDJ_Organizer_v2.5.18_Start_Lights_CM.zip?raw=true) |
| Drivers | `TDJ_Driver_2026R01_v1.2_DUAL_CHANNEL_CM.zip` |

1. Close Assetto Corsa completely.
2. Drag the appropriate ZIP file into **Content Manager** and install.
3. On the organizer PC, enable Python apps **TDJRaceControl** and **TDJMessages** as well as the bundled CSP Lua apps.
4. On competitor PCs, install **Driver only**, enable its CSP Lua app, and do not install the organizer package.
5. Test a two-PC online session before the tournament. Network HUD synchronization and replay stability are **not fully verified**.

## Repository layout

- `src/apps/python/` — Organizer Race Control and Messages apps, plus replay helpers
- `src/apps/lua/` — CSP bridges, signals and Driver HUD
- `src/content/` — app icons and related assets
- `releases/` — complete Content Manager installation packages
- `docs/images/` — project previews and screenshots
- `SHA256SUMS.txt` — installer checksums

## Limitations and safety notes

- This project uses **separate ZIP distribution**, not secure role-based authentication. The organizer installer is public, so do not rely on distribution secrecy for access control.
- Chat mentions such as `@driver` are **public chat text**, not private DMs. Targeted HUD display requires compatible CSP synchronization.
- In-game replay / viewer and camera interaction remain **beta** and can differ by CSP version, car, and track.
- Source, audio, logo assets, and third-party binaries may be subject to separate rights. No open-source license is provided by this archive.
- Do not treat all the design-concept images as actual software screenshots.

## Changelog

| Component | Version | Main change |
| --- | --- | --- |
| Organizer | **2.5.18** | Driver lists, Practice Run, qualifying score publishing and automatic START retries. Green lasts three seconds. Simulation only, live server testing pending. |
| Organizer | 2.5.10 | Safer Quick Replay shutdown; prevents force-kill of a still-attached engine window (Windows live test pending) |
| Organizer | 2.5.9 | Improved replay trimming / duration handling, timeline feedback |
| Organizer | 2.5.8 | Extra CSP race-state fallback channel to handle server limitations |
| Organizer | 2.5.6 | Removed duplicated internal Messages logo/title; keeps native window title |
| Organizer | 2.5.5 | Messenger icon path + readable selected-result button labels |
| Organizer | 2.5.2 | Independent Messages window and organizer layout integration |
| Driver | **1.2** | Dual-channel fallback for race state/targeted HUD transport (real multiplayer testing needed) |

---

**Assetto Corsa / Content Manager / CSP are third-party software. This is an independent tournament tool.**
