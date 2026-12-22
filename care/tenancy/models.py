"""Tenants for a shared install (TENANT_MODE). See sraisth docs/engineering/09-tenancy.md.

Tenant membership lives in link tables owned by this app instead of new columns on upstream models,
so upstream migrations stay untouched and merges stay clean.
"""

import uuid

from django.db import models


class Tenant(models.Model):
    external_id = models.UUIDField(default=uuid.uuid4, unique=True, db_index=True)
    name = models.CharField(max_length=1000)  # same as Facility.name
    is_active = models.BooleanField(default=True)
    created_date = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class TenantFacility(models.Model):
    facility = models.OneToOneField(
        "facility.Facility", on_delete=models.CASCADE, related_name="tenant_link"
    )
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="facility_links"
    )

    def __str__(self):
        return f"{self.facility_id} -> {self.tenant_id}"


class TenantPatient(models.Model):
    """One patient record per tenant: the same person at two clinics is two Patient rows."""

    patient = models.OneToOneField(
        "emr.Patient", on_delete=models.CASCADE, related_name="tenant_link"
    )
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="patient_links"
    )

    def __str__(self):
        return f"{self.patient_id} -> {self.tenant_id}"
