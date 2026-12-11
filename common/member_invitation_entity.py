"""

A coach has a menu item to "invite a client"
- it will give one a page where invitations are displayed & their status
page displays "MemberInvitationEntity" which has:
- id - the id of the invitation
- coach-id who created the invite
- team-id of the team
- invite-url what is sent to the prospective member
- status of the invitation:  open, expired, used
- datetime of when invite was used or expired
- member-id of member who used the invitation
- for-coach - used if the invite is to be used to invite someone to be a coach (can only be created by admin)

"""

from datetime import timedelta, datetime
from unittest import result

from common.app_info import get_current_app_id
from common.entities_getter import get_entity, list_entities
from common.entity_store import EntityObject, EntityStore
from common.member_entity import FirstTimeUserLoggingInException, MembershipRegistry, UnregisteredMemberException, determine_member_status, get_actual_member_detail_from_request_context, get_member_email_from_user_context, get_member_name_from_member_id, get_member_name_from_user_context
from common.member_team_entity import add_member_to_team, get_members_teams
from common.team_entity import team_default_image_url
from common.team_entity import get_team_by_id
import logging

logger = logging.getLogger(__name__)
class MemberInvitationEntity(EntityObject):
    table_name = "MemberInvitationTable"
    fields = ["id", 
              "app", 
              "intended_member_name",   # Name of the member intended to be invited
              "coach_id",               # ID of the coach who created the invitation
              "coach_name",             # Name of the coach who created the invitation
              "team_id",                # ID of the team the invitation is for
              "invite_url",             # URL sent to the prospective member
              "status",                 # Status of the invitation: open, expired, used
              "created_ts",             # Timestamp of when the invitation was created
              "expiration_ts",          # Timestamp of when the invitation will expire
              "used_ts",                # Timestamp of when the invitation was used
              "member_id_using_invitation",              # ID of the member who used the invitation
              "is_for_coach"            # Indicates if the invitation is for a coach
              ]
    key_field = "id"
    partition_field = "app"
    list_presentation = (
        {"label": "Name", "value": lambda entity: entity.get("intended_member_name")},
        {"label": "Team", "value": lambda entity: get_team_by_id(entity.get("team_id")).get("name")},
        {"label": "Expiration", "value": lambda entity: datetime.fromisoformat(entity.get("expiration_ts")).strftime("%b-%d @ %I%p") if entity.get("expiration_ts") else ""},
        {"label": "Status", "value": lambda entity: get_invitation_display_status(entity)},
    )
    card_presentation = {
        "title": lambda entity: entity.get("intended_member_name", ""),
        "image": lambda entity: get_team_by_id(entity.get("team_id")).get("image_url", team_default_image_url()),
        "fields": (
            {"label": "Team", "value": lambda entity: get_team_by_id(entity.get("team_id")).get("name")},
            {"label": "Expiration", "value": lambda entity: datetime.fromisoformat(entity.get("expiration_ts")).strftime("%b-%d @ %I%p") if entity.get("expiration_ts") else ""},
            {"label": "Status", "value": lambda entity: get_invitation_display_status(entity)},
        ),
        "actions": ("edit",)
    }
    def __init__(self, d={}):
        super().__init__(d)

# def get_invitation_status(invitation):
#     if not invitation:
#         return None
#     if invitation.get("status") == "used":
#         return "used"
#     if is_invitation_expired(invitation):
#         return "expired"
#     return "open"


def create_invitation(coach_id, team_id, intended_member_name=None, is_for_coach=False):
    # coach_id is the member_id of the coach creating the invitation
    # team_id is the id of the team the invitation is for, coach_id must be a coach of that team
    # member_name is the name of the member being invited (optional)
    # is_for_coach indicates if the invitation is for inviting a new coach (only admin can create such invites)
    from common.utils import generate_id
    created_ts = datetime.now().isoformat()
    will_expire_after_ts = (datetime.now() + timedelta(days=7)).isoformat()
    invite_id = generate_id('i')
    invitation = MemberInvitationEntity({
        'id': invite_id,
        'app': get_current_app_id(),
        'coach_id': coach_id,
        'coach_name': get_member_name_from_member_id(coach_id),
        'team_id': team_id,
        'intended_member_name': intended_member_name,
        'invite_url': f"?i={invite_id}",
        'status': 'open',
        'created_ts': created_ts,
        'expiration_ts': will_expire_after_ts,
        'used_ts': None,
        'member_id_using_invitation': None,
        'is_for_coach': is_for_coach
    })
    EntityStore().upsert_item(invitation)
    return invitation

def get_invitee_name_from_invite_code(invitation_code):
    invite = get_invite_by_id(invitation_code)
    if invite:
        return invite.get("intended_member_name", None)
    return None

