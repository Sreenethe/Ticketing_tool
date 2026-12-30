from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from typing import Optional

from database import get_db
from dotenv import load_dotenv
from fastapi import Depends, Header, HTTPException
import jwt
from models import (
    AccessDecisionLog,
    ApprovalStatusEnum,
    Assigining,
    RoleEnum,
    SlaStatusEnum,
    StatusEnum,
    Ticket,
    User,
)
from sqlalchemy.orm import Session

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
JWT_SECRET = os.getenv("JWT_SECRET")

if not GOOGLE_CLIENT_ID or not JWT_SECRET:
  raise RuntimeError("Missing GOOGLE_CLIENT_ID or JWT_SECRET in .env file")


def create_session_jwt(user: User) -> str:
  payload = {
      "sub": str(user.id),
      "email": user.email,
      "role": user.role.value if hasattr(user.role, "value") else user.role,
      "exp": datetime.now(timezone.utc) + timedelta(hours=8),
  }
  return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def get_current_user(
    authorization: str = Header(...), db: Session = Depends(get_db)
) -> User:
  try:
    token = authorization.split(" ")[1]
    payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    user_id = int(payload.get("sub"))
    user = db.query(User).filter(User.id == user_id).first()
    if not user or user.is_deleted:
      raise HTTPException(status_code=401, detail="Account not found.")
    if not user.is_active:
      raise HTTPException(
          status_code=403,
          detail="Your account has been deactivated by the Admin.",
      )
    return user
  except HTTPException:
    raise
  except Exception:
    raise HTTPException(status_code=401, detail="Invalid or expired token.")


def get_current_admin(current_user: User = Depends(get_current_user)) -> User:
  role_val = (
      current_user.role.value
      if hasattr(current_user.role, "value")
      else current_user.role
  )
  if role_val != "ADMIN":
    raise HTTPException(status_code=403, detail="Admin access required.")
  return current_user


def get_latest_rejection_reason(db: Session, user_id: int) -> str:
  latest_rejection = (
      db.query(AccessDecisionLog)
      .filter(
          AccessDecisionLog.user_id == user_id,
          AccessDecisionLog.decision == ApprovalStatusEnum.REJECTED,
      )
      .order_by(AccessDecisionLog.decided_at.desc())
      .first()
  )
  if latest_rejection and latest_rejection.feedback_reason:
    return latest_rejection.feedback_reason
  return "No specific reason provided."


def evaluate_sla_status(assignment: Assigining) -> str:
  if not assignment.assigned_at or not assignment.category:
    return SlaStatusEnum.IN_TIME.value

  assigned_time = assignment.assigned_at
  if assigned_time.tzinfo is None:
    assigned_time = assigned_time.replace(tzinfo=timezone.utc)

  deadline = assigned_time + timedelta(
      hours=int(assignment.category.duration_hours)
  )
  check_time = assignment.completed_at or datetime.now(timezone.utc)
  if check_time.tzinfo is None:
    check_time = check_time.replace(tzinfo=timezone.utc)

  return (
      SlaStatusEnum.IN_TIME.value
      if check_time <= deadline
      else SlaStatusEnum.OVERDUE.value
  )
def find_available_support_agent(
    db: Session, exclude_user_id: Optional[int] = None
) -> Optional[User]:
  query = db.query(User).filter(
      User.role == RoleEnum.SUPPORT,
      User.approval_status == ApprovalStatusEnum.APPROVED,
      User.is_active == True,
      User.is_deleted == False,
  )
  if exclude_user_id is not None:
    query = query.filter(User.id != exclude_user_id)

  active_support = query.order_by(User.id.asc()).all()

  for agent in active_support:
    active_count = (
        db.query(Ticket)
        .filter(
            Ticket.assigned_to_id == agent.id,
            Ticket.status.in_([StatusEnum.ASSIGNED, StatusEnum.IN_PROGRESS]),
        )
        .count()
    )
    if active_count == 0:
      return agent

  return None
