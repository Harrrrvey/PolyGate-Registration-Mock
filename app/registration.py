from collections import Counter
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
import json

from .store import Problem, new_id, timestamp


class Registration:
    def __init__(self, store):
        self.s = store

    def student(self, student_id):
        return self.s.require("students", student_id=student_id, status="ACTIVE")

    def policy(self, student_id):
        student = self.student(student_id)
        programme = self.s.require("programmes", programme_id=student["programme_id"])
        return self.s.require("policies", policy_id=programme["policy_id"])

    def plan_version(self, student_id):
        plan = self.s.find("personal_study_plans", student_id=student_id)
        return plan["version"] if plan else None

    def active(self, student_id=None, group_id=None):
        filters = {"semester_id": self.s.semester, "status": "REGISTERED"}
        if student_id is not None:
            filters["student_id"] = student_id
        if group_id is not None:
            filters["group_id"] = group_id
        return self.s.rows("registrations", **filters)

    def waiting(self, student_id=None, group_id=None):
        filters = {"semester_id": self.s.semester, "status": "WAITLISTED"}
        if student_id is not None:
            filters["student_id"] = student_id
        if group_id is not None:
            filters["group_id"] = group_id
        return sorted(self.s.rows("waitlist_entries", **filters), key=lambda row: (timestamp(row["joined_at"]), row["entry_id"]))

    def credits(self, rows):
        return sum(self.s.require("subjects", subject_code=row["subject_code"])["credits"] for row in rows)

    def windows(self, student_id):
        return sorted(self.s.rows("personal_windows", student_id=student_id, semester_id=self.s.semester),
                      key=lambda row: timestamp(row["opens_at"]))

    def context(self, student_id):
        policy = self.policy(student_id)
        windows = self.windows(student_id)
        current = next((w for w in windows if timestamp(w["opens_at"]) <= self.s.now < timestamp(w["closes_at"])), None)
        future = next((w for w in windows if timestamp(w["opens_at"]) > self.s.now), None)
        window = current or future or (windows[-1] if windows else None)
        actions = set(current["allowed_actions"]) if current else set()
        registered = self.credits(self.active(student_id))
        waiting = self.credits(self.waiting(student_id))
        phase_limit = policy["phase_extra_credit_limit"] if window and window["phase"] == "SUBJECT_REGISTRATION" else None
        phase_used = self.credits([
            r for r in self.active(student_id) if window and r["source"] == "STUDENT_SUBMISSION"
            and timestamp(window["opens_at"]) <= timestamp(r["created_at"]) < timestamp(window["closes_at"])
        ])
        return {
            "semester_id": self.s.semester, "phase": window["phase"] if window else None,
            "window_status": "OPEN" if current else "NOT_OPEN" if future else "CLOSED",
            "personal_opens_at": window["opens_at"] if window else None,
            "closes_at": window["closes_at"] if window else None, "can_submit_now": "REGISTER" in actions,
            "capabilities": {
                "browse": bool(current or policy["allow_browse_before_open"]),
                "edit_cart": bool(current or future and policy["allow_cart_before_open"]),
                "register": "REGISTER" in actions, "drop": "DROP" in actions,
                "cancel_waitlist": "CANCEL_WAITLIST" in actions,
                "change_component": "CHANGE_COMPONENT" in actions,
            },
            "credit_limits": {
                "max_registered_credits": policy["max_registered_credits"], "registered_credits": registered,
                "max_waitlist_credits": policy["max_waitlist_credits"], "waitlisted_credits": waiting,
                "phase_extra_credit_limit": phase_limit, "phase_extra_credit_used": phase_used,
                "remaining_registered_credits": max(0, policy["max_registered_credits"] - registered),
                "remaining_waitlist_credits": max(0, policy["max_waitlist_credits"] - waiting),
            },
            "scope": {"enabled_registration_categories": self.s.scenario["enabled_registration_categories"]},
            "rule_version": self.s.scenario["rule_version"],
        }

    def time_problem(self, student_id, capability):
        context = self.context(student_id)
        if context["capabilities"][capability]:
            return None
        status = context["window_status"]
        if status == "NOT_OPEN":
            return Problem(409, "REGISTRATION_NOT_OPEN", "尚未到个人操作时间。",
                           {"opens_at": context["personal_opens_at"]}, "WAIT_UNTIL_OPENS_AT")
        if status == "CLOSED":
            return Problem(409, "REGISTRATION_CLOSED", "选课窗口已关闭。")
        return Problem(409, "ACTION_NOT_AVAILABLE", "当前阶段不允许此操作。")

    def offering(self, subject_code):
        return self.s.require("offerings", semester_id=self.s.semester, subject_code=subject_code)

    def group(self, group_id):
        group = self.s.require("subject_groups", group_id=group_id)
        offering = self.s.require("offerings", offering_id=group["offering_id"])
        self.s.active_semester(offering["semester_id"])
        return group, offering

    def group_view(self, group):
        enrolled = self.active(group_id=group["group_id"])
        waiting = len(self.waiting(group_id=group["group_id"]))
        used = Counter(c for row in enrolled for c in row["component_ids"])
        return {
            **group, "enrolled": len(enrolled), "available_seats": max(0, group["capacity"] - len(enrolled)),
            "waitlist_count": waiting, "waitlist_available": max(0, group["waitlist_capacity"] - waiting),
            "components": [
                {**component, "enrolled": used[component["component_id"]],
                 "available_seats": max(0, component["capacity"] - used[component["component_id"]])}
                for component in group["components"]
            ],
        }

    def plan_problem(self, student_id, subject_code):
        plan = self.s.find("personal_study_plans", student_id=student_id)
        items = [i for i in plan["items"] if i["subject_code"] == subject_code] if plan else []
        if items and not any(i["target_semester_id"] == self.s.semester and i["scheduling_status"] != "NEEDS_REPLAN" for i in items):
            return Problem(409, "STUDY_PLAN_NOT_CURRENT", "个人计划未将此课安排在当前学期。",
                           {"target_semester_ids": [i["target_semester_id"] for i in items]})
        return None

    def eligibility(self, student_id, offering, *, ignore_registration=None, ignore_waitlist=None):
        student = self.student(student_id)
        subject = self.s.require("subjects", subject_code=offering["subject_code"])
        programme_ok = (student["programme_id"] in offering["allowed_programme_ids"]
                        and student["curriculum_version"] == offering["curriculum_version"])
        career_ok = student["academic_career"] in offering["allowed_careers"]
        problems = []
        if offering["registration_category"] not in self.s.scenario["enabled_registration_categories"]:
            problems.append(Problem(403, "CATEGORY_OUT_OF_MOCK_SCOPE", "该课程类别仅作为只读背景。"))
        if not programme_ok or not career_ok:
            problems.append(Problem(403, "SUBJECT_NOT_ALLOWED_FOR_PROGRAMME", "本学期该课程不向此身份或专业开放。"))
        completed = {
            a["subject_code"] for a in self.s.rows("academic_attempts", student_id=student_id)
            if a["result"] in {"PASSED", "EXEMPTED"}
        }
        active = [r for r in self.active(student_id) if r["registration_id"] != ignore_registration]
        registered_codes = {r["subject_code"] for r in active}
        code = subject["subject_code"]
        if code in registered_codes:
            problems.append(Problem(409, "ALREADY_REGISTERED", "该课程已注册。"))
        if any(w["subject_code"] == code and w["entry_id"] != ignore_waitlist for w in self.waiting(student_id)):
            problems.append(Problem(409, "ALREADY_WAITLISTED", "该课程已有活动候补。"))
        if code in completed:
            problems.append(Problem(409, "SUBJECT_ALREADY_PASSED_OR_EXEMPTED", "该课程已经通过或获准免修。"))
        missing = set(subject["prerequisite_codes"]) - completed
        if missing:
            problems.append(Problem(409, "PREREQUISITE_NOT_MET", "尚未满足先修要求。", {"subject_codes": sorted(missing)}))
        exclusions = set(subject["exclusion_codes"]) & (completed | registered_codes)
        if exclusions:
            problems.append(Problem(409, "EXCLUSION_CONFLICT", "与已修或已选课程互斥。", {"subject_codes": sorted(exclusions)}))
        plan_problem = self.plan_problem(student_id, code)
        if plan_problem:
            problems.append(plan_problem)
        return programme_ok, career_ok, problems

    def subject_view(self, student_id, offering):
        subject = self.s.require("subjects", subject_code=offering["subject_code"])
        programme_ok, career_ok, problems = self.eligibility(student_id, offering)
        student = self.student(student_id)
        today = self.s.now.date().isoformat()
        tags = [t for t in self.s.data["tag_definitions"]
                if t["tag_id"] in subject["tag_ids"] and t["effective_from"] <= today
                and (not t["effective_to"] or today < t["effective_to"])
                and (not t["applicable_careers"] or student["academic_career"] in t["applicable_careers"])
                and (not t["applicable_programme_ids"] or student["programme_id"] in t["applicable_programme_ids"])
                and (t["cohort_from"] is None or t["cohort_from"] <= student["cohort_year"])
                and (t["cohort_to"] is None or student["cohort_year"] <= t["cohort_to"])]
        return {**subject, "offering": offering, "tags": tags, "eligibility_for_me": {
            "programme_allowed": programme_ok, "academic_career_allowed": career_ok,
            "academically_eligible": not problems,
            "eligible_requirement_ids": [
                requirement["requirement_id"]
                for requirement in self.s.rows("curriculum_requirements", programme_id=student["programme_id"],
                                               curriculum_version=student["curriculum_version"])
                if requirement["requirement_id"] in offering["eligible_requirement_ids"]
            ] if programme_ok and career_ok else [],
            "can_register": not problems and self.context(student_id)["can_submit_now"],
            "blockers": [self.blocker(p) for p in problems],
        }}

    @staticmethod
    def blocker(problem):
        details = problem.details if isinstance(problem.details, dict) else {}
        return {
            "code": problem.code, "message": problem.message,
            "related_ids": details.get("component_ids", details.get("subject_codes", [])),
        }

    def selection(self, student_id, row, *, ignore_registration=None, ignore_waitlist=None):
        group, offering = self.group(row["group_id"])
        if offering["subject_code"] != row["subject_code"]:
            raise Problem(422, "COMPONENT_SELECTION_INVALID", "班组不属于此课程。")
        selected = row["component_ids"]
        if len(selected) != len(set(selected)) or not any(set(c) == set(selected) for c in group["allowed_combinations"]):
            raise Problem(422, "COMPONENT_SELECTION_INVALID", "请选择一个合法的 Lecture/TUT 组合。")
        _, _, problems = self.eligibility(student_id, offering, ignore_registration=ignore_registration,
                                          ignore_waitlist=ignore_waitlist)
        if problems:
            raise problems[0]
        return group

    def meetings(self, row):
        group, _ = self.group(row["group_id"])
        return [{**meeting, "component_id": component["component_id"]}
                for component in group["components"] if component["component_id"] in row["component_ids"]
                for meeting in component["meetings"]]

    def conflicts(self, row, other_rows):
        own = self.meetings(row)
        pairs = [(a, b) for idx, a in enumerate(own) for b in own[idx + 1:]]
        pairs += [(a, b) for a in own for other in other_rows for b in self.meetings(other)]
        ids = sorted({c for a, b in pairs
                      if a["day"] == b["day"] and a["start"] < b["end"] and b["start"] < a["end"]
                      and set(a["teaching_weeks"]).intersection(b["teaching_weeks"])
                      for c in (a["component_id"], b["component_id"])})
        return Problem(409, "TIMETABLE_CONFLICT", "所选教学组件存在时间冲突。", {"component_ids": ids}) if ids else None

    def has_space(self, row, group, proposed=(), ignore_registration=None):
        registered = [r for r in self.active(group_id=group["group_id"]) if r["registration_id"] != ignore_registration]
        registered += [r for r in proposed if r["group_id"] == group["group_id"]]
        if len(registered) >= group["capacity"]:
            return False
        used = Counter(c for reg in registered for c in reg["component_ids"])
        return all(used[c["component_id"]] < c["capacity"] for c in group["components"]
                   if c["component_id"] in row["component_ids"])

    def cart(self, student_id):
        return self.s.find("carts", student_id=student_id, semester_id=self.s.semester) or {
            "cart_id": f"cart-{student_id}-{self.s.semester}", "student_id": student_id,
            "semester_id": self.s.semester, "version": 0, "items": [],
        }

    def cart_edit(self, student_id, expected=None):
        problem = self.time_problem(student_id, "edit_cart")
        if problem:
            raise problem
        cart = self.cart(student_id)
        if expected is not None and cart["version"] != expected:
            raise Problem(409, "CART_VERSION_CONFLICT", "购物车已变化，请刷新。")
        return cart

    def projection(self, student_id, registered_delta=0, waiting_delta=0):
        registered = self.credits(self.active(student_id))
        waiting = self.credits(self.waiting(student_id))
        return {"registered_before": registered, "registered_after": registered + registered_delta,
                "waitlist_before": waiting, "waitlist_after": waiting + waiting_delta}

    def batch(self, student_id, cart):
        context = self.context(student_id)
        blocked = self.time_problem(student_id, "register")
        global_errors = [blocked] if blocked else []
        if not cart["items"]:
            global_errors.append(Problem(409, "CART_EMPTY", "购物车为空。"))
        candidates = []
        proposed = []
        queued = Counter()
        for row in cart["items"]:
            errors = []
            outcome = "BLOCKED"
            try:
                group = self.selection(student_id, row)
                if self.has_space(row, group, proposed):
                    outcome = "REGISTERED"
                    proposed.append(row)
                elif row["on_full"] == "REJECT":
                    raise Problem(409, "CLASS_FULL", "所选组合已满，且未同意候补。")
                elif not group["waitlist_enabled"] or self.s.queue_closed:
                    raise Problem(409, "WAITLIST_NOT_ENABLED", "该班组当前不开放候补。")
                elif len(self.waiting(group_id=row["group_id"])) + queued[row["group_id"]] >= group["waitlist_capacity"]:
                    raise Problem(409, "WAITLIST_FULL", "该班组候补队列已满。")
                else:
                    outcome = "WAITLISTED"
                    queued[row["group_id"]] += 1
            except Problem as error:
                errors.append(error)
            candidates.append((row, outcome, errors))

        final_codes = {r["subject_code"] for r in self.active(student_id) + proposed}
        items = []
        for row, outcome, errors in candidates:
            if not errors:
                conflict = self.conflicts(row, self.active(student_id) + [p for p in proposed if p is not row])
                if conflict:
                    errors.append(conflict)
                subject = self.s.require("subjects", subject_code=row["subject_code"])
                missing = set(subject["corequisite_codes"]) - final_codes
                excluded = set(subject["exclusion_codes"]) & final_codes
                if missing:
                    errors.append(Problem(409, "COREQUISITE_NOT_MET", "本批最终注册中缺少同修课。", {"subject_codes": sorted(missing)}))
                if excluded:
                    errors.append(Problem(409, "EXCLUSION_CONFLICT", "本批存在互斥课程。", {"subject_codes": sorted(excluded)}))
            items.append({
                "item_id": row["item_id"], "subject_code": row["subject_code"],
                "expected_outcome": "BLOCKED" if errors else outcome,
                "checks": [{"rule": "SELECTION_ELIGIBILITY_CAPACITY", "passed": not errors,
                            "message": errors[0].message if errors else "组合、资格和名额校验已通过。"}],
                "blockers": [self.blocker(error) for error in errors],
                "warnings": ["确认后加入候补，补位不保证。"] if outcome == "WAITLISTED" and not errors else [],
            })
        registered_add = self.credits([r for r, outcome, errors in candidates if outcome == "REGISTERED" and not errors])
        waiting_add = self.credits([r for r, outcome, errors in candidates if outcome == "WAITLISTED" and not errors])
        projection = self.projection(student_id, registered_add, waiting_add)
        limits = context["credit_limits"]
        if registered_add and projection["registered_after"] > limits["max_registered_credits"]:
            global_errors.append(Problem(409, "REGISTERED_CREDIT_LIMIT_EXCEEDED", "正式选课学分超出上限。"))
        if waiting_add and projection["waitlist_after"] > limits["max_waitlist_credits"]:
            global_errors.append(Problem(409, "WAITLIST_CREDIT_LIMIT_EXCEEDED", "候补学分超出上限。"))
        if registered_add and limits["phase_extra_credit_limit"] is not None and (
                limits["phase_extra_credit_used"] + registered_add > limits["phase_extra_credit_limit"]):
            global_errors.append(Problem(409, "PHASE_EXTRA_CREDIT_LIMIT_EXCEEDED", "超出此阶段新增学分限制。"))
        errors = global_errors + [error for _, _, problems in candidates for error in problems]
        return {"items": items, "credit_projection": projection,
                "blockers": [self.blocker(error) for error in global_errors], "can_submit": not errors}, errors

    def save_preview(self, student_id, action, target_id, view, *, cart_version=None, requested=None):
        fingerprint = sha256(json.dumps(view, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        return self.s.add("previews", {
            "preview_id": new_id("preview"), "student_id": student_id, "semester_id": self.s.semester,
            "action": action, "target_id": target_id, "cart_version": cart_version,
            "plan_version": self.plan_version(student_id), "state_fingerprint": fingerprint,
            "expires_at": (self.s.now + timedelta(seconds=self.s.scenario["preview_ttl_seconds"])).isoformat(),
            "requested_group_id": requested["group_id"] if requested else None,
            "requested_component_ids": requested["component_ids"] if requested else [],
            **view,
        })

    def preview_for(self, student_id, action, target, body):
        if not body["user_confirmed"]:
            raise Problem(422, "CONFIRMATION_REQUIRED", "需要学生明确确认后再提交。")
        preview = self.s.find("previews", preview_id=body["preview_id"], student_id=student_id,
                              semester_id=self.s.semester, action=action, target_id=target)
        if not preview:
            raise Problem(409, "INVALID_PREVIEW", "预览与身份、操作或目标不匹配。")
        if timestamp(preview["expires_at"]) <= self.s.now:
            raise Problem(409, "PREVIEW_EXPIRED", "预览已到期，请重新预览。", next_action="REPREVIEW")
        if preview["plan_version"] != self.plan_version(student_id):
            raise Problem(409, "PREVIEW_STALE", "个人修读计划已变化，请重新预览。", next_action="REPREVIEW")
        return preview

    @staticmethod
    def recheck(preview, view, errors):
        fingerprint = sha256(json.dumps(view, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if preview["state_fingerprint"] != fingerprint:
            raise Problem(409, "PREVIEW_STALE", "资格、学分或名额已变化，请重新预览。", view, "REPREVIEW")
        if errors:
            raise errors[0]

    def register(self, student_id, row, source):
        plan = self.s.find("personal_study_plans", student_id=student_id)
        item = next((i for i in plan["items"] if i["subject_code"] == row["subject_code"]
                     and i["target_semester_id"] == self.s.semester), None) if plan else None
        reg_id, attempt_id = new_id("reg"), new_id("attempt")
        self.s.add("academic_attempts", {
            "attempt_id": attempt_id, "student_id": student_id, "plan_item_id": item["plan_item_id"] if item else None,
            "semester_id": self.s.semester, "subject_code": row["subject_code"],
            "registration_id": reg_id, "result": "IN_PROGRESS",
        })
        record = self.s.add("registrations", {
            "registration_id": reg_id, "student_id": student_id, "semester_id": self.s.semester,
            "subject_code": row["subject_code"], "group_id": row["group_id"], "component_ids": list(row["component_ids"]),
            "source": source, "source_adjustment_id": item["source_adjustment_id"] if item else None,
            "plan_item_id": item["plan_item_id"] if item else None, "attempt_id": attempt_id,
            "status": "REGISTERED", "created_at": self.s.now.isoformat(), "dropped_at": None,
        })
        self.s.event(student_id, source, reg_id, None, record)
        return record

    def join(self, student_id, row):
        sequence = len(self.s.data["waitlist_entries"]) + 1
        prefix = f"wait-g{self.s.demo_group}" if self.s.demo_group else "wait"
        entry = self.s.add("waitlist_entries", {
            "entry_id": f"{prefix}-{self.s.scenario['generation']}-{sequence:08d}",
            "student_id": student_id, "semester_id": self.s.semester,
            "subject_code": row["subject_code"], "group_id": row["group_id"], "component_ids": list(row["component_ids"]),
            "status": "WAITLISTED", "joined_at": self.s.now.isoformat(),
            "last_processed_at": None, "last_blockers": [], "registration_id": None,
        })
        self.s.event(student_id, "WAITLIST_JOINED", entry["entry_id"], None, entry)
        return entry

    def submit(self, student_id, body):
        cart = self.cart(student_id)
        preview = self.preview_for(student_id, "CART_SUBMIT", cart["cart_id"], body)
        if body["cart_version"] != cart["version"] or preview["cart_version"] != cart["version"]:
            raise Problem(409, "PREVIEW_STALE", "购物车已修改，请重新预览。", next_action="REPREVIEW")
        view, errors = self.batch(student_id, cart)
        self.recheck(preview, view, errors)
        results = []
        for row, item in zip(cart["items"], view["items"]):
            registered = item["expected_outcome"] == "REGISTERED"
            reg_id = self.register(student_id, row, "STUDENT_SUBMISSION")["registration_id"] if registered else None
            wait_id = self.join(student_id, row)["entry_id"] if not registered else None
            results.append({"item_id": row["item_id"], "outcome": item["expected_outcome"],
                            "registration_id": reg_id, "waitlist_entry_id": wait_id})
        cart["items"].clear()
        cart["version"] += 1
        submission_id = new_id("submission")
        return self.s.add("submissions", {
            "submission_id": submission_id, "student_id": student_id, "semester_id": self.s.semester,
            "preview_id": preview["preview_id"], "reference_number": "MOCK-" + submission_id.split("-")[1].upper(),
            "status": "COMMITTED", "results": results, "created_at": self.s.now.isoformat(),
        })

    def wait_view(self, entry):
        queue = self.waiting(group_id=entry["group_id"])
        return {**entry, "queue_position": next((i for i, item in enumerate(queue, 1)
                                                 if item["entry_id"] == entry["entry_id"]), None),
                "next_processing_at": None if self.s.queue_closed else self.s.scenario["next_top_up_at"]}

    def action_view(self, student_id, action, row, selection=None):
        capability = {"DROP": "drop", "CANCEL_WAITLIST": "cancel_waitlist", "CHANGE_COMPONENT": "change_component"}[action]
        problem = self.time_problem(student_id, capability)
        errors = [problem] if problem else []
        registered = row["status"] == "REGISTERED"
        waiting = row["status"] == "WAITLISTED"
        credit = self.credits([row])
        if action == "DROP":
            if not registered:
                errors.append(Problem(409, "DROP_NOT_ALLOWED", "该注册记录已非有效状态。"))
            if row["source"] in {"DEPARTMENT_PREASSIGNED", "DEPARTMENT_ADJUSTMENT"} and self.policy(student_id)["preassigned_drop_requires_approval"]:
                errors.append(Problem(409, "PREASSIGNED_DROP_APPROVAL_REQUIRED", "预选或系办代注册课程需要专门退选批准。"))
            dependent_codes = [r["subject_code"] for r in self.active(student_id) if r is not row and row["subject_code"] in
                               self.s.require("subjects", subject_code=r["subject_code"])["corequisite_codes"]]
            if dependent_codes:
                errors.append(Problem(409, "COREQUISITE_NOT_MET", "退选将使另一门课程缺少同修课。", {"subject_codes": dependent_codes}))
        if action == "CANCEL_WAITLIST" and not waiting:
            errors.append(Problem(409, "WAITLIST_NOT_ACTIVE", "该候补已非活动状态。"))
        if action == "CHANGE_COMPONENT":
            if not registered:
                errors.append(Problem(409, "CHANGE_NOT_ALLOWED", "只有有效注册才能换班。"))
            else:
                candidate = {**selection, "subject_code": row["subject_code"]}
                try:
                    group = self.selection(student_id, candidate, ignore_registration=row["registration_id"])
                    if candidate["group_id"] == row["group_id"] and set(candidate["component_ids"]) == set(row["component_ids"]):
                        raise Problem(409, "COMPONENT_SELECTION_UNCHANGED", "目标组合与现有组合相同。")
                    conflict = self.conflicts(candidate, [r for r in self.active(student_id) if r is not row])
                    if conflict:
                        raise conflict
                    if not self.has_space(candidate, group, ignore_registration=row["registration_id"]):
                        raise Problem(409, "CLASS_FULL", "目标班别或组件已满。")
                except Problem as error:
                    errors.append(error)
        projection = self.projection(student_id, -credit if action == "DROP" and registered and not errors else 0,
                                     -credit if action == "CANCEL_WAITLIST" and waiting and not errors else 0)
        return {"can_submit": not errors, "items": [], "blockers": [self.blocker(e) for e in errors],
                "credit_projection": projection, "target_state": {"status": row["status"], "group_id": row["group_id"],
                                                                  "component_ids": list(row["component_ids"])}}, errors

    def drop(self, row, replan=True):
        before = deepcopy(row)
        row.update(status="DROPPED", dropped_at=self.s.now.isoformat())
        self.s.require("academic_attempts", attempt_id=row["attempt_id"])["result"] = "DROPPED"
        if replan and row["plan_item_id"]:
            plan = self.s.find("personal_study_plans", student_id=row["student_id"])
            item = next(i for i in plan["items"] if i["plan_item_id"] == row["plan_item_id"])
            item["scheduling_status"] = "NEEDS_REPLAN"
            plan["version"] += 1
        self.s.event(row["student_id"], "REGISTRATION_DROPPED", row["registration_id"], before, row)

    def cancel(self, row):
        before = deepcopy(row)
        row["status"] = "CANCELLED"
        self.s.event(row["student_id"], "WAITLIST_CANCELLED", row["entry_id"], before, row)

    def perform_action(self, student_id, action, row, body):
        target = row.get("registration_id") if action != "CANCEL_WAITLIST" else row["entry_id"]
        preview = self.preview_for(student_id, action, target, body)
        requested = {"group_id": preview["requested_group_id"], "component_ids": preview["requested_component_ids"]}
        view, errors = self.action_view(student_id, action, row, requested)
        self.recheck(preview, view, errors)
        self.s.data["previews"].remove(preview)
        if action == "DROP":
            self.drop(row)
            return {"result": "DROPPED", "registration_id": target, "credit_projection": view["credit_projection"]}
        if action == "CANCEL_WAITLIST":
            self.cancel(row)
            return {"result": "CANCELLED", "entry_id": target, "credit_projection": view["credit_projection"]}
        before = deepcopy(row)
        row.update(requested)
        self.s.event(student_id, "COMPONENT_CHANGED", target, before, row)
        return row
