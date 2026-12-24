import logging
import os
import re
from copy import deepcopy
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response, Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from .contract import install_contract
from .models import (AdjustmentInput, CartConfirmation, CartItemInput, CartPatch, CartPreviewInput,
                     ClockInput, Confirmation, Failure, MarkRead, ResetInput, Selection, SessionInput,
                     Success, TopUpInput)
from .planning import apply_adjustment, curriculum, study_plan
from .scenarios import AUTO_TOP_UP_SECONDS, MAX_DEMO_GROUP, DemoGroup
from .store import Problem, new_id

UI_DIR = Path(__file__).with_name("ui")
LOG = logging.getLogger("polygate")
Bearer = HTTPBearer(auto_error=False, scheme_name="SandboxBearer")
Key = Annotated[str | None, Header(alias="Idempotency-Key")]
PageLimit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[int, Query(ge=0)]
PUBLIC_PREFIX = re.compile(
    r"/(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[a-z0-9][a-z0-9-]*/[a-z][a-z0-9-]*)"
)


def create_app(*, dev_mode=False, operator_token=None):
    default = DemoGroup()
    demo_groups = {0: default}
    unattended = dev_mode and not operator_token
    app = FastAPI(title="PolyGate Subject Registration Mock", version="0.4.1",
                  description="合成学生及单学期选课场景。全部业务动作仅写入进程内 Mock 数据。",
                  openapi_tags=[{"name": "学生"}, {"name": "课程"}, {"name": "选课"},
                                {"name": "候补与退选"}, {"name": "扩展"}, {"name": "运维"}])
    app.state.store = default.store

    async def select_group(request: Request, number: Annotated[int, Header(
        alias="X-Demo-Group", ge=0, le=MAX_DEMO_GROUP,
        description="同组所有请求使用同一编号。省略或填 0 进入原始共享场景。",
    )] = 0):
        values = request.headers.getlist("X-Demo-Group")
        if values and values != [str(number)]:
            raise Problem(422, "INVALID_DEMO_GROUP", "请提供一个规范的演示组编号。")
        if number not in demo_groups:
            demo_groups[number] = DemoGroup(number, seed=default.store.seed, auto_top_up=unattended)
        request.state.demo = demo_groups[number]
        request.state.group_number = number
        return demo_groups[number]

    Demo = Annotated[DemoGroup, Depends(select_group)]
    errors = {status: {"model": Failure} for status in (401, 403, 404, 409, 422)}
    api = APIRouter(prefix="/api/v1", default_response_class=JSONResponse, responses=errors)
    ops = APIRouter(responses=errors)
    term = "/semesters/{semester_id}"

    def meta(request):
        store = getattr(request.state, "demo", default).store
        return {"request_id": request.state.request_id, "mock": True,
                "rule_version": store.scenario["rule_version"], "business_time": store.now.isoformat()}

    def reply(request, data):
        return {"success": True, "data": deepcopy(data), "meta": meta(request)}

    def failure(request, status, code, message, details=None, next_action=None):
        return JSONResponse(status_code=status, content={
            "success": False, "error": {"code": code, "message": message, "details": details or {},
                                       "retryable": False, "next_action": next_action},
            "meta": meta(request),
        })

    @app.middleware("http")
    async def request_context(request, call_next):
        path = request.scope["path"]
        prefix = request.headers.get("X-Forwarded-Prefix", "").rstrip("/")
        if not request.scope.get("root_path") and PUBLIC_PREFIX.fullmatch(prefix):
            # PolyGate strips the public prefix before forwarding the request.
            request.scope["root_path"] = prefix
            request.scope["path"] = prefix + path
            if "raw_path" in request.scope:
                request.scope["raw_path"] = prefix.encode("ascii") + request.scope["raw_path"]
        supplied = request.headers.get("X-Request-ID", "")
        request.state.request_id = supplied if re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", supplied) else new_id("req")
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Mock-API"] = "true"
        if hasattr(request.state, "group_number"):
            response.headers["X-Demo-Group"] = str(request.state.group_number)
        if path.startswith(("/api/", "/internal/", "/health/")):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(Problem)
    async def business_error(request, exc):
        return failure(request, exc.status, exc.code, exc.message, exc.details, exc.next_action)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        details = [{"field": ".".join(map(str, item["loc"])), "message": item["msg"]}
                   for item in exc.errors()]
        return failure(request, 422, "VALIDATION_ERROR", "请求格式不正确。", details)

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        codes = {404: "RESOURCE_NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}
        response = failure(request, exc.status_code, codes.get(exc.status_code, "HTTP_ERROR"), str(exc.detail))
        for key, value in (exc.headers or {}).items():
            response.headers[key] = value
        return response

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        LOG.exception("Unhandled mock API error request_id=%s", request.state.request_id, exc_info=exc)
        response = failure(request, 500, "INTERNAL_ERROR", "模拟服务处理失败。")
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Mock-API"] = "true"
        return response

    async def session(demo: Demo, credentials: Annotated[HTTPAuthorizationCredentials | None, Security(Bearer)]):
        if not credentials:
            raise Problem(401, "AUTHENTICATION_REQUIRED", "请提供模拟学生 Bearer 会话。")
        return demo.store.session(credentials.credentials)

    async def student(demo: Demo, current: Annotated[dict, Depends(session)]):
        return demo.reg.student(current["student_id"])["student_id"]

    async def operator(credentials: Annotated[HTTPAuthorizationCredentials | None, Security(Bearer)]):
        if not operator_token or not credentials or not compare_digest(
                credentials.credentials.encode(), operator_token.encode()):
            raise Problem(403, "OPERATOR_REQUIRED", "此操作需要独立的模拟运维凭据。")
        return "mock-operator"

    async def active_term(demo: Demo, semester_id: str):
        demo.store.active_semester(semester_id)
        return semester_id

    Student = Annotated[str, Depends(student)]
    Operator = Annotated[str, Depends(operator)]
    ActiveTerm = Annotated[str, Depends(active_term)]

    def can_browse(demo: Demo, sid):
        problem = demo.reg.time_problem(sid, "browse")
        if problem:
            raise problem

    def page(items, cursor, limit):
        return {"items": items[cursor:cursor + limit],
                "next_cursor": cursor + limit if cursor + limit < len(items) else None}

    @api.get("/me", operation_id="A01", tags=["学生"], response_model=Success)
    async def me(demo: Demo, request: Request, sid: Student):
        record = demo.reg.student(sid)
        programme = demo.store.require("programmes", programme_id=record["programme_id"])
        return reply(request, {**{key: value for key, value in record.items() if key != "email"},
                               "programme_name": programme["name"]})

    @api.get("/semesters", operation_id="A02", tags=["学生"], response_model=Success)
    async def semesters(demo: Demo, request: Request, sid: Student):
        return reply(request, demo.store.rows("semesters", access_mode="ACTIVE"))

    @api.get(term + "/registration-context", operation_id="A03", tags=["学生"], response_model=Success)
    async def context(demo: Demo, request: Request, sid: Student, semester_id: ActiveTerm):
        return reply(request, demo.reg.context(sid))

    @api.get(term + "/curriculum-requirements", operation_id="A04", tags=["学生"], response_model=Success)
    async def requirements(demo: Demo, request: Request, sid: Student, semester_id: ActiveTerm):
        return reply(request, curriculum(demo.store, sid, semester_id))

    @api.get("/me/study-plan", operation_id="A05", tags=["学生"], response_model=Success)
    async def my_plan(demo: Demo, request: Request, sid: Student, semester_id: str | None = None, include_history: bool = False):
        return reply(request, study_plan(demo.store, sid, semester_id, include_history))

    @api.get("/me/study-plan-adjustments", operation_id="A06", tags=["学生"], response_model=Success)
    async def adjustments(demo: Demo, request: Request, sid: Student,
                          approval_status: Literal["APPROVED", "REJECTED", "REVOKED"] | None = None):
        rows = demo.store.rows("study_plan_adjustments", student_id=sid)
        return reply(request, [row for row in rows if not approval_status or row["approval_status"] == approval_status])

    @api.get("/me/study-plan-adjustments/{adjustment_id}", operation_id="A07", tags=["学生"], response_model=Success)
    async def adjustment(demo: Demo, request: Request, adjustment_id: str, sid: Student):
        row = demo.store.require("study_plan_adjustments", student_id=sid, adjustment_id=adjustment_id)
        plan = study_plan(demo.store, sid, include_history=True)
        item = next((i for i in plan["items"] if i["plan_item_id"] == row["plan_item_id"]), None)
        return reply(request, {**row, "plan_item": item})

    @api.get(term + "/subject-options", operation_id="A08", tags=["课程"], response_model=Success)
    async def options(demo: Demo, request: Request, sid: Student, semester_id: ActiveTerm, q: str = "",
                      requirement_type: Literal["CORE", "PROGRAMME_ELECTIVE", "CAR", "FREE_ELECTIVE"] | None = None,
                      requirement_id: str | None = None, tag_type: str | None = None, tag_code: str | None = None,
                      eligible_only: bool = True, limit: PageLimit = 20, cursor: Cursor = 0):
        can_browse(demo, sid)
        items = []
        for offering in sorted(demo.store.rows("offerings", semester_id=semester_id), key=lambda row: row["subject_code"]):
            view = demo.reg.subject_view(sid, offering)
            if q.strip().casefold() not in (view["subject_code"] + " " + view["title"]).casefold():
                continue
            eligibility = view["eligibility_for_me"]
            if eligible_only and not eligibility["academically_eligible"]:
                continue
            ids = eligibility["eligible_requirement_ids"]
            if requirement_id and requirement_id not in ids:
                continue
            if requirement_type and not any(demo.store.require("curriculum_requirements", requirement_id=i)["type"] == requirement_type for i in ids):
                continue
            if (tag_type or tag_code) and not any((not tag_type or tag["type"] == tag_type) and
                                                  (not tag_code or tag["code"] == tag_code) for tag in view["tags"]):
                continue
            items.append(view)
        return reply(request, page(items, cursor, limit))

    @api.get(term + "/subjects/{subject_code}", operation_id="A09", tags=["课程"], response_model=Success)
    async def subject(demo: Demo, request: Request, subject_code: str, sid: Student, semester_id: ActiveTerm):
        can_browse(demo, sid)
        return reply(request, demo.reg.subject_view(sid, demo.reg.offering(subject_code)))

    @api.get(term + "/subjects/{subject_code}/groups", operation_id="A10", tags=["课程"], response_model=Success)
    async def groups(demo: Demo, request: Request, subject_code: str, sid: Student, semester_id: ActiveTerm):
        can_browse(demo, sid)
        return reply(request, [demo.reg.group_view(demo.reg.group(group_id)[0]) for group_id in demo.reg.offering(subject_code)["group_ids"]])

    @api.get(term + "/subject-groups/{group_id}", operation_id="A11", tags=["课程"], response_model=Success)
    async def group(demo: Demo, request: Request, group_id: str, sid: Student, semester_id: ActiveTerm):
        can_browse(demo, sid)
        return reply(request, demo.reg.group_view(demo.reg.group(group_id)[0]))

    @api.get(term + "/registrations", operation_id="A12", tags=["选课"], response_model=Success)
    async def registrations(demo: Demo, request: Request, sid: Student, semester_id: ActiveTerm,
                            status: Literal["REGISTERED", "DROPPED"] = "REGISTERED"):
        rows = demo.store.rows("registrations", student_id=sid, semester_id=semester_id, status=status)
        return reply(request, [{**row, "subject": demo.store.require("subjects", subject_code=row["subject_code"])} for row in rows])

    @api.get(term + "/timetable", operation_id="A13", tags=["选课"], response_model=Success)
    async def timetable(demo: Demo, request: Request, sid: Student, semester_id: ActiveTerm, include_waitlisted: bool = False):
        rows = demo.reg.active(sid) + (demo.reg.waiting(sid) if include_waitlisted else [])
        return reply(request, [{**meeting, "subject_code": row["subject_code"], "group_id": row["group_id"],
                                "status": row["status"], "official": row["status"] == "REGISTERED"}
                               for row in rows for meeting in demo.reg.meetings(row)])

    @api.get(term + "/waitlist-entries", operation_id="A14", tags=["候补与退选"], response_model=Success)
    async def waitlist(demo: Demo, request: Request, sid: Student, semester_id: ActiveTerm,
                       status: Literal["WAITLISTED", "ENROLLED", "CANCELLED", "EXPIRED"] = "WAITLISTED"):
        rows = demo.store.rows("waitlist_entries", student_id=sid, semester_id=semester_id, status=status)
        return reply(request, [demo.reg.wait_view(row) for row in rows])

    @api.get("/waitlist-entries/{entry_id}", operation_id="A15", tags=["候补与退选"], response_model=Success)
    async def waitlist_detail(demo: Demo, request: Request, entry_id: str, sid: Student):
        row = demo.store.require("waitlist_entries", entry_id=entry_id, student_id=sid)
        result = demo.reg.wait_view(row)
        if row["registration_id"]:
            result["registration"] = demo.store.require("registrations", registration_id=row["registration_id"], student_id=sid)
        return reply(request, result)

    @api.get("/notifications", operation_id="A16", tags=["候补与退选"], response_model=Success)
    async def notifications(demo: Demo, request: Request, sid: Student, read: bool | None = None,
                            limit: PageLimit = 20, cursor: Cursor = 0):
        rows = sorted(demo.store.rows("notifications", student_id=sid), key=lambda row: row["created_at"], reverse=True)
        return reply(request, page([row for row in rows if read is None or bool(row["read_at"]) == read], cursor, limit))

    @api.get(term + "/cart", operation_id="A17", tags=["选课"], response_model=Success)
    async def cart(demo: Demo, request: Request, sid: Student, semester_id: ActiveTerm):
        return reply(request, demo.reg.cart(sid))

    @api.post(term + "/cart/items", operation_id="A18", tags=["选课"], response_model=Success, status_code=201)
    async def add_item(demo: Demo, request: Request, body: CartItemInput, sid: Student, semester_id: ActiveTerm):
        cart = demo.reg.cart_edit(sid)
        row = {"item_id": new_id("item"), **body.model_dump()}
        demo.reg.selection(sid, row)
        if any(item["subject_code"] == row["subject_code"] for item in cart["items"]):
            raise Problem(409, "CART_DUPLICATE_SUBJECT", "该课程已在购物车中。")
        if cart["version"] == 0:
            demo.store.add("carts", cart)
        cart["items"].append(row)
        cart["version"] += 1
        return reply(request, {**row, "cart_version": cart["version"]})

    def find_cart_item(cart, item_id):
        item = next((row for row in cart["items"] if row["item_id"] == item_id), None)
        if not item:
            raise Problem(404, "RESOURCE_NOT_FOUND", "找不到该购物车项。")
        return item

    @api.patch(term + "/cart/items/{item_id}", operation_id="A19", tags=["选课"], response_model=Success)
    async def change_item(demo: Demo, request: Request, item_id: str, body: CartPatch, sid: Student, semester_id: ActiveTerm):
        cart = demo.reg.cart_edit(sid, body.expected_cart_version)
        item = find_cart_item(cart, item_id)
        change = body.model_dump(exclude_none=True, exclude={"expected_cart_version"})
        demo.reg.selection(sid, {**item, **change})
        item.update(change)
        cart["version"] += 1
        return reply(request, {**item, "cart_version": cart["version"]})

    @api.delete(term + "/cart/items/{item_id}", operation_id="A20", tags=["选课"], status_code=204)
    async def delete_item(demo: Demo, item_id: str, sid: Student, semester_id: ActiveTerm,
                          expected_cart_version: Annotated[int, Query(ge=0)]):
        cart = demo.reg.cart_edit(sid, expected_cart_version)
        cart["items"].remove(find_cart_item(cart, item_id))
        cart["version"] += 1
        return Response(status_code=204)

    @api.post(term + "/cart/previews", operation_id="A21", tags=["选课"], response_model=Success)
    async def preview_cart(demo: Demo, request: Request, body: CartPreviewInput, sid: Student, semester_id: ActiveTerm):
        cart = demo.reg.cart(sid)
        if body.cart_version != cart["version"]:
            raise Problem(409, "CART_VERSION_CONFLICT", "购物车已变化，请刷新。")
        view, _ = demo.reg.batch(sid, cart)
        return reply(request, demo.reg.save_preview(sid, "CART_SUBMIT", cart["cart_id"], view, cart_version=cart["version"]))

    @api.post(term + "/cart/submissions", operation_id="A22", tags=["选课"], response_model=Success, status_code=201)
    async def submit_cart(demo: Demo, request: Request, body: CartConfirmation, sid: Student, semester_id: ActiveTerm,
                          idempotency_key: Key = None):
        data = body.model_dump()
        result = demo.store.command(sid, "CART_SUBMIT", demo.reg.cart(sid)["cart_id"], idempotency_key, data,
                                    lambda: demo.reg.submit(sid, data))
        return reply(request, result)

    @api.get("/registration-submissions/{submission_id}", operation_id="A23", tags=["选课"], response_model=Success)
    async def submission(demo: Demo, request: Request, submission_id: str, sid: Student):
        row = demo.store.require("submissions", submission_id=submission_id, student_id=sid)
        results = [{**r, "resource_path": (f"/api/v1/waitlist-entries/{r['waitlist_entry_id']}" if r["waitlist_entry_id"] else
                    f"/api/v1/semesters/{row['semester_id']}/registrations")} for r in row["results"]]
        return reply(request, {**row, "results": results})

    def action_preview(demo: Demo, request, sid, action, collection, key, target, requested=None):
        row = demo.store.require(collection, student_id=sid, **{key: target})
        demo.store.active_semester(row["semester_id"])
        view, _ = demo.reg.action_view(sid, action, row, requested)
        return reply(request, demo.reg.save_preview(sid, action, target, view, requested=requested))

    def action_confirm(demo: Demo, request, sid, action, collection, key, target, body, idempotency_key):
        row = demo.store.require(collection, student_id=sid, **{key: target})
        demo.store.active_semester(row["semester_id"])
        data = body.model_dump()

        def apply():
            result = demo.reg.perform_action(sid, action, row, data)
            if action == "DROP":
                demo.schedule_if_waiting(row["group_id"])
            return result

        return reply(request, demo.store.command(sid, action, target, idempotency_key, data, apply))

    @api.post("/registrations/{registration_id}/drop-previews", operation_id="A24", tags=["候补与退选"], response_model=Success)
    async def drop_preview(demo: Demo, request: Request, registration_id: str, sid: Student):
        return action_preview(demo, request, sid, "DROP", "registrations", "registration_id", registration_id)

    @api.post("/registrations/{registration_id}/drops", operation_id="A25", tags=["候补与退选"],
              response_model=Success, status_code=201)
    async def drop(demo: Demo, request: Request, registration_id: str, body: Confirmation, sid: Student, idempotency_key: Key = None):
        return action_confirm(demo, request, sid, "DROP", "registrations", "registration_id", registration_id, body, idempotency_key)

    @api.post("/waitlist-entries/{entry_id}/cancellation-previews", operation_id="A26", tags=["候补与退选"], response_model=Success)
    async def cancel_preview(demo: Demo, request: Request, entry_id: str, sid: Student):
        return action_preview(demo, request, sid, "CANCEL_WAITLIST", "waitlist_entries", "entry_id", entry_id)

    @api.post("/waitlist-entries/{entry_id}/cancellations", operation_id="A27", tags=["候补与退选"],
              response_model=Success, status_code=201)
    async def cancel(demo: Demo, request: Request, entry_id: str, body: Confirmation, sid: Student, idempotency_key: Key = None):
        return action_confirm(demo, request, sid, "CANCEL_WAITLIST", "waitlist_entries", "entry_id", entry_id, body, idempotency_key)

    @api.get("/subject-tag-definitions", operation_id="X01", tags=["扩展"], response_model=Success)
    async def tags(demo: Demo, request: Request, sid: Student, taxonomy_version: str | None = None):
        return reply(request, [tag for tag in demo.store.data["tag_definitions"]
                               if not taxonomy_version or tag["taxonomy_version"] == taxonomy_version])

    @api.post("/registrations/{registration_id}/component-change-previews", operation_id="X02",
              tags=["扩展"], response_model=Success)
    async def change_preview(demo: Demo, request: Request, registration_id: str, body: Selection, sid: Student):
        return action_preview(demo, request, sid, "CHANGE_COMPONENT", "registrations", "registration_id",
                              registration_id, body.model_dump())

    @api.post("/registrations/{registration_id}/component-changes", operation_id="X03", tags=["扩展"],
              response_model=Success, status_code=201)
    async def change_component(demo: Demo, request: Request, registration_id: str, body: Confirmation, sid: Student,
                               idempotency_key: Key = None):
        return action_confirm(demo, request, sid, "CHANGE_COMPONENT", "registrations", "registration_id",
                              registration_id, body, idempotency_key)

    @api.patch("/notifications/{notification_id}", operation_id="X04", tags=["扩展"], response_model=Success)
    async def mark_read(demo: Demo, request: Request, notification_id: str, body: MarkRead, sid: Student):
        row = demo.store.require("notifications", notification_id=notification_id, student_id=sid)
        row["read_at"] = row["read_at"] or demo.store.now.isoformat()
        return reply(request, row)

    @api.post("/dev/mock-sessions", operation_id="X05", tags=["扩展"], response_model=Success, status_code=201)
    async def login(demo: Demo, request: Request, body: SessionInput):
        if not dev_mode:
            raise Problem(404, "DEV_LOGIN_DISABLED", "本地模拟登录未启用。")
        return reply(request, demo.store.login(body.student_id))

    @api.delete("/dev/mock-sessions/current", operation_id="X06", tags=["扩展"], status_code=204)
    async def logout(current: Annotated[dict, Depends(session)]):
        current["revoked_at"] = datetime.now(timezone.utc).isoformat()
        return Response(status_code=204)

    @ops.get("/health/live", operation_id="I01", tags=["运维"], response_model=Success)
    async def live(demo: Demo, request: Request):
        return reply(request, {"status": "ok", "mode": "mock", "storage": "memory",
                               "next_top_up_at": None if demo.store.queue_closed else demo.store.scenario["next_top_up_at"]})

    @ops.get("/health/ready", operation_id="I02", tags=["运维"], response_model=Success,
             responses={503: {"model": Failure}})
    async def ready(demo: Demo, request: Request):
        store = demo.store
        if not store.find("semesters", semester_id=store.semester, access_mode="ACTIVE") or not store.rows(
                "personal_windows", semester_id=store.semester):
            raise Problem(503, "NOT_READY", "缺少可用学期或选课窗口。")
        return reply(request, {"ready": True, "scenario_id": demo.store.scenario["scenario_id"],
                               "generation": demo.store.scenario["generation"], "dev_login_enabled": dev_mode})

    @ops.post("/internal/mock-scenarios/{scenario_id}/reset", operation_id="I03", tags=["运维"], response_model=Success)
    async def reset(demo: Demo, request: Request, scenario_id: str, body: ResetInput, actor: Operator, idempotency_key: Key = None):
        return reply(request, demo.store.reset(scenario_id, body.expected_generation, idempotency_key))

    @ops.post("/internal/mock-clock/advances", operation_id="I04", tags=["运维"], response_model=Success)
    async def advance(demo: Demo, request: Request, body: ClockInput, actor: Operator, idempotency_key: Key = None):
        return reply(request, demo.store.command(actor, "ADVANCE_CLOCK", demo.store.scenario["scenario_id"], idempotency_key,
                                                 body.model_dump(mode="json"), lambda: demo.scheduler.advance(body.to_business_time)))

    @ops.post("/internal/waitlist-top-up-runs", operation_id="I05", tags=["运维"], response_model=Success, status_code=201)
    async def top_up(demo: Demo, request: Request, body: TopUpInput, actor: Operator, idempotency_key: Key = None):
        demo.store.active_semester(body.semester_id)
        return reply(request, demo.store.command(actor, "TOP_UP", body.semester_id, idempotency_key,
                                                 body.model_dump(), demo.scheduler.run))

    @ops.post("/internal/study-plan-adjustments", operation_id="I06", tags=["运维"], response_model=Success, status_code=201)
    async def import_adjustment(demo: Demo, request: Request, body: AdjustmentInput, actor: Operator, idempotency_key: Key = None):
        data = body.model_dump(mode="json")
        return reply(request, demo.store.command(actor, "STUDY_PLAN_ADJUSTMENT", body.plan_item_id, idempotency_key, data,
                                                 lambda: apply_adjustment(demo.store, demo.reg, data)))

    app.include_router(api)
    app.include_router(ops)
    install_contract(app)

    if UI_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=UI_DIR), name="review-assets")
        review_page = (UI_DIR / "index.html").read_text(encoding="utf-8")

        @app.get("/", include_in_schema=False)
        async def review(request: Request):
            prefix = escape(request.scope.get("root_path", "").rstrip("/"), quote=True)
            page = review_page.replace('<base href="/">', f'<base href="{prefix}/">', 1)
            page = page.replace("{{max_group}}", str(MAX_DEMO_GROUP))
            return HTMLResponse(page.replace("{{auto_seconds}}", str(AUTO_TOP_UP_SECONDS if unattended else 0)))

    return app


app = create_app(dev_mode=os.getenv("POLYGATE_DEV_LOGIN") == "1",
                 operator_token=os.getenv("POLYGATE_OPERATOR_TOKEN"))
