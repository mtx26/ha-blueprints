"""Starts Home Assistant on a clock the test harness can move (tests/run_routine.sh).

The routine's triggers fire at times of day (a reminder, midnight): the tests
move the clock instead of waiting for them. Wall-clock time is shifted by an
offset read from /config/.test_clock, so it survives a restart; the event
loop's monotonic clock is not, so timers keep their real durations.
Usage: python clock.py -c /config [Home Assistant options]
"""
import datetime as dt
import pathlib
import runpy
import sys
import time
import types

FILE = pathlib.Path("/config/.test_clock")

clock = types.ModuleType("routine_clock")
clock.offset = float(FILE.read_text()) if FILE.exists() else 0.0
clock.real_time = time.time
clock.save = lambda offset: FILE.write_text(repr(offset))
sys.modules["routine_clock"] = clock  # the harness integration moves it

time.time = lambda: clock.real_time() + clock.offset

# Before any other Home Assistant module: some import these two by name.
import homeassistant.util.dt as dt_util  # noqa: E402

dt_util.utcnow = lambda: dt.datetime.fromtimestamp(time.time(), dt.UTC)
dt_util.now = lambda time_zone=None: dt.datetime.fromtimestamp(
    time.time(), time_zone or dt_util.get_default_time_zone())

sys.argv = ["homeassistant", *sys.argv[1:]]
runpy.run_module("homeassistant", run_name="__main__", alter_sys=True)
