"""The Sraisth demo clinic seed runs, is idempotent, and gives each clinic its own tenant (dev only, ADR 0012)."""

import os
import runpy
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from care.emr.models import MedicationRequest, Patient, TokenBooking
from care.tenancy.models import TenantFacility, TenantPatient
from care.tenancy.utils import user_tenant_ids

SCRIPT = Path(__file__).parent / "scripts" / "sraisth_demo_clinic.py"


@override_settings(DEBUG=True, IS_PRODUCTION=False, TENANT_MODE=True)
@mock.patch.dict(os.environ, {"SRAISTH_DEMO_PASSWORD": "Test-only-1!"})
class SraisthDemoClinicTests(TestCase):
    def test_seed(self):
        runpy.run_path(str(SCRIPT), run_name="__main__")
        runpy.run_path(
            str(SCRIPT), run_name="__main__"
        )  # second run skips both clinics

        links = TenantFacility.objects.filter(
            facility__name__startswith="Sraisth Demo Clinic"
        )
        self.assertEqual(links.values("tenant").distinct().count(), 2)
        for phone_prefix, count in (("+9198000002", 6), ("+9198000003", 4)):
            patients = Patient.objects.filter(phone_number__startswith=phone_prefix)
            self.assertEqual(patients.count(), count)
            self.assertEqual(
                TenantPatient.objects.filter(patient__in=patients)
                .values("tenant")
                .distinct()
                .count(),
                1,
            )
            self.assertEqual(
                TokenBooking.objects.filter(patient__in=patients).count(),
                min(count - 1, 4),
            )
            rx = MedicationRequest.objects.filter(patient__in=patients)
            self.assertEqual(rx.count(), 3)
            self.assertEqual(rx.values("prescription").distinct().count(), 1)

        users = get_user_model().objects
        self.assertEqual(len(user_tenant_ids(users.get(username="demo-visiting"))), 2)
        self.assertEqual(len(user_tenant_ids(users.get(username="demo-doctor"))), 1)
        self.assertFalse(users.get(username="admin").has_usable_password())
        self.assertEqual(user_tenant_ids(users.get(username="admin")), set())
