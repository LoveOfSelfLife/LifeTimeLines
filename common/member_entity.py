from common.blob_store import BlobStore
from common.entity_store import EntityObject, EntityStore
from werkzeug.utils import secure_filename
from common.member_schema import member_schema
from common.app_info import get_current_app_id
from common.impersonation import get_impersonated_member_id


class FirstTimeUserLoggingInException(Exception):
    def __init__(self):
        super().__init__("First time user")

class UnregisteredMemberException(Exception):
    def __init__(self):
        super().__init__("Unregistered member")

class MemberEntity (EntityObject):
    table_name="MemberTable"
    fields=["id", 
            "app", 
            "name", 
            "level", 
            "short_name", 
            "email", 
            "mobile", 
            "sms_consent", 
            "email_consent", 
            "image_url", 
            "role", 
            "on_the_fly_workout",
            "intensity_scale"       # "RPE" (default) or "RIR": how exercise intensity is displayed for this member
            ]
    key_field="id"
    partition_field="app"
    schema = member_schema
    list_presentation = (
        {"label": "name", "value": lambda entity: entity.get("name", "")},
        {"label": "short_name", "value": lambda entity: entity.get("short_name", "")},
        {"label": "email", "value": lambda entity: entity.get("email")},
        {"label": "role", "value": lambda entity: entity.get("role", "")},
    )
    card_presentation = {
        "title": lambda entity: entity.get("name", ""),
        "image": lambda entity: entity.get("image_url"),
        "fields": (
            {"label": "Short name", "value": lambda entity: entity.get("short_name")},
            {"label": "Email", "value": lambda entity: entity.get("email")},
            {"label": "Role", "value": lambda entity: entity.get("role")},
        ),
        "actions": ("edit",),
    }

    def __init__(self, d={}):
        super().__init__(d)

def get_members_list():
    member_registry = MembershipRegistry()
    return member_registry.get_members_list()

def get_user_profile(member_id):
    member_registry = MembershipRegistry()
    return member_registry.get_member(member_id)

def save_user_profile(profile, request_files):
    es = EntityStore()
    container_name = 'members'
    updated_profile = profile.copy()
    bs = BlobStore(container_name)
    # Handle profile photo upload
    if 'profile_photo' in request_files:
        file = request_files['profile_photo']
        if file and file.filename:
            filename = secure_filename(file.filename)
            # Upload the file to Azure Blob Storage
            # there will be an exception if the same image is uploaded twice, so lets add a timestamp to the filename to make it unique
            import time
            filename = f"{int(time.time())}_{filename}"
            bs.upload(file, filename)
            # Save the blob URL to the user's profile
            updated_profile["image_url"] = f"https://ltltablestorage.blob.core.windows.net/{container_name}/{filename}"
    
    updated_profile["app"] = get_current_app_id()
    es.upsert_item(MemberEntity(updated_profile))
    MembershipRegistry().refresh_members()
    return profile

# returns a dict with "id", "email", "name"
# "id" is the user id, "email" is the primary email, "name" is the name of the user
def get_member_detail_from_user_context(user_context):
    member_id = get_impersonated_member_id()
    if member_id:
        email = get_member_email_from_member_id(member_id)
        name = get_member_name_from_member_id(member_id)
        return { "id": member_id, "email": email, "name": name }
    else:
        return get_actual_member_detail_from_request_context(user_context)

def get_actual_member_detail_from_request_context(request_context):
    member = dict()
    user = request_context.get('user')
    member['id'] = user.get('sub')
    member['email'] = user.get('emails')[0]
    if user.get('idp', None) == 'google.com':
        member['name'] = user.get('name', 'unknown')
    else:
        if user.get('name', None) != 'unknown':
            member['name'] = user.get('name', 'unknown')
        else:
            member['name'] = member.get('email', 'unknown')
    return member

def is_member_an_admin(member_id):
    members_registry = MembershipRegistry()
    member = members_registry.get_member(member_id)
    return member.get('level',0) >= 10 if member else False

def is_member_advanced(member_id):
    members_registry = MembershipRegistry()
    member = members_registry.get_member(member_id)
    return member.get('level',0) == 5 if member else False

def member_allows_on_the_fly_workout(member_id):
    # admins always have access; otherwise it's an opt-in per-member flag, defaulting to False
    if is_member_an_admin(member_id):
        return True
    members_registry = MembershipRegistry()
    member = members_registry.get_member(member_id)
    return bool(member.get('on_the_fly_workout', False)) if member else False

def get_member_intensity_scale(member_id):
    from common.fitness.exercise_intensity import normalize_scale
    member = MembershipRegistry().get_member(member_id) if member_id else None
    return normalize_scale(member.get('intensity_scale') if member else None)

def get_member_email_from_member_id(member_id):
    member_registry = MembershipRegistry()
    member = member_registry.get_member(member_id)
    return member.get('email', None) if member else None

def get_member_name_from_member_id(member_id):
    member_registry = MembershipRegistry()
    member = member_registry.get_member(member_id)
    return member.get('name', None) if member else None

def get_member_id_from_user_context(context):
    return get_member_detail_from_user_context(context).get('id', None)

def get_member_email_from_user_context(context):
    return get_member_detail_from_user_context(context).get('email', None)

def get_member_name_from_user_context(context):
    return get_member_detail_from_user_context(context).get('name', None)

class MembershipRegistry:
    _members = None

    def __init__(self):
        if not MembershipRegistry._members:
            self._load_members()

    def _load_members(self):
        MembershipRegistry._members = {m.get_key_value(): m for m in EntityStore().list_items(MemberEntity({"app": get_current_app_id()}))}
        
    def check_if_member(self, member_id):
        return MembershipRegistry._members.get(member_id, None) is not None
    
    def add_member(self, member_id, member_email, member_name, role='client', level=0):
        member = { "id": member_id, 
                  "email": member_email, 
                  "name": member_name, 
                  "app": get_current_app_id(),
                  "role": role,
                  "level": level}
        EntityStore().upsert_item(MemberEntity(member))
        self._load_members()

    def set_member_as_registered(self, member_id):
        member = self.get_member(self, member_id)
        member['level'] = 1
        EntityStore().upsert_item(MemberEntity(member))
        self._load_members()

    def get_member(self, member_id):
        return MembershipRegistry._members.get(member_id, None)

    def get_members_list(self):
        return list(MembershipRegistry._members.values())
    
    def refresh_members(self):
        self._load_members()

    def verify_member_registration(self, member_id):
        if not self.check_if_member(member_id):
            raise FirstTimeUserLoggingInException()
        member = self.get_member(member_id)
        if member.get('level', 0) == 0:
            raise UnregisteredMemberException()
        member['admin'] = member.get('level', 0) >= 10
        return member

def determine_member_status(member_id):
    status = None
    try:
        MembershipRegistry().verify_member_registration(member_id)
        status = "registered"
    except UnregisteredMemberException:
        status = "unregistered"
    except FirstTimeUserLoggingInException:
        status = "first_time"
    return status
