# Member Invitation Management Routes

from flask import json, jsonify, make_response, redirect, render_template, request, session, abort, url_for
from common.app_info import get_current_app_id

from common.blueprint import create_blueprint
from common.auth import auth
from common.card_presentation import build_card_views

from common.coach_team_entity import get_coachs_teams
from common.entities_getter import delete_entity, filter_entities_by_member_role, get_entities
from common.entity_store import EntityStore
from common.filter_funcs import get_entity_view_from_request, get_filter_terms_from_request
from common.list_presentation import listing_fields
from common.member_entity import get_member_id_from_user_context, get_member_name_from_member_id, is_member_an_admin

from common.member_invitation_entity import create_invitation, get_invitation_display_status
from common.member_invitation_entity import MemberInvitationEntity, get_invite_by_id, save_invite
from common.roles_service import get_primary_team_id_for_context, is_member_coach
from common.team_entity import get_team_by_id
from common.template_renderer import hx_render_template

from datetime import datetime
from common.utils import generate_id
bp = create_blueprint('invites', __name__)

@bp.route('/', methods=['GET', 'POST'])
@auth.login_required
def invites_listing(context=None):
    member_id = get_member_id_from_user_context(context)
    if not member_id:
        abort(401)
    page = int(request.args.get('page', 1))
    filter_terms = get_filter_terms_from_request(MemberInvitationEntity.table_name)

    return invites_listing2(context, member_id, page=page, filter_terms=filter_terms)

def invites_listing2(context=None, member_id=None, page=1, filter_terms=None):
    entity_name = MemberInvitationEntity.table_name
    if not member_id:
        member_id = get_member_id_from_user_context(context)
        if not member_id:
            abort(401)
    if filter_terms is None:
        filter_terms = get_filter_terms_from_request(entity_name)
    view = get_entity_view_from_request(MemberInvitationEntity.table_name)
    fields_to_display = listing_fields(MemberInvitationEntity.list_presentation)
    entities = get_entities(MemberInvitationEntity.table_name, fields_to_display, filter_terms, partition_key=get_current_app_id(), member_id=member_id)
    entities = filter_invitations_by_member_role(member_id, entities)
    entities = [e for e in entities if get_invitation_display_status(e.get('entity')) != "replaced"]
    target = request.args.get('target', None)
    page_size = 100  # Define the number of entities per page
    total_pages = (len(entities) + page_size - 1) // page_size
    start = (page - 1) * page_size
    end = start + page_size
    current = entities[start:end]
    if view == 'card':
        current = build_card_views(current, MemberInvitationEntity.card_presentation)

    if request.headers.get('HX-Target') == 'results-area':
        template_file_name = 'entity_results_partial.html'
    else:
        template_file_name = 'entity_list_component.html'

    # Set results_target_container based on target parameter
    results_target_container = target if target else 'results-area'
    entities_listing_route = f"{url_for('invites.invites_listing')}?entity_table={entity_name}&target={results_target_container}"

    # entity_action_route = f"{url_for('invites.edit_invite')}?entity_table={entity_name}"
    entity_action_route = None
    entity_action_icon='bi-pencil-square'
    entity_action_route_method = None
    entity_action_route_target = None
    entity_action_label='Edit Invite'

    entity_add_route = f"{url_for('invites.create_invite')}?x=1"


    template_data = dict(
        title="Invites Library",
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
        entity_view_route=f"{url_for('invites.view_invite')}?entity_table={entity_name}",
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
                'icon': 'bi-pencil-square', 'label': 'Edit Invite', 'button_label': 'Edit',
            },
        ],
        context=context,
    )
    return hx_render_template(template_file_name, **template_data)

def filter_invitations_by_member_role(member_id, invitations):
    # If I'm an admin, then I should see all invitations.
    if is_member_an_admin(member_id):
        # admins can see all entities, so no filtering needed
        return invitations
    elif is_member_coach(member_id):
        coachs_teams = get_coachs_teams(member_id)
        coachs_team_ids = [t.get('team_id') for t in coachs_teams]
        coaches_invitations = [e for e in invitations if e.get('entity', {}).get('team_id') in coachs_team_ids]
        return coaches_invitations
    else:
        # if the member is not a client, coach, or admin, then they should not see any entities.
        return []

