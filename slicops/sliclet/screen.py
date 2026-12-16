"""Profile monitor Sliclet

:copyright: Copyright (c) 2025 The Board of Trustees of the Leland Stanford Junior University, through SLAC National Accelerator Laboratory (subject to receipt of any required approvals from the U.S. Dept. of Energy).  All Rights Reserved.
:license: http://github.com/slaclab/slicops/LICENSE
"""

from pykern.pkcollections import PKDict
from pykern.pkdebug import pkdc, pkdexc, pkdformat, pkdlog, pkdp
import numpy
import pykern.pkcompat
import pykern.pkconfig
import pykern.util
import queue
import slicops.device
import slicops.device.screen
import slicops.device_db
import slicops.plot
import slicops.sliclet
import threading
import time

_DEVICE_TYPE = "PROF"

_cfg = None

_BUTTONS_DISABLE = (
    ("single_button.ui.enabled", False),
    ("start_button.ui.enabled", False),
    ("stop_button.ui.enabled", False),
)

_TARGET_DISABLE = (
    ("target_in_button.ui.enabled", False),
    ("target_out_button.ui.enabled", False),
)

_TARGET_INVISIBLE = (
    ("target_in_button.ui.visible", False),
    ("target_out_button.ui.visible", False),
    ("target_status.ui.visible", False),
)

_TARGET_VISIBLE = (
    ("target_in_button.ui.visible", True),
    ("target_out_button.ui.visible", True),
    ("target_status.ui.visible", True),
)

_BUTTONS_INVISIBLE = (
    ("single_button.ui.visible", False),
    ("start_button.ui.visible", False),
    ("stop_button.ui.visible", False),
)

_BUTTONS_VISIBLE = (
    ("images_to_average.ui.visible", True),
    ("single_button.ui.visible", True),
    ("start_button.ui.visible", True),
    ("stop_button.ui.visible", True),
)

# Visible once a device is selected
_DEVICE_FIELDS = (
    "background_mode",
    "background_status",
    "grab_background_button",
)

# Visible once there is a plot
_PLOT_FIELDS = (
    "beam_stats",
    "bit_depth",
    "color_map",
    "curve_fit_method",
    "make_background_button",
    "roi",
    "save_to_file",
    "set_marker_button",
    "show_marker",
    "stream_to_file",
    "units",
)


def _ui_attrs(fields, is_on):
    return tuple((f"{f}.ui.{a}", is_on) for f in fields for a in ("enabled", "visible"))


_DEVICE_DISABLE = (
    (
        ("plot.ui.visible", False),
        # Useful to avoid large ctx sends
        ("plot.value", None),
        ("beam_stats.value", None),
        ("background_status.value", "none"),
        ("target_status.value", "unknown"),
        ("csi_name.ui.visible", False),
        ("csi_name.value", None),
    )
    # resolution is only visible when units is mm (see __resolution_visible)
    + _ui_attrs(_DEVICE_FIELDS + _PLOT_FIELDS + ("resolution",), False)
    + _BUTTONS_DISABLE
    + _BUTTONS_INVISIBLE
    + _TARGET_DISABLE
    + _TARGET_INVISIBLE
)

_DEVICE_ENABLE = (
    (("csi_name.ui.visible", True),)
    + _ui_attrs(_DEVICE_FIELDS, True)
    + _BUTTONS_VISIBLE
)

_PLOT_ENABLE = (("plot.ui.visible", True),) + _ui_attrs(_PLOT_FIELDS, True)


