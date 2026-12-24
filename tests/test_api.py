from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

ROOT = "/api/v1"
SEMESTER = "2026-27-sem2"
TERM = f"{ROOT}/semesters/{SEMESTER}"
OPS = {"Authorization": "Bearer test-operator"}
CAR1 = "APSS1A07"
CAR2 = "APSS1A08"


def data(response, status=200):
    assert response.status_code == status, response.text
    envelope = response.json()
    assert envelope["success"] is True and envelope["meta"]["mock"] is True
    assert response.headers["X-Request-ID"] == envelope["meta"]["request_id"]
    return envelope["data"]


def error(response, status, code):
    assert response.status_code == status, response.text
    envelope = response.json()
    assert envelope["success"] is False and envelope["meta"]["mock"] is True
    assert envelope["error"]["code"] == code, envelope
    return envelope["error"]


def login(client, student="24200000d", *, group=None):
    headers = {} if group is None else {"X-Demo-Group": str(group)}
    session = data(client.post(f"{ROOT}/dev/mock-sessions", headers=headers, json={"student_id": student}), 201)
    return {**headers, "Authorization": "Bearer " + session["access_token"]}


def keyed(headers, key):
    return {**headers, "Idempotency-Key": key}


def add(client, headers, subject=CAR1, components=None, on_full="WAITLIST_IF_AVAILABLE"):
    return client.post(f"{TERM}/cart/items", headers=headers, json={
        "subject_code": subject, "group_id": "grp-" + subject,
        "component_ids": components or (["car1-lec", "car1-tut2"] if subject == CAR1 else ["car2-lec"]),
        "on_full": on_full,
    })


def preview(client, headers):
    cart = data(client.get(f"{TERM}/cart", headers=headers))
    return data(client.post(f"{TERM}/cart/previews", headers=headers, json={"cart_version": cart["version"]}))


def submit(client, headers, check, key="submit"):
    return client.post(f"{TERM}/cart/submissions", headers=keyed(headers, key), json={
        "preview_id": check["preview_id"], "cart_version": check["cart_version"], "user_confirmed": True,
    })


def confirm_action(client, headers, prefix, preview_path, final_path, key, request=None):
    check = data(client.post(prefix + "/" + preview_path, headers=headers, json=request))
    assert check["can_submit"], check
    return client.post(prefix + "/" + final_path, headers=keyed(headers, key),
                       json={"preview_id": check["preview_id"], "user_confirmed": True})


def drop_holder(client, *, group=None):
    holder = login(client, "24200002d", group=group)
    return data(confirm_action(client, holder, f"{ROOT}/registrations/reg-holder", "drop-previews", "drops", "drop-holder"), 201)


def advance(client, time, key="clock"):
    return client.post("/internal/mock-clock/advances", headers=keyed(OPS, key), json={"to_business_time": time})


def test_openapi_describes_all_39_operations_and_ui_assets(client):
    spec = client.get("/openapi.json").json()
    ops = {route["operationId"]: route for path in spec["paths"].values() for route in path.values()}
    expected = {f"A{i:02}" for i in range(1, 28)} | {f"X{i:02}" for i in range(1, 7)} | {f"I{i:02}" for i in range(1, 7)}
    assert set(ops) == expected
    for operation in ops.values():
        params = [p for p in operation["parameters"] if p["name"] == "X-Demo-Group"]
        assert len(params) == 1 and params[0]["in"] == "header" and not params[0]["required"]
    assert "201" in ops["A22"]["responses"]
    assert "204" in ops["A20"]["responses"]
    assert ops["A01"]["security"] == [{"SandboxBearer": []}]
    assert any(p["name"] == "Idempotency-Key" and p["required"] for p in ops["A22"]["parameters"])
    response_schema = ops["A22"]["responses"]["201"]["content"]["application/json"]["schema"]
    assert response_schema["properties"]["data"]["$ref"] == "#/components/schemas/MockSubmission"
    assert client.get("/").status_code == 200
    assert "选课评审台" in client.get("/").text
    assert client.get("/assets/review.js").status_code == 200
    assert client.get("/assets/style.css").status_code == 200
    assert data(client.get("/health/live"))["mode"] == "mock"
    assert data(client.get("/health/ready"))["ready"]


