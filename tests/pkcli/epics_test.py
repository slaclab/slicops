"""Test slicops.pkcli.epics

:copyright: Copyright (c) 2025 The Board of Trustees of the Leland Stanford Junior University, through SLAC National Accelerator Laboratory (subject to receipt of any required approvals from the U.S. Dept. of Energy).  All Rights Reserved.
:license: http://github.com/slaclab/slicops/LICENSE
"""


def test_beam_walk():
    from pykern import pkunit
    from slicops.pkcli.epics import _beam_walk
    import random
    import statistics

    def _xs(seed, jitter=0):
        w = _beam_walk(20, jitter, random.Random(seed))
        return [next(w).x for _ in range(5000)]

    def _step(x):
        return statistics.pstdev([b - a for a, b in zip(x, x[1:])])

    x = _xs(1)
    pkunit.pkeq(x, _xs(1), "same seed must give the same walk")
    pkunit.pkok(
        15 < statistics.pstdev(x) < 25, "typical excursion={}", statistics.pstdev(x)
    )
    pkunit.pkok(max(abs(v) for v in x) < 100, "walk must stay bounded")
    j = _xs(1, jitter=10)
    pkunit.pkok(_step(j) > 2 * _step(x), "jitter increases shot to shot motion")
    pkunit.pkok(max(abs(v) for v in j) < 130, "jittered walk must stay bounded")


def test_beam_walk_averaging():
    """Drift must be slow enough that averaging frames removes the jitter"""
    from slicops.pkcli.epics import _beam_walk
    from pykern import pkunit
    import random
    import statistics

    def _moves(n):
        w = _beam_walk(20, 5, random.Random(1))
        x = [next(w).x for _ in range(20000)]
        b = [statistics.mean(x[i : i + n]) for i in range(0, len(x) - n + 1, n)]
        return statistics.pstdev([v - u for u, v in zip(b, b[1:])])

    pkunit.pkok(
        _moves(5) < 0.75 * _moves(1),
        "5 frame average moves={} single frame moves={}",
        _moves(5),
        _moves(1),
    )
