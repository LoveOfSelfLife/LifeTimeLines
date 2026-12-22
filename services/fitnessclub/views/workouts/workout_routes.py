from common.fitness.exercise_parameters import get_editor_type_for_unit_parameter, get_editor_type_for_value_parameter
from common.blueprint import create_blueprint
from datetime import datetime
from ast import literal_eval
from flask import Blueprint, jsonify, make_response, render_template, request, current_app
from common.entity_store import EntityStore, get_entity_obj_from_entity_name
from common.list_presentation import listing_fields
from common.cacher import get_cache_value, set_cache_value, delete_from_cache
from common.entities_getter import resolve_selected_workout_keys, clear_selected_workout_keys, clear_selected_entity_keys, delete_entity, get_entities, as_bool
from common.entities_getter import filter_entities_by_member_role
from common.fitness.exercise_entity import ExerciseEntity, show_exercise_viewer
from common.fitness.exercise_parameters import get_editor_type_for_unit_parameter, get_editor_type_for_value_parameter
from common.filter_funcs import get_entity_view_from_request, get_filter_terms_from_request
from common.template_renderer import hx_render_template
from common.template_renderer import rm_spaces
from common.member_entity import get_member_id_from_user_context, get_member_intensity_scale, get_user_profile, is_member_an_admin
from common.fitness.exercise_intensity import intensity_badges_for_workout, intensity_options, normalize_rpe
from common.roles_service import get_accessible_members_for_context, get_member_role_context
from common.fitness.member_workout_entity import MemberWorkoutDefinitionEntity, MemberWorkoutInstanceEntity, get_exercises_from_workout, map_exercise_to_sections
from common.fitness.edit_workout_object import bring_up_workouts_builder
from common.fitness.programs import get_last_workout_instance_for_workout
from common.fitness.programs import get_last_workout_instance_for_workout
from common.fitness.home_page_view import render_home_page_workout
from common.fitness.workout_state import set_last_add_to_workout_choice, get_active_workout_state, update_active_workout_state, get_last_section, set_last_section as set_last_section_cache, clear_last_section, get_last_exercise_index, set_last_exercise_index as set_last_exercise_index_cache, get_exercise_parameters, set_exercise_parameter, get_exercise_intensities, set_exercise_intensity, remove_exercise_intensity, member_id_from_workout_instance_key
from common.fitness.exercise_alternatives import find_slot, perform_exercise_swap, record_exercise_swap
from common.fitness.exercise_onthefly import record_exercise_removal, record_exercise_addition, record_alternative_changes, shift_alternative_changes
from common.entities_getter import PROGRAM_MULTI_SELECT_SESSION_KEY
import copy

bp = create_blueprint('workouts', __name__)
import logging
logger = logging.getLogger(__name__)
from common.auth import auth
from flask import Flask, render_template, request, redirect, url_for, session, abort
import uuid
import json
from common.fitness.exercise_entity import ExerciseEntity, ExerciseReviewEntity

from common.entities_getter import get_entities, get_entity, get_filtered_entities
from common.card_presentation import build_card_views
from common.fitness import exercise_analytics_db as analytics_db
from common.fitness import exercise_analytics_queries as analytics_queries
from common.fitness.exercise_history_analytics import workout_rows
from common.fitness.exercise_analytics_db import on_workout_instance_deleted, on_workout_instance_saved
from common.fitness.entity_constants import WORKOUT_ENTITY_NAME, WORKOUT_INSTANCE_ENTITY_NAME, WORKOUT_SECTIONS

def get_standard_workout_sections():
    """Get the standard workout sections used for all workouts."""
    return [
        {'name':'Warmup', 'section_type':'warmup', 'exercises':[]},
        {'name':'Core', 'section_type':'core', 'exercises':[]},
        {'name':'Power', 'section_type':'power', 'exercises':[]},            
        {'name':'Combination', 'section_type':'combination', 'exercises':[]},
        {'name':'Strength A', 'section_type':'strength', 'exercises':[]},
        {'name':'Strength B', 'section_type':'strength', 'exercises':[]},
        {'name':'Balance', 'section_type':'balance', 'exercises':[]},
        {'name':'Cardio', 'section_type':'cardio', 'exercises':[]}
    ]

def new_workout(name='New Workout'):
    wid = str(uuid.uuid4())
    w = {
        'id': wid,
        'name': name,
        WORKOUT_SECTIONS: get_standard_workout_sections()
    }
    return MemberWorkoutDefinitionEntity(w)
# ──────────────────────────────────────────────────
@bp.route('/')
@auth.login_required
def index(context=None):
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)
    page = int(request.args.get('page', 1))
    filter_terms = get_filter_terms_from_request(WORKOUT_ENTITY_NAME)
    return workouts_listing2(context, page, filter_terms)

@bp.route('/workouts-listing', methods=['GET', 'POST'])
@auth.login_required
def workouts_listing(context=None):
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)
    page = int(request.args.get('page', 1))
    filter_terms = get_filter_terms_from_request(WORKOUT_ENTITY_NAME)
    return workouts_listing2(context, page, filter_terms)

def workouts_listing2(context=None, page=1, filter_terms=None):
    entity_name = WORKOUT_ENTITY_NAME
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)

    if filter_terms is None:
        filter_terms = get_filter_terms_from_request(entity_name)

    target = request.args.get('target', None)
    view = get_entity_view_from_request(entity_name)
    allow_multi_select = as_bool(request.form.get('allow_multi_select', None),
                                  as_bool(request.args.get('allow_multi_select', None), False))
    selected_entity_keys = resolve_selected_workout_keys(member_id, allow_multi_select=allow_multi_select)    
    fields_to_display = listing_fields(MemberWorkoutDefinitionEntity.list_presentation)
    entities = get_entities(entity_name, fields_to_display, filter_terms, member_id=member_id)

    entities = filter_entities_by_member_role(member_id, entities)

    return workouts_listing_base(context, entity_name, page, target, view, fields_to_display, filter_terms, entities, allow_multi_select=allow_multi_select, selected_entity_keys=selected_entity_keys, modal_mode=False, page_size=100 )

def workouts_listing_base(context, entity_name, page, target, view, fields_to_display, filter_terms, entities, allow_multi_select=False, selected_entity_keys=None, modal_mode=False, page_size=100):
    total_pages = (len(entities) + page_size - 1) // page_size
    start = (page - 1) * page_size
    end = start + page_size
    current = entities[start:end]
    if view == 'card':
        current = build_card_views(current, MemberWorkoutDefinitionEntity.card_presentation)
    selected_entity_keys = selected_entity_keys or []

    if request.headers.get('HX-Target') == 'results-area':
        template_file_name = 'entity_results_partial.html'
    else:
        template_file_name = 'entity_list_component.html'

    # Set results_target_container based on target parameter
    results_target_container = target if target else 'results-area'
    entities_listing_route = f'/workouts/workouts-listing?entity_table={entity_name}&target={results_target_container}'
    if allow_multi_select:
        entities_listing_route += '&allow_multi_select=true'

    if allow_multi_select:
        entity_action_route = None
        entity_action_route_method = None
        entity_action_icon='bi-plus'
        entity_action_route_target = None
        entity_action_label='Import Workout',
    else:
        entity_action_route = f'/workouts/edit?entity_table={entity_name}'
        entity_action_icon='bi-pencil-square'
        entity_action_route_method = None
        entity_action_route_target = None
        entity_action_label='Edit Workout'

    entity_add_route = f"{url_for('workouts.builder_new')}?x=1" if not allow_multi_select else None
    analyze_route = f"{url_for('program_analysis.report', scope='workout')}" if not modal_mode and not allow_multi_select else None

    template_data = dict(
        title="Workouts Library",
        fields_to_display=fields_to_display,
        main_content_container="entities-container",
        entities=current,
        entity_name=entity_name,
        filter_terms=filter_terms,
        args=request.args,
        page=page,
        view=view,
        total_pages=total_pages,
        entity_add_route=entity_add_route,
        entities_listing_route=entities_listing_route,
        entity_view_route=f'/home/workout-preview-modal?entity_table={entity_name}',
        entity_action_route=entity_action_route,
        entity_action_route_method=entity_action_route_method,
        entity_action_route_target=entity_action_route_target,
        entity_action_icon=entity_action_icon,
        entity_action_label=entity_action_label,
        entity_action2_route=analyze_route,
        entity_action2_icon='bi-bar-chart',
        entity_action2_label='Analyze Workout',
        entity_action2_route_target='modals-here',
        favorite_toggle_route='/favorites/toggle',
        results_target_container=results_target_container,
        entity_card_view_html='entity_card_view.html',
        card_actions=[
            {
                'id': 'edit', 'enabled': bool(entity_action_route) and not modal_mode,
                'url': entity_action_route, 'method': 'get', 'target': 'entities-container',
                'icon': 'bi-pencil-square', 'label': 'Edit Workout', 'button_label': 'Edit',
            },
            {
                'id': 'analyze', 'enabled': bool(analyze_route),
                'url': analyze_route, 'method': 'get', 'target': 'modals-here',
                'icon': 'bi-bar-chart', 'label': 'Analyze Workout', 'button_label': 'Analyze',
            },
        ],
        allow_multi_select=allow_multi_select,
        selected_entity_keys=selected_entity_keys,
        multi_select_checkbox_name='selected_entity_keys',
        multi_select_post_route=url_for('workouts.add_multiple_workouts') if allow_multi_select else None,
        multi_select_button_label='Add Selected Workouts',
        multi_select_button_icon='bi-plus-circle',
        modal_mode=modal_mode,
        context=context,
    )

    # displays workouts at the top level
    if modal_mode:
        return hx_render_template('workouts_listing_modal.html', **template_data)

    return hx_render_template(template_file_name, **template_data)



@bp.route('/edit')
@auth.login_required
def edit_workout_details(context=None):
    composite_key_str = request.args.get('key', None)
    composite_key = eval(composite_key_str) if composite_key_str else None
    es = EntityStore()
    workout_to_edit = es.get_item_by_composite_key(composite_key)
    # workout_to_edit = get_entity_obj_from_entity_name(WORKOUT_ENTITY_NAME)
    # workout_to_edit.initialize(w)
    # print(f"editing workoug: {json.dumps(workout_to_edit, indent=4)}")
    return bring_up_workouts_builder(workout_to_edit)
    
@bp.route('/copy', methods=['POST'])
@auth.login_required
def copy_workout(context=None):
    """Copy an existing workout"""
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)
    
    composite_key_str = request.args.get('key', None)
    composite_key = eval(composite_key_str) if composite_key_str else None
    
    es = EntityStore()
    original_workout = es.get_item_by_composite_key(composite_key)
    if not original_workout:
        abort(404)

    # Create copy with new ID and modified name
    copied_workout = original_workout.copy()
    copied_workout['id'] = str(uuid.uuid4())
    copied_workout['name'] = f"Copy of {original_workout['name']}"
    copied_workout['created_by'] = member_id
    copied_workout['created_ts'] = datetime.now().isoformat()
    
    # Save the copy
    workout_entity = MemberWorkoutDefinitionEntity(copied_workout)
    es.upsert_item(workout_entity)
    
    return bring_up_workouts_builder(workout_entity)

@bp.route('/builder/new')
@auth.login_required
def builder_new(context=None):
    w = new_workout()
    return bring_up_workouts_builder(w)

# ── Main Builder View ─────────────────────────────────────────────
@bp.route('/builder/<workout_id>')
@auth.login_required
def builder(context=None, workout_id=None):
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)

    # this will be set when this workout editor has been opened while editing a workout that is part of a program in the program builder.
    # in that case, we want to load the workout that is being edited as part of the program builder flow, which is stored in the cache 
    # with the key 'editing_program_workout'

    editing_program_workout = request.args.get('editing_program_workout', None)

    workout = get_cache_value('current_workout')
    workout_type = get_cache_value('workout_type')

    if workout and workout['id'] == workout_id:
        # Check if current user can save this workout
        can_save_workout = True
        if workout.get('created_by'):
            can_save_workout = (workout.get('created_by') == member_id) \
                or (workout.get('assigned_to_member_id') == member_id) \
                or is_member_an_admin(member_id)

        accessible_members = get_accessible_members_for_context(member_id)
        role_context = get_member_role_context(member_id)
        if workout_type == MemberWorkoutInstanceEntity().get_table_name():
            workout_type = 'workout_instance'
        else:
            workout_type = 'workout_definition'

        saved_workout = get_entity(WORKOUT_ENTITY_NAME, workout_id) if workout_type == 'workout_definition' else None
        can_delete_workout = True
        if workout.get('member_program_id', None):
            # If the workout is part of a program, we may want to restrict we should prevent deleting the workout
            can_delete_workout = False
            # that is, unless the member is an admin
            if is_member_an_admin(member_id):
                can_delete_workout = True

            
        return hx_render_template('workouts/workout_builder2.html', 
                                workout=workout,
                                workout_type=workout_type,
                                context=context, 
                                source='exercises', 
                                editing_program_workout=editing_program_workout,
                                can_analyze_workout=bool(saved_workout),
                                can_save_workout=can_save_workout,
                                accessible_members=accessible_members,
                                role_context=role_context,
                                can_delete_workout=can_delete_workout)


# ── Fragments ────────────────────────────────────────────────────
@bp.route('/builder/<workout_id>/canvas')
@auth.login_required
def workout_canvas(context=None, workout_id=None):
    return workout_canvas2(context, workout_id)

def workout_canvas2(context=None, workout_id=None):
    return workout_dynamic_canvas2(context, workout_id)