class Screen(slicops.sliclet.Base):
    def __init__(self, *args):
        self.__current_value = PKDict(acquire=None, image=None, target=None)
        super().__init__(*args)

    def handle_destroy(self):
        self.__device_destroy()

    def on_change_camera(self, txn, value, **kwargs):
        self.__device_change(txn, txn.field_value("beam_path"), value)

    def on_change_background_mode(self, txn, value, **kwargs):
        self.__reprocess(txn)

    def on_change_beam_path(self, txn, value, **kwargs):
        self.__beam_path_change(txn, value)

    def on_change_bit_depth(self, txn, value, **kwargs):
        self.__reprocess(txn)

    def on_change_curve_fit_method(self, txn, value, **kwargs):
        self.__reprocess(txn)

    def on_change_images_to_average(self, txn, value, **kwargs):
        self.__reprocess(txn)

    def on_change_resolution(self, txn, value, **kwargs):
        self.__reprocess(txn)

    def on_change_roi(self, txn, value, **kwargs):
        self.__reprocess(txn)

    def on_change_show_marker(self, txn, value, **kwargs):
        self.__reprocess(txn)

    def on_change_units(self, txn, value, **kwargs):
        self.__resolution_visible(txn)
        self.__reprocess(txn)

    def on_click_grab_background_button(self, txn, **kwargs):
        if not self.__device or self.__background_grab is not None:
            return
        g = PKDict(frames=[], ignore_until=0, restore=None)
        if (o := self.__device.meta.meta_float.get("beam_off_value")) is not None and (
            self.__device.has_accessor("beam_control")
        ):
            # Like profmon_grabBG: remember the beam state, turn it off, and
            # skip frames already in flight before collecting the background.
            try:
                r = self.__device.get("beam_control")
                self.__device.put("beam_control", o)
            except slicops.device.DeviceError as e:
                self.__user_alert(
                    txn, "background not grabbed: unable to turn beam off error={}", e
                )
                return
            g.pkupdate(
                restore=r, ignore_until=time.monotonic() + _cfg.background_settle_secs
            )
        self.__background_grab = g
        txn.multi_group_attr_set(
            ("grab_background_button.ui.enabled", False),
            (
                "background_status.value",
                "grabbing with beam off..." if g.restore is not None else "grabbing...",
            ),
        )
        if not self.__current_value["acquire"]:
            # Acquire just enough frames, like single_button
            self.__single_button = True
            self.__set(txn, "acquire", True, _BUTTONS_DISABLE)

    def on_click_make_background_button(self, txn, **kwargs):
        if not self.__image_set or (m := self.__image_set.last_mean()) is None:
            self.__user_alert(txn, "no image to make background from")
            return
        self.__background_set(txn, numpy.array(m, dtype=float), "from current image")

    def on_click_save_to_file(self, txn, **kwargs):
        if not self.__image_set or self.__image_set.last_fit() is None:
            self.__user_alert(txn, "no image to save")
            return
        # TODO(pjm) provide download link
        self.__user_alert(
            txn, "saved {}", self.__image_set.save_file(self.save_file_path())
        )

    def on_click_set_marker_button(self, txn, **kwargs):
        if (
            not self.__image_set
            or (f := self.__image_set.last_fit()) is None
            or f.centroid is None
        ):
            self.__user_alert(txn, "no beam centroid for marker")
            return
        self.__marker = f.centroid
        txn.field_value_set("show_marker", True)
        self.__reprocess(txn)

    def on_click_single_button(self, txn, **kwargs):
        self.__single_button = True
        self.__set(txn, "acquire", True, _BUTTONS_DISABLE)

    def on_click_start_button(self, txn, **kwargs):
        self.__set(txn, "acquire", True, _BUTTONS_DISABLE)

    def on_click_stop_button(self, txn, **kwargs):
        self.__set(txn, "acquire", False, _BUTTONS_DISABLE)

    def on_click_target_in_button(self, txn, **kwargs):
        self.__set(txn, "target", True, _TARGET_DISABLE, method="move_target")

    def on_click_target_out_button(self, txn, **kwargs):
        self.__set(txn, "acquire", False, _BUTTONS_DISABLE)
        self.__set(txn, "target", False, _TARGET_DISABLE, method="move_target")

    def handle_init(self, txn):
        self.__background = None
        self.__background_grab = None
        self.__device = None
        self.__handler = None
        self.__image_set = None
        self.__marker = None
        self.__single_button = False
        txn.multi_group_attr_set(
            ("beam_path.constraints.choices", slicops.device_db.beam_paths())
        )
        self.__beam_path_change(txn, None)
        self.__device_change(txn, None, None)
        b = c = None
        if pykern.pkconfig.in_dev_mode():
            b = _cfg.dev.beam_path
            c = _cfg.dev.camera
        # the values are None by default, but this initializes
        # the state of the choices, buttons and fields appropriately
        txn.field_value_set("beam_path", b)
        self.__beam_path_change(txn, b)
        txn.field_value_set("camera", c)

    def handle_start(self, txn):
        self.__device_setup(
            txn, txn.field_value("beam_path"), txn.field_value("camera")
        )

    def __background_end(self, txn):
        """End a grab and restore the beam if it was turned off

        Called on completion, cancel, and device destroy (txn is None).
        """
        g = self.__background_grab
        self.__background_grab = None
        if g is None or g.restore is None:
            return g
        try:
            self.__device.put("beam_control", g.restore)
        except Exception as e:
            pkdlog("restore beam_control={} error={} stack={}", g.restore, e, pkdexc())
            if txn:
                self.__user_alert(
                    txn,
                    "FAILED to turn beam back on (beam_control={}) error={}",
                    g.restore,
                    e,
                )
        return g

    def __background_frame(self, txn, image):
        if image is None or not image.size:
            return False
        g = self.__background_grab
        if time.monotonic() < g.ignore_until:
            # frame may have been taken before the beam was off
            return False
        g.frames.append(image)
        if len(g.frames) < txn.field_value("images_to_average"):
            return False
        self.__background_end(txn)
        n = len(g.frames)
        if g.restore is None:
            self.__user_alert(
                txn, "camera has no beam control; background may include the beam"
            )
            h = f"grabbed {n} frame(s), beam not turned off"
        else:
            h = f"grabbed {n} frame(s) with beam off"
        self.__background_set(txn, numpy.mean(g.frames, axis=0), h)
        return True

    def __background_set(self, txn, background, how):
        self.__background = background
        txn.multi_group_attr_set(
            ("grab_background_button.ui.enabled", True),
            (
                "background_status.value",
                f"{how} at {pykern.pkcompat.utcnow().strftime('%H:%M:%S')}",
            ),
        )
        if txn.field_value("background_mode") == "off":
            self.__user_alert(txn, "background saved; set Use Background to Subtract")
        self.__reprocess(txn)

    def __beam_path_change(self, txn, value):
        def _choices():
            if value is None:
                return ()
            return slicops.device_db.device_names(_DEVICE_TYPE, value)

        txn.multi_group_attr_set(
            ("camera.constraints.choices", _choices()),
            ("camera.value", None),
        )
        # This technically shouldn't happen
        if value is None:
            txn.multi_group_attr_set(
                _DEVICE_DISABLE
                + (("camera.ui.enabled", False), ("camera.ui.visible", False))
            )
        else:
            txn.multi_group_attr_set(
                (("camera.ui.enabled", True), ("camera.ui.visible", True))
            )
        if not self.__device:
            # No device change
            return
        c = self.__device.device_name
        if txn.is_field_value_valid("camera", c):
            # Camera is the same so restore the value, no device change
            txn.field_value_set("camera", c)
        else:
            self.__device_change(txn, value, None)

    def __device_change(self, txn, beam_path, camera):
        self.__device_destroy(txn)
        txn.multi_group_attr_set(_DEVICE_DISABLE)
        self.__device_setup(txn, beam_path, camera)

    def __device_destroy(self, txn=None):
        if not self.__device:
            return
        self.__background_end(txn)
        self.__background = None
        self.__image_set = None
        self.__marker = None
        self.__single_button = False
        self.__handler.destroy()
        self.__handler = None
        try:
            n = self.__device.device_name
        except Exception:
            n = None
        try:
            self.__device.destroy()
        except Exception as e:
            pkdlog("destroy device={} error={}", n, e)
        self.__device = None

    def __device_setup(self, txn, beam_path, camera):
        self.__handler = _Handler(
            self.__handle_device_error,
            PKDict(
                image=self.__handle_image,
                acquire=self.__handle_acquire,
                target_status=self.__handle_target_status,
            ),
        )

        if camera is None:
            return
        try:
            # If there's an epics issues, we have to clear the device
            self.__device = slicops.device.screen.Screen(
                beam_path,
                camera,
                self.__handler,
            )
        except slicops.device.DeviceError as e:
            pkdlog("error={} setting up {}, clearing; stack={}", e, camera, pkdexc())
            self.__device_destroy(txn)
            self.__user_alert(txn, "unable to connect to camera={} error={}", camera, e)
            return
        s = PKDict(_DEVICE_ENABLE + (("csi_name.value", self.__device.meta.csi_name),))
        if self.__device.has_accessor("target_status"):
            s.update(_TARGET_VISIBLE)
        txn.multi_group_attr_set(s)
        self.__new_image_set(txn)

    def __handle_acquire(self, acquire):
        with self.lock_for_update() as txn:
            self.__current_value["acquire"] = acquire
            n = not acquire
            # Leave plot alone
            txn.multi_group_attr_set(
                ("single_button.ui.enabled", n),
                ("start_button.ui.enabled", n),
                (
                    "stop_button.ui.enabled",
                    acquire and not self.__single_button,
                ),
            )
            if not acquire:
                self.__single_button = False
                if self.__background_end(txn) is not None:
                    txn.multi_group_attr_set(
                        ("grab_background_button.ui.enabled", True),
                        ("background_status.value", "grab cancelled"),
                    )

    def __handle_device_error(self, exc):
        self.put_exception(exc)

    def __handle_image(self, image):
        with self.lock_for_update() as txn:
            self.__current_value["image"] = image
            if self.__background_grab is not None:
                done = self.__background_frame(txn, image)
            else:
                done = self.__update_plot(txn)
            if done and self.__single_button:
                self.__set(txn, "acquire", False, _BUTTONS_DISABLE)
                txn.multi_group_attr_set(
                    ("single_button.ui.enabled", True),
                    ("start_button.ui.enabled", True),
                )

    def __image_set_args(self, txn):
        return PKDict(
            background=self.__background,
            marker=self.__marker if txn.field_value("show_marker") else None,
            meta=txn.multi_field_value(
                (
                    "beam_path",
                    "bit_depth",
                    "camera",
                    "csi_name",
                    "curve_fit_method",
                    "images_to_average",
                    "background_mode",
                    "resolution",
                    "roi",
                    "units",
                )
            ),
        )

    def __new_image_set(self, txn):
        self.__image_set = slicops.plot.ImageSet(**self.__image_set_args(txn))

    def __plot_set(self, txn, plot):
        if not txn.group_attr("plot", "ui", "visible"):
            txn.multi_group_attr_set(_PLOT_ENABLE)
            self.__resolution_visible(txn)
        txn.multi_group_attr_set(
            ("plot.value", plot),
            ("beam_stats.value", _beam_stats(plot.stats)),
        )

    def __reprocess(self, txn):
        if not self.__image_set:
            return
        if (p := self.__image_set.reprocess(**self.__image_set_args(txn))) is not None:
            self.__plot_set(txn, p)

    def __handle_target_status(self, status):
        with self.lock_for_update() as txn:
            self.__current_value["target"] = status
            txn.multi_group_attr_set(
                ("target_status", status.name),
                (
                    "target_in_button.ui.enabled",
                    status == slicops.device.screen.TargetStatus.OUT,
                ),
                (
                    "start_button.ui.enabled",
                    status == slicops.device.screen.TargetStatus.IN,
                ),
                (
                    "single_button.ui.enabled",
                    status == slicops.device.screen.TargetStatus.IN,
                ),
                (
                    "target_out_button.ui.enabled",
                    status == slicops.device.screen.TargetStatus.IN,
                ),
            )

    def __resolution_visible(self, txn):
        v = txn.field_value("units") == "mm" and txn.group_attr("plot", "ui", "visible")
        txn.multi_group_attr_set(
            ("resolution.ui.enabled", v), ("resolution.ui.visible", v)
        )

    def __set(self, txn, accessor, value, txn_set, method=None):
        if not self.__device or not self.__handler:
            # buttons already disabled
            return
        v = self.__current_value[accessor]
        if v is not None and v == value:
            # No button disable since nothing changed
            return
        txn.multi_group_attr_set(txn_set)
        try:
            if method is None:
                self.__device.put(accessor, value)
                # Record the request: an image monitor may fire before the
                # acquire monitor, and a stale value here would cause the
                # single/grab stop to be skipped as "unchanged".
                self.__current_value[accessor] = value
            else:
                m = getattr(self.__device, method)
                m(value)
        except slicops.device.DeviceError as e:
            pkdlog(
                "error={} on {}, clearing camera; stack={}", e, self.__device, pkdexc()
            )
            raise pykern.util.APIError(e)

    def __update_plot(self, txn):
        if not self.__device or not self.__handler:
            return False
        if (i := self.__current_value["image"]) is None or not i.size:
            return False
        if (p := self.__image_set.add_frame(i, pykern.pkcompat.utcnow())) is None:
            return False
        self.__plot_set(txn, p)
        if txn.field_value("stream_to_file"):
            self.__user_alert(
                txn, "streamed {}", self.__image_set.save_file(self.save_file_path())
            )
        return True

    def __user_alert(self, txn, fmt, *args):
        # TODO(pjm) a real notification widget; status shows the last message
        m = pkdformat(fmt, *args)
        pkdlog("user alert: {}", m)
        txn.multi_group_attr_set(("status.value", m), ("status.ui.visible", True))


