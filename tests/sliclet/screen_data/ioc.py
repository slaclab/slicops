import numpy

_X = 50
_Y_FACTOR = 1.3
# Camera dark level: constant pedestal plus fixed pattern noise. It is
# the same in every frame so background subtraction removes it exactly.
_PEDESTAL = 10
_PATTERN_MAX = 10
_BEAM_MAX = 235


def background_image(self):
    return _background().flatten()


def beam_image(self):
    return (_background() + _gaussian() * _BEAM_MAX).flatten()


def empty_image(self):
    return [0] * 50 * 65


def size_x(self):
    return _X


def size_y(self):
    return _y_adjust(_X)


def _background():
    r = numpy.random.default_rng(seed=1)
    return _PEDESTAL + r.uniform(0, _PATTERN_MAX, (_y_adjust(_X), _X))


def _gaussian():
    sigma = _X // 5

    def _dist(vec, is_y):
        s = _y_adjust(sigma) if is_y else sigma
        return (vec - vec.shape[0] // 2) ** 2 / (2 * (s**2))

    def _norm(mat):
        return (mat - mat.min()) / (mat.max() - mat.min())

    def _vec(size):
        return numpy.linspace(0, size - 1, size)

    x, y = numpy.meshgrid(_vec(_X), _vec(_y_adjust(_X)))
    return _norm(numpy.exp(-(_dist(x, False) + _dist(y, True))))


def _y_adjust(value):
    return int(value * _Y_FACTOR)