def exercise_with_id_has_param(exercise_id, param):
    exercise : ExerciseEntity = get_entity('ExerciseTable', key=exercise_id, partition_key='exercise')
    if not exercise:
        return False
    return exercise_has_param(exercise, param)

def exercise_has_param(exercise, param):
    if param[0] == 'S':
        return not exercise.is_only_one_set()
    if param[0] == 'R':
        return exercise.get_set_completion_measure() == 'reps'
    if param[0] == 'T':
        return exercise.get_set_completion_measure() == 'time'
    if param[0] == 'D':
        return exercise.get_set_completion_measure() == 'distance'
    if param[0] == 'F':
        return exercise.exercises_uses_external_force()
    return False

def get_initial_params_for_exercise():
    return { 'S':'', 'R':'', 'T':'', 'Tu':'secs', 'D':'', 'Du':'ft', 'F':'', 'Fu':'lbs', 'P':'', 'Pu':'' }

def get_parameter_map():
    return {
        'S':  'sets',
        'R':  'reps',
        'T':  'time',
        'Tu': 'time_unit',
        'D':  'distance',
        'Du': 'dist_unit',
        'F':  'resistance',
        'Fu': 'resist_unit',
        'P':  'tempo',
        'Pu': 'tempo_unit'
    }


@bp.route('/builder/update_param_in_cache', methods=['POST'])
@auth.login_required
def update_param_in_cache(context=None):

    w = get_cache_value('current_workout')

    exid  = request.form['exercise_id']
    workout_id = request.form['workout_id']
    param = request.form['param']
    value = request.form['value'] or None
    for s in w[WORKOUT_SECTIONS]:
        for it in s['exercises']:
            if it['id']==exid:
                it['parameters'][param] = value

    set_cache_value('current_workout', w)

    return ('', 204)

@bp.route('/toggle_carousel_view', methods=['POST'])
@auth.login_required
def toggle_carousel_view(context=None):
    current_view = session.get('workout_view_preference', 'accordion')
    new_view = 'carousel' if current_view == 'accordion' else 'accordion'
    session['workout_view_preference'] = new_view

    # Re-render the active workout panel so HTMX can refresh the view immediately.
    current_workout_state = get_active_workout_state()
    if not current_workout_state:
        abort(404)
    return render_home_page_workout(None, current_workout_state, context)

@bp.route('/toggle_keep_awake', methods=['POST'])
@auth.login_required
def toggle_keep_awake(context=None):
    current_workout_state = get_active_workout_state()
    if not current_workout_state:
        abort(404)
    current_workout_state['keep_screen_awake'] = not current_workout_state.get('keep_screen_awake', False)
    update_active_workout_state(current_workout_state)

    # Re-render the active workout panel so the wake-lock script picks up the new preference.
    return render_home_page_workout(None, current_workout_state, context)

@bp.route('/update_param_in_session', methods=['POST'])
@auth.login_required
def update_param_in_session(context=None):

    current_workout_state = get_active_workout_state()
    current_parameters = current_workout_state.get('exercise_parameters', {})

    exid  = request.form['exercise_id']
    param = request.form['param']
    value = request.form['value'] or ''
    if exid not in current_parameters:
        current_parameters[exid] = get_initial_params_for_exercise()
    current_parameters[exid][param] = value
    update_active_workout_state(current_workout_state)

    return ('', 204)

def get_cached_param_value(exercise_id, param):
    w = get_cache_value('current_workout')
    parameters = None
    value = ''
    for s in w[WORKOUT_SECTIONS]:
        for it in s['exercises']:
            if it['id']==exercise_id:
                parameters = it['parameters']
            if parameters:
                break
        if parameters:
            break
    if parameters:
        value = parameters.get(param, '')
    return value

def get_workout_sections(workout):
    if workout:
        return workout.get('workout_sections', [])
    return []

def get_workout_section(workout, section_name):
    for sec in get_workout_sections(workout):
        if sec['name'] == section_name:
            return sec
    return None

def find_exercise_item_or_alternative(workout, exercise_id):
    """Find the exercise item (or one of its alternatives) with the given id anywhere in the workout."""
    for sec in get_workout_sections(workout):
        for item in sec.get('exercises', []):
            if item.get('id') == exercise_id:
                return item
            for alt in item.get('alternatives', []):
                if alt.get('id') == exercise_id:
                    return alt
    return None

def get_param_from_session_or_workout(current_parameters, exercise_id, param, workout_obj, default_value=''):
    # First check session parameters
    if current_parameters and exercise_id in current_parameters and param in current_parameters[exercise_id]:
        param_value = current_parameters[exercise_id][param]
        if param_value is None or param_value.strip() == 'None':
            return default_value
        else:
            return param_value
    # Then check workout object parameters, including any exercise's alternatives
    item = find_exercise_item_or_alternative(workout_obj, exercise_id)
    if item:
        param_value = item['parameters'].get(param, default_value)
        if param_value is None or (isinstance(param_value, str) and param_value.strip() == 'None'):
            return default_value
        return param_value
    return default_value   

@bp.route('/dynamic_parameters_for_section_viewer/<workout_id>/<section_name>')
@auth.login_required
def dynamic_parameters_for_section_viewer(context=None, workout_id=None, section_name=None):

    # this method as written assumes that the workout parameters are stored in the active_workout_state in the session
    # but when we are editing the parameters of a workout in the program builder, we want to get those parameters from the
    # cache value 'current_workout' instead of the session, since the session is meant to store the state of an active workout that the user is doing, 
    # whereas when we are editing a workout in the program builder, we are not doing that workout, we are just editing the workout object that is stored in the cache.

    # need to determine here if we are actively working out and editing the workout parameters for the workout we are doing, in which case we want to get and update the parameters in the session,
    # or if we are editing a workout in the workout builder, in which case we want to get and update the parameters in the cache.
    # we can determine this based on a flag that is passed in the request args, if editing_program_workout is true, then we are editing the workout in the workout builder, 
    # otherwise we are actively working out and editing the parameters for the workout we are doing.

    editing_program_workout = request.args.get('editing_program_workout', 'false').lower() == 'true'
    purpose_of_parameter_edit = request.args.get("purpose_of_parameter_edit", None)
    workout_view_preference = request.args.get('workout_view_preference', 'accordion')
    last_exercise_index_raw = request.args.get('last_exercise_index', None)
    if last_exercise_index_raw in [None, '']:
        last_exercise_index_raw = get_last_exercise_index(get_member_id_from_user_context(context), workout_id, section_name)
    try:
        last_exercise_index = int(last_exercise_index_raw) if last_exercise_index_raw not in [None, ''] else None
    except (TypeError, ValueError):
        last_exercise_index = None
    active_workout = request.args.get('active_workout', 'false').lower() == 'true'
    allow_on_the_fly_workout = request.args.get('allow_on_the_fly_workout', 'false').lower() == 'true'
    workout_instance = None
    workout_definition = None
    
    # if active_workout:
    if editing_program_workout is False:
        # this block is for when we are doing a workout and want to edit the parameters for that workout, in which case we want to get and update the parameters in the session

        es = EntityStore()
        workout_instance_key = request.args.get('workout_instance_key', None)
        workout_definition_key = request.args.get('workout_definition_key', None)
        can_edit=request.args.get('can_edit', 'false').lower() == 'true'
        active_workout=request.args.get('active_workout', 'false').lower() == 'true'

        # TODO:  trying to figure out how to display the parameters of a workout when the user is previewing
        # the workout from the home page dashboard, in which case we want to show the parameters with the adjustments for the next time already applied, 
        # so that they can see exactly what they will be doing in their next workout.
        # on the home page dashboard, when the user clicks on the workout preview, we can set a flag in the request args to indicate that 
        # we want to show the parameters with the adjustments for the next time already applied, and then in this method, if that flag is set, we can get the last workout instance 
        # for that workout and use the parameters from that workout instance instead of the parameters from the workout definition.
        # issue is that searching for the last workout instance is expensive, so may want to do it before we get here and somehow pass it down

        if workout_instance_key:
            workout_instance = es.get_item_by_composite_key(workout_instance_key)

        elif workout_definition_key:
            workout_definition = es.get_item_by_composite_key(workout_definition_key)

        wrkout_exercises = get_exercises_from_workout(workout_instance if workout_instance else workout_definition)
        exercises = { ex.get('id', None): ex for ex in wrkout_exercises }

        current_workout_state = get_active_workout_state()
        member_id_for_params = workout_instance.get('member_id') if workout_instance else None
        current_parameters = get_exercise_parameters(member_id_for_params) if member_id_for_params else {}
        if purpose_of_parameter_edit == 'finishing_workout_next_time' and current_workout_state:
            current_parameters = current_workout_state.get('adjustments') or current_parameters
        update_url = url_for('workouts.update_param_in_session')

        # in-progress intensities live in the cache until the workout is finished; a finished instance carries them on its exercises
        active_key = (current_workout_state or {}).get('workout_instance_key')
        in_progress = bool(workout_instance and active_key and active_key[0] == workout_instance.get('id'))
        exercise_intensity_badges = intensity_badges_for_workout(
            workout_instance,
            get_member_intensity_scale(get_member_id_from_user_context(context)),
            get_exercise_intensities(member_id_for_params) if in_progress else {})

        section = get_workout_section(workout_instance if workout_instance else workout_definition, section_name)

        exercise_parameters_map = extract_workout_parameters_for_workout(workout_id, 
                                                                        workout_instance if workout_instance else workout_definition, 
                                                                        exercises, 
                                                                        current_parameters, 
                                                                        update_url)
        can_edit_parameters = can_edit or workout_instance 

    else:
        # we enter this block when we are viewing the workout in the workout builder and want to edit the parameters for the workout
        # there are situations where this may occur:
        #
        # 1) we are in the workout builder and we want to edit the parameters for the workout we are building.  Any updates to the parameters in this situation
        #    should update the workout object that is stored in the cache with the key 'current_workout'
        #
        # 2) we are in the program builder and we are editing the parameters of a workout that is part of a program, in which case the updates to the parameters
        #    should update the workout object that is stored im current_program_workouts in the cache. (me thinks...)
        if purpose_of_parameter_edit == 'editing_workout_in_program_builder':

            current_program_workouts = get_cache_value('current_program_workouts')
            workout = next((wk for wk in current_program_workouts if wk.get('id', None) == workout_id), None)
            
            if not workout:
                abort(404)
                
        else:
            workout = get_cache_value('current_workout')
            
        exercises = { ex['id']: ex for ex in get_exercises_from_workout(workout) }
        update_url = url_for('workouts.update_param_in_cache')
        section = get_workout_section(workout, section_name)
        exercise_parameters_map = extract_workout_parameters_for_workout(workout_id, workout, exercises, {}, update_url)
        can_edit_parameters = True
        workout_definition = workout
        workout_definition_key = None
        workout_instance_key = None
        active_workout = False
        exercise_intensity_badges = {}

    if workout_view_preference not in ['accordion', 'carousel']:
        workout_view_preference = 'accordion'        
    workout_section_view_template = "workouts/_section_dynamic_view.html" if workout_view_preference == 'accordion' else "workouts/_section_dynamic_carousel_view.html"

    return render_template(
        workout_section_view_template,
        workout=workout_instance if workout_instance else workout_definition,
        exercise_parameters=exercise_parameters_map.get(section_name, {}),
        exercise_intensity_badges=exercise_intensity_badges,
        section=section,
        exercises=exercises,
        workout_definition_key=workout_definition_key,
        workout_instance_key=workout_instance_key,
        can_edit_parameters=can_edit_parameters, 
        active_workout=active_workout,
        allow_on_the_fly_workout=allow_on_the_fly_workout,
        in_program_builder=editing_program_workout,
        purpose_of_parameter_edit=purpose_of_parameter_edit,
        default_exercise_index=last_exercise_index,
        rs=rm_spaces
    )

def extract_workout_parameters_for_section(workout_id, section_name, workout_obj, exercises, current_parameters, update_url, sections):
    exercise_parameters = {}
    for sec in sections:
        if sec['name'] == section_name:
            section = sec
            for item in sec['exercises']:
                ex = exercises[item['id']]
                exercise_parameters[ex['id']] = { 'param_list': get_param_objects_for_exercise(ex, 
                                                                                               current_parameters, 
                                                                                               workout_obj, 
                                                                                               workout_id, update_url) }
            break
    return exercise_parameters,section

def extract_workout_parameters_for_workout(workout_id, workout_obj, exercises, current_parameters, update_url):
    exercise_parameters_map = {}
    sections = get_workout_sections(workout_obj)
    for sec in sections:
        exercise_parameters_map[sec['name']] = {}
        for item in sec['exercises']:
            ex = exercises[item['id']]
            exercise_parameters_map[sec['name']][ex['id']] = { 'param_list': get_param_objects_for_exercise(ex, 
                                                                                                            current_parameters, 
                                                                                                            workout_obj, 
                                                                                                            workout_id, 
                                                                                                            update_url) }
            for alt in item.get('alternatives', []):
                alt_ex = exercises.get(alt['id'])
                if alt_ex:
                    exercise_parameters_map[sec['name']][alt['id']] = { 'param_list': get_param_objects_for_exercise(alt_ex,
                                                                                                                     current_parameters,
                                                                                                                     workout_obj,
                                                                                                                     workout_id,
                                                                                                                     update_url) }
    return exercise_parameters_map

