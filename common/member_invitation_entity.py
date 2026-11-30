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
from common.entity_store import EntityObject, EntityStore
from common.member_entity import FirstTimeUserException, MembershipRegistry, UnregisteredMemberException, determine_member_status, get_actual_member_detail_from_request_context, get_member_email_from_user_context, get_member_name_from_member_id, get_member_name_from_user_context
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
        {"label": "Status", "value": lambda entity: entity.get("status")},
    )
    card_presentation = {
        "title": lambda entity: entity.get("intended_member_name", ""),
        "image": lambda entity: get_team_by_id(entity.get("team_id")).get("image_url", team_default_image_url()),
        "fields": (
            {"label": "Team", "value": lambda entity: get_team_by_id(entity.get("team_id")).get("name")},
            {"label": "Expiration", "value": lambda entity: datetime.fromisoformat(entity.get("expiration_ts")).strftime("%b-%d @ %I%p") if entity.get("expiration_ts") else ""},
            {"label": "Status", "value": lambda entity: entity.get("status")},
        ),
        "actions": ("edit",)
    }
    def __init__(self, d={}):
        super().__init__(d)

def create_invitation(coach_id, team_id, intended_member_name=None, is_for_coach=False):
    # coach_id is the member_id of the coach creating the invitation
    # team_id is the id of the team the invitation is for, coach_id must be a coach of that team
    # member_name is the name of the member being invited (optional)
    # is_for_coach indicates if the invitation is for inviting a new coach (only admin can create such invites)
    from common.utils import generate_id
    created_ts = datetime.now().isoformat()
    will_expire_after_ts = (datetime.now() + timedelta(days=7)).isoformat()
    invite_id = generate_id('inv')
    invitation = MemberInvitationEntity({
        'id': invite_id,
        'app': get_current_app_id(),
        'coach_id': coach_id,
        'team_id': team_id,
        'intended_member_name': intended_member_name,
        'invite_url': f"?invitation={invite_id}",
        'status': 'open',
        'created_ts': created_ts,
        'expiration_ts': will_expire_after_ts,
        'used_ts': None,
        'member_id_using_invitation': None,
        'is_for_coach': is_for_coach
    })
    EntityStore().upsert_item(invitation)
    return invitation

def is_invitation_expired(invitation):
    # An invitation is considered expired if the current time is past the expiration timestamp
    from datetime import datetime
    expiration_ts = invitation.get("expiration_ts")
    if expiration_ts:
        return datetime.now() > datetime.fromisoformat(expiration_ts)
    # if invitation has no expiration timestamp, consider it expired
    return True

def is_invitation_used(invitation):
    # An invitation is considered used if it has a used timestamp
    used_ts = invitation.get("used_ts")
    if used_ts:
        return True
    return False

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
        5. if someone logs in and the invitation is expired, they will be redirected to '/' and told that the invitation has expired,
           and is no longer valid, in a toast.
    
        1. If someone logs in with the invitation and they are a member and are already on the team that the invite is for, 
           then they will be informed that they cannot use the invite as they are already on that team, and are redirected back to '/'

        2. If someone logs in with the invitation and they are a member and are already on a team, then they will be informed that 
           the invite cannot be used as they are already on a team, and are redirected back to '/'

        3. If someone logs in with the invite and they are a member, but NOT yet on a team, then after they log in the invite will be 
           used to know which team to assign the member to that team, and are redirected back to '/'

        4. If someone logs in, first time, with the invitation, then they will be registered and assigned to the team encoded in the URL, 
           and are redirected back to '/'

    Returns:
        dict: A dictionary containing the result of handling the invitation, with a "message" key describing the outcome.
    """
    result = { "message": "error registering this memeber", 
              "target": '/' }
    
    logger.info(f"Handling invitation for member {member_logging_in_id} with invite {invitation}")
    if not invitation:
        logger.error(f"Invalid invitation for member {member_logging_in_id}")
        result["message"] = "Invalid invitation."
        result["target"] = '/'
        return result

    if is_invitation_expired(invitation):
        logger.error(f"Invitation expired for member {member_logging_in_id}")
        result["message"] = "The invitation expired and is no longer valid."
        result["target"] = '/'
        return result
    
    if member_id_who_used := is_invitation_used(invitation):
        member_name = get_member_name_from_member_id(member_id_who_used)
        logger.error(f"Invitation already used for member {member_id_who_used}")
        result["message"] = f"The invitation has already been used by member {member_name} and is no longer valid."
        result["target"] = '/'
        return result

    team_id = invitation.get("team_id")
    logger.info(f"Invitation to team {team_id} is valid for member {member_logging_in_id}")

    member_status = determine_member_status(member_logging_in_id)
    if member_status == "registered":
        # Check if the member is already on the team the invite is for
        logger.info(f"Checking teams for registered member {member_logging_in_id}")
        mbr_teams = get_members_teams(member_logging_in_id)
        members_team_id = None
        if len(mbr_teams) == 1:
            members_team_id = mbr_teams[0].get("team_id")
            if members_team_id == team_id:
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
        MembershipRegistry().add_member(member_logging_in_id, member_email, member_name)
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
        add_member_to_team(member_logging_in_id, team_id)
        mark_invitation_as_used(invitation, member_logging_in_id)
        logger.info(f"Member {member_logging_in_id} registered and added to team {team_id}")
        result["message"] = "You have registered and added to the team."
        result["target"] = '/'
        return result
    
    return result

def get_invites_list():
    from common.entity_store import EntityStore
    es = EntityStore()
    invites = []
    for t in es.list_items(MemberInvitationEntity({"app": get_current_app_id()})):
        invites.append(t)
    return invites

def get_invite_by_id(invite_id):
    from common.entity_store import EntityStore
    es = EntityStore()
    invite = es.get_item(MemberInvitationEntity({"app": get_current_app_id(), "id": invite_id}))
    return invite

def save_invite(invite_data):
    from common.entity_store import EntityStore
    es = EntityStore()
    invite = MemberInvitationEntity({**invite_data, "app": get_current_app_id()})
    es.upsert_item(invite)
    return invite
