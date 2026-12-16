"""Plot functions

:copyright: Copyright (c) 2025 The Board of Trustees of the Leland Stanford Junior University, through SLAC National Accelerator Laboratory (subject to receipt of any required approvals from the U.S. Dept. of Energy).  All Rights Reserved.
:license: http://github.com/slaclab/slicops/LICENSE
"""

from pykern.pkcollections import PKDict
from pykern.pkdebug import pkdc, pkdexc, pkdlog, pkdp
import h5py
import numpy
import pykern.pkio
import scipy.optimize

#: Fraction removed by the "RMS cut" methods (profmon_process default cut=.05)
_RMS_CUT = 0.05


class ImageSet:
    """Fits images, possibly averaging.

    Can take arbitrary meta data, e.g. pv and it will be written by
    `save_file`.

    Args:
        meta (PKDict): images_to_average, camera, curve_fit_method, pv,
            and optional processing parameters (see `process_image`)
        background (ndarray): image to subtract or show [None]
        marker (PKDict): beam marker in pixel coordinates (col, row) [None]
    """

    def __init__(self, meta, background=None, marker=None):
        self.meta = meta
        self.background = background
        self.marker = marker
        self._frames = []
        self._timestamps = []
        self._prev = None

    def add_frame(self, frame, timestamp):
        """Add and update fit

        Args:
            frame (ndarray): new image
            timestamp (datetime): time of frame
        Returns:
            PKDict: frame and fit or None if not enough frames
        """

        def _mean():
            if len(self._frames) == 1:
                return self._frames[-1]
            return numpy.mean(self._frames, axis=0)

        self._frames.append(frame)
        self._timestamps.append(timestamp)
        if len(self._frames) < self.meta.images_to_average:
            return None
        self._prev = PKDict(
            frames=self._frames,
            mean=_mean(),
            timestamps=self._timestamps,
        )
        self._frames = []
        self._timestamps = []
        return self._process()

    def last_fit(self):
        """Most recent result from `process_image`

        Returns:
            PKDict: result or None if no image yet
        """
        return None if self._prev is None else self._prev.fit

    def last_mean(self):
        """Most recent averaged image before processing

        Returns:
            ndarray: image or None if no image yet
        """
        return None if self._prev is None else self._prev.mean

    def reprocess(self, meta, background=None, marker=None):
        """Change processing parameters and recompute last image

        Pending frames are discarded if images_to_average changes.

        Args:
            meta (PKDict): same as constructor
            background (ndarray): same as constructor
            marker (PKDict): same as constructor
        Returns:
            PKDict: result of `process_image` or None if no image yet
        """
        if meta.images_to_average != self.meta.images_to_average:
            self._frames = []
            self._timestamps = []
        self.meta = meta
        self.background = background
        self.marker = marker
        if self._prev is None:
            return None
        return self._process()

    def save_file(self, dir_path):
        # TODO(robnagler) the naming is a bit goofy, possibly frames/{images,timestamps} and analysis.
        """Creates a hdf5 file with the structure::
            /image Group (attrs: beam stats)
              /background Dataset {ysize, xsize} (if background in use)
              /mean Dataset {ysize, xsize}
              /x Group
                /fit Dataset {xsize}
                /profile Dataset {xsize}
              /y Group
                /fit Dataset {ysize}
                /profile Dataset {ysize}
            /meta Group (camera, curve_fit_method, images_to_average, etc.)
              /frames Dataset {images_to_average, ysize, xsize}
              /timestamps Dataset {images_to_average}

        Args:
            dir_path (py.path): directory
        Returns:
            py.path: file written
        """

        def _image_dim(meta_group, dim):
            g = meta_group.create_group(dim)
            f = self._prev.fit[dim]
            g.create_dataset("profile", data=f.lineout)
            if not f.fit.results:
                return
            g.attrs.update(f.fit.results)
            g.create_dataset("fit", data=f.fit.fit_line)

        def _meta(h5_file):
            g = h5_file.create_group("meta")
            g.attrs.update(_not_none(self.meta))
            g.create_dataset("frames", data=self._prev.frames)
            g.create_dataset(
                "timestamps",
                data=[d.timestamp() for d in self._prev.timestamps],
            )

        def _not_none(values):
            # h5py attrs cannot store None
            return PKDict((k, v) for k, v in values.items() if v is not None)

        def _path():
            # TODO(robnagler) centralize timestamp format
            t = self._prev.timestamps[-1]
            rv = dir_path.join(
                t.strftime("%Y-%m"),
                # microseconds so streamed files do not overwrite each other
                f"{t.strftime('%Y%m%dT%H%M%S.%fZ')}-{self.meta.camera}.h5",
            )
            rv.dirpath().ensure(dir=True)
            pkdlog("Saving image set to {}", rv)
            return rv

        def _writer(path):
            with h5py.File(path, "w") as f:
                _meta(f)
                g = f.create_group("image")
                g.attrs.update(_not_none(self._prev.fit.stats))
                g.create_dataset("mean", data=self._prev.mean)
                if self._prev.fit.background_used:
                    g.create_dataset("background", data=self.background)
                _image_dim(g, "x")
                _image_dim(g, "y")

        rv = _path()
        pykern.pkio.atomic_write(rv, writer=_writer)
        return rv

    def _process(self):
        self._prev.fit = process_image(
            self._prev.mean, self.meta, self.background, self.marker
        )
        return self._prev.fit


