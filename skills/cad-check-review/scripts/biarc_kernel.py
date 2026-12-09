"""Pure mathematical biarc kernel extracted from the alignment fitter."""
import math


def add(a, b):
    return a[0] + b[0], a[1] + b[1]


def sub(a, b):
    return a[0] - b[0], a[1] - b[1]


def mul(a, s):
    return a[0] * s, a[1] * s


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def norm(a):
    return math.hypot(a[0], a[1])


def unit(a):
    length = norm(a)
    return (a[0] / length, a[1] / length) if length else (1.0, 0.0)


def bulge_start(p0, p1, tangent):
    chord = sub(p1, p0)
    length = norm(chord)
    denominator = length + dot(tangent, chord)
    return 0.0 if abs(denominator) < 1e-12 else cross(tangent, chord) / denominator


def biarc(p0, t0, p1, t1):
    t0, t1 = unit(t0), unit(t1)
    vector = sub(p1, p0)
    vector_squared = dot(vector, vector)
    tangent_sum = add(t0, t1)
    tangent_dot = dot(t0, t1)
    denominator = 2.0 * (1.0 - tangent_dot)
    projection = dot(vector, tangent_sum)
    if abs(denominator) < 1e-10:
        linear_denominator = 2.0 * projection
        distance_value = vector_squared / linear_denominator if abs(linear_denominator) > 1e-10 else 0.0
    else:
        distance_value = (-projection + math.sqrt(max(0.0, projection * projection + denominator * vector_squared))) / denominator
    join = mul(add(add(p0, p1), mul(sub(t0, t1), distance_value)), 0.5)
    first_bulge = bulge_start(p0, join, t0)
    reverse_bulge = bulge_start(p1, join, mul(t1, -1.0))
    return join, first_bulge, -reverse_bulge
