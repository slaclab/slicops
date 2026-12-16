"""Test screen

:copyright: Copyright (c) 2024 The Board of Trustees of the Leland Stanford Junior University, through SLAC National Accelerator Laboratory (subject to receipt of any required approvals from the U.S. Dept. of Energy).  All Rights Reserved.
:license: http://github.com/slaclab/slicops/LICENSE
"""

import pytest

_BUTTONS = tuple(f"{k}_button.ui.enabled" for k in ("start", "stop", "single"))


@pytest.mark.asyncio(loop_scope="module")
async def test_basic():
    import os
    from slicops import unit_util

    # Use this package's device_db (DEV_CAMERA has beam_control) and
    # the IOC only writes images on changes so do not wait to settle
    os.environ.update(
        SLICOPS_CONFIG_PACKAGE_PATH="slicops",
        SLICOPS_SLICLET_SCREEN_BACKGROUND_SETTLE_SECS="0",
    )

    async def _buttons(s, expect, msg):
        from pykern import pkunit, pkdebug
        from pykern.pkdebug import pkdlog
        from asyncio.exceptions import CancelledError

        # Wait for buttons to "settle" on expect. The updates
        # are async so we can't control which update returns what.
        v = None
        while True:
            try:
                rv = await s.ctx_update()
            except (CancelledError, TimeoutError):
                # timed out so now report mismatch via pkunit
                pkunit.pkeq(expect, v, msg)
            # Some updates (e.g. status) do not include the buttons
            if None in (
                x := tuple(rv.fields.pkunchecked_nested_get(k) for k in _BUTTONS)
            ):
                continue
            v = x
            if v == expect:
                break
        return rv

    async def _until(s, dotted, check, msg):
        from pykern import pkunit
        from asyncio.exceptions import CancelledError

        # Updates only contain changed fields so wait for the one we want
        while True:
            try:
                rv = await s.ctx_update()
            except (CancelledError, TimeoutError):
                pkunit.pkfail("timed out waiting for {}", msg)
            if (v := rv.fields.pkunchecked_nested_get(dotted)) is not None and check(v):
                return rv

    with unit_util.start_ioc("ioc"):
        async with unit_util.SlicletSetup("screen") as s:
            from pykern import pkunit, pkdebug
            from pykern.pkdebug import pkdc, pkdexc, pkdlog, pkdp
            import asyncio
            import epics
            import numpy

            r = await s.ctx_update()
            pkunit.pkeq("DEV_BEAM_PATH", r.fields.beam_path.value)
            pkunit.pkeq("DEV_CAMERA", r.fields.camera.value)
            await _buttons(s, (True, False, True), "start/single enabled")
            await s.ctx_field_value_set(start_button=None)
            await _buttons(s, (False, False, False), "all disabled after start")
            await _buttons(s, (False, True, False), "acquire should fire")
            r = await s.ctx_update()
            p = r.fields.plot.value
            pkunit.pkeq(65, len(p.raw_pixels))
            pkunit.pkeq(50, len(p.raw_pixels[0]))
            # x fit should be 10
            # beam sits on a noisy pedestal (ioc.background_image)
            pkunit.pkeq(10.0, round(p.x.fit.results.sig, 1))
            pkunit.pkeq(13.0, round(p.y.fit.results.sig, 1))
            n, x, y = r.fields.beam_stats.value.rows[1]
            pkunit.pkeq("Sigma (pixel)", n)
            pkunit.pkeq((10.0, 13.0), (round(float(x), 1), round(float(y), 1)))
            await s.ctx_field_value_set(make_background_button=None)
            await _until(
                s,
                "background_status.value",
                lambda v: v.startswith("from current image"),
                "make background",
            )
            await s.ctx_field_value_set(background_mode="subtract")
            r = await _until(
                s,
                "plot.value",
                lambda v: numpy.max(v.raw_pixels) == 0,
                "image minus itself is zero",
            )
            pkunit.pkeq(
                ["Centroid (pixel)", "n/a", "n/a"], r.fields.beam_stats.value.rows[0]
            )
            await s.ctx_field_value_set(background_mode="off", roi="half")
            r = await _until(
                s, "plot.value", lambda v: len(v.raw_pixels) == 32, "half roi"
            )
            pkunit.pkeq(25, len(r.fields.plot.value.raw_pixels[0]))
            pkunit.pkeq([12.0, 37.0], r.fields.plot.value.x.domain)
            await s.ctx_field_value_set(set_marker_button=None)
            r = await _until(s, "plot.value", lambda v: v.marker, "marker")
            # ioc.gaussian_image centers on shape[0]//2 of the meshgrid (65 rows)
            pkunit.pkeq(32.5, round(r.fields.plot.value.marker.x, 1))
            await s.ctx_field_value_set(save_to_file=None)
            await _until(s, "status.value", lambda v: v.startswith("saved "), "save")
            # Grab BG turns the beam off (SimMode=3), grabs, and turns it back on
            await s.ctx_field_value_set(roi="full", grab_background_button=None)
            await _until(
                s,
                "background_status.value",
                lambda v: v.startswith("grabbed 1 frame(s) with beam off"),
                "grab background",
            )
            pkunit.pkeq(1, epics.caget("13SIM1:cam1:SimMode"), "beam restored")
            await s.ctx_field_value_set(background_mode="subtract")
            r = await _until(
                s,
                "plot.value",
                lambda v: v.x.fit.results and round(v.x.fit.results.sig, 2) == 10.0,
                "pedestal subtracted exactly",
            )
            pkunit.pkeq(13.0, round(r.fields.plot.value.y.fit.results.sig, 2))
            pkunit.pkeq(0.0, float(numpy.min(r.fields.plot.value.raw_pixels)))
            await s.ctx_field_value_set(stop_button=None)
            await _buttons(s, (True, False, True), "stopped")
            await s.ctx_field_value_set(
                beam_path="CU_SPEC",
                curve_fit_method="super_gaussian",
                stop_button=None,
            )
            r = await _buttons(s, (False, False, False), "all disabled after stop")
            pkunit.pkeq(None, r.fields.camera.value)
            # there's no device so buttons on not visible
            pkunit.pkeq(False, r.fields.start_button.ui.visible)
            with pkunit.pkexcept("unknown choice"):
                await s.ctx_field_value_set(camera="DEV_CAMERA")
            # TODO(robnagler) better error handling await _put(ux, "camera", "DEV_CAMERA", Exception)
            await s.ctx_field_value_set(camera="YAG01")
            r = await s.ctx_update()
            pkunit.pkeq("YAGS:IN20:211", r.fields.csi_name.value)