def fit_image(image, method):
    """Attemp an analytical fit for the sum along the x and y dimensions

    Uses scipy.optimize.curve_fit for the fit methods and moments
    for the rms methods.

    Args:
        image (ndarray): 2-d matrix
        method (str): gaussian, asymmetric_gaussian, super_gaussian,
            rms_raw, rms_cut_peak, or rms_cut_area
    Returns:
        PKDict: raw_pixels, x & y={lineout: sum, fit: {fit_line, results: {sig, amp, mean, offset, ...}}
    """

    def _one(profile):
        x = numpy.arange(len(profile))
        try:
            if not len(profile) or numpy.ptp(profile) <= 0:
                # A flat profile has no beam, but curve_fit would "succeed"
                raise _FitError("flat profile")
            fit_line, results = f(x, profile)
        except (
            FloatingPointError,
            RuntimeError,
            TypeError,
            ValueError,
            _FitError,
        ) as e:
            # TODO(pjm): show fitting error message on curve fit method field
            pkdc("fit method={} error={}", method, e)
            fit_line, results = numpy.zeros(len(x)), None
        return PKDict(
            lineout=profile,
            fit=PKDict(fit_line=fit_line, results=results),
        )

    if not (f := _FIT_METHODS.get(method)):
        raise AssertionError(f"invalid fit method={method}")
    return PKDict(
        raw_pixels=image,
        x=_one(image.sum(axis=0)),
        y=_one(image.sum(axis=1)[::-1]),
    )