@bp.route('/create', methods=['GET', 'POST'])
@auth.login_required
def create_invite(context=None):
    """Create a new invite"""
    member_id = get_member_id_from_user_context(context)
    if request.method == 'POST':
        coach_id = member_id
        member_name = request.form.get('member_name')
        team_id = request.form.get('team_id')
        
        if not team_id:
            coachs_teams = get_coachs_teams(member_id)
            coachs_teams_with_details = _enrich_teams_with_details(coachs_teams)
            return hx_render_template('admin/create_invite.html', 
                                      error='Team selection is required', 
                                      form_data=request.form,
                                      coachs_teams=coachs_teams_with_details,
                                      context=context)
        
        try:
            create_invitation(coach_id, team_id, intended_member_name=member_name, is_for_coach=False)            
            response = make_response(invites_listing2(context=context))
            response.headers['HX-Trigger'] = json.dumps({
                "showMessage": {"value": f"Invitation created for {member_name} successfully", "target": "body"}
            })
            return response
        except Exception as e:
            coachs_teams = get_coachs_teams(member_id)
            coachs_teams_with_details = _enrich_teams_with_details(coachs_teams)
            return hx_render_template('admin/create_invite.html', 
                                      error=str(e), 
                                      form_data=request.form,
                                      coachs_teams=coachs_teams_with_details,
                                      context=context)
    
    coachs_teams = get_coachs_teams(member_id)
    coachs_teams_with_details = _enrich_teams_with_details(coachs_teams)
    return hx_render_template('admin/create_invite.html', coachs_teams=coachs_teams_with_details, context=context)

def _enrich_teams_with_details(coachs_teams):
    """Add team name and other details to coach team records"""
    enriched = []
    for coach_team in coachs_teams:
        team_id = coach_team.get('team_id')
        team = get_team_by_id(team_id)
        if team:
            enriched.append({
                'id': team_id,
                'name': team.get('name', 'Unknown Team'),
                **coach_team
            })
        else:
            enriched.append({
                'id': team_id,
                'name': 'Unknown Team',
                **coach_team
            })
    return enriched


@bp.route('/view')
@auth.login_required
def view_invite(context=None):
    """Read-only invite view (name, location, description, coaches, members)"""
    from common.entity_store import EntityStore
    from common.member_entity import get_user_profile

    invite = EntityStore().get_item_by_composite_key(request.args.get('key'))
    if not invite:
        return "Invite not found", 404
    invite_id = invite.get_key_value()
    team = get_team_by_id(invite.get('team_id'))
    status = get_invitation_display_status(invite) or invite.get('status') or 'unknown'

    def fmt(ts):
        try:
            return datetime.fromisoformat(ts).strftime('%b %d, %Y @ %I:%M %p')
        except (TypeError, ValueError):
            return None

    used_by = invite.get('member_id_using_invitation')
    return hx_render_template('invite_view.html', invite=invite, team=team, status=status,
                              invite_link=f"{request.url_root.rstrip('/')}/i/{invite_id}",
                              created=fmt(invite.get('created_ts')),
                              expires=fmt(invite.get('expiration_ts')),
                              used=fmt(invite.get('used_ts')),
                              used_by_name=get_member_name_from_member_id(used_by) if used_by else None,
                              context=context)


@bp.route('/edit')
@auth.login_required
def edit_invite(context=None):
    invite_composite_key = request.args.get('key')
    es = EntityStore()
    invite = es.get_item_by_composite_key(invite_composite_key)
    if not invite:
        return "Invite not found", 404
    return manage_invite2(invite.get_key_value(), context=context)

@bp.route('/<invite_id>/save', methods=['POST'])
@auth.login_required
def save_invite_changes(invite_id, context=None):
    """Save edits to an invite's name, location and description"""
    invite = get_invite_by_id(invite_id)
    if not invite:
        return "Invite not found", 404

    name = (request.form.get('name') or '').strip()
    if not name:
        return hx_render_template('admin/manage_invite.html', invite=invite, error='Invite name is required',
                                  context=context)

    invite_data = dict(invite)
    invite_data.update({
        'name': name,
        'location': request.form.get('location', ''),
        'description': request.form.get('description', ''),
    })

    try:
        save_invite(invite_data)
    except Exception as e:
        return hx_render_template('admin/manage_invite.html', invite=invite, error=str(e),
                                  context=context)

    response = make_response(invites_listing2(context=context))
    response.headers['HX-Trigger'] = json.dumps({
        "showMessage": {"value": f"Invite '{name}' saved successfully", "target": "body"}
    })
    return response

@bp.route('/<invite_id>/delete', methods=['POST'])
@auth.login_required
def delete_invite(invite_id, context=None):
    """Delete an invite and remove all of its member and coach associations"""
    invite = get_invite_by_id(invite_id)
    if not invite:
        return "Invite not found", 404

    response = make_response(invites_listing2(context=context))
    response.headers['HX-Trigger'] = json.dumps({
        "showMessage": {"value": f"Invite '{invite.get('name')}' deleted", "target": "body"}
    })
    return response

@bp.route('/<invite_id>/manage')
@auth.login_required
def manage_invite(invite_id, context=None):
    """Manage invite members and coaches"""
    # invite_cmposite_key = get_invite_by_id(invite_id)
    return manage_invite2(invite_id, context=context)

def manage_invite2(invite_id, context=None):
    """Manage invite members and coaches"""
    invite = get_invite_by_id(invite_id)
    return hx_render_template('admin/manage_invite.html',
                              invite=invite,
                              context=context)

