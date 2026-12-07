# TDJ Championship Edition  🏁

**Tournament Edition — 2026 R01** | Organizer **v2.5.18** · Driver HUD **v1.8**

![TDJ Championship concept cover](docs/images/github-cover.jpg)

> **PUBLIC REPOSITORY:** The owner has approved public distribution of Organizer and Driver packages. Only install Organizer on the tournament administrator PC. This is a beta project, not a validated production release.

نسخة المنظّم 2.5.18 ولوحة المتسابق 1.8.

Installing Organizer v2.5.18 also installs its bundled HUD. Apply the HUD v1.8 archive afterwards if you want its display options on the organizer PC. Replay timing remains approximate.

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

[دليل المتسابق المصوّر | Driver HUD guide](docs/images/driver-hud-v1.8-ar.png)

### تغيير شعار البطولة | Customize the championship logo

1. أغلق اللعبة واحتفظ بنسخة من ملف الشعار الأصلي. مساره داخل مجلد اللعبة هو `assettocorsa/apps/lua/TDJDriver/championship_logos.png`.
2. افتح الصورة في محرر صور مثل GIMP أو Photoshop. ضع شعار بطولتك في مساحة **480 × 96 بكسل**. حافظ على تناسب الشعار واترك المساحة المحيطة به شفافة.
3. صدّر الصورة بصيغة **PNG** بنفس الاسم `championship_logos.png` واستبدل الملف. افتح اللعبة وشغّل **TDJ Driver HUD** لمعاينة الشعار تحت إشارات الانطلاق.
4. الشعار ملف محلي. لعرضه عند الجميع، وزّع الصورة على السايقين لاستبدالها في نفس المسار، أو استبدلها داخل نسخة من حزمة التثبيت في `apps/lua/TDJDriver/` قبل توزيعها. احتفظ بالصورة المخصّصة لإعادة تطبيقها بعد تحديث الحزمة.

To use your championship branding, back up the original PNG and edit it in an image editor. Keep the 480 × 96 transparent canvas and the original filename. Replace the file at the path above and reopen the HUD. Each PC needs a copy. You can also replace the image in your tournament’s installer before distributing it.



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

The current installer archives are under [`releases/`](releases/). Install Organizer only on the race control PC. Drivers can install HUD v1.8.

| Audience | File |
| --- | --- |
| Organizer only | [Organizer v2.5.18](releases/TDJ_Organizer_v2.5.18_Start_Lights_CM.zip?raw=true) |
| Drivers | [Driver HUD v1.8](releases/TDJ_HUD_v1.8_Clean_Overlay.zip?raw=true) |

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
| Driver HUD | **1.8** | Local start light volume, four themes, background opacity and window resizing. Open TDJ HUD Options to customize the display. |
| Driver | 1.2 | Dual-channel fallback for race state/targeted HUD transport (real multiplayer testing needed) |

---

**Assetto Corsa / Content Manager / CSP are third-party software. This is an independent tournament tool.**
