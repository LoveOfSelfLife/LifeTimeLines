# Team Management Routes

from flask import json, jsonify, make_response, redirect, render_template, request, session, abort, url_for
from common.app_info import get_current_app_id

from common.blueprint import create_blueprint
from common.auth import auth
from common.card_presentation import build_card_views
from common.coach_team_entity import assign_coach_to_team, get_coachs_teams, remove_coach_from_team

from common.entities_getter import delete_entity, get_entities
from common.entity_store import EntityStore
from common.filter_funcs import get_entity_view_from_request, get_filter_terms_from_request
from common.list_presentation import listing_fields
from common.member_entity import get_member_id_from_user_context, get_members_list, is_member_an_admin
from common.roles_service import can_member_access_team, get_member_role, get_primary_team_id_for_context, is_member_coach
from common.member_invitation_entity import (create_invitation, extend_invitation, get_invitation_display_status,
                                             get_invite_by_id, get_team_invitations)
from common.team_entity import TeamEntity, get_team_by_id, get_teams_list, save_team
from common.template_renderer import hx_render_template

from datetime import datetime
from common.coach_team_entity import get_team_coaches, get_coachs_teams
from common.member_team_entity import get_team_members, get_members_teams
from common.member_team_entity import add_member_to_team
from common.member_team_entity import remove_member_from_team
from common.coach_team_entity import assign_coach_to_team
from common.coach_team_entity import remove_coach_from_team
from common.utils import generate_id
bp = create_blueprint('teams', __name__)

@bp.route('/', methods=['GET', 'POST'])
@auth.login_required
def teams_listing(context=None):
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)
    page = int(request.args.get('page', 1))
    filter_terms = get_filter_terms_from_request(TeamEntity.table_name)

    return teams_listing2(context, member_id, page=page, filter_terms=filter_terms)

def teams_listing2(context=None, member_id=None, page=1, filter_terms=None):
    entity_name = TeamEntity.table_name
    if not member_id:
        member_id = get_member_id_from_user_context(context)
        if not member_id:
            abort(401)
    if filter_terms is None:
        filter_terms = get_filter_terms_from_request(entity_name)
    view = get_entity_view_from_request(TeamEntity.table_name)
    fields_to_display = listing_fields(TeamEntity.list_presentation)
    entities = get_entities(TeamEntity.table_name, fields_to_display, filter_terms, partition_key=get_current_app_id(), member_id=member_id)
    entities = filter_teams_by_member_role(member_id, entities)
    target = request.args.get('target', None)
    page_size = 100  # Define the number of entities per page
    total_pages = (len(entities) + page_size - 1) // page_size
    start = (page - 1) * page_size
    end = start + page_size
    current = entities[start:end]
    if view == 'card':
        current = build_card_views(current, TeamEntity.card_presentation)

    if request.headers.get('HX-Target') == 'results-area':
        template_file_name = 'entity_results_partial.html'
    else:
        template_file_name = 'entity_list_component.html'

    # Set results_target_container based on target parameter
    results_target_container = target if target else 'results-area'
    entities_listing_route = f"{url_for('teams.teams_listing')}?entity_table={entity_name}&target={results_target_container}"

    entity_action_route = f'/teams/edit?entity_table={entity_name}'
    entity_action_icon='bi-pencil-square'
    entity_action_route_method = None
    entity_action_route_target = None
    entity_action_label='Edit Team'

    entity_add_route = f"{url_for('teams.create_team')}?x=1"


    template_data = dict(
        title="Teams Library",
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
        entity_view_route=f"{url_for('teams.view_team')}?entity_table={entity_name}",
        entity_action_route=entity_action_route,
        entity_action_route_method=entity_action_route_method,
        entity_action_route_target=entity_action_route_target,
        entity_action_icon=entity_action_icon,
        entity_action_label=entity_action_label,
        favorite_toggle_route='/favorites/toggle',
        results_target_container=results_target_container,
        entity_card_view_html='entity_card_view.html',
        card_actions=[
            {
                'id': 'edit', 'enabled': bool(entity_action_route),
                'url': entity_action_route, 'method': 'get', 'target': 'entities-container',
                'icon': 'bi-pencil-square', 'label': 'Edit Team', 'button_label': 'Edit',
            },
        ],
        context=context,
    )
    return hx_render_template(template_file_name, **template_data)

