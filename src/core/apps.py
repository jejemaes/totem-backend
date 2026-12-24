from django.apps import AppConfig
from django.utils.module_loading import autodiscover_modules


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Internal"

    def ready(self):
        # # Django Ninja consider model optional field as pydantic none required field, accepting
        # # NULL. We want only the field to be not required. Nullable should comes from the model.
        # try:
        #     from ._monkeypatch import monkeypatch_ninja
        #     monkeypatch_ninja()
        # except ImportError:
        #     pass

        # The configuration parameters every app declares (`base.configuration`).
        # Before `api`: the configuration controller builds its schemas from them
        # when it is imported, and freezes the registry.
        autodiscover_modules('config')

        # Since we register controller of django ninja extra in all `api` python module of each
        # django application, they need to loaded. In native django ninja, the route is
        # populated by importing every `api.py` file. This is not the case with controllers.
        autodiscover_modules('api')

        # The widget classes any app contributes, keyed by id in
        # `core.html_widget`. `core` is last in `INSTALLED_APPS`, so every app
        # has been loaded by the time this runs.
        autodiscover_modules('html_widget')

        # Also, need to load all services defined
        autodiscover_modules("services")

        # Every service is loaded by now, so cross-service consistency can be
        # checked: a writable relation whose model has no service would only fail
        # on the first request carrying it.
        from .services.registry import ServiceRegistry

        ServiceRegistry.validate()

        # Same idea one layer up: every controller schema must be consistent with
        # its service, and public renames must sit on the right side of the wire.
        from .api.validation import validate_controllers

        validate_controllers()

        # Every model is loaded, so every stored computed field's `depends_on` can
        # be resolved: a malformed one fails here, for every management command,
        # rather than on the first write that should have refreshed it.
        from .orm.fields.computed import build_computed_field_dependency_registry

        build_computed_field_dependency_registry()
