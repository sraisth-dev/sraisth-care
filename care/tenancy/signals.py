from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from care.facility.models.facility import Facility
from care.tenancy.models import Tenant, TenantFacility


@receiver(post_save, sender=Facility)
def facility_gets_tenant(sender, instance, created, **kwargs):
    # shortcut: every new facility is its own tenant (self-signup clinic); multi-facility tenants are
    # assigned with `manage.py tenancy assign-facility` until the onboarding flow (Phase 1) exists.
    if (
        settings.TENANT_MODE
        and created
        and not TenantFacility.objects.filter(facility=instance).exists()
    ):
        TenantFacility.objects.create(
            facility=instance, tenant=Tenant.objects.create(name=instance.name)
        )