def test_identity_isolation_and_dev_login_default_disabled(client):
    error(client.get(f"{ROOT}/me"), 401, "AUTHENTICATION_REQUIRED")
    with TestClient(create_app()) as closed:
        error(closed.post(f"{ROOT}/dev/mock-sessions", json={"student_id": "24200000d"}), 404, "DEV_LOGIN_DISABLED")
    h = login(client)
    assert data(client.get(f"{ROOT}/me", headers=h))["award_level"] == "BACHELOR"
    error(client.get(f"{ROOT}/waitlist-entries/wait-ahead", headers=h), 404, "RESOURCE_NOT_FOUND")
    error(client.post(f"{ROOT}/registrations/reg-holder/drop-previews", headers=h), 404, "RESOURCE_NOT_FOUND")
    error(client.post("/internal/waitlist-top-up-runs", headers=keyed(h, "bad"),
                      json={"semester_id": SEMESTER}), 403, "OPERATOR_REQUIRED")
    assert client.delete(f"{ROOT}/dev/mock-sessions/current", headers=h).status_code == 204
    error(client.get(f"{ROOT}/me", headers=h), 401, "AUTHENTICATION_REQUIRED")


def test_polygate_gateway_prefix_supports_docs_assets_and_api(client):
    prefix = "/student-c/subject-registration-mock"
    gateway = {"X-Forwarded-Prefix": prefix + "/"}

    page = client.get("/", headers=gateway)
    assert page.status_code == 200
    assert f'<base href="{prefix}/">' in page.text
    assert client.get("/assets/review.js", headers=gateway).status_code == 200
    assert client.get("/assets/style.css", headers=gateway).status_code == 200
    assert f"{prefix}/openapi.json" in client.get("/docs", headers=gateway).text
    assert client.get("/openapi.json", headers=gateway).json()["servers"] == [{"url": prefix}]
    assert "servers" not in client.get("/openapi.json").json()

    session = client.post(f"{ROOT}/dev/mock-sessions", headers=gateway, json={"student_id": "24200000d"})
    token = data(session, 201)["access_token"]
    me = client.get(f"{ROOT}/me", headers={**gateway, "Authorization": f"Bearer {token}"})
    assert data(me)["student_id"] == "24200000d"
    assert me.headers["Cache-Control"] == "no-store"

    invalid = client.get("/", headers={"X-Forwarded-Prefix": "//other.example"})
    assert '<base href="/">' in invalid.text


@pytest.mark.parametrize("student,career,award,can_submit", [
    ("26200003d", "TPG", "MASTER", False),
    ("25200004d", "RPG", "MPHIL", True),
    ("24200005d", "RPG", "PHD", True),
])
def test_personal_windows_and_programme_access(client, student, career, award, can_submit):
    h = login(client, student)
    record = data(client.get(f"{ROOT}/me", headers=h))
    assert (record["academic_career"], record["award_level"]) == (career, award)
    context = data(client.get(f"{TERM}/registration-context", headers=h))
    assert context["can_submit_now"] is can_submit
    assert data(client.get(f"{TERM}/subject-options", headers=h))["items"] == []
    error(add(client, h), 403, "SUBJECT_NOT_ALLOWED_FOR_PROGRAMME")
    if not can_submit:
        check = preview(client, h)
        assert check["blockers"][0]["code"] == "REGISTRATION_NOT_OPEN"
        error(submit(client, h, check), 409, "REGISTRATION_NOT_OPEN")