def filter_teams_by_member_role(member_id, entities):
    # If I'm a coach, then I should see teams that I am a coach for
    # If I'm an admin, then I should see all teams.
    if is_member_an_admin(member_id):
        # admins can see all entities, so no filtering needed
        return entities
    elif is_member_coach(member_id):
        coachs_teams = get_coachs_teams(member_id)
        coachs_team_ids = [t.get('team_id') for t in coachs_teams]
        teams_entities = [e for e in entities if e.get('entity', {}).get('id') in coachs_team_ids]
        return teams_entities
    else:
        # if the member is not a client, coach, or admin, then they should not see any entities.
        return []

@bp.route('/create', methods=['GET', 'POST'])
@auth.login_required
def create_team(context=None):
    """Create a new team"""
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)
    if request.method == 'POST':

        team_data = {
            'id': generate_id('team'),
            'name': request.form.get('name'),
            'location': request.form.get('location', ''),
            'description': request.form.get('description', ''),
            'created_date': datetime.now().isoformat(),
            'status': 'active'
        }
        
        try:
            save_team(team_data)
            assign_coach_to_team(member_id, team_data['id'])
            response = make_response(teams_listing2(context=context))
            response.headers['HX-Trigger'] = json.dumps({
                "showMessage": {"value": f"Team '{team_data['name']}' created successfully", "target": "body"}
            })
            return response
        except Exception as e:
            return hx_render_template('admin/create_team.html', 
                                      error=str(e), 
                                      form_data=request.form,
                                      context=context)
    
    return hx_render_template('admin/create_team.html', context=context)


@bp.route('/view')
@auth.login_required
def view_team(context=None):
    """Read-only team view (location, description, members, invitations)"""
    from common.entity_store import EntityStore

    team = EntityStore().get_item_by_composite_key(request.args.get('key'))
    if not team:
        return "Team not found", 404
    return _render_team_view(team, context)

def _render_team_view(team, context, message=None, invite_link=None):
    from common.member_entity import get_user_profile

    team_id = team.get_key_value()
    members = []
    for mt in get_team_members(team_id):
        profile = get_user_profile(mt['member_id'])
        if profile:
            member_info = dict(profile)
            member_info['joined_date'] = _format_date(mt.get('joined_date'))
            members.append(member_info)

    member_id = get_member_id_from_user_context(context)
    can_invite = bool(member_id) and (is_member_an_admin(member_id) or
                                      (is_member_coach(member_id) and can_member_access_team(member_id, team_id)))
    invitations = []
    for inv in get_team_invitations(team_id):
        inv['link'] = _invitation_link(inv['id'])
        inv['expires'] = _format_date(inv.get('expiration_ts'))
        invitations.append(inv)

    response = make_response(hx_render_template('team_view.html', team=team, members=members,
                                                invitations=invitations, can_invite=can_invite,
                                                team_id=team_id, context=context))
    if message:
        response.headers['HX-Trigger'] = json.dumps({"showMessage": {"value": message, "target": "body"}})
    if invite_link:
        response.headers['X-Invite-Link'] = invite_link
    return response


def _format_date(iso_ts):
    try:
        return datetime.fromisoformat(iso_ts).strftime('%b %d, %Y')
    except (TypeError, ValueError):
        return ''

def _invitation_link(invite_id):
    return f"{request.url_root.rstrip('/')}/i/{invite_id}"

def _require_team_inviter(context, team_id):
    member_id = get_member_id_from_user_context(context)
    if not member_id or not (is_member_an_admin(member_id) or
                             (is_member_coach(member_id) and can_member_access_team(member_id, team_id))):
        abort(403)
    return member_id

@bp.route('/<team_id>/invite', methods=['POST'])
@auth.login_required
def create_team_invitation(team_id, context=None):
    """Create an invitation; re-renders the team view with the shareable link in the X-Invite-Link header"""
    member_id = _require_team_inviter(context, team_id)
    team = get_team_by_id(team_id)
    if not team:
        return "Team not found", 404
    name = (request.form.get('name') or '').strip()
    if not name:
        return _render_team_view(team, context, message='Name is required')
    invitation = create_invitation(member_id, team_id, intended_member_name=name)
    return _render_team_view(team, context, message=f'Invitation for {name} created and link copied',
                             invite_link=_invitation_link(invitation['id']))

