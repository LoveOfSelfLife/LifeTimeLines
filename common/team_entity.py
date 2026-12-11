

from common.entity_store import EntityObject
from common.app_info import get_current_app_id
def team_default_image_url():
    return "/static/images/default_team_image.png"

class TeamEntity(EntityObject):
    table_name = "TeamTable"
    fields = ["id", "app", "name", "location", "description", "created_date", "status", "image_url"]
    key_field = "id"
    partition_field = "app"
    # # The team listing page should show how many members are on the team, as well as how many invitations are pending
    list_presentation = (
        {"label": "Name", "value": lambda entity: entity.get("name")},
        {"label": "Location", "value": lambda entity: entity.get("location")},
        {"label": "#Members", "value": lambda entity: get_num_team_members(entity)},
        {"label": "#Pending", "value": lambda entity: get_num_pending_team_invitations(entity)},
        {"label": "Description", "value": lambda entity: entity.get("description")},
    )
    card_presentation = {
        "title": lambda entity: entity.get("name", ""),
        "image": lambda entity: entity.get("image_url", team_default_image_url()),
        "fields": (
            {"label": "Location", "value": lambda entity: entity.get("location")},
            {"label": "Description", "value": lambda entity: entity.get("description")},
            {"label": "#Members", "value": lambda entity: get_num_team_members(entity)},
            {"label": "#Pending", "value": lambda entity: get_num_pending_team_invitations(entity)},
        ),
        "actions": ("edit",)
    }

    def __init__(self, d={}):
        super().__init__(d)

def get_num_pending_team_invitations(team):
    from common.entities_getter import list_entities
    invitations = list_entities("MemberInvitationTable", get_current_app_id())
    return sum(1 for inv in invitations if inv.get("team_id") == team.get("id") and inv.get("status") == "open")

def get_num_team_members(team):
    from common.entities_getter import list_entities
    members = list_entities("MemberTeamTable", get_current_app_id())
    return sum(1 for m in members if m.get("team_id") == team.get("id") )

def get_teams_list():
    from common.entity_store import EntityStore
    es = EntityStore()
    teams = []
    for t in es.list_items(TeamEntity({"app": get_current_app_id()})):
        teams.append(t)
    return teams

def get_team_by_id(team_id):
    from common.entities_getter import get_entity
    # we should use entity cache, not always fetch from the entity store
    team = get_entity(TeamEntity.table_name, team_id, get_current_app_id())
    return team

def save_team(team_data):
    from common.entity_store import EntityStore
    es = EntityStore()
    team = TeamEntity({**team_data, "app": get_current_app_id()})
    es.upsert_item(team)
    return team