def get_coach_name_from_invite_code(invitation_code):
    invite = get_invite_by_id(invitation_code)
    if invite:
        coach_name = invite.get("coach_name", None)
        return coach_name
    return None

def is_invitation_expired(invitation):
    # An invitation is considered expired if the current time is past the expiration timestamp
    from datetime import datetime
    expiration_ts = invitation.get("expiration_ts")
    if expiration_ts:
        return datetime.now() > datetime.fromisoformat(expiration_ts)
    # if invitation has no expiration timestamp, consider it expired
    return True

def is_invitation_replaced(invitation):
    # An invitation is considered replaced if its status is 'replaced'
    return invitation.get("status") == "replaced"

def is_invitation_used(invitation):
    # An invitation is considered used if it has a used timestamp
    used_ts = invitation.get("used_ts", None)
    member_id_using_invitation = invitation.get("member_id_using_invitation", None)
    if used_ts and member_id_using_invitation:
        return member_id_using_invitation
    return None

def mark_invitation_as_used(invitation, member_id):
    from datetime import datetime
    member_name = get_member_name_from_member_id(member_id)
    logger.info(f"Marking invitation {invitation.get('id')} intended for member {invitation.get('intended_member_name')} was used by member {member_name}")
    invitation["status"] = "used"
    invitation["used_ts"] = datetime.now().isoformat()
    invitation["member_id_using_invitation"] = member_id
    EntityStore().upsert_item(MemberInvitationEntity(invitation))

def handle_invitation(invite_id, member_id, request_context):
    from common.member_invitation_entity import get_invite_by_id
    invite = get_invite_by_id(invite_id)
    result = _handle_invitation(invite, member_id, request_context)
    return result

def _handle_invitation(invitation, member_logging_in_id, request_context):
    """
        1.  if someone logs in with the invitation and the invitation is not valid, they will be informed and redirected to '/'
        2.  if someone logs in and the invitation is expired, they will be redirected to '/' and told that the invitation has expired
        3.  check if the invitation has already been used, with two cases:
            3a. the member logging in has already used the invitation, and handle accordingly
            3b. the invitation has already been used by another member, and handle accordingly
        4.  at this point we have a valid, unused invitation.
        
        Next we check the status of the member logging in.
        if they are already on the team that the invitation is for, we will inform them and redirect to '/'
        if they are on a different team, we will inform them that they need to be removed from their current team before using the invite
        if they are not on any team, they can proceed with using the invitation

        Returns:
            dict: A dictionary containing the result of handling the invitation, with a "message" key describing the outcome.
    """
    result = { "message": "error registering this memeber", 
              "target": '/' }
    logger.info(f"Handling invitation for member {member_logging_in_id} with invite {invitation}")

    #1 Check if invitation is valid
    if not invitation:
        logger.error(f"Invalid invitation for member {member_logging_in_id}")
        result["message"] = "Invalid invitation."
        result["target"] = '/'
        return result
    #2 Invitation expired check
    if is_invitation_expired(invitation):
        logger.error(f"Invitation expired for member {member_logging_in_id}")
        result["message"] = "The invitation expired and is no longer valid."
        result["target"] = '/'
        return result
    if is_invitation_replaced(invitation):
        logger.error(f"The invitation has been replaced for member {member_logging_in_id}")
        result["message"] = "The invitation has been replaced and is no longer valid."
        result["target"] = '/'
        return result    
    #3 Check if invitation has already been used
    if member_id_who_used := is_invitation_used(invitation):
        # 3a - the member logging in already used this invitation, so let them know and redirect to '/'
        if member_id_who_used == member_logging_in_id:
            logger.error(f"You already used this invitation. Referenced member ID: {member_id_who_used}")
            result["message"] = "You have already used this invitation."
            result["target"] = '/'
            return result
        # 3b - the invitation has already been used by another member, so it cannot be used again.
        else:
            member_name = get_member_name_from_member_id(member_id_who_used)
            logger.error(f"Invitation already used for member {member_id_who_used}")
            result["message"] = f"The invitation has already been used by member {member_name} and is no longer valid."
            result["target"] = '/'
            return result

    # at this point, the invitation is valid and has not yet been used, so let's check the member logging in
    # if they are already on this team that the invite is for, then we will inform them and redirect to '/'
    # if they are on a different team, we will inform them that they need to be removed from their current team before using the invite
    # if they are not on any team, they can proceed with using the invitation
    
    team_id = invitation.get("team_id")
    logger.info(f"Invitation to team {team_id} is valid for member {member_logging_in_id}")
    # check if the member is already on this team or another team

    member_status = determine_member_status(member_logging_in_id)

    if member_status == "registered":
        # Check if the member is already on the team the invite is for
        logger.info(f"Checking teams for registered member {member_logging_in_id}")
        mbr_teams = get_members_teams(member_logging_in_id)
        if len(mbr_teams) >= 1:
            members_team_id = mbr_teams[0].get("team_id", None)
            if members_team_id and (members_team_id == team_id):
                logger.info(f"Member {member_logging_in_id} is already on team {team_id}")
                result["message"] = "You are already on this team."
                result["target"] = '/'
                return result
            else:
                logger.info(f"Member {member_logging_in_id} is already on a different team: {members_team_id}")
                result["message"] = "You are already on a different team.  Before you can use this invite, ask your coach to remove you from your current team and then try again."
                result["target"] = '/'
                return result
        elif len(mbr_teams) == 0:
            logger.info(f"Member {member_logging_in_id} is not on any team")
            # at this point we have a registered user who is not on any team, so we will assign them to the team in the invitation
            add_member_to_team(member_logging_in_id, team_id)
            mark_invitation_as_used(invitation, member_logging_in_id)
            logger.info(f"Member {member_logging_in_id} added to team {team_id}")
            logger.info(f"Invitation {invitation.get('id', '')} marked as used by member {member_logging_in_id}")
            result["message"] = "You have been added to the team."
            result["target"] = '/'
            return result
    
    elif member_status == "first_time":
        # Register the member and assign to the team
        logger.info(f"Handling first time registration for member {member_logging_in_id}")
        mbr = get_actual_member_detail_from_request_context(request_context)
        member_email = mbr.get("email")
        member_name = mbr.get("name")
        # add the new member to the membership registry
        MembershipRegistry().add_member(member_logging_in_id, member_email, member_name, level=1)
        logger.info(f"Member {member_logging_in_id} added to membership registry")
        # add the new member to the team specified in the invitation
        add_member_to_team(member_logging_in_id, team_id)
        mark_invitation_as_used(invitation, member_logging_in_id)
        logger.info(f"Member {member_logging_in_id} added to team {team_id}")
        result["message"] = "You have been registered and added to the team."
        result["target"] = '/'
        return result
    
    elif member_status == "unregistered":
        # we will set the members level to be greater than 0, and also add the to the team specified in the invitation
        # then we add the new member to the team specified in the invitation
        logger.info(f"Handling unregistered member {member_logging_in_id} for invitation to team {team_id}")
        MembershipRegistry().set_member_as_registered(member_logging_in_id)
        add_member_to_team(member_logging_in_id, team_id)
        mark_invitation_as_used(invitation, member_logging_in_id)
        logger.info(f"Member {member_logging_in_id} registered and added to team {team_id}")
        result["message"] = "You have registered and added to the team."
        result["target"] = '/'
        return result
    
    return result

