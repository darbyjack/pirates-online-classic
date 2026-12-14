# Desktop reference captures — Phase 4 (p4-desktop-ref)

Date: 2026-12-14 ~19:18 UTC. Capture stopped on request; partial results below are final for this run.

## Deliverable screenshots (1280x720 PNGs)

- `ref-chooser.png` — avatar chooser, default-selected avatar on pier, PLAY button visible. Same fixed chooser camera as Android shots.
- `ref-create1.png` — character creation page 1 (Make-A-Pirate, Gender/Shape/Height/Skin Tone swatches visible), in jail interior. Desktop jail floor renders as textured stone slabs.
- `ref-jail.png` — tutorial jail spawn: Nate Pugrat (tutorial state 1) inside cell facing gate, same spawn framing as Android `tut-spawn1.png` (Jeremiah).
- `ref-portroyal.png` — Port Royal spawn (Eric Dockfish): grass yard by Governor's Mansion wall/buildings, quest dialog ("Defeat Navy Soldiers… OK") and Port Royal minimap/HUD visible. This is the spawn viewpoint, **not** the main street; walking/turning toward the street was in progress (W/A/right-drag worked, see below) when capture was stopped. Also saved: `ref-portroyal-spawn.png` (same file), `ref-portroyal-spawn2.png` (second Eric spawn after a later session, facing sea/ship).
- Supporting/intermediate frames in same dir: `poll*.png`, `after-cancel.png`, `select-nate.png`, `select-eric.png`, `portroyalB4_*.png`, `portroyalB5_*.png`, `crop-dialog.png`, plus driver `xtest.py` and session stdout logs `client*_stdout.log`, server logs `astrond.log`/`uberdog.log`/`district.log`.

## Window size / how a true 1280x720 was obtained

- Xvfb `:99 -screen 0 1280x720x24`; screenshots via one-shot `ffmpeg -f x11grab -video_size 1280x720`.
- Stock repo config is `win-size 800 600`. A staged game dir outside the repo was used (`/tmp/poc-ref-stage/game`, symlinks into the repo, real `config/` dir with symlinked prcs + a real `personal.prc`; `resources` symlinked to `/home/glare/dev/resources`). No repo files were modified (`git status` unchanged apart from pre-existing untracked android/ files; no `config/personal.prc` in repo).
- First attempt with only `win-size 1280 720` in personal.prc produced a cropped 1280-tall frame (PLAY off-screen): `pirates/piratesgui/GameOptions.py:config_to_options` sets both width and height from `win_size.getValue()` (first word), i.e. 1280x1280, cropped by the 720p Xvfb. Fix used: seed staged `game_options.txt` (state=working, window/fullscreen 1280x720, copy of repo `last_working_options.txt` values) so the `Options.load()` path (validated against the widescreen table containing (1280,720)) sets the size. Result: true 1280x720 window, PLAY at approx (640,655), CREATE A PIRATE at (150,285) — matching the briefed coordinates.

## Input / navigation

- No xdotool/wmctrl on host. Used `xtest.py` (ctypes libX11/libXtst `XTestFakeMotion/Button/KeyEvent`): click, drag (button 3 = camera look), hold-key, type.
- Session A (`skip-tutorial #f` in staged personal.prc): chooser → click CREATE A PIRATE (150,285) → Jail loading screen → Make-A-Pirate p1 (`ref-create1.png`) → Cancel (35,27) → chooser → select Nate Pugrat banner (150,315) → PLAY (640,655) → jail spawn (`ref-jail.png`).
- Session B (`skip-tutorial #t`): chooser → select Eric Dockfish banner (150,345) → PLAY (640,655) → Port Royal loading screen → spawn (`ref-portroyal.png`, quest dialog still up; OK-button clicks at ~(410,630), incl. 1.5 s hold, did not dismiss it, and Return opens chat instead — movement with W still worked; A turns avatar, right-drag rotates camera).

## Dev server (restarted, left running)