def process_image(image, meta, background=None, marker=None):
    """Apply background, ROI, fit, and axis calibration to an (averaged) image

    Coordinates in pixel units increase to the right (x) and down (y),
    which matches the raw image. Calibrated (mm) coordinates are centered
    on the full image and increase to the right and up.

    Args:
        image (ndarray): 2-d matrix
        meta (PKDict): curve_fit_method plus optional bit_depth (0 is auto),
            background_mode (off, subtract, or show), resolution (um/pixel),
            roi (full or half), units (pixel or mm)
        background (ndarray): same shape as image [None]
        marker (PKDict): col and row in full image pixel coordinates [None]
    Returns:
        PKDict: `fit_image` result plus background_used, centroid (col, row),
            color_range, marker (x, y), stats, units, and x/y domain
    """

    def _background(img):
        if background is None or background.shape != img.shape:
            return img, False
        if (m := meta.get("background_mode")) == "show":
            return background.astype(float), True
        if m == "subtract":
            return numpy.clip(img - background, 0, None), True
        return img, False

    def _centroid(fit, roi):
        x = fit.x.fit.results
        y = fit.y.fit.results
        if not (x and y):
            return None
        return PKDict(
            col=roi.col + x.mean + 0.5,
            # y lineout is reversed (bottom row first)
            row=roi.row + roi.rows - y.mean - 0.5,
        )

    def _color_range():
        if not (b := meta.get("bit_depth")):
            return None
        return [0, 2**b - 1]

    def _correlation(img):
        w = numpy.clip(img, 0, None)
        if (t := w.sum()) <= 0:
            return None
        c = numpy.arange(w.shape[1]) + 0.5
        r = numpy.arange(w.shape[0]) + 0.5
        mc = (w.sum(axis=0) * c).sum() / t
        mr = (w.sum(axis=1) * r).sum() / t
        vc = (w.sum(axis=0) * (c - mc) ** 2).sum() / t
        vr = (w.sum(axis=1) * (r - mr) ** 2).sum() / t
        if vc <= 0 or vr <= 0:
            return None
        return float((w * numpy.outer(r - mr, c - mc)).sum() / t / numpy.sqrt(vc * vr))

    def _roi(img):
        r, c = img.shape
        if meta.get("roi") != "half" or r < 2 or c < 2:
            return img, PKDict(col=0, row=0, cols=c, rows=r)
        rv = PKDict(col=c // 4, row=r // 4, cols=c // 2, rows=r // 2)
        return img[rv.row : rv.row + rv.rows, rv.col : rv.col + rv.cols], rv

    def _stats(fit, axes, img):
        def _dim(dim, to_axis):
            if not (r := fit[dim].fit.results):
                return None, None
            return float(to_axis(r.mean)), float(abs(r.sig * axes[dim].scale))

        rv = PKDict(units=axes.units, sum=float(img.sum()))
        rv.x_mean, rv.x_sig = _dim("x", lambda i: axes.x.of(axes.roi.col + i + 0.5))
        rv.y_mean, rv.y_sig = _dim(
            "y", lambda j: axes.y.of(axes.roi.row + axes.roi.rows - j - 0.5)
        )
        if (c := _correlation(img)) is not None:
            # pixel rows increase down; flip sign when axis y increases up
            c *= numpy.sign(axes.x.scale * axes.y.scale)
        rv.xy_corr = None if c is None else float(c)
        return rv

    i, b = _background(numpy.asarray(image, dtype=float))
    i, roi = _roi(i)
    rv = fit_image(i, meta.curve_fit_method)
    a = _axes(image.shape, roi, meta)
    rv.pkupdate(
        background_used=b,
        centroid=_centroid(rv, roi),
        color_range=_color_range(),
        marker=(
            None
            if marker is None
            else PKDict(x=a.x.of(marker.col), y=a.y.of(marker.row))
        ),
        stats=_stats(rv, a, i),
        units=a.units,
    )
    rv.x.domain = [a.x.of(roi.col), a.x.of(roi.col + roi.cols)]
    # bottom, top
    rv.y.domain = [a.y.of(roi.row + roi.rows), a.y.of(roi.row)]
    return rv


class _Axis(PKDict):
    """Linear map from pixel edge coordinate to axis coordinate"""

    def of(self, pixel):
        return float((pixel - self.origin) * self.scale)


class _FitError(Exception):
    pass


def _axes(shape, roi, meta):
    r, c = shape
    if meta.get("units") == "mm" and (res := meta.get("resolution")):
        # TODO(pjm): use device center and orientation, assumes image center
        s = res / 1000.0
        return PKDict(
            roi=roi,
            units="mm",
            x=_Axis(origin=c / 2, scale=s),
            y=_Axis(origin=r / 2, scale=-s),
        )
    return PKDict(
        roi=roi,
        units="pixel",
        x=_Axis(origin=0, scale=1),
        y=_Axis(origin=0, scale=1),
    )


def _fit_asymmetric_gaussian(x, profile):
    def _asym(x, amplitude, mean, sig_left, sig_right, offset):
        s = numpy.where(x < mean, sig_left, sig_right)
        return amplitude * numpy.exp(-(((x - mean) / s) ** 2) / 2) + offset

    g = _gaussian_popt(x, profile)
    popt, _ = scipy.optimize.curve_fit(
        _asym, x, profile, p0=[g[0], g[1], g[2], g[2], g[3]]
    )
    l, r = abs(popt[2]), abs(popt[3])
    return _asym(x, *popt), PKDict(
        amp=popt[0],
        asym=(r - l) / (r + l) if r + l else 0.0,
        mean=popt[1],
        offset=popt[4],
        sig=(l + r) / 2,
        sig_left=l,
        sig_right=r,
    )


def _fit_gaussian(x, profile):
    popt = _gaussian_popt(x, profile)
    return _gaussian(x, *popt), _gaussian_results(*popt)


def _fit_rms(x, profile, cut_peak=None, cut_area=None):
    p = numpy.clip(numpy.asarray(profile, dtype=float), 0, None)
    o = 0.0
    if cut_peak:
        o = cut_peak * p.max()
        p = numpy.clip(p - o, 0, None)
    elif cut_area and p.sum() > 0:
        # cumulative fraction at bin centers so the cut is symmetric
        c = (numpy.cumsum(p) - p / 2) / p.sum()
        p = numpy.where((c >= cut_area / 2) & (c <= 1 - cut_area / 2), p, 0)
    if (t := p.sum()) <= 0:
        raise _FitError("no signal in profile")
    m = (x * p).sum() / t
    s = numpy.sqrt(((x - m) ** 2 * p).sum() / t)
    # Equal area Gaussian for display
    a = t / (s * numpy.sqrt(2 * numpy.pi)) if s > 0 else p.max()
    return _gaussian(x, a, m, s, o), _gaussian_results(a, m, s, o)


def _fit_super_gaussian(x, profile):
    def _super_gaussian(x, amplitude, mean, sigma, offset, p):
        return amplitude * numpy.exp(-numpy.abs((x - mean) / sigma) ** p) + offset

    # use gaussian fit to guess other distribution starting values
    popt, _ = scipy.optimize.curve_fit(
        _super_gaussian, x, profile, p0=numpy.append(_gaussian_popt(x, profile), 1.1)
    )
    return _super_gaussian(x, *popt), _gaussian_results(*popt[:4]).pkupdate(p=popt[4])


def _gaussian(x, amplitude, mean, sigma, offset):
    return amplitude * numpy.exp(-(((x - mean) / sigma) ** 2) / 2) + offset


def _gaussian_popt(x, profile):
    popt, _ = scipy.optimize.curve_fit(
        _gaussian,
        x,
        profile,
        p0=[
            numpy.mean(profile),
            len(profile) / 2,
            len(profile) / 5,
            numpy.min(profile),
        ],
    )
    return popt


def _gaussian_results(amp, mean, sig, offset):
    # sigma may be negative from the fit
    return PKDict(amp=amp, mean=mean, offset=offset, sig=abs(sig))


_FIT_METHODS = PKDict(
    asymmetric_gaussian=_fit_asymmetric_gaussian,
    gaussian=_fit_gaussian,
    rms_cut_area=lambda x, p: _fit_rms(x, p, cut_area=_RMS_CUT),
    rms_cut_peak=lambda x, p: _fit_rms(x, p, cut_peak=_RMS_CUT),
    rms_raw=_fit_rms,
    super_gaussian=_fit_super_gaussian,
)