def test_catalogue_plan_and_tags(client):
    h = login(client)
    assert [s["semester_id"] for s in data(client.get(f"{ROOT}/semesters", headers=h))] == [SEMESTER]
    error(client.get(f"{ROOT}/semesters/2027-28-sem1/subject-options", headers=h), 404, "SEMESTER_NOT_ACTIVE")
    result = data(client.get(f"{TERM}/subject-options?requirement_type=FREE_ELECTIVE&tag_code=A&limit=1", headers=h))
    assert result["items"][0]["subject_code"] == "APSS1A03" and result["next_cursor"] == 1
    next_page = data(client.get(f"{TERM}/subject-options?requirement_type=FREE_ELECTIVE&tag_code=A&cursor=1&limit=1", headers=h))
    assert next_page["items"][0]["subject_code"] == "APSS1A04"
    subject = data(client.get(f"{TERM}/subjects/{CAR1}", headers=h))
    assert set(subject["eligibility_for_me"]["eligible_requirement_ids"]) == {"req-car", "req-free"}
    groups = data(client.get(f"{TERM}/subjects/{CAR1}/groups", headers=h))
    assert groups[0]["available_seats"] == 2
    group = data(client.get(f"{TERM}/subject-groups/grp-{CAR1}", headers=h))
    assert len(group["allowed_combinations"]) == 4
    assert data(client.get(f"{ROOT}/subject-tag-definitions?taxonomy_version=mock-2025", headers=h))[0]["code"] == "A"
    req = data(client.get(f"{TERM}/curriculum-requirements", headers=h))
    assert [i["subject_code"] for i in req["standard_plan"]] == ["COMP1010"]
    assert len(req["effective_plan_for_me"]["items"]) == 2
    assert all(r["completed_credits"] == 0 for r in req["requirements"])
    assert data(client.get(f"{ROOT}/me/study-plan?semester_id=2027-28-sem1", headers=h))["items"] == []
    historical = data(client.get(f"{ROOT}/me/study-plan?semester_id=2027-28-sem1&include_history=true", headers=h))
    assert historical["items"][0]["historical_in_requested_semester"] is True
    assert data(client.get(f"{ROOT}/me/study-plan-adjustments?approval_status=APPROVED", headers=h))[0]["adjustment_id"] == "adj-001"
    assert data(client.get(f"{ROOT}/me/study-plan-adjustments/adj-001", headers=h))["plan_item"]["plan_item_id"] == "pi-advance"


def test_registration_idempotency_and_complete_component_occupancy(client):
    h = login(client)
    assert data(client.get(f"{TERM}/registration-context", headers=h))["credit_limits"]["registered_credits"] == 6
    item = data(add(client, h), 201)
    assert item["cart_version"] == 1
    check = preview(client, h)
    assert check["can_submit"] and check["credit_projection"]["registered_after"] == 9
    first = data(submit(client, h, check), 201)
    assert data(submit(client, h, check), 201) == first
    reg_id = first["results"][0]["registration_id"]
    submitted = data(client.get(f"{ROOT}/registration-submissions/{first['submission_id']}", headers=h))
    assert submitted["results"][0]["registration_id"] == reg_id
    other = login(client, "24200001d")
    error(client.get(f"{ROOT}/registration-submissions/{first['submission_id']}", headers=other), 404, "RESOURCE_NOT_FOUND")
    regs = data(client.get(f"{TERM}/registrations", headers=h))
    assert len(regs) == 3
    assert next(r for r in regs if r["registration_id"] == reg_id)["component_ids"] == ["car1-lec", "car1-tut2"]
    schedule = data(client.get(f"{TERM}/timetable", headers=h))
    assert len([row for row in schedule if row["subject_code"] == CAR1]) == 2
    view = data(client.get(f"{TERM}/subject-groups/grp-{CAR1}", headers=h))
    assert view["enrolled"] == 1
    assert next(c for c in view["components"] if c["component_id"] == "car1-tut2")["available_seats"] == 0
    error(client.post(f"{TERM}/cart/submissions", headers=keyed(h, "submit"),
                      json={"preview_id": check["preview_id"], "cart_version": 2, "user_confirmed": True}),
          409, "IDEMPOTENCY_KEY_REUSED")


def test_component_conflict_and_cart_versioning(client):
    h = login(client)
    error(add(client, h, components=["car1-lec", "car1-tut1", "car1-tut2"]), 422, "COMPONENT_SELECTION_INVALID")
    item = data(add(client, h, components=["car1-lec", "car1-tut1"]), 201)
    blocked = preview(client, h)
    assert not blocked["can_submit"] and blocked["items"][0]["blockers"][0]["code"] == "TIMETABLE_CONFLICT"
    error(submit(client, h, blocked), 409, "TIMETABLE_CONFLICT")
    path = f"{TERM}/cart/items/{item['item_id']}"
    error(client.patch(path, headers=h, json={"component_ids": ["car1-lec", "car1-tut2"], "expected_cart_version": 0}),
          409, "CART_VERSION_CONFLICT")
    patched = data(client.patch(path, headers=h, json={"component_ids": ["car1-lec", "car1-tut2"], "expected_cart_version": 1}))
    assert patched["cart_version"] == 2
    error(submit(client, h, blocked), 409, "PREVIEW_STALE")
    assert client.delete(path + "?expected_cart_version=2", headers=h).status_code == 204
    assert data(client.get(f"{TERM}/cart", headers=h))["items"] == []
    assert len(data(client.get(f"{TERM}/registrations", headers=h))) == 2


