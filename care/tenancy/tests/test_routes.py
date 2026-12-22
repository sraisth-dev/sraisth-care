"""M3 (sraisth docs/engineering/09-tenancy.md §5): every route is classified, and generated cross-clinic tests.

The generated tests walk config/api_router.py, so a route upstream adds later is tested without editing this file.
Attack state: a clinic-B user with a broad role at B, and an active encounter at B for clinic A's patient
(what POST /encounter/ allowed before M3). In tenant mode none of A's patient data may come back.
"""

import re
import uuid
from pathlib import Path

import yaml
from django.conf import settings
from django.test import override_settings
from rest_framework.routers import SimpleRouter

from care.security.permissions.encounter import EncounterPermissions
from care.security.permissions.patient import PatientPermissions
from care.tenancy.tests.test_isolation import TwoClinics
from config import api_router

ROUTES_FILE = Path(__file__).parents[1] / "routes.yaml"
CLASSES = {
    "tenant",
    "system+tenant",
    "global",
    "auth",
    "patient-portal",
    "pass-through",
}
OK = 200


def router_prefixes() -> list[str]:
    out = []
    for router in vars(api_router).values():
        if isinstance(router, SimpleRouter):
            parent = getattr(router, "parent_regex", "")
            out += [parent + prefix for prefix, _, _ in router.registry]
    return [re.sub(r"\(\?P<(\w+)>[^)]*\)", r"{\1}", p) for p in out]


def nested(root: str) -> list[str]:
    return [p for p in router_prefixes() if p.startswith(root + "/{")]


class RouteClassificationTests(TwoClinics):
    def test_every_route_is_classified(self):
        classified = yaml.safe_load(ROUTES_FILE.read_text())
        missing = sorted(set(router_prefixes()) - set(classified))
        self.assertEqual(missing, [], f"add these routes to {ROUTES_FILE.name}")
        self.assertLessEqual(set(classified.values()), CLASSES)
        self.assertEqual(sorted(set(classified) - set(router_prefixes())), [])


class CrossClinic(TwoClinics):
    def setUp(self):
        super().setUp()
        broad = self.create_role_with_permissions(
            [
                PatientPermissions.can_list_patients.name,
                PatientPermissions.can_view_clinical_data.name,
                PatientPermissions.can_view_questionnaire_responses.name,
                PatientPermissions.can_write_patient.name,
                EncounterPermissions.can_create_encounter.name,
                EncounterPermissions.can_list_encounter.name,
                EncounterPermissions.can_read_encounter.name,
                EncounterPermissions.can_read_encounter_clinical_data.name,
            ]
        )
        self.org_b = org_b = self.create_facility_organization(self.facility_b)
        self.attach_role_facility_organization_user(org_b, self.user_b, broad)
        if settings.TENANT_MODE:  # facilities get a tenant only in tenant mode
            self.link(self.patient_a, self.facility_a)
            self.link(self.patient_b, self.facility_b)
        self.client.force_authenticate(self.user_b)
        with override_settings(
            TENANT_MODE=False
        ):  # the attack, through the API, as before M3
            created = self.client.post(
                "/api/v1/encounter/", self.encounter_body(), format="json"
            )
        self.assertEqual(created.status_code, OK, created.content)

    def encounter_body(self):
        return {
            "patient": str(self.patient_a.external_id),
            "facility": str(self.facility_b.external_id),
            "status": "in_progress",
            "encounter_class": "amb",
            "priority": "routine",
            "organizations": [str(self.org_b.external_id)],
        }

    def url(self, prefix: str) -> str:
        path = prefix.replace("{patient_external_id}", str(self.patient_a.external_id))
        path = path.replace("{facility_external_id}", str(self.facility_a.external_id))
        return "/api/v1/" + re.sub(r"\{\w+\}", lambda _: str(uuid.uuid4()), path) + "/"

    def leaks(self, prefixes) -> list[str]:
        """Routes that answer 200 with rows (some facility lists filter to empty instead of 403)."""
        out = []
        for p in prefixes:
            r = self.client.get(self.url(p))
            if r.status_code == OK and (
                r.json().get("results") or r.json().get("count")
            ):
                out.append(p)
        return out


@override_settings(TENANT_MODE=True)
class CrossClinicTenantModeTests(CrossClinic):
    def test_generated_patient_routes_deny_other_clinic(self):
        prefixes = nested("patient")
        self.assertGreater(len(prefixes), 10)
        # patient routes check access before querying, so any 200 (even an empty list) means access was granted
        granted = [
            p for p in prefixes if self.client.get(self.url(p)).status_code == OK
        ]
        self.assertEqual(granted, [])

    def test_generated_facility_routes_deny_other_clinic(self):
        prefixes = nested("facility")
        self.assertGreater(len(prefixes), 20)
        self.assertEqual(self.leaks(prefixes), [])

    def test_patient_retrieve_and_encounter_list_deny(self):
        a = self.patient_a.external_id
        self.assertIn(self.client.get(f"/api/v1/patient/{a}/").status_code, (403, 404))
        self.assertEqual(
            self.client.get("/api/v1/encounter/", {"patient": a}).status_code, 403
        )
        self.assertIn(
            self.client.get(
                f"/api/v1/facility/{self.facility_a.external_id}/"
            ).status_code,
            (403, 404),
        )

    def test_encounter_create_for_other_clinic_patient_denied(self):
        response = self.client.post(
            "/api/v1/encounter/", self.encounter_body(), format="json"
        )
        self.assertEqual(response.status_code, 403, response.content)

    def test_resource_request_naming_other_clinic_denied(self):
        response = self.client.post(
            "/api/v1/resource/",
            {
                "origin_facility": str(self.facility_a.external_id),
                "assigned_facility": str(self.facility_b.external_id),
                "related_patient": str(self.patient_a.external_id),
                "title": "x",
                "reason": "x",
                "referring_facility_contact_name": "x",
                "referring_facility_contact_number": "+919999900002",
                "status": "pending",
                "category": "patient_care",
                "priority": 1,
                "emergency": False,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403, response.content)


@override_settings(TENANT_MODE=False)
class CrossClinicTenantModeOffTests(CrossClinic):
    """Control: without tenant mode the same attack reads A's data, so the tests above can fail."""

    def test_upstream_behaviour_leaks(self):
        a = self.patient_a.external_id
        self.assertEqual(
            self.client.get(f"/api/v1/patient/{a}/observation/").status_code, OK
        )
        self.assertEqual(
            self.client.get("/api/v1/encounter/", {"patient": a}).status_code, OK
        )
        self.assertIn(
            "facility/{facility_external_id}/users", self.leaks(nested("facility"))
        )