CLASS = Screen


class _Handler(slicops.device.screen.EventHandler):
    def __init__(
        self,
        handle_device_error,
        handle_device_update,
    ):
        self.__destroyed = False
        self.__lock = threading.Lock()
        self.__handle_device_error = handle_device_error
        self.__handle_device_update = handle_device_update

    def destroy(self):
        with self.__lock:
            if self.__destroyed:
                return
            self.__destroyed = True
            self.__handle_device_error = None
            self.__handle_device_update = None

    def on_screen_device_error(self, exc):
        self.__handle_device_error(exc)

    def on_screen_device_update(self, accessor_name, value):
        # TODO move prev value to sliclet within txn
        if not accessor_name in self.__handle_device_update:
            raise AssertionError(f"unsupported accessor={n} {self}")
        h = self.__handle_device_update[accessor_name]
        h(value)


def _beam_stats(stats):
    # Fixed decimals so values keep their width (and decimal points
    # line up) as the beam moves from frame to frame.
    def _fmt(value, spec):
        if value is None:
            return "n/a"
        rv = f"{value:{spec}}"
        # avoid "-0.000"
        return rv[1:] if rv.startswith("-") and float(rv) == 0 else rv

    u = stats.units
    # um resolution in mm
    c = ".3f" if u == "mm" else ".1f"
    return PKDict(
        columns=["", "X", "Y"],
        rows=[
            [f"Centroid ({u})", _fmt(stats.x_mean, c), _fmt(stats.y_mean, c)],
            [f"Sigma ({u})", _fmt(stats.x_sig, c), _fmt(stats.y_sig, c)],
            ["Correlation", _fmt(stats.xy_corr, ".3f")],
            ["Intensity sum", _fmt(stats.sum, ".3e")],
        ],
    )


def _init():
    global _cfg

    _cfg = pykern.pkconfig.init(
        background_settle_secs=(
            1.0,
            float,
            "after turning the beam off, ignore frames for this long",
        ),
        dev=PKDict(
            beam_path=("DEV_BEAM_PATH", str, "dev beam path name"),
            camera=("DEV_CAMERA", str, "dev camera name"),
        ),
    )


_init()