@bp.route('/<team_id>/invitations/<invite_id>/extend', methods=['POST'])
@auth.login_required
def extend_team_invitation(team_id, invite_id, context=None):
    """Replace an expired invitation with a new one; re-renders the team view with the new link in X-Invite-Link"""
    member_id = _require_team_inviter(context, team_id)
    team = get_team_by_id(team_id)
    if not team:
        return "Team not found", 404
    invitation = get_invite_by_id(invite_id)
    if not invitation or invitation.get('team_id') != team_id or get_invitation_display_status(invitation) != 'expired':
        return _render_team_view(team, context, message='Only expired invitations can be extended')
    new_invitation = extend_invitation(invitation, member_id)
    return _render_team_view(team, context, message='New invitation created and link copied',
                             invite_link=_invitation_link(new_invitation['id']))


@bp.route('/edit')
@auth.login_required
def edit_team(context=None):
    team_composite_key = request.args.get('key')
    es = EntityStore()
    team = es.get_item_by_composite_key(team_composite_key)
    if not team:
        return "Team not found", 404
    return manage_team2(team.get_key_value(), context=context)

@bp.route('/<team_id>/save', methods=['POST'])
@auth.login_required
def save_team_changes(team_id, context=None):
    """Save edits to a team's name, location and description"""
    member_id = get_member_id_from_user_context(context)
    team = get_team_by_id(team_id)
    if not team:
        return "Team not found", 404

    name = (request.form.get('name') or '').strip()
    if not name:
        return hx_render_template('admin/manage_team.html', team=team, 
                                  is_admin=is_member_an_admin(member_id),
                                  error='Team name is required',
                                  **_team_membership_data(team_id), context=context)

    team_data = dict(team)
    team_data.update({
        'name': name,
        'location': request.form.get('location', ''),
        'description': request.form.get('description', ''),
    })

    try:
        save_team(team_data)
    except Exception as e:
        return hx_render_template('admin/manage_team.html', team=team, 
                                  is_admin=is_member_an_admin(member_id),
                                  error=str(e),
                                  **_team_membership_data(team_id), context=context)

    response = make_response(teams_listing2(context=context))
    response.headers['HX-Trigger'] = json.dumps({
        "showMessage": {"value": f"Team '{name}' saved successfully", "target": "body"}
    })
    return response

@bp.route('/<team_id>/delete', methods=['POST'])
@auth.login_required
def delete_team(team_id, context=None):
    """Delete a team and remove all of its member and coach associations"""
    team = get_team_by_id(team_id)
    if not team:
        return "Team not found", 404

    for mt in get_team_members(team_id):
        remove_member_from_team(mt['member_id'], team_id)
    for ct in get_team_coaches(team_id):
        remove_coach_from_team(ct['coach_id'], team_id)
    delete_entity(team, partition_key=get_current_app_id())

    response = make_response(teams_listing2(context=context))
    response.headers['HX-Trigger'] = json.dumps({
        "showMessage": {"value": f"Team '{team.get('name')}' deleted", "target": "body"}
    })
    return response

@bp.route('/<team_id>/manage')
@auth.login_required
def manage_team(team_id, context=None):
    """Manage team members and coaches"""
    # team_cmposite_key = get_team_by_id(team_id)
    return manage_team2(team_id, context=context)

def manage_team2(team_id, context=None):
    """Manage team members and coaches"""
    team = get_team_by_id(team_id)
    member_id = get_member_id_from_user_context(context)
    is_admin = is_member_an_admin(member_id)
    return hx_render_template('admin/manage_team.html',
                              team=team,
                              is_admin=is_admin,
                              **_team_membership_data(team_id),
                              context=context)

def _team_membership_data(team_id):
    from common.member_entity import get_user_profile
    # Get current team members and coaches
    team_members = get_team_members(team_id)
    team_coaches = get_team_coaches(team_id)
    
    # Get member details for team members
    members_with_details = []
    for mt in team_members:
        member = get_user_profile(mt['member_id'])
        if member:
            member_info = dict(member)
            member_info['team_joined_date'] = mt.get('joined_date')
            members_with_details.append(member_info)
    
    # Get member details for team coaches
    coaches_with_details = []
    for ct in team_coaches:
        coach = get_user_profile(ct['coach_id'])
        if coach:
            coach_info = dict(coach)
            coach_info['team_assigned_date'] = ct.get('assigned_date')
            coaches_with_details.append(coach_info)
    
    # Get all members for potential assignment
    all_members = get_members_list()
    available_members = [m for m in all_members if not any(tm['member_id'] == m['id'] for tm in team_members)]
    available_coaches = [m for m in all_members if get_member_role(m['id']) == 'coach' and not any(tc['coach_id'] == m['id'] for tc in team_coaches)]
    
    return dict(team_members=members_with_details,
                team_coaches=coaches_with_details,
                available_members=available_members,
                available_coaches=available_coaches)

