"""Leak regressions L1-L5 from sraisth docs/engineering/09-tenancy.md, plus fail-closed and throttling.

Two clinics (tenants A and B) share one install. A patient at each has the same phone number.
"""

from django.core.cache import cache
from django.test import override_settings
from model_bakery import baker

from care.emr.models.patient import PatientIdentifier, PatientIdentifierConfig
from care.tenancy.models import TenantPatient
from care.utils.tests.base import CareAPITestBase

PHONE = "+919999900001"
SEARCH = "/api/v1/patient/search/"
SEARCH_RETRIEVE = "/api/v1/patient/search_retrieve/"


class TwoClinics(CareAPITestBase):
    def setUp(self):
        super().setUp()
        cache.clear()  # throttle and lockout counters live in the cache
        role = self.create_role_with_permissions([])
        self.user_a, self.user_b = self.create_user(), self.create_user()
        self.facility_a = self.create_facility(user=self.user_a)
        self.facility_b = self.create_facility(user=self.user_b)
        for user, facility in (
            (self.user_a, self.facility_a),
            (self.user_b, self.facility_b),
        ):
            self.attach_role_facility_organization_user(
                self.create_facility_organization(facility), user, role
            )
        self.patient_a = self.create_patient(phone_number=PHONE, year_of_birth=1980)
        self.patient_b = self.create_patient(phone_number=PHONE, year_of_birth=1990)

    def link(self, patient, facility):
        TenantPatient.objects.create(
            patient=patient, tenant=facility.tenant_link.tenant
        )

    def names(self, response):
        return {r["name"] for r in response.json()["results"]}


