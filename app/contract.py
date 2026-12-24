"""Publish the bundled domain shapes in the generated OpenAPI contract."""

import json
from copy import deepcopy

from fastapi.openapi.utils import get_openapi

from .store import DATA_DIR

STR = {"type": "string"}
INT = {"type": "integer"}
NUM = {"type": "number"}
BOOL = {"type": "boolean"}
TIME = {"type": "string", "format": "date-time"}


def ref(name):
    return {"$ref": f"#/components/schemas/Mock{name}"}


def many(shape):
    return {"type": "array", "items": shape}


def nullable(shape):
    return {"anyOf": [shape, {"type": "null"}]}


def obj(fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def install_contract(app):
    seed_schema = json.loads((DATA_DIR / "MOCK_DATA_SCHEMA_v0.4.json").read_text(encoding="utf-8"))
    models = json.loads(json.dumps(seed_schema["$defs"]).replace("#/$defs/", "#/components/schemas/Mock"))

    def extend(name, fields, remove=()):
        original = deepcopy(models[name]["properties"])
        for key in remove:
            original.pop(key)
        return obj({**original, **fields})

    def paged(item):
        return obj({"items": many(item), "next_cursor": nullable(INT)})

    models["StudentView"] = extend("Student", {"programme_name": STR}, ("email",))
    models["PlanItemView"] = extend("PlanItem", {"historical_in_requested_semester": BOOL,
                                                "academic_status": STR, "registration_id": nullable(STR)})
    models["PlanView"] = extend("PersonalPlan", {"plan_id": nullable(STR), "version": nullable(INT),
                                                "items": many(ref("PlanItemView"))})
    models["RequirementView"] = extend("Requirement", {"completed_credits": NUM, "remaining_credits": NUM})
    models["ComponentView"] = extend("Component", {"enrolled": INT, "available_seats": INT})
    models["GroupView"] = extend("Group", {"components": many(ref("ComponentView")), "enrolled": INT,
                                          "available_seats": INT, "waitlist_count": INT, "waitlist_available": INT})
    models["SubjectView"] = extend("Subject", {"offering": ref("Offering"), "tags": many(ref("Tag")),
        "eligibility_for_me": obj({"programme_allowed": BOOL, "academic_career_allowed": BOOL,
                                   "academically_eligible": BOOL, "eligible_requirement_ids": many(STR),
                                   "can_register": BOOL, "blockers": many(ref("Blocker"))})})
    models["WaitView"] = extend("Waitlist", {"queue_position": nullable(INT), "next_processing_at": nullable(TIME)})
    models["WaitDetail"] = deepcopy(models["WaitView"])
    models["WaitDetail"]["properties"]["registration"] = ref("Registration")
    models["PreviewItemView"] = extend("PreviewItem", {"subject_code": STR})
    models["PreviewView"] = extend("Preview", {"items": many(ref("PreviewItemView")), "blockers": many(ref("Blocker"))})
    models["PreviewView"]["properties"]["target_state"] = obj({"status": STR, "group_id": STR, "component_ids": many(STR)})
    models["SubmissionDetail"] = extend("Submission", {"results": many(extend("SubmissionResult", {"resource_path": STR}))})
    models["RegistrationContext"] = obj({
        "semester_id": STR, "phase": nullable(STR), "window_status": STR, "personal_opens_at": nullable(TIME),
        "closes_at": nullable(TIME), "can_submit_now": BOOL,
        "capabilities": obj({key: BOOL for key in ("browse", "edit_cart", "register", "drop", "cancel_waitlist", "change_component")}),
        "credit_limits": obj({**{key: NUM for key in ("registered_credits", "waitlisted_credits", "max_registered_credits",
            "max_waitlist_credits", "phase_extra_credit_used", "remaining_registered_credits", "remaining_waitlist_credits")},
            "phase_extra_credit_limit": nullable(NUM)}),
        "scope": obj({"enabled_registration_categories": many(STR)}), "rule_version": STR,
    })
    payloads = {
        "A01": ref("StudentView"), "A02": many(ref("Semester")), "A03": ref("RegistrationContext"),
        "A04": obj({"standard_plan": many(ref("StandardPlanItem")), "effective_plan_for_me": ref("PlanView"),
                    "plan_version": nullable(INT), "requirements": many(ref("RequirementView"))}),
        "A05": ref("PlanView"), "A06": many(ref("Adjustment")), "A07": extend("Adjustment", {"plan_item": nullable(ref("PlanItemView"))}),
        "A08": paged(ref("SubjectView")), "A09": ref("SubjectView"), "A10": many(ref("GroupView")), "A11": ref("GroupView"),
        "A12": many(extend("Registration", {"subject": ref("Subject")})),
        "A13": many(extend("Meeting", {"component_id": STR, "subject_code": STR, "group_id": STR, "status": STR, "official": BOOL})),
        "A14": many(ref("WaitView")), "A15": ref("WaitDetail"), "A16": paged(ref("Notification")),
        "A17": ref("Cart"), "A18": extend("CartItem", {"cart_version": INT}), "A19": extend("CartItem", {"cart_version": INT}),
        "A21": ref("PreviewView"), "A22": ref("Submission"), "A23": ref("SubmissionDetail"),
        "A24": ref("PreviewView"), "A25": obj({"result": {"const": "DROPPED"}, "registration_id": STR, "credit_projection": ref("Projection")}),
        "A26": ref("PreviewView"), "A27": obj({"result": {"const": "CANCELLED"}, "entry_id": STR, "credit_projection": ref("Projection")}),
        "X01": many(ref("Tag")), "X02": ref("PreviewView"), "X03": ref("Registration"), "X04": ref("Notification"),
        "X05": obj({"access_token": STR, "expires_at": TIME}),
        "I01": obj({"status": STR, "mode": STR, "storage": STR, "next_top_up_at": nullable(TIME)}),
        "I02": obj({"ready": BOOL, "scenario_id": STR, "generation": INT, "dev_login_enabled": BOOL}),
        "I03": obj({"scenario_id": STR, "generation": INT, "business_time": TIME}),
        "I04": obj({"business_time": TIME, "top_up_run_ids": many(STR), "queue_closed": BOOL}),
        "I05": ref("TopUpRun"),
        "I06": obj({"adjustment": ref("Adjustment"), "plan_version": INT, "plan_item": ref("PlanItem")}),
    }

    def openapi():
        if app.openapi_schema is None:
            document = get_openapi(title=app.title, version=app.version, description=app.description,
                                   routes=app.routes, tags=app.openapi_tags)
            schemas = document["components"]["schemas"]
            schemas.update({f"Mock{name}": value for name, value in models.items()})
            for methods in document["paths"].values():
                for operation in methods.values():
                    name = operation["operationId"]
                    if name not in payloads:
                        continue
                    for param in operation.get("parameters", []):
                        if param["name"] == "Idempotency-Key":
                            param.update(required=True, schema={"type": "string", "minLength": 1, "maxLength": 128})
                    for status, response in operation["responses"].items():
                        if status in {"200", "201"}:
                            response["content"]["application/json"]["schema"] = obj({
                                "success": {"const": True}, "data": payloads[name],
                                "meta": {"$ref": "#/components/schemas/Meta"},
                            })
            app.openapi_schema = document
        return app.openapi_schema

    app.openapi = openapi