def get_param_objects_for_exercise(exercise, current_parameters, workout_instance, workout_id, update_url):
    param_objects = []
    # TODO:  this method has a lot of repeated code in it, we should refactor it to be more concise and easier to maintain. 
    # maybe have a config that defines the parameters and their properties, then loop through that config to generate the param objects.

    # TODO:  the default value for a parameter should be based on the exercise definition, not just a hardcoded value, as it is implemented now.  
    if exercise_has_param(exercise, 'S'):
        param_value = get_param_from_session_or_workout(current_parameters, exercise['id'], 'S', workout_instance, default_value='0')
        param_objects.append({
            'type': 'var',
            'value': param_value,
            'update_url': update_url,
            'param': 'S',
            'wkout_id': workout_id,
            'ex_id': exercise['id']
        })
        param_objects.append({
            'type': 'text',
            'value': "sets, "
        })


    if exercise_has_param(exercise, 'R'):
        param_value = get_param_from_session_or_workout(current_parameters, exercise['id'], 'R', workout_instance, default_value='0')
        param_objects.append({
            'type': 'var',
            'value': param_value,
            'update_url': update_url,
            'param': 'R',
            'wkout_id': workout_id,
            'ex_id': exercise['id']
        })
            
        param_objects.append({
            'type': 'text',
            'value': "reps, "
        })

    if exercise_has_param(exercise, 'T'):
        param_value = get_param_from_session_or_workout(current_parameters, exercise['id'], 'T', workout_instance, default_value='0')
        # if param_value:
        param_objects.append({
            'type': 'var',
            'value': param_value,
            'update_url': update_url,
            'param': 'T',
            'wkout_id': workout_id,
            'ex_id': exercise['id']
        })
        param_value = get_param_from_session_or_workout(current_parameters, exercise['id'], 'Tu', workout_instance, default_value='sec')
        param_objects.append({
            'type': 'var',
            'value': param_value,
            'update_url': update_url,
            'param': 'Tu',
            'wkout_id': workout_id,
            'ex_id': exercise['id']
        })

    if exercise_has_param(exercise, 'D'):
        
        param_value = get_param_from_session_or_workout(current_parameters, exercise['id'], 'D', workout_instance, default_value='0')
        # if param_value: 
        param_objects.append({
            'type': 'var',
            'value': param_value,
            'update_url': update_url,
            'param': 'D',
            'wkout_id': workout_id,
            'ex_id': exercise['id']
        })
        param_value = get_param_from_session_or_workout(current_parameters, exercise['id'], 'Du', workout_instance, default_value='meters')
        param_objects.append({
            'type': 'var',
            'value': param_value,
            'update_url': update_url,
            'param': 'Du',
            'wkout_id': workout_id,
            'ex_id': exercise['id']
        })

    if exercise_has_param(exercise, 'F'):
        param_value = get_param_from_session_or_workout(current_parameters, exercise['id'], 'F', workout_instance, default_value='0')
        # if param_value:
        param_objects.append({
            'type': 'var',
            'value': param_value,
            'update_url': update_url,
            'param': 'F',
            'wkout_id': workout_id,
            'ex_id': exercise['id']
        })
        param_value = get_param_from_session_or_workout(current_parameters, exercise['id'], 'Fu', workout_instance, default_value='lbs')
        param_objects.append({
            'type': 'var',
            'value': param_value,
            'update_url': update_url,
            'param': 'Fu',
            'wkout_id': workout_id,
            'ex_id': exercise['id']
        })
    return param_objects


def map_section_name_to_type(section_name):
    if 'ramp' in section_name.lower():
        return 'warmup'
    if 'core-power' in section_name.lower():
        return 'core'
    if 'resistance' in section_name.lower():
        return 'strength'
    return section_name.split(' ')[0].lower()

@bp.route('/builder/<workout_id>/dynamic_canvas')
@auth.login_required
def workout_dynamic_canvas(context=None, workout_id=None):
    return workout_dynamic_canvas2(context, workout_id)

def workout_dynamic_canvas2(context=None, workout_id=None):
    w =  get_cache_value('current_workout')
    if not w:
        abort(404)
    # add a section type for each section of the workout if it doesn't already exist
    # section type is just the section name after removing everything after the first space, and converting to lowercase, so "Strength A" becomes "strength"
    for sec in w[WORKOUT_SECTIONS]:
        if 'section_type' not in sec:
            sec['section_type'] = map_section_name_to_type(sec['name'])
    wrkout_exercises = get_exercises_from_workout(w)
    exercises = { ex.get('id', None): ex for ex in wrkout_exercises }
    # also look up each exercise's alternatives so the canvas can display their name/media/parameters
    for sec in w[WORKOUT_SECTIONS]:
        for item in sec.get('exercises', []):
            for alt in item.get('alternatives', []):
                alt_id = alt.get('id')
                if alt_id and alt_id not in exercises:
                    alt_ex = get_entity("ExerciseTable", alt_id)
                    if alt_ex:
                        exercises[alt_id] = alt_ex
    exercise_parameters_map = extract_workout_parameters_for_workout(workout_id, w, exercises, {}, url_for('workouts.update_param_in_cache'))
    exercise_intensity_badges = intensity_badges_for_workout(w, get_member_intensity_scale(get_member_id_from_user_context(context)))
    return hx_render_template('workouts/_workout_dynamic_canvas.html',
                                workout=w,
                                exercises=exercises,
                                exercise_parameters = exercise_parameters_map,
                                exercise_intensity_badges=exercise_intensity_badges,
                                workout_id=workout_id,
                                purpose_of_parameter_edit='workout_builder',
                                can_edit_parameters=True,
                                context=context)


@bp.route('/builder/<workout_id>/exercise-history')
@auth.login_required
def workout_exercise_history(context=None, workout_id=None):
    viewer_id = get_member_id_from_user_context(context)
    if not viewer_id:
        abort(401)

    workout = get_cache_value('current_workout')
    if not workout or workout.get('id') != workout_id:
        abort(404)

    workout_type = get_cache_value('workout_type')
    if workout_type == WORKOUT_INSTANCE_ENTITY_NAME:
        member_id = workout.get('assigned_to_member_id') or workout.get('member_id') or workout.get('created_by')
    else:
        member_id = workout.get('assigned_to_member_id') or workout.get('created_by') or workout.get('member_id')
    if member_id and member_id != viewer_id and not is_member_an_admin(viewer_id):
        role = get_member_role_context(viewer_id)
        if role.get('role') != 'coach' or not any(
                member.get('id') == member_id for member in get_accessible_members_for_context(viewer_id)):
            abort(403)

    return _render_workout_exercise_history(
        context, workout, member_id,
        url_for('workouts.workout_exercise_history', workout_id=workout_id),
        exclude_workout_id=workout_id if workout_type == WORKOUT_INSTANCE_ENTITY_NAME else None)


@bp.route('/viewer/<workout_id>/exercise-history')
@auth.login_required
def active_workout_exercise_history(context=None, workout_id=None):
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)

    state = get_active_workout_state()
    key = state.get('workout_instance_key') if state else None
    if not isinstance(key, (list, tuple)) or len(key) != 3 or key[0] != workout_id \
            or key[2] != WORKOUT_INSTANCE_ENTITY_NAME:
        abort(404)
    if key[1] != member_id:
        abort(403)
    workout = EntityStore().get_item_by_composite_key(key)
    if not workout or workout.get('id') != workout_id or workout.get('member_id') != member_id:
        abort(404)

    return _render_workout_exercise_history(
        context, workout, member_id,
        url_for('workouts.active_workout_exercise_history', workout_id=workout_id),
        exclude_workout_id=workout_id)


def _render_workout_exercise_history(context, workout, member_id, history_url, exclude_workout_id=None):
    exercise_id = request.args.get('exercise_id')
    if not exercise_id:
        abort(400, 'No exercise id provided')
    if not any(item.get('id') == exercise_id
               for section in workout.get(WORKOUT_SECTIONS, [])
               for item in section.get('exercises', [])):
        abort(404)

    unit = request.args.get('unit', 'lbs')
    if unit not in ('lbs', 'kg'):
        abort(400, 'Invalid weight unit')

    exercise = get_entity('ExerciseTable', exercise_id)
    exercise_name = exercise.get('name', exercise_id) if exercise else exercise_id
    has_time = bool(exercise and exercise.get('setCompletionMeasure') == 'time')
    workouts = []
    member_name = None
    if member_id:
        profile = get_user_profile(member_id)
        if profile and profile.get('name'):
            member_name = profile['name']
        else:
            logger.warning('No name found for exercise history member %s', member_id)
            member_name = f'Name unavailable ({member_id})'
        conn = analytics_db.connect()
        try:
            analytics_db.ensure_member_built(conn, member_id)
            history = analytics_queries.exercise_history(conn, member_id, exercise_id)
            if exclude_workout_id:
                history = [row for row in history if row['workout_instance_id'] != exclude_workout_id]
            workouts = workout_rows(history)
            for row, source in zip(workouts, history):
                weight = source['weight_kg']
                if weight is not None:
                    if unit == 'lbs':
                        weight /= analytics_db.LBS_TO_KG
                    row['weight'] = f'{weight:.2f}'.rstrip('0').rstrip('.')
            has_time = has_time or any(row['time_sec'] is not None for row in history)
        finally:
            conn.close()

    return hx_render_template('workouts/_exercise_history_dialog.html',
                              history_url=history_url, exercise_id=exercise_id,
                              exercise_name=exercise_name, history_member_id=member_id,
                              history_member_name=member_name, workouts=workouts,
                              unit=unit, has_time=has_time, context=context)


def _add_exercise_to_workout(workout, exercise, preferred_section=None, main_exercise_id=None):
    # if main_exercise_id is provided, then we look in the preferred section for the exercise 
    # that has the same id as the main_exercise_id, and we then add that exercise as an alternative to it

    if main_exercise_id and preferred_section:
        for section in workout[WORKOUT_SECTIONS]:
            if section['name'] == preferred_section:
                for ex in section['exercises']:
                    if ex['id'] == main_exercise_id:
                        ex.setdefault('alternatives', []).append({
                            'id': exercise['id'],
                            'parameters': get_initial_params_for_exercise()
                        })
                        return

    exid = exercise['id']

    if preferred_section:
        for section in workout[WORKOUT_SECTIONS]:
            if section['name'] == preferred_section:
                section['exercises'].append({
                    'id': exid,
                    'parameters': get_initial_params_for_exercise()
                })
                return

    secs = map_exercise_to_sections(exercise)
    if secs:
        for section in workout[WORKOUT_SECTIONS]:
            if section['name'] in secs:
                section['exercises'].append({
                    'id': exid,
                    'parameters': get_initial_params_for_exercise()
                })
                return

        section = secs[0]
        workout[WORKOUT_SECTIONS].append({
            'name': section,
            'exercises': [{
                'id': exid,
                'parameters': get_initial_params_for_exercise()
            }]
        })
        return

    if len(workout[WORKOUT_SECTIONS]) > 0:
        workout[WORKOUT_SECTIONS][0]['exercises'].append({
            'id': exid,
            'parameters': get_initial_params_for_exercise()
        })
    else:
        workout[WORKOUT_SECTIONS].append({
            'name': 'general',
            'exercises': [{
                'id': exid,
                'parameters': get_initial_params_for_exercise()
            }]
        })

# ── Actions ──────────────────────────────────────────────────────

@bp.route('/builder/<workout_id>/add', methods=['POST'])
@auth.login_required
def add_exercise(context=None, workout_id=None):

    w = get_cache_value('current_workout')
    if w:
        if w['id'] != workout_id:
            abort(404)
    else:
        # if there is no workout in the cache, we create a new one
        w = new_workout()
        set_cache_value('current_workout', w)

    # here we get the key of the exercise from the query parameters
    # and we look it up in the exercise catalog
    # if it is not found we abort with a 404
    # if it is found we add it to the workout
    # and we save the workout to the redis cache
    composite_key_str = request.args.get('key', None)
    composite_key = eval(composite_key_str) if composite_key_str else None
    es = EntityStore()
    entity_instance = get_entity_obj_from_entity_name("ExerciseTable")
    ex = es.get_item_by_composite_key(composite_key)
    if not ex:
        abort(404)
    
    preferred_section = request.args.get('preferred_section', None)
    _add_exercise_to_workout(w, ex, preferred_section=preferred_section)
    set_cache_value('current_workout', w)
    return workout_canvas2(context, workout_id)


# ── Add Exercise to Workout (from Exercise Listing) ──────────────────────────────────────────────────────

def _add_to_workout_response(message, success=False):
    """Empty HTMX response that toasts the message and, on success, closes the shared modal."""
    response = make_response('')
    triggers = {'showMessage': {'value': message, 'target': 'body'}}
    if success:
        triggers['closeModal'] = True
    response.headers['HX-Trigger'] = json.dumps(triggers)
    return response

def check_if_exercise_exists_in_workout(workout, exercise):
    for section in workout.get(WORKOUT_SECTIONS, []):
        if any(e['id'] == exercise['id'] for e in section.get('exercises', [])):
            return True, 'exercise exists in workout'
        for e in section.get('exercises', []):
            if e.get('alternatives', []):
                if any(a['id'] == exercise['id'] for a in e['alternatives']):
                    return True, 'exercise exists as an alternative in workout'
    return False, ''

