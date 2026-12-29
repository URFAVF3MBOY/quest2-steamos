# Set the SteamVR floor with Touch controllers

Build with `REBUILD=1 sh build.sh` from `image/` (see [BUILDING.md](BUILDING.md)).
The prebuilt driver does not read the offset, so the default build omits the tab.
The overlay uses the SteamOS image's Python 3, Pycairo, SteamVR OpenVR
`IVROverlay_028` and Quest 2 controller render models.

1. Press the right Oculus button, select **Floor** (down arrow), then **Measure**.
2. Release the trigger. Touch the floor with either or both controllers.
   The blue grid moves down and stays at the lowest contact when you stand up.
3. Press either trigger to save. Leaving the tab first cancels the preview.
   Use **Eye −2 cm** or **Eye +2 cm** to fine tune, or **Reset** to remove the offset.

The grid shows height only. It does not mark the safe limits of the room.
`q2metapose` places its first good headset pose at 1.6 m. Measure again
after rebooting or restarting tracking, since the physical origin changes.
Restarting just SteamVR keeps the measurement.

The overlay reads the raw poses and projects each controller model onto
the vertical axis. Two consecutive samples reject isolated dips. Confirmation
atomically writes a signed millimetre offset in `$XDG_RUNTIME_DIR/q2-floor-<tracking PID>`.
The driver applies the same translation to head and hands, without feedback
into the raw pose stream. Check `floor.txt` beside `vrdash.txt` for the
saved value. Run `python -m pytest image/src/hmd/test_floor.py` from the repo root.
