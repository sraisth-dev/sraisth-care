from django.apps import AppConfig


class TenancyConfig(AppConfig):
    name = "care.tenancy"
    verbose_name = "Tenancy (shared-install isolation)"

    def ready(self):
        from care.tenancy import signals  # noqa: F401
