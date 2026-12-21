"""Request-level tenant resolution and scoping. Everything here is a no-op unless TENANT_MODE is on."""

from django.conf import settings
from django.core.cache import cache
from django.db.models import Q
from rest_framework.exceptions import Throttled
from rest_framework.throttling import UserRateThrottle

from care.tenancy.models import Tenant

TENANT_HEADER = "HTTP_X_TENANT"


def tenant_mode() -> bool:
    return settings.TENANT_MODE


def user_tenant_ids(user) -> set[int]:
    """Tenants of every facility the user is a member of."""
    return set(
        Tenant.objects.filter(
            facility_links__facility__facilityorganization__facilityorganizationuser__user=user,
            is_active=True,
        ).values_list("id", flat=True)
    )


def active_tenant_id(request) -> int | None:
    """X-Tenant (a tenant external_id) if it is one of the user's tenants, else the user's only tenant.

    None means "no tenant": callers must return nothing (fail closed), never everything.
    """
    ids = user_tenant_ids(request.user)
    wanted = request.META.get(TENANT_HEADER)
    if wanted:
        return (
            Tenant.objects.filter(external_id=wanted, id__in=ids)
            .values_list("id", flat=True)
            .first()
        )
    return next(iter(ids)) if len(ids) == 1 else None


def scope_patients(qs, request):
    """Patients of the active tenant only. Superusers are not scoped (platform staff; audit in M3)."""
    if not tenant_mode() or request.user.is_superuser:
        return qs
    tid = active_tenant_id(request)
    return qs.filter(tenant_link__tenant_id=tid) if tid else qs.none()


def scope_users(qs, request):
    """Users who work at a facility of the active tenant, plus the requesting user."""
    if not tenant_mode() or request.user.is_superuser:
        return qs
    tid = active_tenant_id(request)
    if not tid:
        return qs.filter(id=request.user.id)
    return qs.filter(
        Q(facilityorganizationuser__organization__facility__tenant_link__tenant_id=tid)
        | Q(id=request.user.id)
    ).distinct()


class PatientSearchThrottle(UserRateThrottle):
    scope = "tenancy_patient_search"
    rate = "60/min"

    def allow_request(self, request, view):
        return True if not tenant_mode() else super().allow_request(request, view)


class PatientSearchRetrieveThrottle(PatientSearchThrottle):
    # search_retrieve guesses year of birth (~120 values): keep brute force slow
    scope = "tenancy_patient_search_retrieve"
    rate = "10/min"


PHONE_FAILURE_LIMIT = 5
PHONE_FAILURE_WINDOW = 60 * 60


def check_phone_lockout(phone_number: str):
    if (
        tenant_mode()
        and cache.get(f"tenancy:sr-fail:{phone_number}", 0) >= PHONE_FAILURE_LIMIT
    ):
        raise Throttled(
            detail="Too many failed lookups for this phone number; try again later"
        )


def record_phone_failure(phone_number: str):
    if tenant_mode():
        key = f"tenancy:sr-fail:{phone_number}"
        cache.add(key, 0, PHONE_FAILURE_WINDOW)
        cache.incr(key)
