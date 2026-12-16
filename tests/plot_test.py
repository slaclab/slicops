"""Test plot

:copyright: Copyright (c) 2025 RadiaSoft LLC.  All Rights Reserved.
:license: http://www.apache.org/licenses/LICENSE-2.0.html
"""

from pykern import pkunit


def test_fit_methods():
    from slicops.plot import process_image

    i = _beam()
    for m, tol in (
        ("gaussian", 0.05),
        ("asymmetric_gaussian", 0.05),
        ("rms_raw", 0.05),
        ("rms_cut_peak", 1.0),
        ("rms_cut_area", 1.0),
    ):
        s = process_image(i, _meta(curve_fit_method=m)).stats
        pkunit.pkeq(30.5, round(s.x_mean, 1), "method={} x_mean", m)
        pkunit.pkeq(25.5, round(s.y_mean, 1), "method={} y_mean", m)
        pkunit.pkok(abs(s.x_sig - 6) <= tol, "method={} x_sig={}", m, s.x_sig)
        pkunit.pkok(abs(s.y_sig - 4) <= tol, "method={} y_sig={}", m, s.y_sig)
    s = process_image(i, _meta(curve_fit_method="super_gaussian")).stats
    pkunit.pkeq(30.5, round(s.x_mean, 1))
    f = process_image(i * 0, _meta(curve_fit_method="rms_raw"))
    pkunit.pkeq(None, f.x.fit.results)
    pkunit.pkeq(None, f.stats.x_mean)
    pkunit.pkeq(None, f.centroid)


def test_imageset_reprocess():
    from datetime import datetime

    i = _imageset()
    s = i.imageset
    m = s.meta.copy()
    m.roi = "half"
    f = s.reprocess(m)
    pkunit.pkeq((2, 2), f.raw_pixels.shape)
    pkunit.pkeq(f, s.last_fit())
    pkunit.pkeq(i.expected_mean, s.last_mean().tolist())
    s.add_frame(i.frame.raw_pixels, datetime.now())
    m = m.copy()
    m.images_to_average = 1
    s.reprocess(m)
    # pending frame was discarded so one frame is a complete set
    pkunit.pkok(s.add_frame(i.frame.raw_pixels, datetime.now()), "expecting a fit")


def test_imageset_save_to_file():
    from glob import glob
    from pykern import pkio
    import h5py

    i = _imageset()
    with pkio.save_chdir(pkunit.work_dir()) as w:
        i.imageset.save_file(w)
        with h5py.File(glob("2024-09/*.h5")[0]) as h:
            pkunit.pkeq(
                h["/image/mean"][:].tolist(),
                i.expected_mean,
            )


def test_imageset_stats():
    i = _imageset()
    f = i.frame
    pkunit.pkeq(
        f.raw_pixels.tolist(),
        i.expected_mean,
    )
    pkunit.pkeq(
        f.x.lineout.tolist(),
        [0.5, 2.5, 12.5, 2.5, 0.5],
    )
    pkunit.pkeq(
        f.y.lineout.tolist(),
        [3, 5, 7.5, 3],
    )
    pkunit.pkeq(round(f.x.fit.results.sig, 2), 0.53)
    pkunit.pkeq([round(v, 2) for v in f.x.fit.fit_line], [0.5, 2.5, 12.5, 2.5, 0.5])


def test_process_background():
    import numpy
    from slicops.plot import process_image

    i = _beam()
    b = numpy.full(i.shape, 5.0)
    s = process_image(i + b, _meta(curve_fit_method="rms_raw"), b).stats
    pkunit.pkok(s.x_sig > 15, "no subtraction x_sig={}", s.x_sig)
    f = process_image(
        i + b, _meta(curve_fit_method="rms_raw", background_mode="subtract"), b
    )
    pkunit.pkeq(True, f.background_used)
    pkunit.pkeq(6.0, round(f.stats.x_sig, 2))
    f = process_image(i, _meta(background_mode="show"), b)
    pkunit.pkeq(5.0, float(f.raw_pixels.max()))
    # mismatched background shape is ignored
    f = process_image(i, _meta(background_mode="subtract"), b[1:])
    pkunit.pkeq(False, f.background_used)


