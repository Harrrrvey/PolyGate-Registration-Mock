from copy import deepcopy
from datetime import timedelta

from .store import Problem, new_id, timestamp


def study_plan(store, student_id, semester_id=None, include_history=False):
    student = store.require("students", student_id=student_id)
    if semester_id:
        store.require("semesters", semester_id=semester_id)
    plan = store.find("personal_study_plans", student_id=student_id)
    result = {**plan} if plan else {
        "plan_id": None, "student_id": student_id, "programme_id": student["programme_id"],
        "curriculum_version": student["curriculum_version"], "version": None,
    }
    items = []
    for item in plan["items"] if plan else []:
        target_match = semester_id is None or item["target_semester_id"] == semester_id
        historical = include_history and item["original_semester_id"] == semester_id
        if not target_match and not historical:
            continue
        attempts = store.rows("academic_attempts", student_id=student_id, plan_item_id=item["plan_item_id"])
        complete = any(a["result"] in {"PASSED", "EXEMPTED"} for a in attempts)
        if complete and not include_history:
            continue
        active = store.find("registrations", student_id=student_id, plan_item_id=item["plan_item_id"],
                            status="REGISTERED")
        items.append({**item, "historical_in_requested_semester": not target_match,
                      "academic_status": "COMPLETED" if complete else "REGISTERED" if active else "NOT_REGISTERED",
                      "registration_id": active["registration_id"] if active else None})
    return {**result, "items": items}


def curriculum(store, student_id, semester_id):
    student = store.require("students", student_id=student_id)
    filters = {"programme_id": student["programme_id"], "curriculum_version": student["curriculum_version"]}
    plan = study_plan(store, student_id, semester_id)
    requirements = []
    for row in store.rows("curriculum_requirements", **filters):
        completed = sum(f["credited_credits"] for f in store.rows("requirement_fulfilments", student_id=student_id,
                        requirement_id=row["requirement_id"], status="CONFIRMED"))
        requirements.append({**row, "completed_credits": completed, "remaining_credits": max(0, row["required_credits"] - completed)})
    return {"standard_plan": store.rows("standard_plan_items", semester_id=semester_id, **filters),
            "effective_plan_for_me": plan, "plan_version": plan["version"], "requirements": requirements}


def apply_adjustment(store, registration, body):
    approval = body["approval"]
    if timestamp(approval["approved_at"]) > store.now:
        raise Problem(409, "APPROVAL_NOT_EFFECTIVE", "批准时间晚于当前模拟时间。")
    if approval["waivers"]:
        raise Problem(422, "WAIVER_NOT_SUPPORTED", "本期只模拟移课，不执行额外规则豁免。")
    if store.find("study_plan_adjustments", adjustment_id=body["adjustment_id"]) or any(
        a["approval"]["approval_reference"] == approval["approval_reference"] for a in store.data["study_plan_adjustments"]
    ):
        raise Problem(409, "ADJUSTMENT_ALREADY_RECORDED", "此批准已记录。")
    plan = store.require("personal_study_plans", student_id=body["student_id"])
    if plan["version"] != body["expected_plan_version"]:
        raise Problem(409, "STUDY_PLAN_VERSION_CONFLICT", "个人计划版本已变化。")
    item = next((i for i in plan["items"] if i["plan_item_id"] == body["plan_item_id"]), None)
    if item is None:
        raise Problem(404, "RESOURCE_NOT_FOUND", "找不到该学生的计划项。")
    if item["target_semester_id"] != body["from_semester_id"]:
        raise Problem(409, "STUDY_PLAN_VERSION_CONFLICT", "计划项不在批准指定的原学期。")
    origin = store.require("semesters", semester_id=body["from_semester_id"])
    target = store.require("semesters", semester_id=body["to_semester_id"])
    forward = target["teaching_start"] > origin["teaching_start"]
    if origin["semester_id"] == target["semester_id"] or forward != (body["type"] == "DEFER"):
        raise Problem(422, "INVALID_ADJUSTMENT_DIRECTION", "提前或延后的方向与学期不符。")
    if target["teaching_end"] < store.now.date().isoformat():
        raise Problem(409, "ADJUSTMENT_TARGET_PAST", "不能将待修课程移至已结束学期。")
    if any(a["result"] in {"PASSED", "EXEMPTED"} for a in store.rows("academic_attempts", plan_item_id=item["plan_item_id"],
                                                                     student_id=body["student_id"])):
        raise Problem(409, "STUDY_PLAN_ALREADY_COMPLETED", "此计划项已完成。")
    active = store.find("registrations", student_id=body["student_id"], plan_item_id=item["plan_item_id"], status="REGISTERED")
    if active and not body["drop_existing"]:
        raise Problem(409, "ADJUSTMENT_ACTIVE_REGISTRATION", "现有注册需由本次批准明确一并处理。")
    if active:
        blockers = [r for r in registration.active(body["student_id"]) if r is not active and active["subject_code"] in
                    store.require("subjects", subject_code=r["subject_code"])["corequisite_codes"]]
        if blockers:
            raise Problem(409, "COREQUISITE_NOT_MET", "现有同修关系阻止此次移课。")
        registration.drop(active, replan=False)
    for entry in registration.waiting(body["student_id"]):
        if entry["subject_code"] == item["subject_code"] and entry["semester_id"] == origin["semester_id"]:
            registration.cancel(entry)
    before = deepcopy(item)
    item.update(target_semester_id=target["semester_id"], scheduling_status="MOVED_BY_APPROVAL",
                source_adjustment_id=body["adjustment_id"])
    plan["version"] += 1
    store.scenario["plan_version"] += 1
    record = store.add("study_plan_adjustments", {
        **{key: value for key, value in body.items() if key != "drop_existing"}, "application_status": "APPLIED",
    })
    store.event(body["student_id"], "STUDY_PLAN_ADJUSTMENT_APPLIED", body["adjustment_id"], before, item)
    return {"adjustment": record, "plan_version": plan["version"], "plan_item": item}


