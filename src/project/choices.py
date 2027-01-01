from django.db import models


class ProjectStatus(models.TextChoices):
    """Where a project stands. It moves forward only -- created, running,
    finished, or straight from created to finished -- except from finished back
    to created, which starts it over (see `PROJECT_STATUS_TRANSITIONS`)."""

    CREATED = "created", "Created"
    RUNNING = "running", "Running"
    FINISHED = "finished", "Finished"


# `{status: the statuses it may move to}`. Staying in a status is no move, and
# always allowed: see `ProjectService.validate_data`.
PROJECT_STATUS_TRANSITIONS = {
    ProjectStatus.CREATED: {ProjectStatus.RUNNING, ProjectStatus.FINISHED},
    ProjectStatus.RUNNING: {ProjectStatus.FINISHED},
    ProjectStatus.FINISHED: {ProjectStatus.CREATED},
}
