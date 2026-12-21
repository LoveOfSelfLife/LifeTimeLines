import inspect
import json
from pathlib import Path

import pytest
from flask import Flask, render_template
from werkzeug.exceptions import BadRequest

from common.fitness.exercise_intensity import (
    EFFORT_COLORS, apply_intensities_to_workout, format_intensity, intensity_badge, intensity_badges_for_workout,
    intensity_options, normalize_rpe,
)

SERVICE = Path(__file__).resolve().parents[2] / 'services' / 'fitnessclub'


def test_rir_is_displayed_as_ten_minus_rpe():
    assert format_intensity(8, 'RPE') == 'RPE 8'
    assert format_intensity(8, 'RIR') == 'RIR 2'
    assert format_intensity(10, 'RIR') == 'RIR 0'
    assert format_intensity(None, 'RPE') == ''
    assert format_intensity(11, 'RPE') == ''
    assert format_intensity(8, 'unknown') == 'RPE 8'
    assert [(o['value'], o['rpe']) for o in intensity_options('RIR')] == [(10 - r, r) for r in range(5, 11)]
    assert [o['rpe'] for o in intensity_options('RPE')] == list(range(5, 11))
    assert normalize_rpe('7') == 7 and normalize_rpe('') is None and normalize_rpe('4') is None


def workout():
    return {'workout_sections': [
        {'name': 'a', 'exercises': [{'id': 'squat', 'parameters': {}}, {'id': 'row', 'parameters': {}}]},
        {'name': 'b', 'exercises': [{'id': 'press', 'parameters': {}, 'intensity': 6}]},
    ]}


def test_intensities_are_stored_on_matching_exercise_items_as_rpe():
    w = workout()
    apply_intensities_to_workout(w, {'squat': {'intensity': 8}, 'press': {'intensity': 9}, 'missing': {'intensity': 5}})
    assert w['workout_sections'][0]['exercises'][0]['intensity'] == 8
    assert 'intensity' not in w['workout_sections'][0]['exercises'][1]
    assert w['workout_sections'][1]['exercises'][0]['intensity'] == 9


def test_badges_prefer_in_progress_values_over_stored_ones():
    badges = intensity_badges_for_workout(workout(), 'RIR', {'squat': {'intensity': 8}, 'press': {'intensity': 9}})
    assert {k: v['label'] for k, v in badges.items()} == {'squat': 'RIR 2', 'press': 'RIR 1'}
    assert badges['squat']['color'] == EFFORT_COLORS[8]
    assert {k: v['label'] for k, v in intensity_badges_for_workout(workout(), 'RPE').items()} == {'press': 'RPE 6'}


def test_each_effort_has_its_color_and_text_color():
    assert [o['color'] for o in intensity_options('RPE')] == [EFFORT_COLORS[r] for r in range(5, 11)]
    assert [o['text_color'] for o in intensity_options('RPE')] == ['#fff', '#fff', '#000', '#000', '#fff', '#fff']
    assert intensity_badge(10, 'RIR') == {'label': 'RIR 0', 'color': EFFORT_COLORS[10], 'text_color': '#fff'}
    assert intensity_badge(3, 'RPE') is None


@pytest.fixture
def routes_app(monkeypatch):
    monkeypatch.syspath_prepend(str(SERVICE))
    from views.workouts import workout_routes as routes

    stored = {}
    state = {'workout_instance_key': ['inst', 'member', 'MemberWorkoutInstanceTable']}
    monkeypatch.setattr(routes, 'get_active_workout_state', lambda: state)
    monkeypatch.setattr(routes, 'set_exercise_intensity', lambda m, e, v: stored.__setitem__((m, e), v))
    monkeypatch.setattr(routes, 'remove_exercise_intensity', lambda m, e: stored.pop((m, e), None))
    monkeypatch.setattr(routes, 'get_exercise_intensities', lambda m: {'squat': {'intensity': 8}})
    monkeypatch.setattr(routes, 'get_member_id_from_user_context', lambda context: 'member')
    monkeypatch.setattr(routes, 'get_member_intensity_scale', lambda member_id: 'RIR')
    monkeypatch.setattr(routes, 'get_entity', lambda table, key: {'id': key, 'name': 'Squat'})
    app = Flask(__name__, template_folder=str(SERVICE / 'templates'))
    app.register_blueprint(routes.bp, url_prefix='/workouts')
    app.secret_key = 'test'
    return routes, app, stored


KEY = str(('inst', 'member', 'MemberWorkoutInstanceTable'))


def test_save_route_stores_and_clears_intensity(routes_app):
    routes, app, stored = routes_app
    save = inspect.unwrap(routes.save_exercise_intensity)
    with app.test_request_context('/', method='POST', data={'workout_instance_key': KEY, 'exercise_id': 'squat', 'rpe': '8'}):
        response = save(context={})
    assert stored == {('member', 'squat'): 8}
    assert set(json.loads(response.headers['HX-Trigger'])) == {'workoutChanged', 'closeModal'}
    with app.test_request_context('/', method='POST', data={'workout_instance_key': KEY, 'exercise_id': 'squat', 'rpe': ''}):
        save(context={})
    assert stored == {}
    with app.test_request_context('/', method='POST', data={'workout_instance_key': KEY, 'exercise_id': 'squat', 'rpe': '11'}):
        with pytest.raises(BadRequest):
            save(context={})


