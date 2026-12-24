import os

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist
from django.utils.deconstruct import deconstructible


@deconstructible(path="base.files.paths.RecordPath")
class RecordPath:
    """ `upload_to` of a file field: the file is stored under the record it
    belongs to, `<app_label>.<model_name>/<field_name>/<pk>/<filename>`.

    The storage reads the path back (`parse`) to tell on the `FileReference`
    which record and field the file is attached to: it only receives the name.
    The field name is given here because `upload_to` is not told which field it
    serves. The pk must exist before the INSERT, which `FileField.pre_save`
    precedes: true of the ULID and UUID primary keys, not of an auto-increment.
    """

    def __init__(self, field_name):
        self.field_name = field_name

    def __call__(self, instance, filename):
        return f"{instance._meta.label_lower}/{self.field_name}/{instance.pk}/{os.path.basename(filename)}"

    @staticmethod
    def parse(name):
        """ The `(res_model, res_field, res_id)` encoded in a stored path, or
        `(None, None, None)` if the path does not follow the convention.

        The model and the field are checked against the registry, so a path
        that only looks like the convention gives no false record.
        """
        parts = str(name).split("/")
        if len(parts) != 4 or not all(parts):
            return None, None, None
        res_model, res_field, res_id, __ = parts
        try:
            apps.get_model(res_model)._meta.get_field(res_field)
        except (LookupError, ValueError, FieldDoesNotExist):
            return None, None, None
        return res_model, res_field, res_id
