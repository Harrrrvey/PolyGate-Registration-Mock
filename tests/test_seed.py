"""Verify the expanded seed as a usable business scenario, not just JSON rows."""

import json
import re
from collections import Counter
from pathlib import Path

import pytest

from app.registration import Registration
from app.store import Store, timestamp


def test_expanded_catalogue_and_student_number_contract():
    store = Store()
    seed = store.data
    for collection in ["students", "programmes", "subjects", "offerings", "subject_groups",
                       "personal_windows", "standard_plan_items", "personal_study_plans",
                       "registrations", "waitlist_entries", "requirement_fulfilments"]:
        assert 30 <= len(seed[collection]) <= 50, collection
    students = seed["students"]
    assert len({s["student_id"] for s in students}) == len(students)
    assert len({s["student_id"][2:8] for s in students}) == len(students)
    for student in students:
        assert re.fullmatch(r"[0-9]{8}d", student["student_id"])
        assert int(student["student_id"][:2]) == student["cohort_year"] % 100
        assert student["netid"] == student["student_id"]
        assert student["email"].endswith("@example.invalid")
    provenance = json.loads((Path(__file__).parents[1] / "app/data/MOCK_DATA_SOURCES_v0.4.json").read_text())
    assert set(provenance["subject_sources"]) == {s["subject_code"] for s in seed["subjects"]}
    assert set(provenance["programme_sources"]) == {p["programme_id"] for p in seed["programmes"]}
    assert not any("Mock" in p["name"] for p in seed["programmes"])
    assert not any(s["subject_code"].startswith("MOCK") for s in seed["subjects"])


def test_seeded_registrations_and_queues_are_valid_and_do_not_oversell():
    store = Store()
    reg = Registration(store)
    for student in store.data["students"]:
        sid = student["student_id"]
        active, waiting = reg.active(sid), reg.waiting(sid)
        assert reg.credits(active) <= reg.policy(sid)["max_registered_credits"]
        assert reg.credits(waiting) <= reg.policy(sid)["max_waitlist_credits"]
        assert not ({r["subject_code"] for r in active} & {w["subject_code"] for w in waiting})
        for record in active:
            group, offering = reg.group(record["group_id"])
            assert sid in {s["student_id"] for s in store.data["students"]}
            assert student["programme_id"] in offering["allowed_programme_ids"]
            assert student["academic_career"] in offering["allowed_careers"]
            assert record["component_ids"] in group["allowed_combinations"]
            assert reg.conflicts(record, [r for r in active if r is not record]) is None
            attempt = store.require("academic_attempts", attempt_id=record["attempt_id"])
            assert (attempt["student_id"], attempt["subject_code"], attempt["registration_id"], attempt["result"]) == (
                sid, record["subject_code"], record["registration_id"], "IN_PROGRESS")
        for entry in waiting:
            group = reg.selection(sid, entry, ignore_waitlist=entry["entry_id"])
            assert not reg.has_space(entry, group), entry["entry_id"]
            assert reg.conflicts(entry, active) is None
            assert timestamp(entry["joined_at"]) <= store.now
    for group in store.data["subject_groups"]:
        active = reg.active(group_id=group["group_id"])
        assert len(active) <= group["capacity"]
        assert len(reg.waiting(group_id=group["group_id"])) <= group["waitlist_capacity"]
        for component in group["components"]:
            assert sum(component["component_id"] in r["component_ids"] for r in active) <= component["capacity"]


def test_plans_and_confirmed_results_reference_the_same_student_and_programme():
    store = Store()
    seen = set()
    credits = Counter()
    for plan in store.data["personal_study_plans"]:
        student = store.require("students", student_id=plan["student_id"])
        assert student["programme_id"] == plan["programme_id"]
        for item in plan["items"]:
            assert item["plan_item_id"] not in seen
            seen.add(item["plan_item_id"])
            standard = store.require("standard_plan_items", standard_item_id=item["standard_item_id"])
            requirement = store.require("curriculum_requirements", requirement_id=item["requirement_id"])
            assert standard["programme_id"] == requirement["programme_id"] == student["programme_id"]
            assert standard["subject_code"] == item["subject_code"]
    for fulfilment in store.data["requirement_fulfilments"]:
        student = store.require("students", student_id=fulfilment["student_id"])
        attempt = store.require("academic_attempts", attempt_id=fulfilment["attempt_id"])
        requirement = store.require("curriculum_requirements", requirement_id=fulfilment["requirement_id"])
        assert attempt["student_id"] == student["student_id"]
        assert requirement["programme_id"] == student["programme_id"]
        assert attempt["result"] in {"PASSED", "EXEMPTED"}
        credits[student["student_id"], requirement["requirement_id"]] += fulfilment["credited_credits"]
        assert credits[student["student_id"], requirement["requirement_id"]] <= requirement["required_credits"]


def test_multi_programme_offering_projects_only_the_current_students_requirements(client):
    student = client.app.state.store.data["students"][6]
    response = client.post("/api/v1/dev/mock-sessions", json={"student_id": student["student_id"]})
    assert response.status_code == 201
    token = response.json()["data"]["access_token"]
    response = client.get("/api/v1/semesters/2026-27-sem2/subjects/APSS1A03",
                          headers={"Authorization": "Bearer " + token})
    assert response.status_code == 200
    assert response.json()["data"]["eligibility_for_me"]["eligible_requirement_ids"] == ["req-car-" + student["programme_id"]]
    assert client.post("/api/v1/dev/mock-sessions", json={"student_id": "ug-001"}).status_code == 422


@pytest.mark.parametrize("subject_code", ["APSS1BN12", "APSS1BN14", "AMA1D04"])
def test_other_car_clusters_cannot_satisfy_the_primary_car_a_requirement(client, subject_code):
    session = client.post("/api/v1/dev/mock-sessions", json={"student_id": "24200000d"}).json()["data"]
    headers = {"Authorization": "Bearer " + session["access_token"]}
    response = client.get(f"/api/v1/semesters/2026-27-sem2/subjects/{subject_code}", headers=headers)
    assert response.status_code == 200
    view = response.json()["data"]
    assert view["eligibility_for_me"]["eligible_requirement_ids"] == ["req-free"]
    # The same mapping must govern the requirements-filtered search endpoint.
    response = client.get("/api/v1/semesters/2026-27-sem2/subject-options",
                          headers=headers, params={"q": subject_code, "requirement_id": "req-car"})
    assert response.json()["data"]["items"] == []
