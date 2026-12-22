"""Sraisth demo clinics (dev only, fictional people): two Indian OPD clinics in Pune, each with its own doctor,
receptionist and patients (Indian phone numbers and addresses), tomorrow's appointments and one visit with a
prescription. A visiting consultant works at both clinics, to demonstrate the clinic switcher (tenancy M5).

  SRAISTH_DEMO_PASSWORD=... python manage.py load_fixtures --path care/fixtures/scripts/sraisth_demo_clinic.py

Safe to re-run: a clinic that exists is skipped. In TENANT_MODE each clinic is its own tenant and every patient is
linked to it. Staff get no government-organisation roles (they cross clinics, sraisth ADR 0009). The upstream
fixture loader creates superuser "admin" with password "admin"; this script makes its password unusable.
On dev it runs as Cloud Run job care-dev-seed with config.settings.demo_seed (sraisth ADR 0012).
"""

import os
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from care.emr.models import Organization, Patient
from care.emr.models.organization import FacilityOrganizationUser
from care.facility.models import Facility
from care.fixtures.constants import DEFAULT_AVAILABILITY
from care.fixtures.context import care_fixture_context
from care.tenancy.models import TenantFacility, TenantPatient

COMMON = {
    "description": "Fictional family-medicine OPD clinic used to demonstrate Sraisth Health. Not a real clinic.",
    "facility_type": "Private Hospital",  # upstream list has no small-clinic type
    "is_public": False,  # public facilities show in the cross-clinic directory
    "features": [],
}
# Numbers are made up (India has no fictional range): staff +91 98000 001xx, patients 98000 002xx / 003xx.
CLINICS = [
    {
        "facility": {
            **COMMON,
            "name": "Sraisth Demo Clinic, Kothrud",
            "address": "Shop 4, Demo Arcade, Karve Road, Kothrud, Pune, Maharashtra",
            "pincode": 411038,
            "latitude": 18.5074,
            "longitude": 73.8077,
            "phone_number": "+912025430000",
        },
        "staff": [
            (
                "Doctor",
                "demo-doctor",
                "Meera",
                "Kulkarni",
                "female",
                "Dr",
                "+919800000101",
            ),
            ("Staff", "demo-reception", "Rahul", "Patil", "male", "", "+919800000102"),
        ],
        "locality": "Kothrud",
        "pincode": 411038,
        "patients": [
            (
                "Sunita Deshpande",
                "female",
                "1968-03-14",
                "B_positive",
                "12 Mayur Colony",
                "+919800000201",
            ),
            (
                "Arvind Joshi",
                "male",
                "1955-11-02",
                "O_positive",
                "7 Ideal Colony",
                "+919800000202",
            ),
            (
                "Priya Nair",
                "female",
                "1991-07-21",
                "A_positive",
                "Flat 302, Shivtirth Nagar",
                "+919800000203",
            ),
            (
                "Imran Shaikh",
                "male",
                "1984-01-09",
                "AB_positive",
                "B-14 Dahanukar Colony",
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
                "5 Bhusari Colony",
                "+919800000206",
            ),
        ],
    },
    {
        "facility": {
            **COMMON,
            "name": "Sraisth Demo Clinic, Baner",
            "address": "2nd floor, Demo Plaza, Baner Road, Baner, Pune, Maharashtra",
            "pincode": 411045,
            "latitude": 18.5590,
            "longitude": 73.7868,
            "phone_number": "+912025440000",
        },
        "staff": [
            (
                "Doctor",
                "demo-doctor-baner",
                "Sanjay",
                "Iyer",
                "male",
                "Dr",
                "+919800000111",
            ),
            (
                "Staff",
                "demo-reception-baner",
                "Pooja",
                "Gaikwad",
                "female",
                "",
                "+919800000112",
            ),
        ],
        "locality": "Baner",
        "pincode": 411045,
        "patients": [
            (
                "Neha Bhosale",
                "female",
                "1988-12-03",
                "A_negative",
                "9 Pancard Club Road",
                "+919800000301",
            ),
            (
                "Vikram Rao",
                "male",
                "1962-04-26",
                "B_positive",
                "Flat 1104, Baner Heights",
                "+919800000302",
            ),
            (
                "Ayesha Khan",
                "female",
                "1996-08-11",
                "O_positive",
                "17 Balewadi Phata",
                "+919800000303",
            ),
            (
                "Ganesh More",
                "male",
                "1971-02-19",
                "AB_negative",
                "3 Sus Road",
                "+919800000304",
            ),
        ],
    },
]
# Works at both clinics: logs in to a choice of clinic (tenancy M5).
VISITING = ("Doctor", "demo-visiting", "Anil", "Mehta", "male", "Dr", "+919800000121")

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
NOTES = [
    "Follow-up: blood pressure",
    "Fever for two days",
    "Diabetes review",
    "New patient",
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


def user_id(
    base, district, password, role, username, first, last, gender, prefix, phone
):
    existing = get_user_model().objects.filter(username=username).first()
    if existing:
        return str(existing.external_id)
    return base.create_user(
        district,
        username=username,
        first_name=first,
        last_name=last,
        gender=gender,
        prefix=prefix,
        phone_number=phone,
        email=f"{username}@demo.sraisth.invalid",
        password=password,
    ).id


def load_clinic(base, clinic, district, password, now):
    facility = base.create_facility(district, **clinic["facility"])
    fid = facility.id
    link = TenantFacility.objects.filter(facility__external_id=fid).first()
    if link:  # the fixture superuser belongs to several clinics: pick this one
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
    doctor = None
    for role, *details in [*clinic["staff"], VISITING]:
        uid = user_id(base, district, password, role, *details)
        for org in (admin_org, opd):
            base.add_user_to_facility_organization(fid, org.id, uid, roles[role].id)
        doctor = doctor or (uid if role == "Doctor" else None)

    patients = []
    for name, gender, dob, blood, street, phone in clinic["patients"]:
        p = base.create_patient(
            district,
            name=name,
            gender=gender,
            date_of_birth=dob,
            blood_group=blood,
            address=f"{street}, {clinic['locality']}, Pune, Maharashtra",
            pincode=clinic["pincode"],
            phone_number=phone,
        )
        if link:  # superuser-created patients are not linked automatically
            pk = Patient.objects.only("id").get(external_id=p.id).id
            TenantPatient.objects.get_or_create(
                patient_id=pk, defaults={"tenant_id": link.tenant_id}
            )
        patients.append(p)

    tomorrow = (now + timedelta(days=1)).date().isoformat()
    base.create_schedule(
        fid,
        resource_type="practitioner",
        resource_id=doctor,
        name="OPD",
        valid_from=now.strftime("%Y-%m-%dT00:00:00"),
        valid_to=(now + timedelta(days=30)).strftime("%Y-%m-%dT23:59:59"),
        availabilities=[DEFAULT_AVAILABILITY],
    )
    slots = base.get_slots_for_day(
        fid, resource_type="practitioner", resource_id=doctor, day=tomorrow
    )
    booked = list(zip(slots.get("results", []), patients[1:], NOTES, strict=False))
    for slot, patient, note in booked:
        base.create_appointment(fid, slot_id=slot.id, patient_id=patient.id, note=note)

    visit = base.create_encounter(
        patients[0].id,
        fid,
        organizations=[opd.id],
        status="in_progress",
        encounter_class="amb",
        priority="routine",
        period={
            "start": (now - timedelta(minutes=20)).isoformat()
        },  # shown as the visit date on the Rx
    )
    url = reverse(
        "medication-request-list", kwargs={"patient_external_id": patients[0].id}
    )
    for item in RX:
        base.post(url, medication_request(visit.id, doctor, *item, now))
    base.client.credentials()
    # the loader's superuser became a member by creating the clinic; it is not clinic staff
    FacilityOrganizationUser.objects.filter(
        user__username="admin", organization__facility__external_id=fid
    ).delete()
    log(
        f"{clinic['facility']['name']}: {len(patients)} patients, {len(booked)} appointments, 1 visit with Rx"
    )


def load(base):
    password = os.environ.get("SRAISTH_DEMO_PASSWORD")
    if not password:
        msg = "Set SRAISTH_DEMO_PASSWORD (dev: Secret Manager demo-password)"
        raise RuntimeError(msg)
    district = govt_org(base, "Pune", parent=govt_org(base, "Maharashtra"))
    now = timezone.localtime()
    for clinic in CLINICS:
        if Facility.objects.filter(
            name=clinic["facility"]["name"], deleted=False
        ).exists():
            log(f"{clinic['facility']['name']} exists: skipped")
            continue
        load_clinic(base, clinic, district, password, now)
    # the loader's superuser is only used in-process (force_authenticate); never allow password login
    get_user_model().objects.filter(username="admin").update(
        password="!disabled-by-sraisth-seed"
    )


if __name__ == "__main__":
    with care_fixture_context() as base:
        load(base)