- How it was originally launched: staged cluster at `/tmp/poc-server-test2` (created 06:16 by `ios/game/run-local-server.sh` + `prepare_server.py`; logs there show last prior run 17:25–17:33). `prepare_server.py` requires a *new* work dir, so the existing staged dir was reused and the three processes relaunched manually with the same commands as `run-local-server.sh`:
  - Astron: `cd /tmp/poc-server-test2/astron && ./astrond --loglevel info config/astrond.yml` — PID **1365040**, listening 127.0.0.1:6667 (also 7199/7197).
  - UberDOG: `cd /tmp/poc-server-test2/game && PYTHONPATH=/home/glare/dev/pirates-online-classic /tmp/poc-venv/bin/python -u -m pirates.uberdog.ServiceStart --base-channel 1000000 --stateserver 10000 --astron-ip 127.0.0.1:7199 --eventlogger-ip 127.0.0.1:7197 config/server.prc config/general.prc config/dev.prc` — PID **1365252**.
  - District AI: same env, `pirates.ai.ServiceStart --base-channel 401000000 --district-name Simulator …` — PID **1365353**.
  - Logs for this run: `astrond.log`, `uberdog.log`, `district.log` in this directory. **Left running** (loopback-only dev server, no production connection).
- Note: I first restarted the similar staged dir `/tmp/poc-server-test`, found its DBs empty (8-byte semidbm stubs, no avatars), killed it, and switched to `/tmp/poc-server-test2`, whose `astron/databases/astrondb/*.yaml` holds account `android-dev` (100000000) with Jeremiah Truemonger (tutorial=2), Nate Pugrat (tutorial=1), Eric Dockfish (tutorial=0, Port Royal return location).

## GL identity (desktop reference renderer)

From pre-existing `p4-desktop/gl_identity_v2.json` (same host/venv/pipe as these captures):
- Panda3D 1.10.16, Python 3.11.16 (`/tmp/poc-venv`), glxGraphicsPipe.
- Renderer: **llvmpipe (LLVM 22.1.2, 256 bits)**, Vendor Mesa, version **4.6 (Compatibility Profile) Mesa 26.2.4-1ubuntu1~26.04.1**, GLSL 4.60, shader model 6. (Xvfb + Mesa software GL in client log `~/.local/state/PiratesOnlineClassic/logs/client-20261214-190043.log` etc.)

## Client exit status

- Session A: terminated with SIGTERM after captures (no exit file; timeout wrapper killed, cf. session B4 `EXIT:143`).
- Port Royal attempts B/B2/B3 **crashed, exit 1**: `OSError: Could not load model file(s): ['models/islands/pir_m_are_isl_mysterious_01_worldmap']` (then `_03`) in `MapDecor.PlaceOnMap` — these mysterious-island worldmap models are absent from the available resource set. The Android tolerance flag `poc-allow-missing-decor-models` is gated to Android only (`MapDecor._missing_decor_tolerated` returns False on desktop), so the flag alone did not help on desktop.
- Workaround used for B4/B5 (staged dir only): placeholder copies of `phase_3/models/islands/rambleshack_worldmap.bam` placed at `/tmp/poc-ref-stage/extra/models/islands/pir_m_are_isl_mysterious_{01..10}_worldmap.bam` + `model-path /tmp/poc-ref-stage/extra` in staged personal.prc. These are only used for the off-screen world-map-ball decor island icons, **not** for Port Royal street/terrain assets. With that, Port Royal loaded and spawned normally.
- Session B4: exited `EXIT:143` (SIGTERM via timeout wrapper, written to `clientB4_stdout.log`) after spawn/movement tests. Session B5: `EXIT:143` in `clientB5_stdout.log` (SIGTERM on cleanup at stop request).

## Cleanup

- Client and Xvfb processes started for captures were killed (verified: no `client_main`/`Xvfb :99`/x11grab ffmpeg processes remain). Dev server processes above intentionally left running on 127.0.0.1.

## Not completed

- `ref-portroyal.png` is the Eric spawn yard view, not a main-street viewpoint (walk/turn toward street was mid-attempt when told to stop; W/A/right-drag camera do work). No offline model-viewer close-ups were needed because the server path ultimately succeeded.
