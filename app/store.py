import hashlib
import json
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

DATA_DIR = Path(__file__).with_name("data")


class Problem(Exception):
    def __init__(self, status, code, message, details=None, next_action=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = {} if details is None else details
        self.next_action = next_action


def new_id(prefix):
    return f"{prefix}-{uuid4().hex[:16]}"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def timestamp(value):
    return datetime.fromisoformat(value)


class Store:
    """One isolated in-memory scenario. Request handlers execute synchronously on one event loop."""

    def __init__(self, *, seed=None, demo_group=0):
        self.demo_group = demo_group
        self.seed = seed if seed is not None else json.loads(
            (DATA_DIR / "MOCK_DATA_v0.4.json").read_text(encoding="utf-8")
        )
        self.data = deepcopy(self.seed)
        self.reset_receipts = {}
        # Runtime closure state is separate from the seed contract.
        self.queue_closed = False

    @property
    def scenario(self):
        return self.data["scenario"]

    @property
    def now(self):
        return timestamp(self.scenario["business_time"])

    @property
    def semester(self):
        return self.scenario["active_semester_id"]

    def set_clock(self, value):
        self.scenario["business_time"] = value.isoformat()

    def rows(self, collection, **filters):
        return [row for row in self.data[collection]
                if all(row.get(key) == value for key, value in filters.items())]

    def find(self, collection, **filters):
        return next(iter(self.rows(collection, **filters)), None)

    def require(self, collection, **filters):
        row = self.find(collection, **filters)
        if row is None:
            raise Problem(404, "RESOURCE_NOT_FOUND", "找不到该资源。")
        return row

    def active_semester(self, semester_id):
        if semester_id != self.semester:
            raise Problem(404, "SEMESTER_NOT_ACTIVE", "该学期仅用于计划或历史，当前不能操作。")

    def add(self, collection, record):
        self.data[collection].append(record)
        return record

    def event(self, student_id, kind, related_id, before, after):
        self.add("events", {
            "event_id": new_id("event"), "student_id": student_id, "type": kind,
            "related_id": related_id, "before": deepcopy(before), "after": deepcopy(after),
            "effective_at": self.now.isoformat(),
        })

    def command(self, actor, action, target, key, payload, apply):
        if not key or not key.strip() or len(key) > 128:
            raise Problem(422, "IDEMPOTENCY_KEY_REQUIRED", "请提供 1–128 字符的 Idempotency-Key。")
        key = key.strip()
        hashed = digest(json.dumps(payload, sort_keys=True, ensure_ascii=False))
        filters = {"student_id": actor, "action": action, "target_id": target, "key": key}
        existing = self.find("idempotency_records", **filters)
        if existing and timestamp(existing["expires_at"]) > self.now:
            if existing["request_hash"] != hashed:
                raise Problem(409, "IDEMPOTENCY_KEY_REUSED", "同一幂等键已用于不同参数。")
            return deepcopy(existing["response_body"])
        before = deepcopy(self.data)
        queue_closed_before = self.queue_closed
        try:
            result = apply()
            if existing:
                self.data["idempotency_records"].remove(existing)
            self.add("idempotency_records", {
                **filters, "request_hash": hashed, "http_status": 200 if action == "ADVANCE_CLOCK" else 201,
                "response_body": deepcopy(result), "expires_at": (self.now + timedelta(hours=24)).isoformat(),
            })
            return result
        except Exception:
            self.data = before
            self.queue_closed = queue_closed_before
            raise

    def reset(self, scenario_id, generation, key):
        if not key or not key.strip() or len(key) > 128:
            raise Problem(422, "IDEMPOTENCY_KEY_REQUIRED", "请提供有效的 Idempotency-Key。")
        if scenario_id != self.scenario["scenario_id"]:
            raise Problem(404, "RESOURCE_NOT_FOUND", "场景不存在。")
        receipt = self.reset_receipts.get((scenario_id, generation, key))
        if receipt and receipt["generation"] == self.scenario["generation"]:
            return receipt
        if generation != self.scenario["generation"]:
            raise Problem(409, "SCENARIO_GENERATION_CONFLICT", "场景已被重置，请刷新代次。")
        self.data = deepcopy(self.seed)
        self.queue_closed = False
        self.scenario["generation"] = generation + 1
        result = {"scenario_id": scenario_id, "generation": generation + 1, "business_time": self.now.isoformat()}
        self.reset_receipts = {(scenario_id, generation, key): result}
        return result

    def login(self, student_id):
        self.require("students", student_id=student_id, status="ACTIVE")
        token = token_urlsafe(32)
        expires = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()
        self.add("mock_sessions", {
            "session_id": new_id("session"), "student_id": student_id, "token_hash": digest(token),
            "expires_at": expires, "revoked_at": None,
        })
        return {"access_token": token, "expires_at": expires}

    def session(self, token):
        session = self.find("mock_sessions", token_hash=digest(token))
        if not session or session["revoked_at"] or timestamp(session["expires_at"]) <= datetime.now(timezone.utc):
            raise Problem(401, "AUTHENTICATION_REQUIRED", "需要有效的模拟学生会话。")
        return session
