from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, model_validator

FullPolicy = Literal["REJECT", "WAITLIST_IF_AVAILABLE"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SessionInput(Input):
    student_id: str = Field(pattern=r"^[0-9]{8}d$")


class Selection(Input):
    group_id: str = Field(min_length=1)
    component_ids: list[str] = Field(min_length=1, max_length=12)


class CartItemInput(Selection):
    subject_code: str = Field(min_length=1)
    on_full: FullPolicy


class CartPatch(Input):
    expected_cart_version: int = Field(ge=0)
    component_ids: list[str] | None = Field(default=None, min_length=1, max_length=12)
    on_full: FullPolicy | None = None

    @model_validator(mode="after")
    def has_change(self):
        if self.component_ids is None and self.on_full is None:
            raise ValueError("至少提供 component_ids 或 on_full")
        return self


class CartPreviewInput(Input):
    cart_version: int = Field(ge=0)


class Confirmation(Input):
    preview_id: str = Field(min_length=1)
    user_confirmed: StrictBool


class CartConfirmation(Confirmation):
    cart_version: int = Field(ge=0)


class MarkRead(Input):
    read: Literal[True]


class ClockInput(Input):
    to_business_time: AwareDatetime


class TopUpInput(Input):
    semester_id: str


class ResetInput(Input):
    expected_generation: int = Field(ge=1)


class Approval(Input):
    approval_reference: str = Field(min_length=1)
    approved_by: str = Field(min_length=1)
    approved_at: AwareDatetime
    reason_code: str = Field(min_length=1)
    conditions: list[str] = Field(default_factory=list)
    waivers: list[str] = Field(default_factory=list)
    source: Literal["SYNTHETIC_FIXTURE", "SYNTHETIC_IMPORT"]


class AdjustmentInput(Input):
    adjustment_id: str = Field(min_length=1)
    student_id: str = Field(pattern=r"^[0-9]{8}d$")
    plan_item_id: str
    type: Literal["ADVANCE", "DEFER"]
    from_semester_id: str
    to_semester_id: str
    approval_status: Literal["APPROVED"] = "APPROVED"
    application_status: Literal["PENDING"] = "PENDING"
    expected_plan_version: int = Field(ge=1)
    approval: Approval
    drop_existing: StrictBool = False


class Meta(BaseModel):
    request_id: str
    mock: Literal[True] = True
    rule_version: str
    business_time: datetime


class Success(BaseModel):
    success: Literal[True] = True
    data: dict | list
    meta: Meta


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict | list
    retryable: bool = False
    next_action: str | None = None


class Failure(BaseModel):
    success: Literal[False] = False
    error: ErrorDetail
    meta: Meta