def test_full_waitlist_cancel_drop_then_scheduled_promotion(client):
    h = login(client)
    data(add(client, h), 201)
    data(add(client, h, CAR2), 201)
    check = preview(client, h)
    result = data(submit(client, h, check, "mixed"), 201)
    assert [item["outcome"] for item in result["results"]] == ["REGISTERED", "WAITLISTED"]
    wait_id = result["results"][1]["waitlist_entry_id"]
    assert data(client.get(f"{TERM}/waitlist-entries", headers=h))[0]["queue_position"] == 2
    assert all(row["subject_code"] != CAR2 for row in data(client.get(f"{TERM}/timetable", headers=h)))
    assert any(not row["official"] for row in data(client.get(f"{TERM}/timetable?include_waitlisted=true", headers=h)))
    ahead = login(client, "24200001d")
    data(confirm_action(client, ahead, f"{ROOT}/waitlist-entries/wait-ahead", "cancellation-previews", "cancellations", "cancel"), 201)
    assert data(client.get(f"{ROOT}/waitlist-entries/{wait_id}", headers=h))["queue_position"] == 1
    assert drop_holder(client)["result"] == "DROPPED"
    assert data(client.get(f"{ROOT}/waitlist-entries/{wait_id}", headers=h))["status"] == "WAITLISTED"
    assert data(client.get(f"{ROOT}/notifications", headers=h))["items"] == []
    run = data(advance(client, "2027-01-04T11:00:00+08:00"))
    assert len(run["top_up_run_ids"]) == 1
    enrolled = data(client.get(f"{ROOT}/waitlist-entries/{wait_id}", headers=h))
    assert enrolled["status"] == "ENROLLED" and enrolled["queue_position"] is None
    assert enrolled["registration"]["source"] == "WAITLIST_PROMOTION"
    limits = data(client.get(f"{TERM}/registration-context", headers=h))["credit_limits"]
    assert (limits["registered_credits"], limits["waitlisted_credits"]) == (12, 0)
    notification = data(client.get(f"{ROOT}/notifications?read=false", headers=h))["items"][0]
    assert notification["recipient"].endswith(".invalid")
    assert notification["related_registration_id"] == enrolled["registration_id"]
    read = data(client.patch(f"{ROOT}/notifications/{notification['notification_id']}", headers=h, json={"read": True}))
    assert read["read_at"]
    extra = data(client.post("/internal/waitlist-top-up-runs", headers=keyed(OPS, "manual"),
                             json={"semester_id": SEMESTER}), 201)
    assert extra["enrolled_entry_ids"] == []
    assert len(data(client.get(f"{ROOT}/notifications", headers=h))["items"]) == 1


def test_promotion_skips_candidate_who_lost_eligibility(client):
    h = login(client)
    data(add(client, h, CAR2), 201)
    wait_id = data(submit(client, h, preview(client, h)), 201)["results"][0]["waitlist_entry_id"]
    # A synthetic rule change between queue entry and the next scheduled run.
    store = client.app.state.store
    store.require("subjects", subject_code=CAR2)["prerequisite_codes"] = ["COMP1011"]
    drop_holder(client)
    data(advance(client, "2027-01-04T11:00:00+08:00"))
    ahead = login(client, "24200001d")
    skipped = data(client.get(f"{ROOT}/waitlist-entries/wait-ahead", headers=ahead))
    assert skipped["status"] == "WAITLISTED" and skipped["last_blockers"][0]["code"] == "PREREQUISITE_NOT_MET"
    assert data(client.get(f"{ROOT}/waitlist-entries/{wait_id}", headers=h))["status"] == "ENROLLED"


