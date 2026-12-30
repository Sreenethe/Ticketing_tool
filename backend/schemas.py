import re
from typing import Literal
from pydantic import BaseModel, field_validator


class GoogleAuthRequest(BaseModel):
  token: str


class AccessRequestPayload(BaseModel):
  token: str
  role: Literal["EMPLOYEE", "SUPPORT"]
  empid: str

  @field_validator("empid")
  @classmethod
  def validate_empid(cls, value: str) -> str:
    cleaned = value.strip().upper()
    if not re.fullmatch(r"EMP\d{3}", cleaned):
      raise ValueError(
          "Employee ID must be 6 characters: 'EMP' followed by 3 digits (e.g.,"
          " EMP102)."
      )
    return cleaned


class DenyUserRequest(BaseModel):
  reason: str


class CategoryCreate(BaseModel):
  category_name: str
  duration_hours: int


class TicketAssign(BaseModel):
  support_user_id: int


class TicketStatusUpdate(BaseModel):
  status: Literal["PENDING", "ASSIGNED", "IN_PROGRESS", "COMPLETED"]


class OverdueReasonRequest(BaseModel):
  reason: str
