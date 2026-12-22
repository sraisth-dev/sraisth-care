"""Sraisth demo clinic (dev only, fictional people): one Indian OPD clinic with a doctor, a receptionist,
patients with Indian phone numbers and addresses, tomorrow's appointments, and a visit with a prescription.

  SRAISTH_DEMO_PASSWORD=... python manage.py load_fixtures --path care/fixtures/scripts/sraisth_demo_clinic.py

Safe to re-run: does nothing if the clinic exists. In TENANT_MODE the clinic becomes its own tenant and every
patient is linked to it. Staff get no government-organisation roles (they cross clinics, sraisth ADR 0009).
On dev it runs as Cloud Run job care-dev-seed with config.settings.demo_seed (sraisth ADR 0012).
"""

import os
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from care.emr.models import Organization
from care.facility.models import Facility
from care.fixtures.constants import DEFAULT_AVAILABILITY
from care.fixtures.context import care_fixture_context
from care.tenancy.models import TenantFacility, TenantPatient

CLINIC = {
    "name": "Sraisth Demo Clinic, Kothrud",
    "description": "Fictional family-medicine OPD clinic used to demonstrate Sraisth Health. Not a real clinic.",
    "facility_type": "Private Hospital",  # upstream list has no small-clinic type
    "address": "Shop 4, Demo Arcade, Karve Road, Kothrud, Pune, Maharashtra",
    "pincode": 411038,
    "latitude": 18.5074,
    "longitude": 73.8077,
    "phone_number": "+912025430000",
    "is_public": False,  # public facilities show in the cross-clinic directory
    "features": [],
}
STAFF = {
    "Doctor": ("demo-doctor", "Meera", "Kulkarni", "female", "Dr", "+919800000101"),
    "Staff": ("demo-reception", "Rahul", "Patil", "male", "", "+919800000102"),
}
# name, gender, date of birth, blood group, address, phone. Numbers are made up (India has no fictional range).
PATIENTS = [
    (
        "Sunita Deshpande",
        "female",
        "1968-03-14",
        "B_positive",
        "12 Mayur Colony, Kothrud",
        "+919800000201",
    ),
    (
        "Arvind Joshi",
        "male",
        "1955-11-02",
        "O_positive",
        "7 Ideal Colony, Kothrud",
        "+919800000202",
    ),
    (
        "Priya Nair",
        "female",
        "1991-07-21",
        "A_positive",
        "Flat 302, Shivtirth Nagar, Paud Road",
        "+919800000203",
    ),
    (
        "Imran Shaikh",
        "male",
        "1984-01-09",
        "AB_positive",
        "B-14 Dahanukar Colony, Kothrud",
        "+919800000204",
    ),
    (
        "Kavita Pawar",
        "female",
        "1979-09-30",
        "O_negative",
        "22 Karve Nagar Lane 3",
        "+919800000205",
    ),
    (
        "Rohan Kulkarni",
        "male",
        "2009-05-17",
        "B_negative",
        "5 Bhusari Colony, Kothrud",
        "+919800000206",
    ),
]
ADDRESS_SUFFIX = ", Pune, Maharashtra"
PINCODE = 411038

ORAL = {"system": "http://snomed.info/sct", "code": "26643006", "display": "Oral route"}
TABLET = {"system": "http://unitsofmeasure.org", "code": "{tbl}", "display": "tablet"}
# SNOMED CT clinical drugs (codes *verify* against SNOMED CT India before reuse outside demo data)
RX = [
    (
        "322236009",
        "Paracetamol 500 mg oral tablet",
        8,
        3,
        "After food, if fever above 100 °F",
        True,
    ),
    (
        "319283006",
        "Amlodipine 5 mg oral tablet",
        24,
        30,
        "Once daily in the morning",
        False,
    ),
    (
        "325278007",
        "Metformin 500 mg oral tablet",
        12,
        30,
        "Twice daily after breakfast and dinner",
        False,
    ),
]


def log(message):
    print(message)  # noqa: T201


def govt_org(base, name, parent=None):
    org = Organization.objects.filter(
        name=name, org_type="govt", parent__external_id=parent
    ).first()
    if org:
        return str(org.external_id)
    meta = {"country": "India", "govt_org_type": "district" if parent else "state"}
    return base.create_organization(
        org_type="govt", name=name, parent=parent, metadata=meta
    ).id