def test_checkout_cannot_exceed_either_credit_limit(client):
    h = login(client)
    policy = client.app.state.store.require("policies", policy_id="policy-ug")
    policy.update(max_registered_credits=6, max_waitlist_credits=2)
    data(add(client, h), 201)
    data(add(client, h, CAR2), 201)
    check = preview(client, h)
    assert not check["can_submit"]
    assert {b["code"] for b in check["blockers"]} == {"REGISTERED_CREDIT_LIMIT_EXCEEDED", "WAITLIST_CREDIT_LIMIT_EXCEEDED"}
    error(submit(client, h, check), 409, "REGISTERED_CREDIT_LIMIT_EXCEEDED")
    assert len(data(client.get(f"{TERM}/registrations", headers=h))) == 2
    assert data(client.get(f"{TERM}/waitlist-entries", headers=h)) == []


def test_stale_or_expired_preview_cannot_change_state(client):
    h = login(client)
    data(add(client, h), 201)
    check = preview(client, h)
    error(client.post(f"{TERM}/cart/submissions", headers=keyed(h, "unconfirmed"),
                      json={"preview_id": check["preview_id"], "cart_version": 1, "user_confirmed": False}),
          422, "CONFIRMATION_REQUIRED")
    data(advance(client, "2027-01-04T10:35:00+08:00"))
    error(submit(client, h, check), 409, "PREVIEW_EXPIRED")
    assert len(data(client.get(f"{TERM}/registrations", headers=h))) == 2


def test_atomic_component_swap_and_preassigned_drop_block(client):
    h = login(client)
    preassigned = data(client.post(f"{ROOT}/registrations/reg-core/drop-previews", headers=h))
    assert preassigned["blockers"][0]["code"] == "PREASSIGNED_DROP_APPROVAL_REQUIRED"
    error(client.post(f"{ROOT}/registrations/reg-core/drops", headers=keyed(h, "drop-core"),
                      json={"preview_id": preassigned["preview_id"], "user_confirmed": True}),
          409, "PREASSIGNED_DROP_APPROVAL_REQUIRED")
    data(add(client, h), 201)
    reg_id = data(submit(client, h, preview(client, h)), 201)["results"][0]["registration_id"]
    prefix = f"{ROOT}/registrations/{reg_id}"
    target = {"group_id": f"grp-{CAR1}", "component_ids": ["car1-lec", "car1-tut1"]}
    blocked = data(client.post(prefix + "/component-change-previews", headers=h, json=target))
    assert blocked["blockers"][0]["code"] == "TIMETABLE_CONFLICT"
    error(client.post(prefix + "/component-changes", headers=keyed(h, "conflict"),
                      json={"preview_id": blocked["preview_id"], "user_confirmed": True}), 409, "TIMETABLE_CONFLICT")
    assert next(r for r in data(client.get(f"{TERM}/registrations", headers=h))
                if r["registration_id"] == reg_id)["component_ids"] == ["car1-lec", "car1-tut2"]
    target["component_ids"] = ["car1-lec", "car1-tut3"]
    swapped = data(confirm_action(client, h, prefix, "component-change-previews", "component-changes", "swap", target), 201)
    assert swapped["component_ids"] == target["component_ids"]
    group = data(client.get(f"{TERM}/subject-groups/grp-{CAR1}", headers=h))
    assert group["enrolled"] == 1
    assert next(c for c in group["components"] if c["component_id"] == "car1-tut2")["available_seats"] == 1


def test_concurrent_submissions_do_not_oversell_last_seat(client):
    a, b = login(client), login(client, "24200001d")
    data(confirm_action(client, b, f"{ROOT}/waitlist-entries/wait-ahead", "cancellation-previews", "cancellations", "withdraw-ahead"), 201)
    drop_holder(client)
    data(add(client, a, CAR2, on_full="REJECT"), 201)
    data(add(client, b, CAR2, on_full="REJECT"), 201)
    pa, pb = preview(client, a), preview(client, b)
    assert pa["can_submit"] and pb["can_submit"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(submit, client, h, p, "race") for h, p in [(a, pa), (b, pb)]]
        responses = [job.result() for job in jobs]
    assert sorted(r.status_code for r in responses) == [201, 409]
    error(next(r for r in responses if r.status_code == 409), 409, "PREVIEW_STALE")
    assert data(client.get(f"{TERM}/subject-groups/grp-{CAR2}", headers=a))["enrolled"] == 1