@bp.route('/add-exercise-to-workout', methods=['POST'])
@auth.login_required
def add_exercise_to_workout(context=None):
    """Add an exercise to a workout directly from the exercise listing view.
    
    Request params:
    - exercise_key: composite key of the exercise to add
    - workout_id: ID of the workout to add to
    - section_name: name of the section to add the exercise to
    - create_new_workout_name: (optional) name for a new workout to create
    
    Responds with HX-Trigger events: showMessage always, plus closeModal on success.
    """
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)
    
    exercise_key_str = request.form.get('exercise_key') or request.args.get('exercise_key')
    workout_id = request.form.get('workout_id') or request.args.get('workout_id')
    section_name = request.form.get('section_name') or request.args.get('section_name')
    create_new_workout_name = request.form.get('create_new_workout_name') or request.args.get('create_new_workout_name')
    
    if not exercise_key_str or not section_name:
        abort(400, 'exercise_key and section_name are required')
    
    # Get the exercise
    try:
        exercise_key = literal_eval(exercise_key_str)
    except (ValueError, SyntaxError):
        abort(400, 'Invalid exercise_key format')
    
    es = EntityStore()
    exercise = es.get_item_by_composite_key(exercise_key)
    if not exercise:
        return _add_to_workout_response('Exercise not found')
    
    # Handle new workout creation
    if create_new_workout_name:
        # Create a new workout with the standard sections
        workout = new_workout(create_new_workout_name)
        workout['created_by'] = member_id
        workout['created_ts'] = datetime.now().isoformat()
        workout['updated_by'] = member_id
        workout['updated_ts'] = datetime.now().isoformat()
        
        # Add exercise to the specified section
        _add_exercise_to_workout(workout, exercise, preferred_section=section_name)
        
        # Save the workout to storage
        es.upsert_item(workout)
        
        set_last_add_to_workout_choice(member_id, workout['id'], section_name)
        return _add_to_workout_response(
            f'Added {exercise.get("name", "exercise")} to new workout "{create_new_workout_name}"', success=True)
    
    elif workout_id:
        # Add to existing workout
        # Get the workout from storage
        workout_entity = MemberWorkoutDefinitionEntity()
        workout = get_entity(workout_entity.get_table_name(), workout_id)
        if not workout:
            return _add_to_workout_response('Workout not found')
        
        # Verify member owns the workout
        if member_id not in (workout.get('created_by'), workout.get('assigned_to_member_id')):
            return _add_to_workout_response('You do not have permission to edit this workout')

        # check if the workout already has an exercise with the same id
        exists, message = check_if_exercise_exists_in_workout(workout, exercise)
        if exists:
            return _add_to_workout_response(message)
        
        # Add the exercise to the specified section
        section = next((s for s in workout.get(WORKOUT_SECTIONS, []) if s['name'] == section_name), None)
        
        if section is None:
            return _add_to_workout_response(f'Section "{section_name}" not found in workout')
        section['exercises'].append({
            'id': exercise['id'],
            'parameters': get_initial_params_for_exercise()
        })
        
        # Update the workout in storage
        workout['updated_by'] = member_id
        workout['updated_ts'] = datetime.now().isoformat()
        es.upsert_item(workout)
        
        set_last_add_to_workout_choice(member_id, workout_id, section_name)
        return _add_to_workout_response(
            f'Added {exercise.get("name", "exercise")} to "{workout.get("name")}" - {section_name}', success=True)
    
    else:
        return _add_to_workout_response('Choose a workout')


@bp.route('/builder/<workout_id>/add-multiple', methods=['POST'])
@auth.login_required
def add_multiple_exercises(context=None, workout_id=None):
    w = get_cache_value('current_workout')
    if w:
        if w['id'] != workout_id:
            abort(404)
    else:
        w = new_workout()
        set_cache_value('current_workout', w)

    selected_keys = request.form.getlist('selected_entity_keys')
    preferred_section = request.args.get('preferred_section') or request.form.get('preferred_section')

    add_multiple_as_alternatives = request.form.get('add_as_alternatives') or request.args.get('add_as_alternatives')
    selected_keys = list(dict.fromkeys([key for key in selected_keys if key]))

    if not selected_keys:
        response = make_response('')
        response.headers['HX-Trigger'] = json.dumps({
            "refreshWorkoutCanvas": {"target": "body"},
            "showMessage": {"target": "body", "value": "No exercises selected."}
        })
        return response
    
    es = EntityStore()
    added_count = 0

    # if add_multiple_as_alternatives is to 'true', then we check if there are more that 1 exercises selected,
    # if only one exercise is selected, we can proceed normally
    # if more than one exercise is selected, then we add the first exercise into the workout normally, but all subsequent exercises are added as alternatives
    # to the one exercise that is added to the workout
    if add_multiple_as_alternatives == 'true' and len(selected_keys) > 1:
        # we add the first exercise normally, and the rest as alternatives
        first = True
        for composite_key_str in selected_keys:
            if first:
                main_exercise_id = _add_ex_to_workout(w, composite_key_str, preferred_section)
                if main_exercise_id:
                    added_count += 1
                first = False
            else:
                # add as alternative to the first exercise
                if _add_ex_to_workout(w, composite_key_str, preferred_section, main_exercise_id):
                    added_count += 1
        pass
    else:
        for composite_key_str in selected_keys:

            if _add_ex_to_workout(w, composite_key_str, preferred_section):
                added_count += 1

    set_cache_value('current_workout', w)
    clear_selected_entity_keys(get_member_id_from_user_context(context))

    response = make_response('')
    response.headers['HX-Trigger'] = json.dumps({
        "refreshWorkoutCanvas": {"target": "body"},
        "showMessage": {"target": "body", "value": f"Added {added_count} exercise(s)."}
    })
    return response

def _add_ex_to_workout(w, composite_key_str, preferred_section, main_exercise_id=None):
    try:
        composite_key = literal_eval(composite_key_str)
    except (ValueError, SyntaxError):
        return None
    es = EntityStore()
    ex = es.get_item_by_composite_key(composite_key)
    if not ex:
        return None
    exists, message = check_if_exercise_exists_in_workout(w, ex)
    if exists:
        return None
    _add_exercise_to_workout(w, ex, preferred_section=preferred_section, main_exercise_id=main_exercise_id)
    return ex['id']

@bp.route('/builder/add-workouts', methods=['POST'])
@auth.login_required
def add_multiple_workouts(context=None):
    current_workout = get_cache_value('current_workout')
    if not current_workout:
        current_workout = new_workout()
        set_cache_value('current_workout', current_workout)

    selected_keys = request.form.getlist('selected_entity_keys')
    selected_keys = list(dict.fromkeys([key for key in selected_keys if key]))

    if not selected_keys:
        response = make_response('')
        response.headers['HX-Trigger'] = json.dumps({
            "refreshWorkoutCanvas": {"target": "body"},
            "showMessage": {"target": "body", "value": "No workouts selected."}
        })
        return response

    es = EntityStore()
    added_count = 0
    for composite_key_str in selected_keys:
        try:
            composite_key = literal_eval(composite_key_str)
        except (ValueError, SyntaxError):
            continue

        ex = es.get_item_by_composite_key(composite_key)
        if not ex:
            continue

        status, count = _add_workout_to_workout(current_workout, ex)
        if status:
            added_count += count

    set_cache_value('current_workout', current_workout)
    clear_selected_entity_keys(get_member_id_from_user_context(context))

    response = make_response('')
    response.headers['HX-Trigger'] = json.dumps({
        "refreshWorkoutCanvas": {"target": "body"},
        "showMessage": {"target": "body", "value": f"Added {added_count} exercises from selected workouts."}
    })
    return response

@bp.route('/builder/<workout_id>/add-alternatives', methods=['POST'])
@auth.login_required
def add_multiple_alternatives(context=None, workout_id=None):
    w = get_cache_value('current_workout')
    if not w or w['id'] != workout_id:
        abort(404)

    target_exercise_id = request.args.get('target_exercise_id') or request.form.get('target_exercise_id')
    if not target_exercise_id:
        abort(400, "target_exercise_id is required")

    target_item = find_exercise_item_or_alternative(w, target_exercise_id)
    if not target_item:
        abort(404, "Target exercise not found in workout")

    selected_keys = request.form.getlist('selected_entity_keys')
    selected_keys = list(dict.fromkeys([key for key in selected_keys if key]))

    if not selected_keys:
        response = make_response('')
        response.headers['HX-Trigger'] = json.dumps({
            "refreshWorkoutCanvas": {"target": "body"},
            "showMessage": {"target": "body", "value": "No alternative exercises selected."}
        })
        return response

    es = EntityStore()
    added_count = 0
    alternatives = target_item.setdefault('alternatives', [])
    for composite_key_str in selected_keys:
        try:
            composite_key = literal_eval(composite_key_str)
        except (ValueError, SyntaxError):
            continue

        ex = es.get_item_by_composite_key(composite_key)
        if not ex:
            continue

        alternatives.append({'id': ex['id'], 'parameters': get_initial_params_for_exercise()})
        added_count += 1

    set_cache_value('current_workout', w)
    clear_selected_entity_keys(get_member_id_from_user_context(context))

    response = make_response('')
    response.headers['HX-Trigger'] = json.dumps({
        "refreshWorkoutCanvas": {"target": "body"},
        "showMessage": {"target": "body", "value": f"Added {added_count} alternative(s)."}
    })
    return response

@bp.route('/builder/<workout_id>/remove_alternative', methods=['POST'])
@auth.login_required
def remove_alternative(context=None, workout_id=None):
    w = get_cache_value('current_workout')
    if not w or w['id'] != workout_id:
        abort(404)

    target_exercise_id = request.form['exercise_id']
    alternative_id = request.form['alternative_id']

    item = find_exercise_item_or_alternative(w, target_exercise_id)
    if item:
        item['alternatives'] = [a for a in item.get('alternatives', []) if a.get('id') != alternative_id]

    set_cache_value('current_workout', w)

    # HTMX row-level delete: return 200 so hx-swap="delete" is applied.
    if request.headers.get('HX-Request'):
        return ('', 200)

    return workout_canvas2(context, workout_id)


@bp.route('/builder/<workout_id>/swap_alternative', methods=['POST'])
@auth.login_required
def swap_alternative(context=None, workout_id=None):
    """Replace a primary exercise with one of its alternatives in the workout builder."""
    workout = get_cache_value('current_workout')
    if not workout or workout['id'] != workout_id:
        abort(404)

    exercise_id = request.form.get('exercise_id')
    alternative_id = request.form.get('alternative_id')
    if not exercise_id or not alternative_id:
        abort(400, 'exercise_id and alternative_id are required')

    item = find_exercise_item_or_alternative(workout, exercise_id)
    if not item:
        abort(404, 'Exercise not found in workout')

    if not perform_exercise_swap(item, alternative_id):
        abort(404, 'Alternative exercise not found in workout')

    set_cache_value('current_workout', workout)
    return workout_canvas2(context, workout_id)


@bp.route('/builder/<workout_id>/add-as-alternative', methods=['POST'])
@auth.login_required
def add_as_alternative(context=None, workout_id=None):
    """Convert a Ctrl-dragged primary or alternative exercise into an alternative."""
    workout = get_cache_value('current_workout')
    if not workout or workout.get('id') != workout_id:
        abort(404)

    exercise_id = request.form.get('exercise_id')
    source_parent_exercise_id = request.form.get('source_parent_exercise_id')
    target_exercise_id = request.form.get('target_exercise_id')
    if not exercise_id or not target_exercise_id or exercise_id == target_exercise_id:
        abort(400, 'Different exercise_id and target_exercise_id values are required')

    source_item = None
    source_section = None
    target_item = None
    for section in workout[WORKOUT_SECTIONS]:
        for item in section['exercises']:
            if not source_parent_exercise_id and item['id'] == exercise_id and source_item is None:
                source_item = item
                source_section = section
            if item['id'] == target_exercise_id and target_item is None:
                target_item = item
            if item['id'] == source_parent_exercise_id:
                for alternative in item.get('alternatives', []):
                    if alternative['id'] == exercise_id:
                        source_item = alternative
                        source_section = item
                        break
    if not source_item or not target_item:
        abort(404, 'Exercise not found in workout')
    if source_section is target_item:
        abort(400, 'An alternative cannot be added to its current primary exercise')

    if source_parent_exercise_id:
        source_section['alternatives'].remove(source_item)
    else:
        source_section['exercises'].remove(source_item)
    target_item.setdefault('alternatives', []).append(source_item)

    set_cache_value('current_workout', workout)
    return workout_dynamic_canvas2(context, workout_id)


@bp.route('/builder/<workout_id>/promote-alternative', methods=['POST'])
@auth.login_required
def promote_alternative(context=None, workout_id=None):
    """Move a normally dragged alternative into a primary exercise list position."""
    workout = get_cache_value('current_workout')
    if not workout or workout.get('id') != workout_id:
        abort(404)

    exercise_id = request.form.get('exercise_id')
    source_parent_exercise_id = request.form.get('source_parent_exercise_id')
    target_section_name = request.form.get('target_section')
    target_index = request.form.get('target_index', type=int)
    if not exercise_id or not source_parent_exercise_id or target_section_name is None or target_index is None:
        abort(400, 'Alternative, parent, and target position are required')

    source_parent = find_exercise_item_or_alternative(workout, source_parent_exercise_id)
    target_section = next((section for section in workout[WORKOUT_SECTIONS] if section['name'] == target_section_name), None)
    if not source_parent or not target_section:
        abort(404, 'Exercise or section not found')

    alternative = next((item for item in source_parent.get('alternatives', []) if item['id'] == exercise_id), None)
    if not alternative:
        abort(404, 'Alternative exercise not found')

    source_parent['alternatives'].remove(alternative)
    target_index = max(0, min(target_index, len(target_section['exercises'])))
    target_section['exercises'].insert(target_index, alternative)

    set_cache_value('current_workout', workout)
    return workout_dynamic_canvas2(context, workout_id)

