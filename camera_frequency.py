"""Select the camera's integer divider and multiplier settings."""
from itertools import product
import math
from camera_model import CameraError

KEYS=('PreDivider','Multiplier','PostDivider')
FACTOR_MAX=5


def cycle_output_count(input_count, post_divider, pre_divider, multiplier):
    """Match the reference C calculation, including integer division before multiplication."""
    return input_count // post_divider // pre_divider * multiplier


def solve_cycle_output(input_count, target_height, limits=None):
    """Prefer the smallest sufficient output, or the largest shortfall if none is sufficient."""
    if input_count <= 0 or target_height <= 0:
        raise CameraError('周期有效脉冲和理论图高必须大于 0。')

    limits = limits or {}
    # Preserve C loop order for ties. Device ranges can narrow, but cannot expand, 1–5.
    allowed = {}
    for key in ('PostDivider', 'PreDivider', 'Multiplier'):
        capability = limits.get(key, {})
        minimum = int(capability.get('min', 1))
        maximum = int(capability.get('max', FACTOR_MAX))
        increment = max(1, int(capability.get('inc', 1)))
        allowed[key] = [factor for factor in range(1, FACTOR_MAX + 1)
                        if minimum <= factor <= maximum and (factor - minimum) % increment == 0]
        if not allowed[key]:
            raise CameraError(f'{key} 在设备支持范围与 1～5 内没有可用值。')

    best_score = None
    best = None
    for post, pre, mul in product(allowed['PostDivider'], allowed['PreDivider'], allowed['Multiplier']):
        output = cycle_output_count(input_count, post, pre, mul)
        if output < target_height:
            score = (2, -output)
        elif 10 * output <= 11 * target_height:
            score = (0, output)
        else:
            score = (1, output)
        if best_score is None or score < best_score:
            best_score = score
            best = {'pre_divider': pre, 'multiplier': mul, 'post_divider': post, 'output_count': output}
    return {**best, 'tier': best_score[0], 'limits_verified': all(key in limits for key in KEYS)}


def solve_cycle_capacity(required_lines,counts_per_cycle,limits=None):
    """Recommend whole-number multiplication and leave capture idle time."""
    if required_lines<=0 or counts_per_cycle<=0:raise CameraError('周期所需行数和输入计数必须大于0。')
    limits=limits or {}
    for key in ('PreDivider','PostDivider'):
        cap=limits.get(key,{'min':1,'max':256,'inc':1})
        if not cap.get('min',1)<=1<=cap.get('max',256) or (1-cap.get('min',1))%max(1,cap.get('inc',1)):
            raise CameraError('设备不支持预/后分频为1的整数倍频方案，请使用专业标定方式。')
    cap=limits.get('Multiplier',{'min':1,'max':256,'inc':1});minimum=int(cap.get('min',1));step=max(1,int(cap.get('inc',1)))
    low=minimum+max(0,math.ceil((1-minimum)/step))*step
    needed=max(low,math.ceil(required_lines/counts_per_cycle-1e-12))
    mult=low+math.ceil((needed-low)/step)*step
    if mult>min(FACTOR_MAX,cap.get('max',FACTOR_MAX)):raise CameraError('1～5内的倍频不足以满足图高和周期空档。')
    return {'pre_divider':1,'multiplier':mult,'post_divider':1,'ratio':mult,'ratio_error_percent':None,
            'limits_verified':all(k in limits for k in KEYS),'strategy':'cycle','required_lines':required_lines}


def supported_cycle_height(lines_per_cycle, height_limit=None):
    """Return a Height that consumes exactly one Z-to-Z interval, if available."""
    height = round(lines_per_cycle)
    # Tolerate floating-point noise. A fractional pulse count is a period average
    # and cannot be used as a fixed Height without clipping or crossing a Z edge.
    if height < 1 or not math.isclose(lines_per_cycle, height, rel_tol=0, abs_tol=1e-8):
        return None

    limits = height_limit or {}
    minimum = int(limits.get('min', 0))
    maximum = limits.get('max', math.inf)
    increment = max(1, int(limits.get('inc', 1)))
    if not minimum <= height <= maximum or (height - minimum) % increment:
        return None
    return height


def solve_frequency(target_ratio, limits=None, *, full_cycle_counts=None):
    """Find the closest sampling ratio within both project and camera limits.

    For a complete cycle, input counts are per Z-to-Z interval. A candidate must
    yield a writable Height before its image proportion is compared. The closest
    ratio is returned as a diagnostic if no candidate produces a writable Height.
    """
    if not math.isfinite(target_ratio) or target_ratio <= 0:
        raise CameraError('目标倍分频比必须为正数。')

    limits = limits or {}
    allowed_factors = []
    for key in KEYS:
        capability = limits.get(key, {})
        minimum = int(capability.get('min', 1))
        maximum = min(FACTOR_MAX, int(capability.get('max', FACTOR_MAX)))
        increment = max(1, int(capability.get('inc', 1)))
        first = minimum + max(0, math.ceil((1 - minimum) / increment)) * increment
        if first > maximum:
            raise CameraError(key + '在设备支持范围与1～5内没有可用值。')
        allowed_factors.append(range(first, maximum + 1, increment))

    best_score = None
    height_limit = limits.get('Height')
    for pre_divider, multiplier, post_divider in product(*allowed_factors):
        total_division = pre_divider * post_divider
        ratio = multiplier / total_division
        if full_cycle_counts is None:
            # The original pitch mode measures the relative error in mm/line.
            incompatible_height = False
            error = target_ratio / ratio - 1
        else:
            incompatible_height = supported_cycle_height(full_cycle_counts * ratio, height_limit) is None
            # An object's height in pixels is proportional to the output pulse count.
            error = ratio / target_ratio - 1

        score = (incompatible_height, abs(error), total_division, pre_divider, post_divider, multiplier)
        if best_score is None or score < best_score:
            best_score = score
            best_factors = (pre_divider, multiplier, post_divider, ratio)

    pre_divider, multiplier, post_divider, ratio = best_factors
    return {
        'pre_divider': pre_divider,
        'multiplier': multiplier,
        'post_divider': post_divider,
        'ratio': ratio,
        'ratio_error_percent': 100 * (ratio / target_ratio - 1),
        'limits_verified': all(key in limits for key in KEYS),
    }
