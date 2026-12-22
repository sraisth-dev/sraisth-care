"""Tenant context for Celery tasks (sraisth docs/engineering/09-tenancy.md §6.5).

A task published during a request carries the request's active tenant in a message header; the worker restores it
into `current_tenant` while the task runs (M4 RLS will read it). In TENANT_MODE a task that is not classified as
system and has no tenant raises, at publish and again at run. Platform staff and system tasks carry SYSTEM.
A Task base class, not Celery signals: Celery logs and swallows exceptions raised in signal handlers.
No model imports at module level: Celery resolves the task class while Django is still loading models.
"""

from contextvars import ContextVar

from celery import Task
from django.conf import settings

HEADER = "sraisth_tenant"
SYSTEM = "system"

current_request = ContextVar("sraisth_request", default=None)
current_tenant = ContextVar("sraisth_task_tenant", default=None)

# Cross-tenant by design: periodic cleanups over every clinic, and mail to one user about their own account.
SYSTEM_TASKS = {
    "care.emr.tasks.cleanup_expired_otps.cleanup_expired_otps",
    "care.emr.tasks.cleanup_expired_token_slots.cleanup_expired_token_slots",
    "care.emr.tasks.cleanup_incomplete_file_uploads.cleanup_incomplete_file_uploads",
    "care.emr.tagging.base.autohandle_expired_tasks",
    "care.emr.tasks.totp.send_totp_enabled_email",
    "care.emr.tasks.totp.send_totp_disabled_email",
}
# Work on one clinic's rows; need a tenant in TENANT_MODE.
TENANT_TASKS = {
    "care.emr.models.location.handle_cascade",
    "care.emr.models.resource_category.summarise_monetary_components",
    "care.emr.resources.account.sync_items.rebalance_account_task",
    "care.emr.tagging.base.handle_expired_tag",
    "care.emr.tasks.report_generation.generate_report_task",
}


class TenantContextMiddleware:
    """Makes the current request visible to task publishing (Django has no global request)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = current_request.set(request)
        try:
            return self.get_response(request)
        finally:
            current_request.reset(token)


def publishing_tenant():
    """Tenant for a task published now: the request's active tenant, else the running task's tenant."""
    request = current_request.get()
    if request is None:
        return current_tenant.get()  # inside a task (or beat/shell: None)
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return None
    if user.is_superuser:
        return SYSTEM
    from care.tenancy.utils import active_tenant_id

    return active_tenant_id(request)


def needs_tenant(name) -> bool:
    return settings.TENANT_MODE and name not in SYSTEM_TASKS


class TenantTask(Task):
    def apply_async(self, args=None, kwargs=None, **options):
        headers = dict(options.get("headers") or {})
        tenant = headers.get(HEADER) or publishing_tenant()
        if self.name in SYSTEM_TASKS:
            tenant = tenant or SYSTEM
        if tenant is None and needs_tenant(self.name):
            msg = f"{self.name} published without a tenant (09-tenancy §6.5)"
            raise RuntimeError(msg)
        if tenant is not None:
            headers[HEADER] = tenant
        return super().apply_async(
            args,
            kwargs,
            headers=headers,
            **{k: v for k, v in options.items() if k != "headers"},
        )

    def __call__(self, *args, **kwargs):
        tenant = self.request.get(HEADER) or (self.request.headers or {}).get(HEADER)
        if tenant is None and needs_tenant(self.name):
            msg = f"{self.name} ran without a tenant (09-tenancy §6.5)"
            raise RuntimeError(msg)
        token = current_tenant.set(tenant)
        try:
            return super().__call__(*args, **kwargs)
        finally:
            current_tenant.reset(token)
