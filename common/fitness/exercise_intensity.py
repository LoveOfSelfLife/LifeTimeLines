"""
Exercise intensity is always stored as an RPE value (5-10) on the exercise item of a workout instance
section (``item['intensity']``).  A member's profile ``intensity_scale`` ("RPE" or "RIR") only decides how
that value is displayed and entered, using RPE = 10 - RIR.
"""

SCALE_RPE = 'RPE'
SCALE_RIR = 'RIR'
INTENSITY_SCALES = (SCALE_RPE, SCALE_RIR)
DEFAULT_INTENSITY_SCALE = SCALE_RPE
MIN_RPE = 5  # RPE 5-10 corresponds to RIR 5-0
MAX_RPE = 10


# keyed by canonical intensity, i.e. RPE (5-10)
# EFFORT_COLORS = {
#     5: '#1d60bc',
#     6: '#4983c3',
#     7: '#779dbf',
#     8: '#a19e99',
#     9: '#c65b48',
#     10: '#c2181d'
# }
EFFORT_COLORS = {
    5: '#377ee3',
    6: '#64a2e7',
    7: '#9bbcd9',
    8: '#c1bdb8',
    9: '#ea8470',
    10: '#ea3d38'
}

# text colour shown on top of each EFFORT_COLORS background
EFFORT_TEXT_COLORS = {
    5: '#fff',
    6: '#fff',
    7: '#000',
    8: '#000',
    9: '#fff',
    10: '#fff'
}

def normalize_scale(scale):
    return scale if scale in INTENSITY_SCALES else DEFAULT_INTENSITY_SCALE


def normalize_rpe(value):
    """Returns the value as an int RPE within range, or None if it is empty or invalid."""
    try:
        rpe = int(value)
    except (TypeError, ValueError):
        return None
    return rpe if MIN_RPE <= rpe <= MAX_RPE else None


def rpe_to_display_value(rpe, scale):
    return 10 - rpe if normalize_scale(scale) == SCALE_RIR else rpe


def format_intensity(rpe, scale):
    """e.g. "RPE 8", or "RIR 2" for the same stored value; '' when there is no intensity."""
    rpe = normalize_rpe(rpe)
    if rpe is None:
        return ''
    scale = normalize_scale(scale)
    return f"{scale} {rpe_to_display_value(rpe, scale)}"


def intensity_badge(rpe, scale):
    """Display data for an intensity ({'label', 'color', 'text_color'}), or None when there is no valid intensity."""
    rpe = normalize_rpe(rpe)
    if rpe is None:
        return None
    return {'label': format_intensity(rpe, scale), 'color': EFFORT_COLORS[rpe], 'text_color': EFFORT_TEXT_COLORS[rpe]}


def intensity_options(scale):
    """Choices for the intensity dialog (RPE 5-10 or RIR 5-0), least to most intense, each with the RPE value that gets stored."""
    scale = normalize_scale(scale)
    return [{'rpe': rpe, 'value': rpe_to_display_value(rpe, scale), 'color': EFFORT_COLORS[rpe],
             'text_color': EFFORT_TEXT_COLORS[rpe]}
            for rpe in range(MIN_RPE, MAX_RPE + 1)]


def intensity_badges_for_workout(workout, scale, overrides=None):
    """
    Maps exercise id -> intensity_badge for every exercise in the workout that has an intensity.
    overrides (exercise id -> {'intensity': rpe}) holds in-progress values that are not yet saved on the workout;
    an override takes precedence over the value stored on the workout.
    """
    badges = {}
    for section in (workout or {}).get('workout_sections', []):
        for item in section.get('exercises', []):
            badge = intensity_badge(item.get('intensity'), scale)
            if badge:
                badges[item.get('id')] = badge
    for exercise_id, entry in (overrides or {}).items():
        badge = intensity_badge(entry.get('intensity'), scale)
        if badge:
            badges[exercise_id] = badge
    return badges


def apply_intensities_to_workout(workout, intensities):
    """Stores each in-progress intensity (exercise id -> {'intensity': rpe}) on the matching exercise items."""
    for section in workout.get('workout_sections', []):
        for item in section.get('exercises', []):
            entry = intensities.get(item.get('id'))
            rpe = normalize_rpe(entry.get('intensity')) if entry else None
            if rpe is not None:
                item['intensity'] = rpe
