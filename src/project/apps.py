from django.apps import AppConfig


class ProjectConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "project"
    verbose_name = "Projects"

    populate_dependencies = ["user"]  # the roles are `user.userrole` records
    populate_fixtures = ["user_roles"]
