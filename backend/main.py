
from datetime import datetime, timedelta, timezone
import os
import re
import shutil
from typing import Literal, Optional
import uuid
from sqlalchemy import func
from dotenv import load_dotenv
from pathlib import Path

from database import get_db
from email_utils import send_approval_email, send_rejection_email
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
import jwt
from models import (
    AccessDecisionLog,
    ApprovalStatusEnum,
    Assigining,
    Categories,
    SlaStatusEnum,
    StatusEnum,
    Ticket,
    RoleEnum,
    User,
)
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount uploads directory for ticket screenshot attachments
UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
JWT_SECRET = os.getenv("JWT_SECRET")

if not GOOGLE_CLIENT_ID or not JWT_SECRET:
  raise RuntimeError("Missing GOOGLE_CLIENT_ID or JWT_SECRET in .env file")


# --- Pydantic Schemas ---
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


# --- Auth & SLA Helpers ---
def create_session_jwt(user: User) -> str:
  payload = {
      "sub": str(user.id),  # JWT 'sub' claim must be a string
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


# --- 1. Authentication & Onboarding Routes ---
@app.get("/auth/me")
def check_session_status(current_user: User = Depends(get_current_user)):
  return {
      "id": current_user.id,
      "name": current_user.name,
      "email": current_user.email,
      "role": (
          current_user.role.value
          if hasattr(current_user.role, "value")
          else current_user.role
      ),
      "is_active": current_user.is_active,
  }


@app.post("/auth/google")
def google_login(data: GoogleAuthRequest, db: Session = Depends(get_db)):
  try:
    idinfo = id_token.verify_oauth2_token(
        data.token,
        google_requests.Request(),
        GOOGLE_CLIENT_ID,
        clock_skew_in_seconds=120,
    )
  except ValueError as e:
    raise HTTPException(
        status_code=401, detail=f"Invalid Google token: {str(e)}"
    )

  user = db.query(User).filter(User.email == idinfo["email"]).first()

  if user:
    if user.is_deleted:
      raise HTTPException(
          status_code=403,
          detail="This account has been removed. Contact your Admin.",
      )
    if not user.is_active:
      raise HTTPException(
          status_code=403,
          detail="Your account is currently deactivated. Contact your Admin.",
      )
    if not user.sub or user.sub in ("temp-admin-sub", "pending_google_sub"):
      user.sub = idinfo["sub"]
      db.commit()

    status_val = (
        user.approval_status.value
        if hasattr(user.approval_status, "value")
        else user.approval_status
    )
    role_val = user.role.value if hasattr(user.role, "value") else user.role

    if status_val == "PENDING":
      return {
          "status": "PENDING_APPROVAL",
          "message": (
              "Your request is still pending Admin approval. You will receive"
              " an email once approved."
          ),
      }

    if status_val == "REJECTED":
      reason_text = get_latest_rejection_reason(db, user.id)
      return {
          "status": "REQUEST_REJECTED",
          "reason": reason_text,
          "message": (
              f"Your previous request was rejected. Reason: {reason_text}"
          ),
      }

    return {
        "status": "LOGIN_SUCCESS",
        "access_token": create_session_jwt(user),
        "role": role_val,
        "name": user.name,
    }

  return {
      "status": "REGISTRATION_REQUIRED",
      "email": idinfo["email"],
      "name": idinfo.get("name"),
  }


@app.post("/auth/request-access")
def request_access(data: AccessRequestPayload, db: Session = Depends(get_db)):
  try:
    idinfo = id_token.verify_oauth2_token(
        data.token,
        google_requests.Request(),
        GOOGLE_CLIENT_ID,
        clock_skew_in_seconds=120,
    )
  except ValueError as e:
    raise HTTPException(
        status_code=401, detail=f"Invalid Google token: {str(e)}"
    )

  existing_user = db.query(User).filter(User.email == idinfo["email"]).first()

  if existing_user:
    if existing_user.is_deleted:
      raise HTTPException(
          status_code=403,
          detail="This account was removed. Contact your Admin to restore it.",
      )

    status_val = (
        existing_user.approval_status.value
        if hasattr(existing_user.approval_status, "value")
        else existing_user.approval_status
    )

    if status_val == "PENDING":
      raise HTTPException(
          status_code=400,
          detail="Your request is already pending Admin approval.",
      )
    if status_val == "APPROVED":
      raise HTTPException(
          status_code=400,
          detail="Your account is already approved. Please sign in.",
      )

    if status_val == "REJECTED":
      empid_owner = db.query(User).filter(User.empid == data.empid).first()
      if empid_owner and empid_owner.id != existing_user.id:
        raise HTTPException(
            status_code=400, detail="Employee ID already exists."
        )

      existing_user.empid = data.empid
      existing_user.role = data.role
      existing_user.approval_status = ApprovalStatusEnum.PENDING
      db.commit()

      return {
          "status": "REQUEST_SUBMITTED",
          "message": (
              "Your updated access request has been re-submitted to the Admin."
          ),
      }

  if db.query(User).filter(User.empid == data.empid).first():
    raise HTTPException(status_code=400, detail="Employee ID already exists.")

  # User.id auto-increments; store Google's 'sub' in User.sub
  new_request = User(
      sub=idinfo["sub"],
      email=idinfo["email"],
      email_verified=idinfo.get("email_verified", False),
      name=idinfo.get("name", "User"),
      empid=data.empid,
      role=data.role,
      approval_status=ApprovalStatusEnum.PENDING,
  )
  db.add(new_request)
  db.commit()

  return {
      "status": "REQUEST_SUBMITTED",
      "message": (
          "Request sent to Admin. You will receive an email once approved."
      ),
  }


# --- 2. Admin User Management & Approval Routes ---
@app.get("/admin/pending-users")
def get_pending_users(
    db: Session = Depends(get_db), admin: User = Depends(get_current_admin)
):
  users = (
      db.query(User)
      .filter(
          User.approval_status == ApprovalStatusEnum.PENDING,
          User.is_deleted == False,
      )
      .all()
  )
  return [
      {
          "id": u.id,
          "name": u.name,
          "email": u.email,
          "empid": u.empid,
          "role": u.role.value if hasattr(u.role, "value") else u.role,
          "created_at": u.created_at,
      }
      for u in users
  ]


@app.post("/admin/approve-user/{user_id}")
def approve_user(
    user_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
  user = (
      db.query(User)
      .filter(User.id == user_id, User.is_deleted == False)
      .first()
  )
  if not user:
    raise HTTPException(status_code=404, detail="User request not found")

  user.approval_status = ApprovalStatusEnum.APPROVED
  role_val = user.role.value if hasattr(user.role, "value") else user.role

  log_entry = AccessDecisionLog(
      user_id=user.id,
      reviewed_by_admin_id=admin.id,
      decision=ApprovalStatusEnum.APPROVED,
      feedback_reason="Approved by Admin",
  )
  db.add(log_entry)
  db.commit()

  background_tasks.add_task(
      send_approval_email, user.email, user.name, role_val
  )
  return {"message": f"{user.name} approved as {role_val}. Approval email sent."}


@app.post("/admin/deny-user/{user_id}")
def deny_user(
    user_id: int,
    data: DenyUserRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
  if not data.reason.strip():
    raise HTTPException(status_code=400, detail="Rejection reason is required")

  user = (
      db.query(User)
      .filter(User.id == user_id, User.is_deleted == False)
      .first()
  )
  if not user:
    raise HTTPException(status_code=404, detail="User request not found")

  user.approval_status = ApprovalStatusEnum.REJECTED

  log_entry = AccessDecisionLog(
      user_id=user.id,
      reviewed_by_admin_id=admin.id,
      decision=ApprovalStatusEnum.REJECTED,
      feedback_reason=data.reason.strip(),
  )
  db.add(log_entry)
  db.commit()

  background_tasks.add_task(
      send_rejection_email, user.email, user.name, data.reason.strip()
  )
  return {"message": f"{user.name}'s request was rejected. Feedback email sent."}


@app.get("/admin/decision-logs")
def get_decision_logs(
    db: Session = Depends(get_db), admin: User = Depends(get_current_admin)
):
  logs = (
      db.query(AccessDecisionLog)
      .order_by(AccessDecisionLog.decided_at.desc())
      .all()
  )
  return [
      {
          "id": log.id,
          "user_name": log.user.name if log.user else "Unknown",
          "user_email": log.user.email if log.user else "Unknown",
          "empid": log.user.empid if log.user else "-",
          "role": (
              log.user.role.value
              if log.user and hasattr(log.user.role, "value")
              else (log.user.role if log.user else "-")
          ),
          "decision": (
              log.decision.value
              if hasattr(log.decision, "value")
              else log.decision
          ),
          "feedback_reason": log.feedback_reason,
          "decided_at": log.decided_at,
      }
      for log in logs
  ]


@app.get("/admin/users")
def get_all_users(
    db: Session = Depends(get_db), admin: User = Depends(get_current_admin)
):
  users = (
      db.query(User)
      .filter(User.is_deleted == False)
      .order_by(User.created_at.desc())
      .all()
  )
  return [
      {
          "id": u.id,
          "name": u.name,
          "email": u.email,
          "empid": u.empid,
          "role": u.role.value if hasattr(u.role, "value") else u.role,
          "approval_status": (
              u.approval_status.value
              if hasattr(u.approval_status, "value")
              else u.approval_status
          ),
          "is_active": u.is_active,
      }
      for u in users
  ]


@app.patch("/admin/users/{user_id}/toggle-active")
def toggle_user_active(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
  if user_id == admin.id:
    raise HTTPException(
        status_code=400, detail="You cannot deactivate your own Admin account."
    )

  user = (
      db.query(User)
      .filter(User.id == user_id, User.is_deleted == False)
      .first()
  )
  if not user:
    raise HTTPException(status_code=404, detail="User not found")

  user.is_active = not user.is_active
  db.commit()
  state = "activated" if user.is_active else "deactivated"
  return {"message": f"{user.name} has been {state}."}


@app.delete("/admin/users/{user_id}")
def soft_delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
  if user_id == admin.id:
    raise HTTPException(
        status_code=400, detail="You cannot delete your own Admin account."
    )

  user = (
      db.query(User)
      .filter(User.id == user_id, User.is_deleted == False)
      .first()
  )
  if not user:
    raise HTTPException(status_code=404, detail="User not found")

  user.is_deleted = True
  user.is_active = False
  db.commit()
  return {"message": f"{user.name} ({user.empid}) has been removed."}


@app.get("/admin/support-staff")
def get_support_staff(
    db: Session = Depends(get_db), admin: User = Depends(get_current_admin)
):
  staff = (
      db.query(User)
      .filter(
          User.role == "SUPPORT",
          User.approval_status == ApprovalStatusEnum.APPROVED,
          User.is_active == True,
          User.is_deleted == False,
      )
      .all()
  )
  return [{"id": s.id, "name": s.name, "empid": s.empid} for s in staff]


# --- 3. Categories & SLA Duration Routes ---
@app.get("/categories")
def list_categories(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
  cats = db.query(Categories).filter(Categories.is_active == True).all()
  return [
      {
          "id": c.id,
          "category_name": c.category_name,
          "duration_hours": c.duration_hours,
      }
      for c in cats
  ]


@app.post("/admin/categories")
def create_category(
    data: CategoryCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
  if (
      db.query(Categories)
      .filter(Categories.category_name == data.category_name.strip())
      .first()
  ):
    raise HTTPException(status_code=400, detail="Category already exists.")

  cat = Categories(
      category_name=data.category_name.strip(),
      duration_hours=data.duration_hours,
      is_active=True,
  )
  db.add(cat)
  db.commit()
  db.refresh(cat)
  return {
      "message": (
          f"Category '{cat.category_name}' created ({cat.duration_hours}h SLA)."
      ),
      "id": cat.id,
  }

# def find_available_support_agent(db: Session) -> Optional[User]:
#   active_support = (
#       db.query(User)
#       .filter(
#           User.role == RoleEnum.SUPPORT,
#           User.approval_status == ApprovalStatusEnum.APPROVED,
#           User.is_active == True,
#           User.is_deleted == False,
#       )
#       .all()
#   )
#   for agent in active_support:
#     active_count = (
#         db.query(Ticket)
#         .filter(
#             Ticket.assigned_to_id == agent.id,
#             Ticket.status.in_(
#                 [StatusEnum.PENDING, StatusEnum.ASSIGNED, StatusEnum.IN_PROGRESS]
#             ),
#         )
#         .count()
#     )
#     if active_count == 0:
#       return agent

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

  # Only return a Support agent who currently has ZERO active tickets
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

  # All support agents are busy -> ticket waits in PENDING queue
  return None


  # Pick the Support agent with the lowest count of active (non-completed) tickets
  best_agent = min(
      active_support,
      key=lambda agent: db.query(Ticket)
      .filter(
          Ticket.assigned_to_id == agent.id,
          Ticket.status.in_(
              [StatusEnum.PENDING, StatusEnum.ASSIGNED, StatusEnum.IN_PROGRESS]
          ),
      )
      .count(),
  )
  return best_agent


# --- 4. Ticketing, Image Upload & SLA Assignment Routes ---
@app.post("/tickets")
def create_ticket(
    subject: str = Form(...),
    description: str = Form(...),
    category_id: int = Form(...),
    image: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
  category = db.query(Categories).filter(Categories.id == category_id).first()
  if not category:
    raise HTTPException(status_code=404, detail="Selected category not found.")

  saved_image_url = None
  if image and image.filename:
    if image.content_type not in ALLOWED_IMAGE_TYPES:
      raise HTTPException(
          status_code=400,
          detail="Only PNG, JPG, WEBP, or GIF images are allowed.",
      )
    ext = os.path.splitext(image.filename)[1]
    unique_filename = f"{uuid.uuid4().hex}{ext}"
    file_path = os.path.join(UPLOAD_DIR, unique_filename)
    with open(file_path, "wb") as buffer:
      shutil.copyfileobj(image.file, buffer)
    saved_image_url = f"/uploads/{unique_filename}"

  available_agent = find_available_support_agent(db, exclude_user_id = current_user.id)
  ticket = Ticket(
      subject=subject,
      description=description,
      category_id=category_id,
      image_path=saved_image_url,
      user_id=current_user.id,
      assigned_to_id=available_agent.id if available_agent else None,
      status=StatusEnum.ASSIGNED if available_agent else StatusEnum.PENDING,
  )
  db.add(ticket)
  db.commit()
  db.refresh(ticket)

  if available_agent:
    assignment = Assigining(
        ticket_id=ticket.id,
        category_id=ticket.category_id,
        user_id=ticket.user_id,
        assigned_to_id=available_agent.id,
        status=StatusEnum.ASSIGNED,
        assigned_at=datetime.now(timezone.utc),
    )
    db.add(assignment)
    db.commit()
    return {
        "message": (
            f"Ticket created and auto-assigned to {available_agent.name}."
        ),
        "ticket_id": ticket.id,
        "assigned_to": available_agent.name,
    }

  return {
      "message": (
          "Ticket created (all support staff are currently busy; queued in"
          " PENDING)."
      ),
      "ticket_id": ticket.id,
  }


  # if available_agent:
  #   assignment = Assigining(
  #     ticket_id=ticket.id,
  #     category_id=ticket.category_id,
  #     user_id=ticket.user_id,
  #     assigned_to_id=available_agent.id,
  #     status=StatusEnum.ASSIGNED,
  #     assigned_at=datetime.now(timezone.utc),
  # )
  # db.add(assignment)
  # db.commit()
  # return {
  #     "message": f"Ticket created and auto-assigned to {available_agent.name}.",
  #     "ticket_id": ticket.id,
  #     "assigned_to": available_agent.name,
  # }

  # return {
  #     "message": "Ticket created (no support staff currently available; queued for Admin).",
  #       "ticket_id": ticket.id, }

@app.get("/tickets")
def list_tickets(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
  role_val = (
      current_user.role.value
      if hasattr(current_user.role, "value")
      else current_user.role
  )

  if role_val == "ADMIN":
    tickets = db.query(Ticket).order_by(Ticket.created_at.desc()).all()
  # elif role_val == "SUPPORT":
  #   tickets = (
  #       db.query(Ticket)
  #       .filter(
  #           (Ticket.assigned_to_id == current_user.id)
  #           | (Ticket.assigned_to_id.is_(None))
  #       )
  #       .order_by(Ticket.created_at.desc())
  #       .all()
  #   )
  elif role_val == "SUPPORT":
    tickets = (
        db.query(Ticket)
        .filter(Ticket.assigned_to_id == current_user.id)
        .order_by(Ticket.created_at.desc())
        .all()
    )

  else:
    tickets = (
        db.query(Ticket)
        .filter(Ticket.user_id == current_user.id)
        .order_by(Ticket.created_at.desc())
        .all()
    )

  results = []
  for t in tickets:
    assignment = (
        db.query(Assigining)
        .filter(Assigining.ticket_id == t.id)
        .order_by(Assigining.id.desc())
        .first()
    )
    sla_status = None
    if assignment:
      sla_status = (
          assignment.completion_time.value
          if assignment.completion_time
          else evaluate_sla_status(assignment)
      )

    deadline_at = None
    if assignment and assignment.assigned_at and assignment.category:
      assigned_time = assignment.assigned_at
      if assigned_time.tzinfo is None:
        assigned_time = assigned_time.replace(tzinfo=timezone.utc)
      deadline_dt = assigned_time + timedelta(
          hours=int(assignment.category.duration_hours)
      )
      deadline_at = deadline_dt.isoformat()

    results.append({
        "id": t.id,
        "subject": t.subject,
        "description": t.description,
        "image_path": t.image_path,
        "category": t.category.category_name if t.category else "General",
        "duration_hours": t.category.duration_hours if t.category else None,
        "deadline_at": deadline_at,
        "status": t.status.value if hasattr(t.status, "value") else t.status,
        "sla_status": sla_status,
        "overdue_reason": assignment.overdue_reason if assignment else None,
        "created_by": t.creator.name if t.creator else "Unknown",
        "assigned_to": t.assignee.name if t.assignee else "Unassigned",
        "assigned_to_email": t.assignee.email if t.assignee else "-",
        "assigned_to_id": t.assigned_to_id,
        "created_at": t.created_at,
    })
  return results

@app.patch("/tickets/{ticket_id}/status")
def update_ticket_status(
    ticket_id: int,
    data: TicketStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
  role_val = (
      current_user.role.value
      if hasattr(current_user.role, "value")
      else current_user.role
  )
  if role_val not in ["SUPPORT", "ADMIN"]:
    raise HTTPException(
        status_code=403, detail="Only Support or Admin can update status"
    )

  ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
  if not ticket:
    raise HTTPException(status_code=404, detail="Ticket not found")

  assignment = (
      db.query(Assigining)
      .filter(Assigining.ticket_id == ticket.id)
      .order_by(Assigining.id.desc())
      .first()
  )

  # 1. Verify ownership BEFORE changing any fields
  if role_val == "SUPPORT":
    if (
        ticket.assigned_to_id is not None
        and ticket.assigned_to_id != current_user.id
    ):
      raise HTTPException(
          status_code=403,
          detail="This ticket is assigned to another support agent.",
      )

    if (
        assignment
        and evaluate_sla_status(assignment) == SlaStatusEnum.OVERDUE.value
        and not assignment.overdue_reason
    ):
      raise HTTPException(
          status_code=403,
          detail=(
              "This ticket is OVERDUE. Please submit the overdue reason before"
              " taking any action."
          ),
      )
    
    if ticket.assigned_to_id is None:
      ticket.assigned_to_id = current_user.id

  # 2. Enforce step-by-step transition (IN_PROGRESS before COMPLETED)
  new_status = StatusEnum(data.status)
  if (
      new_status == StatusEnum.COMPLETED
      and ticket.status != StatusEnum.IN_PROGRESS
  ):
    raise HTTPException(
        status_code=400,
        detail=(
            "Ticket must be moved to IN_PROGRESS before marking it COMPLETED."
        ),
    )

  ticket.status = new_status

  # 3. Sync Assigining table
  assignment = (
      db.query(Assigining).filter(Assigining.ticket_id == ticket.id).first()
  )
  if not assignment:
    assignment = Assigining(
        ticket_id=ticket.id,
        category_id=ticket.category_id,
        user_id=ticket.user_id,
        assigned_to_id=ticket.assigned_to_id,
        status=new_status,
        assigned_at=datetime.now(timezone.utc),
    )
    db.add(assignment)
  else:
    assignment.status = new_status

  # 4. On COMPLETED: record SLA result & auto-assign oldest waiting PENDING ticket
  if new_status == StatusEnum.COMPLETED:
    assignment.completed_at = datetime.now(timezone.utc)
    assignment.completion_time = SlaStatusEnum(evaluate_sla_status(assignment))

    if ticket.assigned_to_id:
      next_ticket = (
          db.query(Ticket)
          .filter(
              Ticket.status == StatusEnum.PENDING,
              Ticket.assigned_to_id.is_(None),
              Ticket.user_id != ticket.assigned_to_id,
          )
          .order_by(Ticket.created_at.asc(), Ticket.id.asc())
          .first()
      )
      if next_ticket:
        next_ticket.assigned_to_id = ticket.assigned_to_id
        next_ticket.status = StatusEnum.ASSIGNED
        db.add(
            Assigining(
                ticket_id=next_ticket.id,
                category_id=next_ticket.category_id,
                user_id=next_ticket.user_id,
                assigned_to_id=ticket.assigned_to_id,
                status=StatusEnum.ASSIGNED,
                assigned_at=datetime.now(timezone.utc),
            )
        )

  db.commit()
  return {"message": f"Ticket marked as {data.status}"}


class OverdueReasonRequest(BaseModel):
  reason: str


@app.post("/tickets/{ticket_id}/overdue-reason")
def submit_overdue_reason(
    ticket_id: int,
    data: OverdueReasonRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
  if not data.reason or not data.reason.strip():
    raise HTTPException(status_code=400, detail="Overdue reason is required.")

  ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
  if not ticket:
    raise HTTPException(status_code=404, detail="Ticket not found.")
  if ticket.assigned_to_id != current_user.id:
    raise HTTPException(
        status_code=403, detail="This ticket is not assigned to you."
    )

  assignment = (
      db.query(Assigining)
      .filter(Assigining.ticket_id == ticket.id)
      .order_by(Assigining.id.desc())
      .first()
  )
  if not assignment:
    raise HTTPException(status_code=404, detail="Assignment record not found.")

  assignment.completion_time = SlaStatusEnum.OVERDUE
  assignment.overdue_reason = data.reason.strip()
  db.commit()
  return {"message": f"Overdue reason recorded for Ticket #{ticket.id}."}







# @app.patch("/admin/tickets/{ticket_id}/assign")
# def assign_ticket(
#     ticket_id: int,
#     data: TicketAssign,
#     db: Session = Depends(get_db),
#     admin: User = Depends(get_current_admin),
# ):
#   ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
#   if not ticket:
#     raise HTTPException(status_code=404, detail="Ticket not found")

#   ticket.assigned_to_id = data.support_user_id
#   ticket.status = StatusEnum.ASSIGNED

#   assignment = (
#       db.query(Assigining).filter(Assigining.ticket_id == ticket.id).first()
#   )
#   if not assignment:
#     assignment = Assigining(
#         ticket_id=ticket.id,
#         category_id=ticket.category_id,
#         user_id=ticket.user_id,
#         assigned_to_id=data.support_user_id,
#         status=StatusEnum.ASSIGNED,
#         assigned_at=datetime.now(timezone.utc),
#     )
#     db.add(assignment)
#   else:
#     assignment.assigned_to_id = data.support_user_id
#     assignment.status = StatusEnum.ASSIGNED
#     assignment.assigned_at = datetime.now(timezone.utc)

#   db.commit()


#   return {"message": "Ticket assigned and SLA timer started."}

# @app.patch("/tickets/{ticket_id}/status")
# def update_ticket_status(
#     ticket_id: int,
#     data: TicketStatusUpdate,
#     db: Session = Depends(get_db),
#     current_user: User = Depends(get_current_user),
# ):
#   role_val = (
#       current_user.role.value
#       if hasattr(current_user.role, "value")
#       else current_user.role
#   )
#   if role_val not in ["SUPPORT", "ADMIN"]:
#     raise HTTPException(
#         status_code=403, detail="Only Support or Admin can update status"
#     )

#   ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
#   if not ticket:
#     raise HTTPException(status_code=404, detail="Ticket not found")

#   # 1. Verify ownership BEFORE changing any fields
#   if role_val == "SUPPORT":
#     if (
#         ticket.assigned_to_id is not None
#         and ticket.assigned_to_id != current_user.id
#     ):
#       raise HTTPException(
#           status_code=403,
#           detail="This ticket is assigned to another support agent.",
#       )
#     if ticket.assigned_to_id is None:
#       ticket.assigned_to_id = current_user.id

#   # 2. Enforce step-by-step transition (IN_PROGRESS before COMPLETED)
#   new_status = StatusEnum(data.status)
#   if (
#       new_status == StatusEnum.COMPLETED
#       and ticket.status != StatusEnum.IN_PROGRESS
#   ):
#     raise HTTPException(
#         status_code=400,
#         detail=(
#             "Ticket must be moved to IN_PROGRESS before marking it COMPLETED."
#         ),
#     )

#   ticket.status = new_status

#   # 3. Sync Assigining table
#   assignment = (
#       db.query(Assigining).filter(Assigining.ticket_id == ticket.id).first()
#   )
#   if not assignment:
#     assignment = Assigining(
#         ticket_id=ticket.id,
#         category_id=ticket.category_id,
#         user_id=ticket.user_id,
#         assigned_to_id=ticket.assigned_to_id,
#         status=new_status,
#         assigned_at=datetime.now(timezone.utc),
#     )
#     db.add(assignment)
#   else:
#     assignment.status = new_status

#   # 4. On COMPLETED: record SLA result & auto-assign oldest waiting PENDING ticket
#   if new_status == StatusEnum.COMPLETED:
#     assignment.completed_at = datetime.now(timezone.utc)
#     assignment.completion_time = SlaStatusEnum(evaluate_sla_status(assignment))

#     if ticket.assigned_to_id:
#       next_ticket = (
#           db.query(Ticket)
#           .filter(
#               Ticket.status == StatusEnum.PENDING,
#               Ticket.assigned_to_id.is_(None),
#               Ticket.user_id != ticket.assigned_to_id,
#           )
#           .order_by(Ticket.created_at.asc(), Ticket.id.asc())
#           .first()
#       )
#       if next_ticket:
#         next_ticket.assigned_to_id = ticket.assigned_to_id
#         next_ticket.status = StatusEnum.ASSIGNED
#         db.add(
#             Assigining(
#                 ticket_id=next_ticket.id,
#                 category_id=next_ticket.category_id,
#                 user_id=next_ticket.user_id,
#                 assigned_to_id=ticket.assigned_to_id,
#                 status=StatusEnum.ASSIGNED,
#                 assigned_at=datetime.now(timezone.utc),
#             )
#         )

#   db.commit()
#   return {"message": f"Ticket marked as {data.status}"}







# @app.patch("/tickets/{ticket_id}/status")
# def update_ticket_status(
#     ticket_id: int,
#     data: TicketStatusUpdate,
#     db: Session = Depends(get_db),
#     current_user: User = Depends(get_current_user),
# ):
#   role_val = (
#       current_user.role.value
#       if hasattr(current_user.role, "value")
#       else current_user.role
#   )
#   if role_val not in ["SUPPORT", "ADMIN"]:
#     raise HTTPException(
#         status_code=403, detail="Only Support or Admin can update status"
#     )

#   ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
#   if not ticket:
#     raise HTTPException(status_code=404, detail="Ticket not found")

#   new_status = StatusEnum(data.status)
#   if (
#       new_status == StatusEnum.COMPLETED
#       and ticket.status != StatusEnum.IN_PROGRESS
#   ):
#     raise HTTPException(
#         status_code=400,
#         detail=(
#             "Ticket must be moved to IN_PROGRESS before marking it COMPLETED."
#         ),
#     )

#   ticket.status = new_status

#   # if role_val == "SUPPORT" and ticket.assigned_to_id is None:
#   #   ticket.assigned_to_id = current_user.id

#   if role_val == "SUPPORT" and ticket.assigned_to_id != current_user.id:
#     raise HTTPException(
#         status_code=403,
#         detail="You can only update tickets assigned to you.",
#     )


#   assignment = (
#       db.query(Assigining).filter(Assigining.ticket_id == ticket.id).first()
#   )
#   if not assignment:
#     assignment = Assigining(
#         ticket_id=ticket.id,
#         category_id=ticket.category_id,
#         user_id=ticket.user_id,
#         assigned_to_id=ticket.assigned_to_id,
#         status=new_status,
#         assigned_at=datetime.now(timezone.utc),
#     )
#     db.add(assignment)
#   else:
#     assignment.status = new_status

#   if new_status == StatusEnum.COMPLETED:
#     assignment.completed_at = datetime.now(timezone.utc)
#     assignment.completion_time = SlaStatusEnum(evaluate_sla_status(assignment))

#     # Auto-assign the oldest waiting PENDING ticket to this freed-up Support agent
#     if ticket.assigned_to_id:
#       next_ticket = (
#           db.query(Ticket)
#           .filter(
#               Ticket.status == StatusEnum.PENDING,
#               Ticket.assigned_to_id.is_(None),
#           )
#           .order_by(Ticket.created_at.asc())
#           .first()
#       )
#       if next_ticket:
#         next_ticket.assigned_to_id = ticket.assigned_to_id
#         next_ticket.status = StatusEnum.ASSIGNED
#         db.add(
#             Assigining(
#                 ticket_id=next_ticket.id,
#                 category_id=next_ticket.category_id,
#                 user_id=next_ticket.user_id,
#                 assigned_to_id=ticket.assigned_to_id,
#                 status=StatusEnum.ASSIGNED,
#                 assigned_at=datetime.now(timezone.utc),
#             )
#         )  

#   db.commit()
#   return {"message": f"Ticket marked as {data.status}"}