@override_settings(TENANT_MODE=True)
class TenantModeOnTests(TwoClinics):
    def setUp(self):
        super().setUp()
        self.link(self.patient_a, self.facility_a)
        self.link(self.patient_b, self.facility_b)

    def retrieve_body(self, patient):
        return {
            "phone_number": PHONE,
            "year_of_birth": patient.year_of_birth,
            "partial_id": str(patient.external_id)[:5],
        }

    def test_facility_creation_creates_tenant(self):
        self.assertNotEqual(
            self.facility_a.tenant_link.tenant_id, self.facility_b.tenant_link.tenant_id
        )

    def test_l1_phone_search_only_own_tenant(self):
        self.client.force_authenticate(self.user_b)
        response = self.client.post(SEARCH, {"phone_number": PHONE}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.names(response), {self.patient_b.name})

    def test_l2_search_retrieve_other_tenant_denied(self):
        self.client.force_authenticate(self.user_b)
        other = self.client.post(
            SEARCH_RETRIEVE, self.retrieve_body(self.patient_a), format="json"
        )
        self.assertEqual(other.status_code, 403)
        own = self.client.post(
            SEARCH_RETRIEVE, self.retrieve_body(self.patient_b), format="json"
        )
        self.assertEqual(own.status_code, 200)

    def test_l2_phone_lockout_after_failures(self):
        self.client.force_authenticate(self.user_b)
        wrong = {**self.retrieve_body(self.patient_b), "year_of_birth": 1900}
        for _ in range(5):
            self.assertEqual(
                self.client.post(SEARCH_RETRIEVE, wrong, format="json").status_code, 403
            )
        # even the correct answer is refused once the phone number is locked
        right = self.client.post(
            SEARCH_RETRIEVE, self.retrieve_body(self.patient_b), format="json"
        )
        self.assertEqual(right.status_code, 429)

    def test_l2_user_throttle(self):
        self.client.force_authenticate(self.user_b)
        codes = [
            self.client.post(
                SEARCH_RETRIEVE,
                {
                    "phone_number": f"+91999990{i:04d}",
                    "year_of_birth": 1980,
                    "partial_id": "00000",
                },
                format="json",
            ).status_code
            for i in range(11)
        ]
        self.assertEqual(codes[:10], [403] * 10)
        self.assertEqual(codes[10], 429)

    def test_l3_user_list_only_own_tenant(self):
        self.client.force_authenticate(self.user_b)
        response = self.client.get("/api/v1/users/?limit=100")
        self.assertEqual(response.status_code, 200)
        usernames = {u["username"] for u in response.json()["results"]}
        self.assertIn(self.user_b.username, usernames)
        self.assertNotIn(self.user_a.username, usernames)

    def test_l5_global_identifier_config_search_scoped(self):
        config = baker.make(
            PatientIdentifierConfig, facility=None, status="active", config={}
        )
        PatientIdentifier.objects.create(
            patient=self.patient_a, config=config, value="ID-A-1"
        )
        self.client.force_authenticate(self.user_b)
        response = self.client.post(
            SEARCH,
            {"config": str(config.external_id), "value": "ID-A-1"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["results"], [])

    def test_retrieve_other_tenant_patient_404(self):
        self.client.force_authenticate(self.user_b)
        response = self.client.get(f"/api/v1/patient/{self.patient_a.external_id}/")
        self.assertEqual(response.status_code, 404)

    def test_no_active_tenant_fails_closed(self):
        both = self.create_user()
        role = self.create_role_with_permissions([])
        for facility in (self.facility_a, self.facility_b):
            self.attach_role_facility_organization_user(
                self.create_facility_organization(facility), both, role
            )
        self.client.force_authenticate(both)
        self.assertEqual(
            self.client.post(SEARCH, {"phone_number": PHONE}, format="json").json()[
                "results"
            ],
            [],
        )
        tenant_a = self.facility_a.tenant_link.tenant.external_id
        chosen = self.client.post(
            SEARCH, {"phone_number": PHONE}, format="json", HTTP_X_TENANT=str(tenant_a)
        )
        self.assertEqual(self.names(chosen), {self.patient_a.name})

    def test_x_facility_picks_that_facilitys_clinic(self):
        both = self.create_user()
        role = self.create_role_with_permissions([])
        for facility in (self.facility_a, self.facility_b):
            self.attach_role_facility_organization_user(
                self.create_facility_organization(facility), both, role
            )
        self.client.force_authenticate(both)
        for facility, patient in (
            (self.facility_a, self.patient_a),
            (self.facility_b, self.patient_b),
        ):
            response = self.client.post(
                SEARCH,
                {"phone_number": PHONE},
                format="json",
                HTTP_X_FACILITY=str(facility.external_id),
            )
            self.assertEqual(self.names(response), {patient.name})
        garbage = self.client.post(
            SEARCH, {"phone_number": PHONE}, format="json", HTTP_X_FACILITY="not-a-uuid"
        )
        self.assertEqual(garbage.json()["results"], [])

    def test_foreign_x_facility_header_ignored(self):
        self.client.force_authenticate(self.user_b)
        response = self.client.post(
            SEARCH,
            {"phone_number": PHONE},
            format="json",
            HTTP_X_FACILITY=str(self.facility_a.external_id),
        )
        self.assertEqual(response.json()["results"], [])

    def test_foreign_x_tenant_header_ignored(self):
        self.client.force_authenticate(self.user_b)
        tenant_a = self.facility_a.tenant_link.tenant.external_id
        response = self.client.post(
            SEARCH, {"phone_number": PHONE}, format="json", HTTP_X_TENANT=str(tenant_a)
        )
        self.assertEqual(response.json()["results"], [])

    def test_unassigned_patient_invisible(self):
        TenantPatient.objects.filter(patient=self.patient_b).delete()
        self.client.force_authenticate(self.user_b)
        self.assertEqual(
            self.client.post(SEARCH, {"phone_number": PHONE}, format="json").json()[
                "results"
            ],
            [],
        )


@override_settings(TENANT_MODE=False)
class TenantModeOffTests(TwoClinics):
    def test_upstream_behaviour_unchanged(self):
        self.client.force_authenticate(self.user_b)
        response = self.client.post(SEARCH, {"phone_number": PHONE}, format="json")
        self.assertEqual(
            self.names(response), {self.patient_a.name, self.patient_b.name}
        )
        codes = [
            self.client.post(
                SEARCH_RETRIEVE,
                {"phone_number": PHONE, "year_of_birth": 1900, "partial_id": "00000"},
                format="json",
            ).status_code
            for _ in range(12)
        ]
        self.assertEqual(
            set(codes), {403}
        )  # no throttle or lockout when tenant mode is off