def check_that_workouts_share_no_common_exercises(workout1, workout2):
    for section1 in workout1.get(WORKOUT_SECTIONS, []):
        for ex1 in section1.get('exercises', []):
            exists, _ = check_if_exercise_exists_in_workout(workout2, ex1)
            if exists:
                return False
            for alt1 in ex1.get('alternatives', []):
                exists, _ = check_if_exercise_exists_in_workout(workout2, alt1)
                if exists:
                    return False
    return True

# this is the method we use to add a source workout to an existing workout, which is the current workout in the cache.  
# We will add all the exercises from the source workout to the current workout, including their parameters.
def _add_workout_to_workout(current_workout, source_workout):

    if not source_workout:
        return False, 0
    
    # current_workout is the current workout from the cache
    # source_workout is the workout we are adding to the current workout, i.e. is the source of the exercises
    # we will add the exercises from the source to the current, including the parameters of each exercise
    
    # first make sure that the source workout does not share any exercises with the current workout
    if not check_that_workouts_share_no_common_exercises(current_workout, source_workout):
        return False, 0
    added_count = 0
    for src_sect in source_workout[WORKOUT_SECTIONS]:
        source_copied = False
        src_sect_name = src_sect['name']

        # find the section in the current workout and add the exercises to it
        # if there are no exercises in the source section, we will not add the section to the current workout
        if not src_sect.get('exercises', []):
            continue
        for curr_sect in current_workout[WORKOUT_SECTIONS]:
            if curr_sect['name'].lower() == src_sect_name.lower():
                add_exercises_to_section(src_sect, curr_sect)
                source_copied = True
                break
        if not source_copied:
            # if the section does not exist in the current workout, we will add it and then add the exercises to it
            new_section = {
                'name': src_sect_name,
                'exercises': []
            }
            add_exercises_to_section(src_sect, new_section)
            current_workout[WORKOUT_SECTIONS].append(new_section)
        added_count += len(src_sect.get('exercises', []))

    return True, added_count

            
def add_exercises_to_section(src_sect, curr_sect):
    # add the exercises from the wk section to the current workout section
    for ex in src_sect['exercises']:
        curr_sect['exercises'].append( copy.deepcopy(ex) )


@bp.route('/builder/<workout_id>/remove', methods=['POST'])
@auth.login_required
def remove_exercise(context=None, workout_id=None):

    w = get_cache_value('current_workout')

    exid = request.form['exercise_id']
    for s in w[WORKOUT_SECTIONS]:
        s['exercises'] = [it for it in s['exercises'] if it['id']!=exid]

    set_cache_value('current_workout', w)

    # HTMX row-level delete: return 200 so hx-swap="delete" is applied.
    if request.headers.get('HX-Request'):
        return ('', 200)

    return workout_canvas2(context, workout_id)

@bp.route('/builder/<workout_id>/updatename', methods=['POST'])
@auth.login_required
def update_workout_name(context=None, workout_id=None):

    w = get_cache_value('current_workout')
    w['name'] = request.form['name']
    set_cache_value('current_workout', w)
    return workout_canvas2(context, workout_id)

@bp.route('/builder/<workout_id>/update_hide_workout', methods=['POST'])
@auth.login_required
def update_hide_workout(context=None, workout_id=None):
    w = get_cache_value('current_workout')
    w['hide_workout'] = 'hide_workout' in request.form
    set_cache_value('current_workout', w)
    return workout_canvas2(context, workout_id)

@bp.route('/builder/<workout_id>/update_times', methods=['POST'])
@auth.login_required
def update_workout_times(context=None, workout_id=None):
    import pytz
    w = get_cache_value('current_workout')
    if not w or w.get('id') != workout_id:
        abort(404)
    if get_cache_value('workout_type') != WORKOUT_INSTANCE_ENTITY_NAME:
        abort(400)

    eastern = pytz.timezone('US/Eastern')
    parsed = {}
    for form_key, field in (('started_ts', 'started_ts'), ('finished_ts', 'finished_ts')):
        value = request.form.get(form_key)
        if not value:
            continue
        try:
            dt = datetime.fromisoformat(value)
        except ValueError:
            return ('Invalid date/time', 400)
        if dt.tzinfo is None:
            dt = eastern.localize(dt)
        parsed[field] = dt

    started = parsed.get('started_ts') or (datetime.fromisoformat(w['started_ts']) if w.get('started_ts') else None)
    finished = parsed.get('finished_ts') or (datetime.fromisoformat(w['finished_ts']) if w.get('finished_ts') else None)
    if started and finished and started.tzinfo and finished.tzinfo and finished < started:
        return ('End must not be before start', 400)

    for field, dt in parsed.items():
        w[field] = dt.isoformat()
    set_cache_value('current_workout', w)
    return ('', 204)

@bp.route('/builder/<workout_id>/update_assigned_member', methods=['POST'])
@auth.login_required
def update_assigned_member(context=None, workout_id=None):
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)

    w = get_cache_value('current_workout')
    if not w or w.get('id') != workout_id:
        abort(404)

    assigned_member_id = request.form['assigned_member_id']
    w['assigned_to_member_id'] = assigned_member_id

    set_cache_value('current_workout', w)

    response = make_response('', 200)
    return response

@bp.route('/builder/<workout_id>/move', methods=['POST'])
@auth.login_required
def move_exercise(context=None, workout_id=None):

    w = get_cache_value('current_workout')

    exid = request.form['exercise_id']
    to = request.form['to_section']
    # remove from any
    moved_exercise = None
    for s in w[WORKOUT_SECTIONS]:
        # first, get a handle on the exercise to be moved
        for it in s['exercises']:
            if it['id']==exid:
                moved_exercise = it
        # then, remove it from the current section
        s['exercises'] = [it for it in s['exercises'] if it['id']!=exid]
    # add to target
    for s in w[WORKOUT_SECTIONS]:
        if s['name']==to:
            s['exercises'].append(moved_exercise or {
              'id':exid,
              'parameters':get_initial_params_for_exercise()
            })

    set_cache_value('current_workout', w)
    return workout_canvas2(context, workout_id)

@bp.route('/builder/<workout_id>/reorder', methods=['POST'])
@auth.login_required
def reorder_exercises(context=None, workout_id=None):

    w = get_cache_value('current_workout')

    sec = request.form['section']
    order = request.form.getlist('order[]')
    for s in w[WORKOUT_SECTIONS]:
        if s['name']==sec:
            lookup = {it['id']:it for it in s['exercises']}
            s['exercises'] = [lookup[i] for i in order if i in lookup]
            break

    set_cache_value('current_workout', w)
    
    return workout_canvas2(context, workout_id)

@bp.route('/builder/<workout_id>/update_param', methods=['POST'])
@auth.login_required
def update_param(context=None, workout_id=None):

    w = get_cache_value('current_workout')

    exid  = request.form['exercise_id']
    param = request.form['param']
    value = request.form['value'] or None
    for s in w[WORKOUT_SECTIONS]:
        for it in s['exercises']:
            if it['id']==exid:
                it['parameters'][param] = value

    set_cache_value('current_workout', w)

    return ('', 204)

@bp.route("/update-workout-param-value/<workout_id>/<exercise_id>/<param>", methods=["PUT"])
def save_data(workout_id, exercise_id, param, context=None):
    orig_value = request.form.get("orig_param_value", "")
    new_value = request.form.get("new-param-value", "")
    is_active_workout = request.form.get("active_workout", "false").lower() == "true"
    unit_param_value = request.form.get("unit_param_value", "")
    purpose_of_parameter_edit = request.args.get("purpose_of_parameter_edit", None)
    unit_param_id = request.form.get("unit_param_id", None)

    # if the new_value is empty of just whitespace, then revert back to the original value
    if not new_value or not new_value.strip():
        new_value = orig_value

    # Here you would typically save the new value to your database
    logger.debug(f"Saving new value for workout {workout_id}, exercise {exercise_id}, param {param}: '{orig_value}' -> '{new_value}'")

    if is_active_workout:
        logger.debug(f"Active workout flag is set. This means the user is currently doing the workout and we should update the workout state in the session with the new parameter value for real-time tracking and analytics purposes.")
        current_workout_state = get_active_workout_state()
        if not current_workout_state:
            logger.warning("No active workout state found in session. This should not happen if the active workout flag is set. Aborting update.")
            return ('', 400)

        # stored as an atomic per-exercise Redis hash field, not in the session blob, so rapid
        # successive field saves can never race and clobber each other's values
        member_id = member_id_from_workout_instance_key(current_workout_state.get('workout_instance_key'))
        set_exercise_parameter(member_id, exercise_id, param, new_value)

    else:
        logger.debug(f"Active workout flag is not set. This means the user is editing the workout in the workout builder and we should update the workout in the cache with the new parameter value so that it is reflected in the workout builder view.")

        if purpose_of_parameter_edit == "finishing_workout_next_time":
            current_workout_state = get_active_workout_state()
            if not current_workout_state:
                logger.warning("No active workout state found in session while saving next-time workout adjustments. Aborting update.")
                return ('', 400)

            adjustments = current_workout_state.get('adjustments', {})
            exercise = adjustments.get(exercise_id)
            if exercise is None:
                member_id = member_id_from_workout_instance_key(current_workout_state.get('workout_instance_key'))
                exercise = get_exercise_parameters(member_id).get(exercise_id, {}).copy()
            exercise[param] = new_value
            adjustments[exercise_id] = exercise
            current_workout_state['adjustments'] = adjustments
            update_active_workout_state(current_workout_state)

        elif purpose_of_parameter_edit == "editing_workout_in_program_builder":
            logger.debug(f"Purpose of parameter edit is editing_workout_in_program_builder. This means we are editing a workout that is part of a program in the program builder, so we need to update the workout object that is stored in current_program_workouts in the cache with the new parameter value.")
            current_program_workouts = get_cache_value('current_program_workouts')
            if not current_program_workouts:
                logger.warning("No current program workouts found in cache. This should not happen if we are editing a workout in the program builder. Aborting update.")
                return ('', 400)

            for wk in current_program_workouts:
                if wk['id'] == workout_id:
                    for s in wk[WORKOUT_SECTIONS]:
                        for it in s['exercises']:
                            if it['id']==exercise_id:
                                it['parameters'][param] = new_value
                    break
            set_cache_value('current_program_workouts', current_program_workouts)
            
        else:
            w = get_cache_value('current_workout')
            if w:
                item = find_exercise_item_or_alternative(w, exercise_id)
                if item:
                    item['parameters'][param] = new_value

                set_cache_value('current_workout', w)

    # Return the updated content to replace the form
    html = get_initial_editable_text2(workout_id, exercise_id, param, new_value, active_workout=is_active_workout, purpose_of_parameter_edit=purpose_of_parameter_edit)
    response = make_response(html)
    if param in ('T', 'Tu'):
        response.headers['HX-Trigger'] = json.dumps({
            "timerParamChanged": {"exerciseId": exercise_id, "param": param, "value": new_value}
        })
    return response

@bp.route('/builder/<workout_id>/save', methods=['POST'])
@auth.login_required
def save_workout(context=None, workout_id=None):
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)
    
    workout = get_cache_value('current_workout')
    workout_type = get_cache_value('workout_type')
    if not workout or workout['id'] != workout_id:
        abort(404)

    workout_instance = get_entity_obj_from_entity_name(workout_type if workout_type else WORKOUT_ENTITY_NAME)

    # this is where we save the newly created workout
    logger.info(f'Saving workout to {workout_type if workout_type else WORKOUT_ENTITY_NAME}')
    es = EntityStore()
    if workout.get('created_ts') is None:
        workout['created_ts'] = datetime.now().isoformat()
    if workout.get('created_by') is None:
        workout['created_by'] = member_id
    workout['updated_by'] = member_id
    workout['updated_ts'] = datetime.now().isoformat()

    workout_instance.initialize(workout)
    es.upsert_item(workout_instance)
    if workout_type == WORKOUT_INSTANCE_ENTITY_NAME:
        # an edited workout instance is refreshed in the analytics db
        on_workout_instance_saved(workout)
        return_to_workout_listing_fn = workouts_history_listing2
    else:
        return_to_workout_listing_fn = workouts_listing2

    response = make_response()
    response.headers['HX-Trigger'] = json.dumps({
        "eventListChanged": { "target": "body" },
            "showMessage": { 
            "target": "body",
            "value": "workout saved." }
        })     
    return response



    delete_from_cache('current_workout')

    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)

    response = make_response(return_to_workout_listing_fn(context))
    response.headers['HX-Trigger'] = json.dumps({
        "eventListChanged": { "target": "body" },
            "showMessage": { 
            "target": "body",
            "value": "workout saved." }
        })     
    return response
@bp.route('/builder/<workout_id>/delete', methods=['POST'])
@auth.login_required
def delete_workout(context=None, workout_id=None):
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)
    
    workout = get_cache_value('current_workout')
    workout_type = get_cache_value('workout_type')
    if not workout or workout['id'] != workout_id:
        abort(404)

    workout_instance = get_entity_obj_from_entity_name(workout_type if workout_type else WORKOUT_ENTITY_NAME)
    workout_instance.initialize(workout)

    # this is where we delete the workout
    logger.info('Deleting workout')
    es = EntityStore()
    es.delete_item(workout_instance)
    if workout_type == WORKOUT_INSTANCE_ENTITY_NAME:
        on_workout_instance_deleted(workout_id)
        return_to_workout_listing_fn = workouts_history_listing2
    else:
        return_to_workout_listing_fn = workouts_listing2

    delete_from_cache('current_workout')

    delete_entity(workout_instance, workout_instance.get_partition_value())
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)

    # if we are deleting a workout definition, then we go back to the workouts_listing2 view,
    # but if we are deleting a workout instance, then we go to the workouts instance listing view
    response = make_response(return_to_workout_listing_fn(context))
    response.headers['HX-Trigger'] = json.dumps({
        "eventListChanged": { "target": "body" },
            "showMessage": { 
            "target": "body",
            "value": "workout deleted." }
        })     
    return response