def test_approved_deferral_preserves_history_and_invalidates_preview(client):
    h = login(client)
    data(add(client, h), 201)
    check = preview(client, h)
    body = {
        "adjustment_id": "adj-defer-test", "student_id": "24200000d", "plan_item_id": "pi-core",
        "type": "DEFER", "from_semester_id": SEMESTER, "to_semester_id": "2027-28-sem1",
        "expected_plan_version": 2,
        "approval": {"approval_reference": "MOCK-DEFER-TEST", "approved_by": "mock-dept",
                     "approved_at": "2027-01-04T10:00:00+08:00", "reason_code": "DEFER_TEST",
                     "source": "SYNTHETIC_IMPORT"},
    }
    error(client.post("/internal/study-plan-adjustments", headers=keyed(OPS, "defer"), json=body),
          409, "ADJUSTMENT_ACTIVE_REGISTRATION")
    body["drop_existing"] = True
    result = data(client.post("/internal/study-plan-adjustments", headers=keyed(OPS, "defer"), json=body), 201)
    assert data(client.post("/internal/study-plan-adjustments", headers=keyed(OPS, "defer"), json=body), 201) == result
    assert result["plan_version"] == 3
    assert data(client.get(f"{TERM}/registrations?status=DROPPED", headers=h))[0]["registration_id"] == "reg-core"
    assert data(client.get(f"{ROOT}/me/study-plan?semester_id=2027-28-sem1", headers=h))["items"][0]["plan_item_id"] == "pi-core"
    assert [item["plan_item_id"] for item in data(client.get(f"{ROOT}/me/study-plan?semester_id={SEMESTER}", headers=h))["items"]] == ["pi-advance"]
    error(submit(client, h, check), 409, "PREVIEW_STALE")


def test_final_round_expiry_and_reset_revoke_old_sessions(client):
    h = login(client, "24200001d")
    result = data(advance(client, "2027-01-08T00:00:00+08:00"))
    assert result["queue_closed"]
    assert data(client.get(f"{ROOT}/waitlist-entries/wait-ahead", headers=h))["status"] == "EXPIRED"
    assert not data(client.get(f"{TERM}/registration-context", headers=h))["can_submit_now"]
    path = "/internal/mock-scenarios/registration-demo/reset"
    first = data(client.post(path, headers=keyed(OPS, "reset"), json={"expected_generation": 1}))
    assert first["generation"] == 2
    assert data(client.post(path, headers=keyed(OPS, "reset"), json={"expected_generation": 1})) == first
    error(client.get(f"{ROOT}/me", headers=h), 401, "AUTHENTICATION_REQUIRED")
    fresh = login(client, "24200001d")
    assert data(client.get(f"{ROOT}/waitlist-entries/wait-ahead", headers=fresh))["queue_position"] == 1


def test_http_validation_errors_and_trace_id(client):
    h = login(client)
    response = client.post(f"{TERM}/cart/items", headers={**h, "X-Request-ID": "review-01"}, json={"bad": True})
    error(response, 422, "VALIDATION_ERROR")
    assert response.headers["X-Request-ID"] == "review-01"
    error(client.get(f"{ROOT}/does-not-exist", headers=h), 404, "RESOURCE_NOT_FOUND")
    error(client.post(f"{ROOT}/me", headers=h), 405, "METHOD_NOT_ALLOWED")


def join_full_class(client, group):
    h = login(client, group=group)
    data(add(client, h, CAR2), 201)
    result = data(submit(client, h, preview(client, h)), 201)["results"][0]
    assert result["outcome"] == "WAITLISTED"
    return h, result["waitlist_entry_id"]


def cancel_ahead(client, group):
    ahead = login(client, "24200001d", group=group)
    data(confirm_action(client, ahead, f"{ROOT}/waitlist-entries/wait-ahead",
                        "cancellation-previews", "cancellations", "cancel"), 201)