class Scheduler:
    def __init__(self, store, registration):
        self.s = store
        self.registration = registration

    def bounds(self):
        windows = self.s.rows("personal_windows", semester_id=self.s.semester)
        return min(timestamp(w["opens_at"]) for w in windows), max(timestamp(w["closes_at"]) for w in windows)

    def run(self, final=False):
        start, end = self.bounds()
        if self.s.queue_closed or self.s.now < start or self.s.now >= end and not final:
            raise Problem(409, "TOP_UP_NOT_AVAILABLE", "当前不在候补补位阶段。")
        reg = self.registration
        run = {"run_id": new_id("topup"), "semester_id": self.s.semester, "started_at": self.s.now.isoformat(),
               "status": "COMPLETED", "processed_entry_ids": [], "enrolled_entry_ids": [], "created_notification_ids": []}
        for entry in reg.waiting():
            student_id = entry["student_id"]
            run["processed_entry_ids"].append(entry["entry_id"])
            entry["last_processed_at"] = self.s.now.isoformat()
            try:
                group = reg.selection(student_id, entry, ignore_waitlist=entry["entry_id"])
                if not self.s.require("students", student_id=student_id)["status"] == "ACTIVE":
                    raise Problem(409, "STUDENT_NOT_ACTIVE", "学籍不允许补位。")
                conflict = reg.conflicts(entry, reg.active(student_id))
                if conflict:
                    raise conflict
                subject = self.s.require("subjects", subject_code=entry["subject_code"])
                if set(subject["corequisite_codes"]) - {r["subject_code"] for r in reg.active(student_id)}:
                    raise Problem(409, "COREQUISITE_NOT_MET", "缺少已注册的同修课。")
                if reg.credits(reg.active(student_id)) + subject["credits"] > reg.policy(student_id)["max_registered_credits"]:
                    raise Problem(409, "REGISTERED_CREDIT_LIMIT_EXCEEDED", "补位将超过正式学分上限。")
                if not reg.has_space(entry, group):
                    raise Problem(409, "CLASS_FULL", "该组件组合仍然满额。")
            except Problem as error:
                entry["last_blockers"] = [reg.blocker(error)]
                continue
            record = reg.register(student_id, entry, "WAITLIST_PROMOTION")
            before = deepcopy(entry)
            entry.update(status="ENROLLED", registration_id=record["registration_id"], last_blockers=[])
            self.s.event(student_id, "WAITLIST_ENROLLED", entry["entry_id"], before, entry)
            student = self.s.require("students", student_id=student_id)
            notification = self.s.add("notifications", {
                "notification_id": new_id("notification"), "student_id": student_id,
                "type": "WAITLIST_ENROLLED", "channel": "MOCK_EMAIL", "recipient": student["email"],
                "subject": f"候补补位成功 · {entry['subject_code']}",
                "body": f"你已在模拟系统成功注册 {entry['subject_code']}。",
                "related_registration_id": record["registration_id"], "delivery_status": "DELIVERED",
                "attempt_count": 1, "read_at": None, "created_at": self.s.now.isoformat(),
            })
            run["enrolled_entry_ids"].append(entry["entry_id"])
            run["created_notification_ids"].append(notification["notification_id"])
        if final:
            for entry in reg.waiting():
                before = deepcopy(entry)
                entry["status"] = "EXPIRED"
                self.s.event(entry["student_id"], "WAITLIST_EXPIRED", entry["entry_id"], before, entry)
            self.s.queue_closed = True
        return self.s.add("top_up_runs", run)

    def advance(self, target):
        if target < self.s.now or target > self.s.now + timedelta(days=90):
            raise Problem(422, "INVALID_CLOCK_TARGET", "模拟时间只能向前推进，每次最多 90 天。")
        _, end = self.bounds()
        next_at = timestamp(self.s.scenario["next_top_up_at"])
        interval = timedelta(minutes=self.s.scenario["top_up_interval_minutes"])
        runs = []
        while not self.s.queue_closed and next_at <= target and next_at < end:
            self.s.set_clock(next_at)
            runs.append(self.run()["run_id"])
            next_at += interval
        if target >= end and not self.s.queue_closed:
            self.s.set_clock(end)
            runs.append(self.run(final=True)["run_id"])
        self.s.scenario["next_top_up_at"] = next_at.isoformat()
        self.s.set_clock(target)
        return {"business_time": self.s.now.isoformat(), "top_up_run_ids": runs, "queue_closed": self.s.queue_closed}
