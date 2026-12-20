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


def intensity_options(scale):
    """Choices for the intensity dialog, each with the RPE value that gets stored."""
    scale = normalize_scale(scale)
    options = [{'rpe': rpe, 'value': rpe_to_display_value(rpe, scale)} for rpe in range(MIN_RPE, MAX_RPE + 1)]
    return sorted(options, key=lambda option: option['value'])


def intensity_labels_for_workout(workout, scale, overrides=None):
    """
    Maps exercise id -> display label for every exercise in the workout that has an intensity.
    overrides (exercise id -> {'intensity': rpe}) holds in-progress values that are not yet saved on the workout;
    an override takes precedence over the value stored on the workout.
    """
    labels = {}
    for section in (workout or {}).get('workout_sections', []):
        for item in section.get('exercises', []):
            label = format_intensity(item.get('intensity'), scale)
            if label:
                labels[item.get('id')] = label
    for exercise_id, entry in (overrides or {}).items():
        label = format_intensity(entry.get('intensity'), scale)
        if label:
            labels[exercise_id] = label
    return labels


def apply_intensities_to_workout(workout, intensities):
    """Stores each in-progress intensity (exercise id -> {'intensity': rpe}) on the matching exercise items."""
    for section in workout.get('workout_sections', []):
        for item in section.get('exercises', []):
            entry = intensities.get(item.get('id'))
            rpe = normalize_rpe(entry.get('intensity')) if entry else None
            if rpe is not None:
                item['intensity'] = rpe