@bp.route('/builder/<workout_id>/cancel-editing', methods=['POST'])
@auth.login_required
def cancel_editing_workout(context=None, workout_id=None):
    workout_type = get_cache_value('workout_type')
    if workout_type == WORKOUT_INSTANCE_ENTITY_NAME:
        delete_from_cache('current_workout')
        response = make_response(workouts_history_listing2(context))
        response.headers['HX-Trigger'] = json.dumps({
            "eventListChanged": { "target": "body" },
                "showMessage": { 
                "target": "body",
                "value": "canceled editing workout." }
            })     
        return response

    editing_program_workout = get_cache_value('workout_editor_context')
    if editing_program_workout and editing_program_workout.get('editing_program_workout', None) is not None:
        delete_from_cache('workout_editor_context')
        return redirect(url_for('program.builder'))
    else:
        delete_from_cache('current_workout')
        response = make_response(workouts_listing2(context))
        response.headers['HX-Trigger'] = json.dumps({
            "eventListChanged": { "target": "body" },
                "showMessage": { 
                "target": "body",
                "value": "canceled editing workout." }
            })     
        return response

# this is the route we use to save a workout that is part of a program, i.e. a workout that is being edited from within the program view. 
# When we save a workout from within the program view we want to replace the workout in the cached list of program workouts with the newly saved workout, 
# so that when we return to the program view the updated workout is displayed in the program canvas.
# we also do NOT want to persist this workout yet, because the workout is still being edited within the program and we only want to persist the workout when the user saves the program.
@bp.route('/builder/<workout_id>/save-program-workout', methods=['POST'])
@auth.login_required
def save_program_workout(context=None, workout_id=None):
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)
    
    workout = get_cache_value('current_workout')
    if not workout or workout['id'] != workout_id:
        abort(404)

    current_program_workouts = get_cache_value('current_program_workouts')

    for idx, wk in enumerate(current_program_workouts):
        if wk['id'] == workout_id:
            current_program_workouts[idx] = workout  # replace the workout in the cached list of program workouts with the newly saved workout
            set_cache_value('current_program_workouts', current_program_workouts)  # update the cache with the modified list of program workouts
            break
    response = make_response()
    response.headers['HX-Trigger'] = json.dumps({
        "eventListChanged": { "target": "body" },
            "showMessage": { 
            "target": "body",
            "value": "workout saved." }
        })     
    return response

    delete_from_cache('workout_editor_context') # clear the workout editor context from the cache since we are done editing the workout within the program context
    return redirect(url_for('program.builder'))

@bp.route('/builder/<workout_id>/save_copy', methods=['POST'])
@auth.login_required
def save_workout_copy(context=None, workout_id=None):
    member_id =get_member_id_from_user_context(context)
    if not member_id:
        abort(401)

    workout = get_cache_value('current_workout')
    if not workout or workout['id'] != workout_id:
        abort(404)

    workout_definition = MemberWorkoutDefinitionEntity()
    # when we copy a workout that is part of a program,
    # we don't want the copy to also be part of that program,
    # so we clear the member_program_id field
    workout['member_program_id'] = None

    # this is where we save the newly created workout
    logger.info('Saving workout copy')
    es = EntityStore()
    workout['id'] = str(uuid.uuid4())
    new_name = (request.headers.get('HX-Prompt') or request.form.get('name') or '').strip()
    if not new_name:
        abort(400)
    workout['name'] = new_name
    workout['created_by'] = member_id
    workout['created_ts'] = datetime.now().isoformat()
    workout_definition.initialize(workout)
    es.upsert_item(workout_definition)

    delete_from_cache('current_workout')

    response = make_response(workouts_listing2(context))
    response.headers['HX-Trigger'] = json.dumps({
        "eventListChanged": { "target": "body" },
            "showMessage": { 
            "target": "body",
            "value": "copy of workout saved." }
        })
    return response


########################################
# displays the exercise library within the workout builder

@bp.route('/builder/exercises', methods=['GET', 'POST'])
@auth.login_required
def exercise_listing(context=None):
    workout_id = request.args.get('workout_id', None)
    target = request.args.get('target', None)
    div_id = target
    entity_name = "ExerciseTable"
    page = int(request.args.get('page', 1))
    page_size = 100
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)
    view = get_entity_view_from_request(
        entity_name, member_id=member_id, legacy_cache_key=f'view_preference_{member_id}'
    )
 
    
    fields_to_display = listing_fields(ExerciseEntity.list_presentation)
    filter_terms = get_filter_terms_from_request(entity_name)
    entities = get_entities(entity_name, fields_to_display, filter_terms, member_id=member_id)
    
    total_pages = (len(entities) + page_size - 1) // page_size
    start = (page - 1) * page_size
    end = start + page_size
    current = entities[start:end]

    if view == 'card':
        current = build_card_views(current, ExerciseEntity.card_presentation)

    if not entity_name:
        return "No entity name provided", 404
    entity_type = get_entity_obj_from_entity_name(entity_name)
    if request.headers.get('HX-Target') in ['results-area']:
        template_file_name = 'entity_results_partial.html'
    else:
        template_file_name = 'entity_list_component.html'

    return hx_render_template(template_file_name,
                              fields_to_display=fields_to_display,
                              title="Exercises Library",                              
                              main_content_container='xyz',
                              entities=current,
                              entity_name=entity_name,
                              entity_display_name=entity_type.get_display_name(),
                              filter_terms=filter_terms,
                              args=request.args,
                              page=page,
                              view=view,
                              total_pages=total_pages,
                              entities_listing_route=f'/workouts/builder/exercises?entity_table={entity_name}&target={target}&workout_id={workout_id}',
                              entity_view_route=f'/exercises/view?entity_table={entity_name}',
                              entity_action_route=f'/workouts/builder/{workout_id}/add?entity_table={entity_name}',
                              entity_action_route_method='post',
                              entity_action_route_target="canvas",                              
                              entity_action_icon='bi-plus',
                              entity_action_label='Add Exercise',
                              results_target_container=target if target else 'results-area',
                              context=context,
                              entity_card_view_html='entity_card_view.html',
                              card_actions=[{
                                  'id': 'add_to_workout',
                                  'enabled': True,
                                  'url': f'/workouts/builder/{workout_id}/add?entity_table={entity_name}',
                                  'method': 'post',
                                  'target': 'canvas',
                                  'icon': 'bi-plus',
                                  'label': 'Add Exercise',
                              }]
                              )      

########################################
# displays the workouts library within the workout builder

@bp.route('/workouts-listing-modal', methods=['GET'])
@auth.login_required
def workouts_listing_modal(context=None):
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)

    clear_selected_workout_keys(member_id)

    page = int(request.args.get('page', 1))
    page_size = 100
    target = request.args.get('target')
    view = get_entity_view_from_request(WORKOUT_ENTITY_NAME)
    fields_to_display = listing_fields(MemberWorkoutDefinitionEntity.list_presentation)
    filter_terms = get_filter_terms_from_request(WORKOUT_ENTITY_NAME)
    entities = get_entities(WORKOUT_ENTITY_NAME, fields_to_display, filter_terms, member_id=member_id)
    entities = filter_entities_by_member_role(member_id, entities)

    # context, entity_name, page, target, view, fields_to_display, filter_terms, entities, allow_multi_select=True, selected_entity_keys=[], modal_mode=True,
    
    return workouts_listing_base(
        context,
        WORKOUT_ENTITY_NAME,
        page,
        target,
        view,
        fields_to_display,
        filter_terms,
        entities,
        allow_multi_select=True,
        selected_entity_keys=[],
        modal_mode=True,
    )


from common.entities_getter import get_entity


@bp.route("/viewer/workout/<workout_id>/set_section/<section_name>", methods=["POST"])
@auth.login_required
def set_last_section(context=None, workout_id=None, section_name=None):
    # guard: make sure section_name is valid for this workout_id…
    logger.debug(f"Setting last section for workout {workout_id} to {section_name}")
    set_last_section_cache(get_member_id_from_user_context(context), workout_id, section_name)
    return ("", 204)

@bp.route("/viewer/workout/<workout_id>/set_last_exercise_index/<section_name>", methods=["POST"])
@bp.route("/viewer/workout/<workout_id>/set_last_exercise_index/<section_name>/<int:exercise_index>", methods=["POST"])
@auth.login_required
def set_last_exercise_index(context=None, workout_id=None, section_name=None, exercise_index=None):
    if exercise_index is None:
        exercise_index_raw = request.form.get('exercise_index', None)
        try:
            exercise_index = int(exercise_index_raw) if exercise_index_raw is not None else 0
        except (TypeError, ValueError):
            exercise_index = 0
    set_last_exercise_index_cache(get_member_id_from_user_context(context), workout_id, section_name, exercise_index)
    return ("", 204)

@bp.route("/viewer/exercise/<exercise_id>/details")
@auth.login_required
def exercise_details(context=None, exercise_id=None):
    exercise = get_entity("ExerciseTable", exercise_id)
    allow_popups = request.args.get("allow_popups", default='false')
    modal_mode = request.args.get("modal_mode", default='false').lower() == 'true'
    return show_exercise_viewer(exercise, context, show_dismiss_btn=allow_popups.lower() == 'true')


@bp.route("/viewer/exercise/<exercise_id>/feedback", methods=["POST"])
@auth.login_required
def exercise_feedback(context=None, exercise_id=None):
    workout_id = request.args.get("workout_id", None)
    exercise = get_entity("ExerciseTable", exercise_id)
    if not exercise:
        abort(404)
    data = request.get_json(silent=True) or {}
    adjust = request.form.get("adjust")
    # adjust = data.get("adjust")
    # TODO: record feedback (e.g. save to DB, adjust next workout)
    current_app.logger.info(f"Feedback for {exercise_id}: {adjust!r}")

    current_workout_state = get_active_workout_state()
    current_app.logger.info(f"Current workout state: {current_workout_state}")

    adjustments = current_workout_state.get('adjustments', {})
    exercise_adjustment = adjustments.get(exercise_id, 0)
    if adjust == 'up':
        exercise_adjustment += 5
    elif adjust == 'down':
        exercise_adjustment -= 5
    adjustments[exercise_id] = exercise_adjustment
    current_workout_state['adjustments'] = adjustments
    update_active_workout_state(current_workout_state)

    adjust_str = format_exercise_adjustment(exercise_adjustment)

    return f'<p id="adjust-{exercise_id}-{workout_id}" hx-swap-oob="true" style="text-align: right;">{adjust_str}</p>'

# this route is used to display the details of workouts that have been completed
# it is used in the workout history page, and it displays the details of a workout, including date & time of the workout, 
# the exercises performed, and the parameters used for each exercise
@bp.route('/view_workout_detail')
@auth.login_required
def view_workout_detail(context):
    es = EntityStore()
    workout_key_str = request.args.get("workout_key", None)
    workout_key = eval(workout_key_str) if workout_key_str else None
    workout = es.get_item_by_composite_key(workout_key)
    wrkout_exercises = get_exercises_from_workout(workout)
    exercises = { ex.get('id', None): ex for ex in wrkout_exercises }

    # parse ISO timestamp → datetime for nicer formatting
    workout['Timestamp'] = datetime.fromisoformat(workout['Timestamp'])
    # {{ workout.Timestamp.strftime('%A, %B %d, %Y at %-I:%M %p') }}
    return render_template(
        'workouts/workout_detail.html',
        workout=workout,
        exercises=exercises
    )

def format_exercise_adjustment(exercise_adjustment=None):
    adjust_str = ''
    try:
        if exercise_adjustment is None:
            return ''
        # if int(exercise_adjustment) > 0:
        #     adjust_str = f'next workout: +{exercise_adjustment}'
        # elif int(exercise_adjustment) < 0:
        #     adjust_str = f'next workout: - {abs(exercise_adjustment)}'
        # else:
        #     adjust_str = ''
    except Exception as e:
        adjust_str = ''
    return adjust_str

bp.add_app_template_filter(format_exercise_adjustment, name='format_adjustment')


