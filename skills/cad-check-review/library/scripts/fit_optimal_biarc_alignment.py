import math

def add(a, b):
    return (a[0] + b[0], a[1] + b[1])

def sub(a, b):
    return (a[0] - b[0], a[1] - b[1])

def mul(a, s):
    return (a[0] * s, a[1] * s)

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
    t0, t1 = (unit(t0), unit(t1))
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
    return (join, first_bulge, -reverse_bulge)

def arc_dense(start, end, bulge, steps):
    if abs(bulge) < 1e-10:
        return [start, end]
    chord = sub(end, start)
    chord_length = norm(chord)
    midpoint = mul(add(start, end), 0.5)
    left = (-chord[1] / chord_length, chord[0] / chord_length)
    center_offset = chord_length * (1.0 - bulge * bulge) / (4.0 * bulge)
    center = add(midpoint, mul(left, center_offset))
    radius = norm(sub(start, center))
    start_angle = math.atan2(start[1] - center[1], start[0] - center[0])
    theta = 4.0 * math.atan(bulge)
    return [(center[0] + radius * math.cos(start_angle + theta * index / steps), center[1] + radius * math.sin(start_angle + theta * index / steps)) for index in range(steps + 1)]

def point_segment_distance(point, a, b):
    ab = sub(b, a)
    denominator = dot(ab, ab)
    if denominator == 0.0:
        return norm(sub(point, a))
    ratio = max(0.0, min(1.0, dot(sub(point, a), ab) / denominator))
    projection = add(a, mul(ab, ratio))
    return norm(sub(point, projection))

def edge_geometry(points, tangents, start, end):
    join, b0, b1 = biarc(points[start], tangents[start], points[end], tangents[end])
    steps = max(8, min(30, (end - start) // 10))
    dense0 = arc_dense(points[start], join, b0, steps)
    dense1 = arc_dense(join, points[end], b1, steps)
    dense = dense0 + dense1[1:]
    maximum = 0.0
    reference = points[start:end + 1:5]
    if reference[-1] != points[end]:
        reference = reference + [points[end]]
    for point in reference:
        distance_value = min((point_segment_distance(point, dense[index], dense[index + 1]) for index in range(len(dense) - 1)))
        maximum = max(maximum, distance_value)
    return (maximum, join, b0, b1)

def optimal_path(segment_count):
    count = len(points)
    infinity = float('inf')
    dp = [[infinity] * count for _ in range(segment_count + 1)]
    previous = [[None] * count for _ in range(segment_count + 1)]
    dp[0][0] = 0.0
    for segments in range(1, segment_count + 1):
        for end in range(1, count):
            for start in range(segments - 1, end):
                if dp[segments - 1][start] == infinity:
                    continue
                candidate = max(dp[segments - 1][start], edge_cache[start, end][0])
                if candidate < dp[segments][end]:
                    dp[segments][end] = candidate
                    previous[segments][end] = start
    path = [count - 1]
    end = count - 1
    for segments in range(segment_count, 0, -1):
        end = previous[segments][end]
        if end is None:
            return (infinity, [])
        path.append(end)
    path.reverse()
    return (dp[segment_count][count - 1], path)

def write_geometry(segment_count, path):
    target = Path(f'{OUT_PREFIX}_{segment_count:02d}.txt')
    with target.open('w', encoding='ascii', newline='\n') as stream:
        for start, end in zip(path, path[1:]):
            _error, join, b0, b1 = edge_cache[start, end]
            p0 = points[start]
            stream.write(f'{p0[0]:.9f} {p0[1]:.9f} {b0:.12f}\n')
            stream.write(f'{join[0]:.9f} {join[1]:.9f} {b1:.12f}\n')
        p1 = points[path[-1]]
        stream.write(f'{p1[0]:.9f} {p1[1]:.9f} 0.0\n')
    return target