def test_two_demo_groups_independently_release_the_same_seat_and_reset(client):
    with ThreadPoolExecutor(max_workers=2) as pool:
        (a, first), (b, second) = pool.map(lambda number: join_full_class(client, number), [1, 2])
    assert first != second

    def state(h):
        group = data(client.get(f"{TERM}/subject-groups/grp-{CAR2}", headers=h))
        queue = data(client.get(f"{TERM}/waitlist-entries", headers=h))
        timetable = data(client.get(f"{TERM}/timetable", headers=h))
        notices = data(client.get(f"{ROOT}/notifications", headers=h))["items"]
        return (group["available_seats"], [w["queue_position"] for w in queue],
                any(m["subject_code"] == CAR2 and m["official"] for m in timetable), len(notices))

    assert state(a) == state(b) == (0, [2], False, 0)
    error(client.get(f"{ROOT}/waitlist-entries/{first}", headers=b), 404, "RESOURCE_NOT_FOUND")
    for number, h in [(1, a), (2, b)]:
        cancel_ahead(client, number)
        assert state(h) == (0, [1], False, 0)
        drop_holder(client, group=number)
        assert state(h) == (1, [1], False, 0)
        ops = {**OPS, "X-Demo-Group": str(number)}
        target = data(client.get("/health/live", headers=ops))["next_top_up_at"]
        assert target == "2027-01-04T11:00:00+08:00"
        run = data(client.post("/internal/mock-clock/advances", headers=keyed(ops, "clock"),
                               json={"to_business_time": target}))
        assert len(run["top_up_run_ids"]) == 1
        assert state(h) == (0, [], True, 1)
        if number == 1:
            assert state(b) == (0, [2], False, 0)
            assert state(login(client)) == (0, [], False, 0)

    reset = "/internal/mock-scenarios/registration-demo/reset"
    result = data(client.post(reset, headers=keyed({**OPS, "X-Demo-Group": "1"}, "reset"),
                              json={"expected_generation": 1}))
    assert result["generation"] == 2
    error(client.get(f"{ROOT}/me", headers=a), 401, "AUTHENTICATION_REQUIRED")
    assert state(login(client, group=1)) == (0, [], False, 0)
    assert state(b) == (0, [], True, 1)
    assert data(client.get("/health/ready", headers=b))["generation"] == 1


def test_demo_group_sessions_carts_and_previews_do_not_cross_groups(client):
    a, b = login(client, group=32), login(client, group=1)
    error(client.get(f"{ROOT}/me", headers={"Authorization": a["Authorization"]}), 401, "AUTHENTICATION_REQUIRED")
    error(client.get(f"{ROOT}/me", headers={**a, "X-Demo-Group": "1"}), 401, "AUTHENTICATION_REQUIRED")
    data(add(client, a), 201)
    assert data(client.get(f"{TERM}/cart", headers=b))["items"] == []
    data(add(client, b), 201)
    check = preview(client, a)
    error(submit(client, b, check), 409, "INVALID_PREVIEW")
    data(submit(client, a, check), 201)
    data(submit(client, b, preview(client, b)), 201)
    legacy = login(client)
    assert data(client.get(f"{ROOT}/me", headers={**legacy, "X-Demo-Group": "0"}))["student_id"] == "24200000d"


def test_invalid_or_ambiguous_demo_group_cannot_fall_back_to_shared_state(client):
    for value in ["-1", "33", "01", "foo", "", "1.0"]:
        assert client.get("/health/ready", headers={"X-Demo-Group": value}).status_code == 422
    assert client.get("/health/ready", headers=[("X-Demo-Group", "1"), ("X-Demo-Group", "2")]).status_code == 422


def test_unattended_promotion_only_runs_for_the_numbered_group_that_released_a_seat(monkeypatch):
    monkeypatch.setattr("app.scenarios.AUTO_TOP_UP_SECONDS", 0)
    with TestClient(create_app(dev_mode=True)) as client:
        h, entry_id = join_full_class(client, 3)
        other, other_id = join_full_class(client, 4)
        cancel_ahead(client, 3)
        drop_holder(client, group=3)
        enrolled = data(client.get(f"{ROOT}/waitlist-entries/{entry_id}", headers=h))
        assert enrolled["registration"]["source"] == "WAITLIST_PROMOTION"
        assert len(data(client.get(f"{ROOT}/notifications", headers=h))["items"]) == 1
        assert data(client.get(f"{ROOT}/waitlist-entries/{other_id}", headers=other))["queue_position"] == 2
        error(client.post("/internal/waitlist-top-up-runs", headers=keyed(h, "try"),
                          json={"semester_id": SEMESTER}), 403, "OPERATOR_REQUIRED")
        drop_holder(client)
        assert data(client.get("/health/live"))["next_top_up_at"] == "2027-01-04T11:00:00+08:00"