@bp.route("/viewer/exercise/save_params", methods=["POST"])
@auth.login_required
def save_exercise_parameters(context=None):
    """Save updated exercise parameters for the current workout"""
    exercise_id = request.args.get("exercise_id", None)
    workout_id = request.args.get("workout_id", None)
    workout_instance_key = request.args.get("workout_instance_key", None)
    if not exercise_id:
        abort(400, "exercise_id is required")
    if not workout_id:
        abort(400, "workout_id is required")
    
    # Get the exercise details
    exercise = get_entity("ExerciseTable", exercise_id)
    if not exercise:
        abort(404)
    
    es = EntityStore()
    # Get the workout details to find the exercise parameters
    workout_instance = es.get_item_by_composite_key(workout_instance_key)
    if not workout_instance :
        abort(404)
    
    # Find the exercise item in the workout to get original parameters
    item = None
    for section in workout_instance.get(WORKOUT_SECTIONS, []):
        for ex_item in section.get("exercises", []):
            if ex_item.get("id") == exercise_id:
                item = ex_item
                break
        if item:
            break
    
    if not item:
        abort(404, "Exercise not found in workout")
    
    # Get form data for new parameters
    new_parameters = {}
    if request.form.get("sets"):
        new_parameters["sets"] = int(request.form.get("sets"))
    if request.form.get("reps"):
        new_parameters["reps"] = int(request.form.get("reps"))
    if request.form.get("weight"):
        new_parameters["weight"] = float(request.form.get("weight"))
    if request.form.get("weight_unit"):
        new_parameters["weight_unit"] = request.form.get("weight_unit")
    if request.form.get("time"):
        new_parameters["time"] = int(request.form.get("time"))
    
    current_app.logger.info(f"Saving exercise parameters for {exercise_id}: {new_parameters}")
    
    # Update workout state with new parameters
    current_workout_state = get_active_workout_state()
    if not current_workout_state:
        current_workout_state = {}
    
    exercise_parameters = current_workout_state.get('exercise_parameters', {})
    exercise_parameters[exercise_id] = new_parameters
    current_workout_state['exercise_parameters'] = exercise_parameters
    update_active_workout_state(current_workout_state)
    
    # Return updated parameter display HTML
    return render_template("workouts/_exercise_parameters_display.html",
                           exercise_id=exercise_id,
                           workout_id=workout_id,
                           workout_instance_key=workout_instance_key,
                           item=item,
                           current_parameters=new_parameters)


@bp.route("/viewer/exercise/save_future_params", methods=["POST"])
@auth.login_required
def save_future_exercise_parameters(context=None):
    """Save updated default parameters for future workouts with this exercise"""
    exercise_id = request.args.get("exercise_id", None)
    workout_id = request.args.get("workout_id", None)
    workout_instance_key = request.args.get("workout_instance_key", None)

    if not exercise_id:
        abort(400, "exercise_id is required")
    if not workout_id:
        abort(400, "workout_id is required")
    
    # Get the exercise details
    exercise = get_entity("ExerciseTable", exercise_id) 
    if not exercise:
        abort(404)

    es = EntityStore()
    # Get the workout details to find the exercise parameters
    workout_instance = es.get_item_by_composite_key(workout_instance_key)
    if not workout_instance :
        abort(404)

    # Find the exercise item in the workout to get original parameters
    item = None
    for section in workout_instance.get(WORKOUT_SECTIONS, []):
        for ex_item in section.get("exercises", []):
            if ex_item.get("id") == exercise_id:
                item = ex_item
                break
        if item:
            break
    
    if not item:
        abort(404, "Exercise not found in workout")


    
    # Get form data for new default parameters
    new_parameters = {}
    if request.form.get("sets"):
        new_parameters["sets"] = int(request.form.get("sets"))
    if request.form.get("reps"):
        new_parameters["reps"] = int(request.form.get("reps"))
    if request.form.get("weight"):
        new_parameters["weight"] = float(request.form.get("weight"))
    if request.form.get("weight_unit"):
        new_parameters["weight_unit"] = request.form.get("weight_unit")
    if request.form.get("time"):
        new_parameters["time"] = int(request.form.get("time"))
    
    current_app.logger.info(f"Saving future exercise parameters for {exercise_id}: {new_parameters}")
    
    # Update workout state with new parameters
    current_workout_state = get_active_workout_state()
    if not current_workout_state:
        current_workout_state = {}
    adjustments = current_workout_state.get('adjustments', {})
    adjustments[exercise_id] = new_parameters
    current_workout_state['adjustments'] = adjustments
    update_active_workout_state(current_workout_state)


    return render_template("workouts/_exercise_parameters_nexttime_display.html",
                           exercise_id=exercise_id,
                           workout_id=workout_id,
                           workout_instance_key=workout_instance_key,
                           item=item,
                           current_parameters=new_parameters)


@bp.route("/viewer/exercise/alternatives/<section_name>/<int:slot_index>")
@auth.login_required
def show_exercise_alternatives(context=None, section_name=None, slot_index=None):
    """Show a modal listing the alternative exercises available for a workout slot."""
    workout_instance_key = request.args.get("workout_instance_key", None)
    if not workout_instance_key:
        abort(400, "workout_instance_key is required")

    es = EntityStore()
    workout_instance = es.get_item_by_composite_key(literal_eval(workout_instance_key))
    if not workout_instance:
        abort(404, "Workout instance not found")

    item = find_slot(workout_instance, section_name, slot_index)
    if not item:
        abort(404, "Exercise slot not found")

    return render_active_alternatives(item, workout_instance_key, section_name, slot_index)


def render_active_alternatives(item, workout_instance_key, section_name, slot_index):
    current_exercise = get_entity("ExerciseTable", item.get("id"))
    alternative_exercises = []
    for alt in item.get("alternatives", []):
        alt_exercise = get_entity("ExerciseTable", alt.get("id"))
        if alt_exercise:
            alternative_exercises.append(alt_exercise)

    return render_template("workouts/_exercise_alternatives_modal.html",
                           current_exercise=current_exercise,
                           alternative_exercises=alternative_exercises,
                           workout_instance_key=workout_instance_key,
                           section_name=section_name,
                           slot_index=slot_index)


def get_active_alternative_slot(workout_instance_key, section_name, slot_index):
    if not workout_instance_key:
        abort(400, "workout_instance_key is required")
    try:
        key = literal_eval(workout_instance_key)
    except (ValueError, SyntaxError):
        abort(400, "Invalid workout instance key")
    if not isinstance(key, (list, tuple)) or len(key) != 3 or key[2] != MemberWorkoutInstanceEntity.table_name:
        abort(400, "Invalid workout instance key")
    es = EntityStore()
    workout_instance = es.get_item_by_composite_key(key)
    if not workout_instance:
        abort(404, "Workout instance not found")
    item = find_slot(workout_instance, section_name, slot_index)
    if not item:
        abort(404, "Exercise slot not found")
    return es, workout_instance, item




@bp.route("/viewer/exercise/intensity/<exercise_id>/<section_name>")
@auth.login_required
def choose_exercise_intensity(context=None, exercise_id=None, section_name=None):
    workout_instance_key = request.args.get("workout_instance_key")
    if not workout_instance_key:
        abort(400, "workout_instance_key is required")
    member_id = member_id_from_workout_instance_key(literal_eval(workout_instance_key))
    scale = get_member_intensity_scale(get_member_id_from_user_context(context))
    exercise = get_entity("ExerciseTable", exercise_id)
    current = get_exercise_intensities(member_id).get(exercise_id, {}).get('intensity')

    return render_template("workouts/_exercise_intensity_modal.html",
                           workout_instance_key=workout_instance_key,
                           exercise_id=exercise_id,
                           exercise_name=exercise.get('name') if exercise else '',
                           section_name=section_name,
                           scale=scale,
                           options=intensity_options(scale),
                           current_rpe=normalize_rpe(current))


@bp.route("/viewer/exercise/intensity", methods=["POST"])
@auth.login_required
def save_exercise_intensity(context=None):
    """Record (or clear, when rpe is blank) the member's intensity for an exercise of the active workout."""
    exercise_id = request.form.get("exercise_id")
    workout_instance_key = request.form.get("workout_instance_key")
    if not exercise_id or not workout_instance_key:
        abort(400, "exercise_id and workout_instance_key are required")
    if not get_active_workout_state():
        abort(400, "No active workout")

    rpe_raw = request.form.get("rpe", "")
    rpe = normalize_rpe(rpe_raw)
    if rpe_raw.strip() and rpe is None:
        abort(400, "rpe must be between 5 and 10")

    member_id = member_id_from_workout_instance_key(literal_eval(workout_instance_key))
    if rpe is None:
        remove_exercise_intensity(member_id, exercise_id)
    else:
        set_exercise_intensity(member_id, exercise_id, rpe)

    response = make_response('')
    response.headers['HX-Trigger'] = json.dumps({
        "workoutChanged": {"target": "body"},
        "closeModal": {"target": "body"}
    })
    return response

@bp.route("/viewer/exercise/add-choice/<section_name>/<int:slot_index>")
@auth.login_required
def choose_active_exercise_addition(context=None, section_name=None, slot_index=None):
    workout_instance_key = request.args.get("workout_instance_key")
    get_active_alternative_slot(workout_instance_key, section_name, slot_index)
    return render_template("workouts/_exercise_add_choice_modal.html",
                           workout_instance_key=workout_instance_key,
                           section_name=section_name, slot_index=slot_index)


@bp.route("/viewer/exercise/alternatives/<section_name>/<int:slot_index>/add", methods=["POST"])
@auth.login_required
def add_active_alternatives(context=None, section_name=None, slot_index=None):
    workout_instance_key = request.args.get("workout_instance_key") or request.form.get("workout_instance_key")
    es, workout_instance, item = get_active_alternative_slot(workout_instance_key, section_name, slot_index)

    selected_keys = list(dict.fromkeys(key for key in request.form.getlist('selected_entity_keys') if key))
    if not selected_keys:
        response = make_response('', 204)
        response.headers['HX-Trigger'] = json.dumps({
            "showMessage": {"target": "body", "value": "No exercises selected."}
        })
        return response

    selected_exercises = []
    for key in selected_keys:
        try:
            composite_key = literal_eval(key)
        except (ValueError, SyntaxError):
            abort(400, "Invalid exercise key")
        if not isinstance(composite_key, (list, tuple)) or len(composite_key) != 3 or composite_key[2] != ExerciseEntity.table_name:
            abort(400, "Invalid exercise key")
        exercise = es.get_item_by_composite_key(composite_key)
        if not exercise:
            abort(404, "Selected exercise not found")
        selected_exercises.append(exercise)

    alternatives = item.setdefault('alternatives', [])
    existing_ids = {item.get('id')} | {alt.get('id') for alt in alternatives}
    for exercise in selected_exercises:
        if exercise['id'] not in existing_ids:
            alternatives.append({'id': exercise['id'], 'parameters': get_initial_params_for_exercise()})
            existing_ids.add(exercise['id'])
    es.upsert_item(workout_instance)
    current_workout_state = get_active_workout_state() or {}
    record_alternative_changes(current_workout_state, section_name, slot_index, item)
    update_active_workout_state(current_workout_state)
    clear_selected_entity_keys(get_member_id_from_user_context(context))

    response = make_response(render_active_alternatives(item, workout_instance_key, section_name, slot_index))
    response.headers['HX-Trigger'] = json.dumps({"workoutChanged": {"target": "body"}})
    return response


@bp.route("/viewer/exercise/alternatives/<section_name>/<int:slot_index>/remove", methods=["POST"])
@auth.login_required
def remove_active_alternative(context=None, section_name=None, slot_index=None):
    workout_instance_key = request.form.get("workout_instance_key")
    alternative_id = request.form.get("alternative_exercise_id")
    if not workout_instance_key or not alternative_id:
        abort(400, "workout_instance_key and alternative_exercise_id are required")

    es, workout_instance, item = get_active_alternative_slot(workout_instance_key, section_name, slot_index)

    alternatives = item.get('alternatives', [])
    index = next((i for i, alt in enumerate(alternatives) if alt.get('id') == alternative_id), None)
    if index is None:
        abort(404, "Alternative exercise not found in this slot")
    alternatives.pop(index)
    es.upsert_item(workout_instance)
    current_workout_state = get_active_workout_state() or {}
    record_alternative_changes(current_workout_state, section_name, slot_index, item)
    update_active_workout_state(current_workout_state)

    response = make_response(render_active_alternatives(item, workout_instance_key, section_name, slot_index))
    response.headers['HX-Trigger'] = json.dumps({"workoutChanged": {"target": "body"}})
    return response


@bp.route("/viewer/exercise/alternatives/<section_name>/<int:slot_index>/swap", methods=["POST"])
@auth.login_required
def swap_exercise_alternative(context=None, section_name=None, slot_index=None):
    """Swap the chosen alternative into the given workout slot for the active instance."""
    workout_instance_key = request.form.get("workout_instance_key", None)
    alternative_exercise_id = request.form.get("alternative_exercise_id", None)
    if not workout_instance_key or not alternative_exercise_id:
        abort(400, "workout_instance_key and alternative_exercise_id are required")

    es = EntityStore()
    workout_instance = es.get_item_by_composite_key(literal_eval(workout_instance_key))
    if not workout_instance:
        abort(404, "Workout instance not found")

    item = find_slot(workout_instance, section_name, slot_index)
    if not item:
        abort(404, "Exercise slot not found")

    swap_info = perform_exercise_swap(item, alternative_exercise_id)
    if not swap_info:
        abort(404, "Alternative exercise not found in this slot")

    es.upsert_item(workout_instance)

    current_workout_state = get_active_workout_state() or {}
    record_exercise_swap(current_workout_state, section_name, slot_index, swap_info)
    if any(change['section_name'] == section_name and change['slot_index'] == slot_index
           for change in current_workout_state.get('alternative_changes', [])):
        record_alternative_changes(current_workout_state, section_name, slot_index, item)
    update_active_workout_state(current_workout_state)

    response = make_response('')
    response.headers['HX-Trigger'] = json.dumps({
        "exerciseSwapped": {"target": "body"},
        "closeModal": {"target": "body"}
    })
    return response