def test_process_calibration():
    from slicops.plot import process_image

    f = process_image(_beam(), _meta(units="mm", resolution=10.0))
    pkunit.pkeq("mm", f.units)
    pkunit.pkeq([-0.4, 0.4], f.x.domain)
    pkunit.pkeq([-0.3, 0.3], f.y.domain)
    pkunit.pkeq(-0.095, round(f.stats.x_mean, 4))
    pkunit.pkeq(0.045, round(f.stats.y_mean, 4))
    pkunit.pkeq(0.06, round(f.stats.x_sig, 4))
    f = process_image(_beam(), _meta())
    pkunit.pkeq("pixel", f.units)
    pkunit.pkeq([0.0, 80.0], f.x.domain)
    pkunit.pkeq([60.0, 0.0], f.y.domain)


def test_process_correlation():
    import numpy
    from slicops.plot import process_image

    i = numpy.eye(20)
    pkunit.pkeq(1.0, round(process_image(i, _meta()).stats.xy_corr, 6))
    pkunit.pkeq(
        -1.0,
        round(
            process_image(i, _meta(units="mm", resolution=1.0)).stats.xy_corr,
            6,
        ),
    )


def test_process_display():
    from pykern.pkcollections import PKDict
    from slicops.plot import process_image

    f = process_image(_beam(), _meta(bit_depth=8), marker=PKDict(col=10, row=20))
    pkunit.pkeq([0, 255], f.color_range)
    pkunit.pkeq(PKDict(x=10.0, y=20.0), f.marker)
    pkunit.pkeq(30.5, round(f.centroid.col, 1))
    pkunit.pkeq(25.5, round(f.centroid.row, 1))
    f = process_image(_beam(), _meta())
    pkunit.pkeq(None, f.color_range)
    pkunit.pkeq(None, f.marker)


def test_process_roi():
    from slicops.plot import process_image

    f = process_image(_beam(), _meta(roi="half"))
    pkunit.pkeq((30, 40), f.raw_pixels.shape)
    pkunit.pkeq([20.0, 60.0], f.x.domain)
    pkunit.pkeq([45.0, 15.0], f.y.domain)
    pkunit.pkeq(30.5, round(f.stats.x_mean, 1))
    pkunit.pkeq(25.5, round(f.stats.y_mean, 1))
    pkunit.pkeq(30.5, round(f.centroid.col, 1))
    pkunit.pkeq(25.5, round(f.centroid.row, 1))


def _beam():
    """60x80 Gaussian at row=25, col=30 with sig_y=4, sig_x=6"""
    import numpy

    def _g(n, mean, sig):
        return numpy.exp(-(((numpy.arange(n) - mean) / sig) ** 2) / 2)

    return numpy.outer(_g(60, 25, 4), _g(80, 30, 6)) * 100


def _imageset():
    from datetime import datetime
    from pykern.pkcollections import PKDict
    from slicops.plot import ImageSet
    import numpy

    def _image(values):
        return numpy.array(values).reshape(4, 5)

    i = ImageSet(
        PKDict(
            images_to_average=2,
            camera="Test",
            curve_fit_method="gaussian",
            pv="test",
        )
    )
    pkunit.pkeq(
        i.add_frame(
            _image(
                [
                    0,
                    0,
                    5,
                    0,
                    0,
                    0,
                    5,
                    10,
                    0,
                    0,
                    0,
                    0,
                    5,
                    5,
                    0,
                    0,
                    0,
                    5,
                    0,
                    0,
                ]
            ),
            datetime.strptime("2024-09-19 15:45:30", "%Y-%m-%d %H:%M:%S"),
        ),
        None,
    )
    return PKDict(
        imageset=i,
        frame=i.add_frame(
            _image(
                [
                    1,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    1,
                ]
            ),
            datetime.strptime("2024-09-19 15:45:31", "%Y-%m-%d %H:%M:%S"),
        ),
        expected_mean=_image(
            [
                0.5,
                0,
                2.5,
                0,
                0,
                0,
                2.5,
                5,
                0,
                0,
                0,
                0,
                2.5,
                2.5,
                0,
                0,
                0,
                2.5,
                0,
                0.5,
            ]
        ).tolist(),
    )


def _meta(**kwargs):
    from pykern.pkcollections import PKDict

    return PKDict(curve_fit_method="gaussian", images_to_average=1).pkupdate(kwargs)