def get_invites_list():
    invites = list_entities("MemberInvitationTable", partition_key=get_current_app_id())
    return invites


def get_invitation_display_status(invitation):
    """Return 'open' or 'expired' for pending invitations, or used if used, or None for replaced ones."""
    status = invitation.get("status", None)
    if status == 'used':
        return 'used'
    if status == 'replaced':
        return 'replaced'
    expired = is_invitation_expired(invitation)
    return "expired" if expired else "open"

def get_team_invitations(team_id):
    """Pending (open or expired) invitations for a team, newest first, each with a 'display_status'."""
    result = []
    for inv in get_invites_list():
        if inv.get("team_id") != team_id or inv.get("is_for_coach") in (True, "True", "true"):
            continue
        display_status = get_invitation_display_status(inv)
        if display_status and display_status != "replaced":
            item = dict(inv)
            item["display_status"] = display_status
            result.append(item)
    result.sort(key=lambda i: i.get("created_ts") or "", reverse=True)
    return result

def extend_invitation(invitation, coach_id):
    """Replace an expired invitation with a fresh one for the same person and team."""
    new_invite = create_invitation(coach_id, invitation.get("team_id"),
                                   intended_member_name=invitation.get("intended_member_name"))
    invitation["status"] = "replaced"
    EntityStore().upsert_item(MemberInvitationEntity(invitation))
    return new_invite

def get_invite_by_id(invite_id):
    invite = get_entity("MemberInvitationTable", key=invite_id, partition_key=get_current_app_id())
    # from common.entity_store import EntityStore
    # es = EntityStore()
    # invite = es.get_item(MemberInvitationEntity({"app": get_current_app_id(), "id": invite_id}))
    return invite

def save_invite(invite_data):
    from common.entity_store import EntityStore
    es = EntityStore()
    invite = MemberInvitationEntity({**invite_data, "app": get_current_app_id()})
    es.upsert_item(invite)
    return invite