@bp.route("/viewer/exercise/active/remove", methods=["POST"])
@auth.login_required
def remove_active_exercise(context=None):
    """Remove an exercise from the active workout instance (on-the-fly editing)."""
    workout_instance_key = request.form.get("workout_instance_key", None)
    section_name = request.form.get("section_name", None)
    slot_index_raw = request.form.get("slot_index", None)
    if not workout_instance_key or section_name is None or slot_index_raw is None:
        abort(400, "workout_instance_key, section_name and slot_index are required")
    slot_index = int(slot_index_raw)

    es = EntityStore()
    workout_instance = es.get_item_by_composite_key(literal_eval(workout_instance_key))
    if not workout_instance:
        abort(404, "Workout instance not found")

    section = get_workout_section(workout_instance, section_name)
    if not section or slot_index >= len(section.get('exercises', [])):
        abort(404, "Exercise slot not found")

    removed_item = section['exercises'].pop(slot_index)
    es.upsert_item(workout_instance)

    current_workout_state = get_active_workout_state() or {}
    record_exercise_removal(current_workout_state, removed_item.get('id'))
    shift_alternative_changes(current_workout_state, section_name, slot_index, inserted=False)
    update_active_workout_state(current_workout_state)

    response = make_response('')
    response.headers['HX-Trigger'] = json.dumps({
        "workoutChanged": {"target": "body"}
    })
    return response


@bp.route("/viewer/exercise/active/add", methods=["POST"])
@auth.login_required
def add_active_exercises(context=None):
    """Add one or more exercises to the active workout instance, right after a given slot (on-the-fly editing)."""
    workout_instance_key = request.args.get("workout_instance_key") or request.form.get("workout_instance_key")
    section_name = request.args.get("section_name") or request.form.get("section_name")
    slot_index_raw = request.args.get("slot_index") or request.form.get("slot_index")
    if not workout_instance_key or section_name is None or slot_index_raw is None:
        abort(400, "workout_instance_key, section_name and slot_index are required")
    slot_index = int(slot_index_raw)

    es = EntityStore()
    workout_instance = es.get_item_by_composite_key(literal_eval(workout_instance_key))
    if not workout_instance:
        abort(404, "Workout instance not found")

    section = get_workout_section(workout_instance, section_name)
    if not section:
        abort(404, "Section not found")

    selected_keys = request.form.getlist('selected_entity_keys')
    selected_keys = list(dict.fromkeys([key for key in selected_keys if key]))

    if not selected_keys:
        response = make_response('')
        response.headers['HX-Trigger'] = json.dumps({
            "showMessage": {"target": "body", "value": "No exercises selected."}
        })
        return response

    exercises_list = section['exercises']
    insert_pos = min(slot_index + 1, len(exercises_list))
    anchor_id = exercises_list[slot_index].get('id') if 0 <= slot_index < len(exercises_list) else None

    current_workout_state = get_active_workout_state() or {}
    added_count = 0
    for composite_key_str in selected_keys:
        try:
            composite_key = literal_eval(composite_key_str)
        except (ValueError, SyntaxError):
            continue

        ex = es.get_item_by_composite_key(composite_key)
        if not ex:
            continue

        new_item = {'id': ex['id'], 'parameters': get_initial_params_for_exercise(), 'alternatives': []}
        exercises_list.insert(insert_pos, new_item)
        shift_alternative_changes(current_workout_state, section_name, insert_pos - 1, inserted=True)
        record_exercise_addition(current_workout_state, section_name, anchor_id, new_item['id'], new_item['parameters'])
        anchor_id = new_item['id']
        insert_pos += 1
        added_count += 1

    es.upsert_item(workout_instance)
    update_active_workout_state(current_workout_state)

    response = make_response('')
    response.headers['HX-Trigger'] = json.dumps({
        "workoutChanged": {"target": "body"},
        "closeModal": {"target": "body"},
        "showMessage": {"target": "body", "value": f"Added {added_count} exercise(s)."}
    })
    return response


@bp.route("/get-editor-for-parameter/<workout_id>/<exercise_id>/<param>")
def get_edit_form(workout_id, exercise_id, param, context=None):
    orig_param_value = request.args.get("value", "")
    unit_param_value = request.args.get("unit-param-value", "")
    active_workout = request.args.get("active_workout", "false").lower() == "true"
    purpose_of_parameter_edit = request.args.get('purpose_of_parameter_edit', None)
    component_id = f"param-{workout_id}-{exercise_id}-{param}"
    # this is where we would look at the exercise definition to determine the type of the parameter and return the appropriate editor. 
    # which for now is just return a text input for all parameters.
    # the types of editors we want to support include:
    # - numeric input for parameters like "R", "S", and "F", when "Fu" is kg or lbs.  
    # - if Fu is "bands", then F 
    #   becomes a dropdown with options like "light (yellow)", "medium (green)", "heavy (black)". 
    #   So we would need to look at the current values of the parameter unit to determine the type of editor to return.
    # - dropdown for parameters for standard units,
    #   e.g Fu force units - [kg, lbs], or for Tu time units - (sec, min, hour), Du distance units - (meters, yards, miles) and Pu - pace units (rate, tempo)
    # - text input 
    # 
    # seems like the exercise object would hold the relationship between parameter units and the domain of values for that parameter
    # e.g. if Fu is kg or lb, then F would be numeric, perhaps with a certain range of valid values. If Fu is bands, then F would be a dropdown 
    # with options like light, medium, heavy. So we would need to look at the current value of Fu to determine the type of editor to return for F.
    # so the logic would be:
    # 1) get the current value of the parameter that we want to edit (which is passed in as a query parameter for now, but could also be looked up from the workout definition or workout instance)
    # 2) determine the type of the parameter (numeric, dropdown, text) based on the current value and the exercise definition
    # 3) return the appropriate editor for that parameter type, with the current value pre-filled in the editor.
    #
    # I think we need 2 functions to determine the range of values for a parameter (both funcs would take the exercise definition as input):
    # 1) a function that accepts a unit parameter, Fu, Tu, Du, or Pu, and returns the range of values for that unit, e.g Fu is ["kg", "lbs"], Tu is ["sec", "min", "hour"], Du is ["meters", "yards", "miles"], Pu is ["rate", "tempo"]
    # 2) a funtion that accepts the parameter we want to edit, e.g. F, T, D, or P, and the current value of the unit parameter, e.g. Fu, Tu, Du, or Pu, and 
    # returns the appropriate editor type and range of values for that parameter.
    # so the editor for a F parameter would be numeric if Fu is kg or lbs, but would be a dropdown with options light, medium, heavy if Fu is bands.
    #

    if param in ['Fu', 'Tu', 'Du', 'Pu']:
        editor_info = get_editor_type_for_unit_parameter(param, None)
    else:
        editor_info = get_editor_type_for_value_parameter(param, unit_param_value, None)

    if editor_info['type'] == 'choice':
        options_html = "".join([f'<option value="{opt}" {"selected" if opt == orig_param_value else ""}>{opt}</option>' for opt in editor_info['options']])
        return f"""
            <form id="{component_id}" 
                hx-put="/workouts/update-workout-param-value/{workout_id}/{exercise_id}/{param}?purpose_of_parameter_edit={purpose_of_parameter_edit}" 
                hx-target="#{component_id}" 
                hx-swap="outerHTML" 
                class="d-inline-block flex-shrink-0"
                hx-trigger="change, focusout">
                <input type="hidden" name="orig_param_value" value="{orig_param_value}">
                <input type="hidden" name="active_workout" value="{active_workout}">
                <input type="hidden" name="unit_param_value" value="{unit_param_value}">
                <select
                    name="new-param-value"
                    class="form-select form-select-sm"
                    size="3"
                    style="width: 7rem; min-width: 7rem; color: #212529; background-color: #fff; flex: 0 0 auto;"
                    autofocus >
                    {options_html}
                </select>                
            </form>
        """
    else:
        input_type = "number" if editor_info['type'] == 'numeric' else "text"
        return f"""
                <!-- The editable form (returned by server) -->
                <form id="{component_id}" 
                    hx-put="/workouts/update-workout-param-value/{workout_id}/{exercise_id}/{param}?purpose_of_parameter_edit={purpose_of_parameter_edit}" 
                    hx-target="#{component_id}" 
                    hx-swap="outerHTML" 
                    hx-trigger="focusout">
                    <input type="hidden" name="orig_param_value" value="{orig_param_value}">
                    <input type="hidden" name="active_workout" value="{active_workout}">
                    <input type="hidden" name="unit_param_value" value="{unit_param_value}">                
                    <input type="{input_type}" 
                        name="new-param-value" 
                        value="{orig_param_value}" 
                        style="width: 6ch; max-width: 8ch;"
                        onfocus="this.select()"
                        onkeydown="if (event.key === 'Enter') {{ event.preventDefault(); this.blur(); }}"
                        autofocus>
                </form>
                """

def get_initial_editable_text2(workout_id, exercise_id, param, param_value, active_workout="false", purpose_of_parameter_edit=None):
    # This function would typically fetch the current text from a database based on the item_id
    component_id = f"param-{workout_id}-{exercise_id}-{param}"
    unit_param_component_id = f"param-{workout_id}-{exercise_id}-{param}u"
    is_a_unit_param = True if len(param) == 2 and param[1] == 'u' else False

    if is_a_unit_param:
        unit_param_htmx = 'name="unit-param-value"'
    else:
        unit_param_htmx = f"""
        hx-vals='js:{{ "unit-param-value": document.getElementById("{unit_param_component_id}")?.textContent.trim() || "" }}' 
        name="{param}"
        """

    new_html =  f"""
                <div id="{component_id}"
                  class="d-flex align-items-baseline"
                  hx-get="/workouts/get-editor-for-parameter/{workout_id}/{exercise_id}/{param}?value={param_value}&active_workout={active_workout}&purpose_of_parameter_edit={purpose_of_parameter_edit}"
                  {unit_param_htmx}
                  hx-target="#{component_id}" 
                  hx-trigger="click"
                  hx-swap="outerHTML">
                  { param_value }
                  <i class="bi bi-pencil-square text-muted ms-1" style="font-size: 0.75rem; margin-left:0px;" title="Click to edit"
                    aria-hidden="true"></i>
                </div>           
           """

    # old_html = f"""
    #   <div id="{component_id}"
    #    class="d-flex align-items-baseline"
	#    hx-get="/workouts/get-editor-for-parameter/{workout_id}/{exercise_id}/{param}?value={param_value}"
	#    hx-target="#{component_id}"
	#    hx-trigger="click"
	#    hx-swap="outerHTML">
	#    { param_value }
    #    <i class="bi bi-pencil-square text-muted ms-1" style="font-size: 0.75rem; margin-left:0px;" title="Click to edit"
    #           aria-hidden="true"></i>
	#   </div>
    # """   

    return new_html

@bp.route('/history', methods=['GET','POST'])
@auth.login_required
def workouts_history_listing(context=None):
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)
    page = int(request.args.get('page', 1))
    filter_terms = get_filter_terms_from_request(WORKOUT_INSTANCE_ENTITY_NAME)
    return workouts_history_listing2(context, page, filter_terms)

def get_sort_key_fn_for_entity(entity_name):
    if entity_name == "MemberWorkoutInstanceTable":
        return lambda x: x.get('started_ts', '')
    else:
        return None
def workouts_history_listing2(context=None, page=1, filter_terms=None):
    entity_name = MemberWorkoutInstanceEntity().get_table_name()
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)

    if filter_terms is None:
        filter_terms = get_filter_terms_from_request(entity_name)

    target = request.args.get('target', None)
    view = get_entity_view_from_request(entity_name)
    
    fields_to_display = listing_fields(MemberWorkoutInstanceEntity.list_presentation)
    sort_key_fn=get_sort_key_fn_for_entity(entity_name)
    entities = get_entities(entity_name, fields_to_display, filter_terms, partition_key=member_id, sort_key_fn=sort_key_fn, sort_ascending=False, member_id=member_id)

    entities = filter_entities_by_member_role(member_id, entities)

    return workouts_history_listing_base(context, entity_name, page, target, view, fields_to_display, filter_terms, entities)

def workouts_history_listing_base(context, entity_name, page, target, view, fields_to_display, filter_terms, entities):
    page_size = 100
    total_pages = (len(entities) + page_size - 1) // page_size
    start = (page - 1) * page_size
    end = start + page_size
    current = entities[start:end]
    if view == 'card':
        current = build_card_views(current, MemberWorkoutInstanceEntity.card_presentation)

    if request.headers.get('HX-Target') == 'results-area':
        template_file_name = 'entity_results_partial.html'
    else:
        template_file_name = 'entity_list_component.html'

    # Set results_target_container based on target parameter
    results_target_container = target if target else 'results-area'
    target = target if target else 'results-area'
    edit_route = f'/workouts/edit?entity_table={entity_name}'
    # displays workouts at the top level
    return hx_render_template(
        template_file_name,
        entity_name=entity_name,
        title="Workout History",
        main_content_container="entities-container",        
        fields_to_display=fields_to_display,
        entities=current,
        filter_terms=filter_terms,
        args=request.args,
        page=page,
        view=view,
        total_pages=total_pages,
        entity_add_route=f"",
        entities_listing_route=f'/workouts/history?target={target}',
        entity_view_route=f"{url_for('home.completed_workout_details_modal')}?x=y",
        entity_action_route=edit_route,
        entity_action_icon='bi-pencil-square',  
        entity_action_label='Edit Workout',
        favorite_toggle_route='/favorites/toggle',
        results_target_container=results_target_container,
        entity_card_view_html='entity_card_view.html',
        card_actions=[{
            'id': 'edit', 'enabled': True,
            'url': edit_route,
            'method': 'get', 'target': 'entities-container',
            'icon': 'bi-pencil-square', 'label': 'Edit Workout', 'button_label': 'Edit',
        }],
        modal_mode=False,
        context=context)
                
                