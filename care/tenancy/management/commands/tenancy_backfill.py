"""Assign tenants to existing facilities and patients. Dry run unless --apply; safe to re-run.

  python manage.py tenancy_backfill           # print what would change
  python manage.py tenancy_backfill --apply

Rules: every facility without a tenant becomes its own tenant. A patient belongs to the tenant of the
facility of their earliest encounter. Patients seen at several tenants are reported (they need a
per-tenant split, 09-tenancy §3.1). Patients with no encounter stay unassigned, which in TENANT_MODE
makes them invisible (fail closed) until assigned.
"""

from collections import Counter

from django.core.management.base import BaseCommand
from django.db import transaction

from care.emr.models.encounter import Encounter
from care.emr.models.patient import Patient
from care.facility.models.facility import Facility
from care.tenancy.models import Tenant, TenantFacility, TenantPatient


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply", action="store_true", help="write changes (default: dry run)"
        )

    def handle(self, *args, apply=False, **options):
        with transaction.atomic():
            new_facilities = 0
            for facility in Facility.objects.filter(tenant_link__isnull=True).order_by(
                "id"
            ):
                TenantFacility.objects.create(
                    facility=facility, tenant=Tenant.objects.create(name=facility.name)
                )
                new_facilities += 1

            stats = Counter()
            for patient in (
                Patient.objects.filter(tenant_link__isnull=True)
                .order_by("id")
                .iterator()
            ):
                tenants = list(
                    Encounter.objects.filter(
                        patient=patient, facility__tenant_link__isnull=False
                    )
                    .order_by("created_date")
                    .values_list("facility__tenant_link__tenant_id", flat=True)
                )
                if not tenants:
                    stats["unassigned (no encounter)"] += 1
                    continue
                TenantPatient.objects.create(patient=patient, tenant_id=tenants[0])
                stats["assigned"] += 1
                if len(set(tenants)) > 1:
                    stats["seen at several tenants (needs split)"] += 1

            self.stdout.write(f"facilities given a tenant: {new_facilities}")
            for k, v in sorted(stats.items()):
                self.stdout.write(f"patients {k}: {v}")
            if not apply:
                transaction.set_rollback(True)
                self.stdout.write(
                    self.style.WARNING("dry run: nothing written (use --apply)")
                )
            else:
                self.stdout.write(self.style.SUCCESS("applied"))
