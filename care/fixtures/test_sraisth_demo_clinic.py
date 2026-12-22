"""The Sraisth demo clinic seed runs, is idempotent, and lands in its own tenant (dev only, sraisth ADR 0012)."""

import os
import runpy
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings

from care.emr.models import MedicationRequest, Patient, TokenBooking
from care.facility.models import Facility
from care.tenancy.models import TenantFacility, TenantPatient

SCRIPT = Path(__file__).parent / "scripts" / "sraisth_demo_clinic.py"


@override_settings(DEBUG=True, IS_PRODUCTION=False, TENANT_MODE=True)
@mock.patch.dict(os.environ, {"SRAISTH_DEMO_PASSWORD": "Test-only-1!"})
class SraisthDemoClinicTests(TestCase):
    def test_seed(self):
        runpy.run_path(str(SCRIPT), run_name="__main__")
        runpy.run_path(str(SCRIPT), run_name="__main__")  # second run is a no-op

        facility = Facility.objects.get(name__startswith="Sraisth Demo Clinic")
        tenant = TenantFacility.objects.get(facility=facility).tenant_id
        patients = Patient.objects.filter(phone_number__startswith="+9198000002")
        self.assertEqual(patients.count(), 6)
        self.assertEqual(
            TenantPatient.objects.filter(
                patient__in=patients, tenant_id=tenant
            ).count(),
            6,
        )
        self.assertEqual(TokenBooking.objects.filter(patient__in=patients).count(), 4)
        rx = MedicationRequest.objects.filter(patient__in=patients)
        self.assertEqual(rx.count(), 3)
        self.assertEqual(rx.values("prescription").distinct().count(), 1)