def medication_request(
    encounter_id, doctor_id, code, display, every_h, days, text, as_needed, at
):
    return {
        "encounter": encounter_id,
        "status": "active",
        "intent": "order",
        "category": "outpatient",
        "priority": "routine",
        "do_not_perform": False,
        "medication": {
            "system": "http://snomed.info/sct",
            "code": code,
            "display": display,
        },
        "authored_on": at.isoformat(),
        "requester": doctor_id,
        "dosage_instruction": [
            {
                "sequence": 1,
                "text": text,
                "patient_instruction": text,
                "as_needed_boolean": as_needed,
                "route": ORAL,
                "timing": {
                    "repeat": {
                        "frequency": 1,
                        "period": every_h,
                        "period_unit": "h",
                        "bounds_duration": {"value": days, "unit": "d"},
                    }
                },
                "dose_and_rate": {
                    "type": "ordered",
                    "dose_quantity": {"value": "1", "unit": TABLET},
                },
            }
        ],
        "create_prescription": {
            "name": "OPD prescription",
            "alternate_identifier": f"SRAISTH-DEMO-RX-{encounter_id[:8]}",
        },
    }


def load(base):
    if Facility.objects.filter(name=CLINIC["name"], deleted=False).exists():
        log(f"{CLINIC['name']} exists: nothing to do")
        return
    password = os.environ.get("SRAISTH_DEMO_PASSWORD")
    if not password:
        msg = "Set SRAISTH_DEMO_PASSWORD (dev: Secret Manager demo-password)"
        raise RuntimeError(msg)

    state = govt_org(base, "Maharashtra")
    district = govt_org(base, "Pune", parent=state)
    facility = base.create_facility(district, **CLINIC)
    fid = facility.id
    link = TenantFacility.objects.filter(facility__external_id=fid).first()
    tenant = link and link.tenant_id
    if link:  # the fixture superuser may belong to several clinics: pick this one (X-Tenant)
        base.client.credentials(HTTP_X_TENANT=str(link.tenant.external_id))

    roles = base.get_roles()
    admin_org = next(
        o for o in base.get_facility_organizations(fid) if o.name == "Administration"
    )
    opd = base.create_facility_organization(
        fid,
        name="General OPD",
        org_type="dept",
        description="Family medicine outpatient department.",
    )
    users = {}
    for role, (username, first, last, gender, prefix, phone) in STAFF.items():
        user = base.create_user(
            district,
            username=username,
            first_name=first,
            last_name=last,
            gender=gender,
            prefix=prefix,
            phone_number=phone,
            email=f"{username}@demo.sraisth.invalid",
            password=password,
        )
        for org in (admin_org, opd):
            base.add_user_to_facility_organization(fid, org.id, user.id, roles[role].id)
        users[role] = user
    doctor = users["Doctor"]

    patients = []
    for name, gender, dob, blood, street, phone in PATIENTS:
        p = base.create_patient(
            district,
            name=name,
            gender=gender,
            date_of_birth=dob,
            blood_group=blood,
            address=street + ADDRESS_SUFFIX,
            pincode=PINCODE,
            phone_number=phone,
        )
        if tenant:  # superuser-created patients are not linked automatically
            TenantPatient.objects.get_or_create(
                patient_id=_pk(p.id), defaults={"tenant_id": tenant}
            )
        patients.append(p)

    now = timezone.localtime()
    tomorrow = (now + timedelta(days=1)).date().isoformat()
    base.create_schedule(
        fid,
        resource_type="practitioner",
        resource_id=doctor.id,
        name="Dr Kulkarni OPD",
        valid_from=now.strftime("%Y-%m-%dT00:00:00"),
        valid_to=(now + timedelta(days=30)).strftime("%Y-%m-%dT23:59:59"),
        availabilities=[DEFAULT_AVAILABILITY],
    )
    slots = base.get_slots_for_day(
        fid, resource_type="practitioner", resource_id=doctor.id, day=tomorrow
    )
    notes = [
        "Follow-up: blood pressure",
        "Fever for two days",
        "Diabetes review",
        "New patient",
    ]
    for slot, patient, note in zip(
        slots.get("results", []), patients[1:], notes, strict=False
    ):
        base.create_appointment(fid, slot_id=slot.id, patient_id=patient.id, note=note)

    visit = base.create_encounter(
        patients[0].id,
        fid,
        organizations=[opd.id],
        status="in_progress",
        encounter_class="amb",
        priority="routine",
        period={"start": (now - timedelta(minutes=20)).isoformat()},  # shown as the visit date on the Rx
    )
    url = reverse(
        "medication-request-list", kwargs={"patient_external_id": patients[0].id}
    )
    for code, display, every_h, days, text, as_needed in RX:
        base.post(
            url,
            medication_request(
                visit.id, doctor.id, code, display, every_h, days, text, as_needed, now
            ),
        )
    log(
        f"{CLINIC['name']}: {len(patients)} patients, {len(slots.get('results', [])[:4])} appointments, 1 visit with {len(RX)} medicines"
    )


def _pk(external_id):
    from care.emr.models import Patient

    return Patient.objects.only("id").get(external_id=external_id).id


if __name__ == "__main__":
    with care_fixture_context() as base:
        load(base)