def test_dialog_uses_member_scale_and_posts_rpe(routes_app):
    routes, app, _ = routes_app
    with app.test_request_context('/', query_string={'workout_instance_key': KEY}):
        html = inspect.unwrap(routes.choose_exercise_intensity)(context={}, exercise_id='squat', section_name='a')
    assert 'RIR (reps in reserve)' in html and 'How intense was Squat?' in html
    assert html.count('hx-post=') == 7
    assert '&#34;rpe&#34;: &#34;10&#34;' in html
    for color in EFFORT_COLORS.values():
        assert f'background-color: {color}' in html
    assert html.count('border: 3px solid #fff') == 1


@pytest.mark.parametrize('template', ['_section_dynamic_view.html', '_section_dynamic_carousel_view.html'])
def test_section_views_show_button_during_workout_and_badge_afterwards(routes_app, template):
    _, app, _ = routes_app
    app.jinja_env.globals['rs'] = lambda value: value.replace(' ', '')
    section = {'name': 'a', 'exercises': [{'id': 'squat', 'parameters': {}}]}
    context = dict(section=section, exercises={'squat': {'id': 'squat', 'name': 'Squat'}}, workout={'id': 'w'},
                   workout_instance_key=KEY, default_exercise_index=None, exercise_parameters={'squat': {'param_list': []}},
                   exercise_intensity_badges={'squat': intensity_badge(8, 'RIR')})
    with app.test_request_context('/'):
        active = render_template('workouts/' + template, active_workout=True, **context)
        finished = render_template('workouts/' + template, active_workout=False, **context)
    assert '/viewer/exercise/intensity/squat/a' in active
    assert 'RIR 2' in active and f'background-color: {EFFORT_COLORS[8]}' in active
    assert '/viewer/exercise/intensity/' not in finished
    assert 'badge' in finished and 'RIR 2' in finished and f'background-color: {EFFORT_COLORS[8]}' in finished


def test_finishing_workout_stores_intensity_on_instance_only(routes_app, monkeypatch):
    _, app, _ = routes_app
    from views.program import programs_routes as routes

    instance = {'id': 'inst', 'member_id': 'member', 'member_workout_def_id': 'def',
                'workout_sections': [{'name': 'a', 'exercises': [{'id': 'squat', 'parameters': {}}]}]}
    saved = []

    class Store:
        def get_item_by_composite_key(self, key):
            return instance

        def upsert_item(self, obj):
            saved.append(obj)

    monkeypatch.setattr(routes, 'EntityStore', Store)
    monkeypatch.setattr(routes, 'get_active_workout_state', lambda: {'adjustments': {}})
    monkeypatch.setattr(routes, 'get_exercise_parameters', lambda member_id: {})
    monkeypatch.setattr(routes, 'get_exercise_intensities', lambda member_id: {'squat': {'intensity': 8}})
    monkeypatch.setattr(routes, 'on_workout_instance_saved', lambda obj: None)
    monkeypatch.setattr(routes, 'clear_active_workout_state', lambda member_id: None)
    monkeypatch.setattr(routes, 'clear_last_section', lambda member_id, workout_id: None)
    with app.test_request_context('/', method='POST', data={'next_time_strategy': 'original'}):
        inspect.unwrap(routes.really_finish_workout)(context={}, workout_instance_key=KEY)
    assert instance['workout_sections'][0]['exercises'][0]['intensity'] == 8
    assert saved == [instance]


def test_profile_form_offers_intensity_scale_with_current_choice():
    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(SERVICE / 'templates'), autoescape=True)
    env.globals['url_for'] = lambda endpoint, filename: '/static/' + filename
    template = env.get_template('profile/profile2.html')
    rir = template.render(profile={'id': 'm', 'name': 'N', 'short_name': 'N', 'email': 'e', 'mobile': 'm', 'intensity_scale': 'RIR'}, update_url='/u')
    default = template.render(profile={'id': 'm', 'name': 'N', 'short_name': 'N', 'email': 'e', 'mobile': 'm'}, update_url='/u')
    assert 'name="intensity_scale"' in rir
    assert 'value="RIR" style="color: #000;" selected' in rir and 'value="RPE" style="color: #000;" selected' not in rir
    assert 'value="RPE" style="color: #000;" selected' in default


def test_completed_workout_modal_shows_intensity_badge():
    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(SERVICE / 'templates'), autoescape=True)
    env.globals['url_for'] = lambda endpoint, filename: '/static/' + filename
    sections = [{'name': 'a', 'items': [
        {'exercise': {'id': 'squat', 'name': 'Squat'}, 'param_list': [], 'intensity_badge': intensity_badge(8, 'RIR')},
        {'exercise': {'id': 'row', 'name': 'Row'}, 'param_list': [], 'intensity_badge': None}]}]
    html = env.get_template('home/modals/completed_workout_details_modal.html').render(
        workout_name='W', workout_sections=sections, workout_instance={}, start_time=None, end_time=None)
    assert html.count('bi-fire') == 1 and 'RIR 2' in html and f'background-color: {EFFORT_COLORS[8]}' in html