@bp.route('/<team_id>/add_member', methods=['POST'])
@auth.login_required
def add_member_to_team_route(team_id, context=None):
    response_status = 200
    

    """Add a member to a team"""
    member_id = request.form.get('member_id')
    if not member_id:
        response_message = json.dumps({
                "showMessage": {"value": "Member ID required", "target": "body"}
            })
        response_status = 400
    else:
        # Check if member is already on another team (clients can only be on one team)
        member_role = get_member_role(member_id)
        if member_role == 'client':
            existing_teams = get_members_teams(member_id, get_current_app_id())
            if len(existing_teams) > 0:
                response_message = json.dumps({
                    "showMessage": {"value": "Client is already on another team. Clients can only be on one team at a time.", "target": "body"}
                })
                response_status = 400

        if response_status == 200:
            add_member_to_team(member_id, team_id)

        response = make_response(manage_team2(team_id, context=context))
        
        if response_status == 200:
            response_message = json.dumps({
                "showMessage": {"value": "Member added to team successfully", "target": "body"}
            })

    response.headers['HX-Trigger'] = response_message
    return response, response_status 

@bp.route('/<team_id>/remove_member', methods=['POST'])
@auth.login_required
def remove_member_from_team_route(team_id, context=None):
    """Remove a member from a team"""
    member_id = request.form.get('member_id')
    if not member_id:
        return "Member ID required", 400
    

    remove_member_from_team(member_id, team_id)
    
    response = make_response(manage_team2(team_id, context=context))
    response.headers['HX-Trigger'] = json.dumps({
        "showMessage": {"value": "Member removed from team successfully", "target": "body"}
    })
    return response

@bp.route('/<team_id>/add_coach', methods=['POST'])
@auth.login_required
def add_coach_to_team_route(team_id, context=None):
    """Assign a coach to a team"""
    coach_id = request.form.get('coach_id')
    if not coach_id:
        return "Coach ID required", 400
    
    assign_coach_to_team(coach_id, team_id)
    
    response = make_response(manage_team2(team_id, context=context))
    response.headers['HX-Trigger'] = json.dumps({
        "showMessage": {"value": "Coach assigned to team successfully", "target": "body"}
    })
    return response

@bp.route('/<team_id>/remove_coach', methods=['POST'])
@auth.login_required
def remove_coach_from_team_route(team_id, context=None):
    """Remove a coach from a team"""
    coach_id = request.form.get('coach_id')
    if not coach_id:
        return "Coach ID required", 400
    
    
    remove_coach_from_team(coach_id, team_id)
    
    response = make_response(manage_team2(team_id, context=context))
    response.headers['HX-Trigger'] = json.dumps({
        "showMessage": {"value": "Coach removed from team successfully", "target": "body"}
    })
    return response
    
@bp.route("/select", methods=["POST"])
@auth.login_required
def select_team(context=None):
    """Allow coaches to select their active team"""
    from common.roles_service import set_primary_team_id_for_context, get_member_role, get_teams_managed_by_coach
    import json
    from flask import make_response
    
    team_id = request.form.get('team_id')
    member_id = get_member_id_from_user_context(context)
    
    if not team_id:
        return "Team ID required", 400
    
    # Verify user is a coach and has access to this team
    if get_member_role(member_id) != 'coach':
        return "Only coaches can select teams", 403
    
    coach_teams = get_teams_managed_by_coach(member_id)
    if not any(t['id'] == team_id for t in coach_teams):
        return "Access denied to this team", 403
    
    # Set the selected team in session
    set_primary_team_id_for_context(team_id)
    
    # Find the team name for the success message
    selected_team = next((t for t in coach_teams if t['id'] == team_id), None)
    team_name = selected_team['name'] if selected_team else team_id
    
    # The member badge is swapped out-of-band; the client re-renders the current major view on teamChanged
    from flask import render_template
    from common.app_info import get_current_app_metadata
    from common.member_entity import MembershipRegistry
    from common.roles_service import get_member_role_context
    badge = render_template('_member_badge.html',
                            app_metadata=get_current_app_metadata(),
                            member=MembershipRegistry().get_member(member_id),
                            role_context=get_member_role_context(member_id),
                            oob=True)
    response = make_response(badge)
    response.headers['HX-Trigger'] = json.dumps({
        "showMessage": {"value": f"Switched to team: {team_name}", "target": "body"},
        "teamChanged": {"team_id": team_id}
    })
    return response
