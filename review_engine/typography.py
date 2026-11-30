"""Versioned native font conversion from the 720 x 1280 preview canvas.

libass sizes a font by its Windows ascender + descender; Jianying uses em
units. These ratios come from the exact frozen font files, not UI font names.
"""
REVISION = 'zoey-native-type-20261125-v1'
SCALES = {'caption': 1000 / 1228, 'accent': 1000 / 1120,
          'risk': 2048 / 2744}


def native_size(plan, role, size):
    if plan.get('nativeTypography') != REVISION:
        return size
    return size * SCALES.get(role, 1)


def calibrated(plan):
    return plan.get('nativeTypography') == REVISION
