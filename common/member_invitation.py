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

from common.app_info import get_current_app_id
from common.entity_store import EntityObject, EntityStore

class MemberInvitationEntity(EntityObject):
    table_name = "MemberInvitationTable"
    fields = ["id", "app", "coach_id", "team_id", "invite_url", "status", "created_ts", "used_or_expired_ts", "member_id", "is_for_coach"]
    key_field = "id"
    partition_field = "app"

    def __init__(self, d={}):
        super().__init__(d)

def create_invitation(coach_id, team_id, member_name=None, is_for_coach=False):
    # coach_id is the member_id of the coach creating the invitation
    # team_id is the id of the team the invitation is for, coach_id must be a coach of that team
    # member_name is the name of the member being invited (optional)
    # is_for_coach indicates if the invitation is for inviting a new coach (only admin can create such invites)
    from common.utils import generate_id
    from datetime import datetime

    invite_id = generate_id('invite')
    invitation = MemberInvitationEntity({
        'id': invite_id,
        'app': get_current_app_id(),
        'coach_id': coach_id,
        'team_id': team_id,
        'intended_for_member': member_name,
        'invite_url': f"?invitation={invite_id}",
        'status': 'open',
        'created_ts': datetime.now().isoformat(),
        'used_or_expired_ts': None,
        'member_id': None,
        'is_for_coach': is_for_coach
    })
    EntityStore().upsert_item(invitation)
    return invitation
    