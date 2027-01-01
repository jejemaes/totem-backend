from django.db.models import Model, Q

from user.access_policy import BaseRule
from user.access_rights import register_permission

from project.models import Project

# ---------------------------------------------------------
# Define Scopes
# ---------------------------------------------------------

# No delete: a project is archived, which is updating it (`toggle-archive`).
register_permission("totem.project.create", "Create Projects", is_public=True)
register_permission("totem.project.read", "Read Projects", is_public=True)
register_permission("totem.project.update", "Update Projects", is_public=True)

# ---------------------------------------------------------
# Access rules
# ---------------------------------------------------------

# None on what a project generates: generating and carrying a change to it needs
# no scope of its own (see `AccountService._create_for_projects`), while reading
# it goes through its own routes, under their scopes and rules.
#
# The "all" rule is not decorative, see `account.security`.


class ProjectManageOwnRule(BaseRule):
    identifier: str = "project_manage_own"
    model: Model = Project
    name: str = "Manage Own Projects"
    description: str = "Only the projects you are in charge of."
    operations = ["create", "read", "update"]

    def scope_filter(self, context) -> Q:
        if context.user:
            return Q(user_id=context.user.pk)
        return Q()


class ProjectManageAllRule(BaseRule):
    identifier: str = "project_manage_all"
    model: Model = Project
    name: str = "Manage All Projects"
    description: str = "Every project, whoever is in charge of it."
    operations = ["create", "read", "update"]

    def scope_filter(self, context) -> Q:
        return ~Q(pk__in=[])  # always true
