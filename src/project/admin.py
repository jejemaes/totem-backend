from django.contrib import admin

from project.models import Project

# The admin writes through `Model.save()`, around the service layer: a new name,
# code or activity is not carried to what the project generated, and nothing is
# generated from here. So those fields are read-only once the project exists, and
# the admin adds and deletes none: `ProjectService` is their only writer.


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "user", "date_start", "date_end", "active")
    list_filter = ("active",)
    search_fields = ("code", "name")
    readonly_fields = ("code", "name", "active")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
