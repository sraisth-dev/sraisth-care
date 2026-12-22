"""Request-level tenant resolution and scoping. Everything here is a no-op unless TENANT_MODE is on."""

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db.models import Q
from rest_framework.exceptions import PermissionDenied, Throttled
from rest_framework.throttling import UserRateThrottle

from care.tenancy.models import Tenant, TenantFacility, TenantPatient

TENANT_HEADER = "HTTP_X_TENANT"
FACILITY_HEADER = "HTTP_X_FACILITY"  # the web app sends the facility it is showing (M5)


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
    """The tenant chosen by X-Tenant (tenant external_id) or X-Facility (facility external_id), if it is one of the
    user's tenants; without either header, the user's only tenant.

    None means "no tenant": callers must return nothing (fail closed), never everything. A header can only pick
    among the user's own tenants.
    """
    ids = user_tenant_ids(request.user)
    wanted = request.META.get(TENANT_HEADER)
    facility = request.META.get(FACILITY_HEADER)
    try:
        if wanted:
            return (
                Tenant.objects.filter(external_id=wanted, id__in=ids)
                .values_list("id", flat=True)
                .first()
            )
        if facility:
            return (
                TenantFacility.objects.filter(
                    facility__external_id=facility, tenant_id__in=ids
                )
                .values_list("tenant_id", flat=True)
                .first()
            )
    except ValidationError:  # not a UUID
        return None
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


def scope_by_facility(qs, request, path=""):
    """Rows whose facility (reached through `path`, e.g. "origin_facility__"; "" for Facility) is in the active tenant."""
    if not tenant_mode() or request.user.is_superuser:
        return qs
    tid = active_tenant_id(request)
    return qs.filter(**{f"{path}tenant_link__tenant_id": tid}) if tid else qs.none()


def patient_in_user_tenants(user, patient) -> bool:
    """For permission checks that have no request: the patient belongs to one of the user's tenants."""
    if not tenant_mode() or user.is_superuser:
        return True
    return TenantPatient.objects.filter(
        patient=patient, tenant_id__in=user_tenant_ids(user)
    ).exists()


def facility_in_user_tenants(user, facility_id) -> bool:
    if not tenant_mode() or user.is_superuser:
        return True
    return TenantFacility.objects.filter(
        facility_id=facility_id, tenant_id__in=user_tenant_ids(user)
    ).exists()


def require_active_tenant(request, *, facilities=(), patients=()):
    """Tenant mode: every referenced facility and patient (external ids; None skipped) is in the active tenant."""
    if not tenant_mode() or request.user.is_superuser:
        return
    facilities = {str(f) for f in facilities if f}
    patients = {str(p) for p in patients if p}
    tid = active_tenant_id(request)
    if not tid or (
        TenantFacility.objects.filter(
            tenant_id=tid, facility__external_id__in=facilities
        ).count()
        != len(facilities)
        or TenantPatient.objects.filter(
            tenant_id=tid, patient__external_id__in=patients
        ).count()
        != len(patients)
    ):
        raise PermissionDenied("This record belongs to another clinic")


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
