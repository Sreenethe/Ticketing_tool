
# from datetime import datetime, timedelta, timezone
# from typing import Literal, Optional
# from database import get_db
# from email_utils import send_approval_email
# from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
# from fastapi.middleware.cors import CORSMiddleware
# from google.auth.transport import requests as google_requests
# from google.oauth2 import id_token
# import jwt
# from models import User,Ticket
# from pydantic import BaseModel
# from sqlalchemy.orm import Session

# app = FastAPI()

# app.add_middleware(
#     CORSMiddleware,
#     allow_origins=["http://localhost:5173"],
#     allow_credentials=True,
#     allow_methods=["*"],
#     allow_headers=["*"],
# )

# GOOGLE_CLIENT_ID = "837574860035-ebf101onpmlt1hrb09vb5nnverti23d6.apps.googleusercontent.com"
# JWT_SECRET = "143a84d7e832f162cc081be810e21dcad9f9c03e5bbbe4c8d19f5539890e9b8a"


# class GoogleAuthRequest(BaseModel):
#   token: str


# class AccessRequestPayload(BaseModel):
#   token: str
#   role: Literal["EMPLOYEE", "SUPPORT"]  # Strictly allows only these two roles
#   empid: str


# class TicketCreate(BaseModel):
#   title: str
#   description: str
#   category: str = "General"
#   priority: Literal["LOW", "MEDIUM", "HIGH"] = "MEDIUM"


# class TicketAssign(BaseModel):
#   support_user_id: int


# class TicketStatusUpdate(BaseModel):
#   status: Literal["OPEN", "IN_PROGRESS", "RESOLVED"]

# def create_session_jwt(user: User):
#   payload = {
#       "sub": user.sub,
#       "email": user.email,
#       "role": user.role,
#       "exp": datetime.now(timezone.utc) + timedelta(hours=8),
#   }
#   return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


# # Dependency to verify that the caller is an Admin
# def require_admin(authorization: str = Header(...)):
#   try:
#     token = authorization.split(" ")[1]
#     payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
#     if payload.get("role") != "ADMIN":
#       raise HTTPException(status_code=403, detail="Admin access required")
#     return payload
#   except Exception:
#     raise HTTPException(status_code=401, detail="Invalid or expired token")


# # 1. Google Login Check
# @app.post("/auth/google")
# def google_login(data: GoogleAuthRequest, db: Session = Depends(get_db)):
#   try:
#     idinfo = id_token.verify_oauth2_token(
#         data.token, google_requests.Request(), GOOGLE_CLIENT_ID, clock_skew_in_seconds=120
#     )
#   except ValueError as e:
#     print("GOOGLE VERIFY ERROR:", str(e))
#     raise HTTPException(status_code=401, detail=f"Invalid Google token: {str(e)}")
   

#   user = db.query(User).filter(User.email == idinfo["email"]).first()

#   if user:
#     # Link real Google sub if pre-seeded Admin logs in for the first time
#     if user.sub == "pending_google_sub":
#       user.sub = idinfo["sub"]
#       db.commit()

#     # Block login if Admin hasn't approved yet
#     if user.approval_status == "PENDING":
#       return {
#           "status": "PENDING_APPROVAL",
#           "message": (
#               "Your request is still pending Admin approval. You will receive"
#               " an email once approved."
#           ),
#       }
#     if user.approval_status == "REJECTED":
#       raise HTTPException(
#           status_code=403, detail="Your access request was declined."
#       )

#     # Approved -> Redirect to respective dashboard
#     return {
#         "status": "LOGIN_SUCCESS",
#         "access_token": create_session_jwt(user),
#         "role": user.role,
#         "name": user.name,
#     }

#   # Not in DB -> Frontend opens Pop-up for Role & EmpID
#   return {
#       "status": "REGISTRATION_REQUIRED",
#       "email": idinfo["email"],
#       "name": idinfo.get("name"),
#   }


# # 2. Submit Pop-up Request (Goes to Admin Dashboard as PENDING)
# @app.post("/auth/request-access")
# def request_access(data: AccessRequestPayload, db: Session = Depends(get_db)):
#   try:
#     idinfo = id_token.verify_oauth2_token(
#         data.token, google_requests.Request(), GOOGLE_CLIENT_ID, clock_skew_in_seconds=60,
#     )
#   except ValueError:
#     raise HTTPException(status_code=401, detail="Invalid Google token")

#   if db.query(User).filter(User.email == idinfo["email"]).first():
#     raise HTTPException(
#         status_code=400, detail="Request already submitted for this email."
#     )

#   if db.query(User).filter(User.empid == data.empid).first():
#     raise HTTPException(status_code=400, detail="Employee ID already exists.")

#   new_request = User(
#       sub=idinfo["sub"],
#       email=idinfo["email"],
#       email_verified=idinfo.get("email_verified", False),
#       name=idinfo.get("name", "User"),
#       empid=data.empid,
#       role=data.role,
#       approval_status="PENDING",
#   )
#   db.add(new_request)
#   db.commit()

#   return {
#       "status": "REQUEST_SUBMITTED",
#       "message": (
#           "Request sent to Admin. You will receive an email once approved."
#       ),
#   }


# # 3. Admin Dashboard: Fetch All Pending Requests
# @app.get("/admin/pending-users")
# def get_pending_users(
#     db: Session = Depends(get_db), admin: dict = Depends(require_admin)
# ):
#   users = db.query(User).filter(User.approval_status == "PENDING").all()
#   return [
#       {
#           "sub": u.sub,
#           "name": u.name,
#           "email": u.email,
#           "empid": u.empid,
#           "role": u.role,
#           "created_at": u.created_at,
#       }
#       for u in users
#   ]


# # 4. Admin Dashboard: Approve Request & Trigger Email
# @app.post("/admin/approve-user/{user_id}")
# def approve_user(
#     user_id: int,
#     background_tasks: BackgroundTasks,
#     db: Session = Depends(get_db),
#     admin: dict = Depends(require_admin),
# ):
#   user = db.query(User).filter(User.sub == user_id).first()
#   if not user:
#     raise HTTPException(status_code=404, detail="User request not found")

#   user.approval_status = "APPROVED"
#   db.commit()

#   # Send email in background so the Admin dashboard responds instantly
#   background_tasks.add_task(
#       send_approval_email, user.email, user.name, user.role
#   )

#   return {"message": f"{user.name} approved as {user.role}. Email sent."}

# # Helper to get the currently logged-in user from JWT
# def get_current_user(
#     authorization: str = Header(...), db: Session = Depends(get_db)
# ):
#   try:
#     token = authorization.split(" ")[1]
#     payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
#     user = db.query(User).filter(User.email == payload.get("email")).first()
#     if not user:
#       raise HTTPException(status_code=401, detail="User not found")
#     return user
#   except Exception:
#     raise HTTPException(status_code=401, detail="Invalid or expired token")


# # 1. EMPLOYEE: Raise a new ticket
# @app.post("/tickets")
# def create_ticket(
#     data: TicketCreate,
#     db: Session = Depends(get_db),
#     current_user: User = Depends(get_current_user),
# ):
#   ticket = Ticket(
#       title=data.title,
#       description=data.description,
#       category=data.category,
#       priority=data.priority,
#       created_by_id=current_user.id,
#   )
#   db.add(ticket)
#   db.commit()
#   db.refresh(ticket)
#   return {"message": "Ticket created", "ticket_id": ticket.id}


# # 2. ALL ROLES: View tickets filtered by role
# @app.get("/tickets")
# def list_tickets(
#     db: Session = Depends(get_db),
#     current_user: User = Depends(get_current_user),
# ):
#   if current_user.role == "ADMIN":
#     tickets = db.query(Ticket).order_by(Ticket.created_at.desc()).all()
#   elif current_user.role == "SUPPORT":
#     # Support sees tickets assigned to them OR unassigned open tickets
#     tickets = (
#         db.query(Ticket)
#         .filter(
#             (Ticket.assigned_to_id == current_user.id)
#             | (Ticket.assigned_to_id.is_(None))
#         )
#         .order_by(Ticket.created_at.desc())
#         .all()
#     )
#   else:  # EMPLOYEE
#     tickets = (
#         db.query(Ticket)
#         .filter(Ticket.created_by_id == current_user.id)
#         .order_by(Ticket.created_at.desc())
#         .all()
#     )

#   return [
#       {
#           "id": t.id,
#           "title": t.title,
#           "description": t.description,
#           "category": t.category,
#           "priority": t.priority,
#           "status": t.status,
#           "created_by": t.creator.name if t.creator else "Unknown",
#           "assigned_to": t.assignee.name if t.assignee else "Unassigned",
#           "assigned_to_id": t.assigned_to_id,
#           "created_at": t.created_at,
#       }
#       for t in tickets
#   ]


# # 3. ADMIN: Get all approved Support staff (for assignment dropdown)
# @app.get("/admin/support-staff")
# def get_support_staff(
#     db: Session = Depends(get_db), admin: dict = Depends(require_admin)
# ):
#   staff = (
#       db.query(User)
#       .filter(User.role == "SUPPORT", User.approval_status == "APPROVED")
#       .all()
#   )
#   return [{"id": s.id, "name": s.name, "empid": s.empid} for s in staff]


# # 4. ADMIN: Assign a ticket to a Support user
# @app.patch("/admin/tickets/{ticket_id}/assign")
# def assign_ticket(
#     ticket_id: int,
#     data: TicketAssign,
#     db: Session = Depends(get_db),
#     admin: dict = Depends(require_admin),
# ):
#   ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
#   if not ticket:
#     raise HTTPException(status_code=404, detail="Ticket not found")
#   ticket.assigned_to_id = data.support_user_id
#   if ticket.status == "OPEN":
#     ticket.status = "IN_PROGRESS"
#   db.commit()
#   return {"message": "Ticket assigned successfully"}


# # 5. SUPPORT / ADMIN: Update ticket status (OPEN -> IN_PROGRESS -> RESOLVED)
# @app.patch("/tickets/{ticket_id}/status")
# def update_ticket_status(
#     ticket_id: int,
#     data: TicketStatusUpdate,
#     db: Session = Depends(get_db),
#     current_user: User = Depends(get_current_user),
# ):
#   if current_user.role not in ["SUPPORT", "ADMIN"]:
#     raise HTTPException(
#         status_code=403, detail="Only Support or Admin can update status"
#     )

#   ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
#   if not ticket:
#     raise HTTPException(status_code=404, detail="Ticket not found")

#   ticket.status = data.status
#   # Auto-assign if an unassigned Support agent picks it up
#   if current_user.role == "SUPPORT" and ticket.assigned_to_id is None:
#     ticket.assigned_to_id = current_user.id
#   db.commit()
#   return {"message": f"Ticket marked as {data.status}"}



from datetime import datetime, timedelta, timezone
from typing import Literal
from database import get_db
from email_utils import send_approval_email, send_rejection_email
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
import jwt
from models import AccessDecisionLog, ApprovalStatusEnum, Ticket, User
from pydantic import BaseModel
from sqlalchemy.orm import Session

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

GOOGLE_CLIENT_ID = "837574860035-ebf101onpmlt1hrb09vb5nnverti23d6.apps.googleusercontent.com"
JWT_SECRET = "143a84d7e832f162cc081be810e21dcad9f9c03e5bbbe4c8d19f5539890e9b8a"


class GoogleAuthRequest(BaseModel):
  token: str


class AccessRequestPayload(BaseModel):
  token: str
  role: Literal["EMPLOYEE", "SUPPORT"]
  empid: str


class DenyUserRequest(BaseModel):
  reason: str


class TicketCreate(BaseModel):
  title: str
  description: str
  category: str = "General"
  priority: Literal["LOW", "MEDIUM", "HIGH"] = "MEDIUM"


class TicketAssign(BaseModel):
  support_user_sub: str


class TicketStatusUpdate(BaseModel):
  status: Literal["OPEN", "IN_PROGRESS", "RESOLVED"]


def create_session_jwt(user: User):
  payload = {
      "sub": user.sub,
      "email": user.email,
      "role": user.role.value if hasattr(user.role, "value") else user.role,
      "exp": datetime.now(timezone.utc) + timedelta(hours=8),
  }
  return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


# Helper: Verify caller is an Admin and return the Admin User object
def get_current_admin(
    authorization: str = Header(...), db: Session = Depends(get_db)
):
  try:
    token = authorization.split(" ")[1]
    payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    if payload.get("role") != "ADMIN":
      raise HTTPException(status_code=403, detail="Admin access required")
    admin_user = db.query(User).filter(User.email == payload.get("email")).first()
    if not admin_user:
      raise HTTPException(status_code=401, detail="Admin user not found")
    return admin_user
  except HTTPException:
    raise
  except Exception:
    raise HTTPException(status_code=401, detail="Invalid or expired token")


# Helper: Get currently logged-in user from JWT
def get_current_user(
    authorization: str = Header(...), db: Session = Depends(get_db)
):
  try:
    token = authorization.split(" ")[1]
    payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    user = db.query(User).filter(User.email == payload.get("email")).first()
    if not user:
      raise HTTPException(status_code=401, detail="User not found")
    return user
  except HTTPException:
    raise
  except Exception:
    raise HTTPException(status_code=401, detail="Invalid or expired token")


# 1. Google Login Check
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
    print("GOOGLE VERIFY ERROR:", str(e))
    raise HTTPException(status_code=401, detail=f"Invalid Google token: {str(e)}")

  user = db.query(User).filter(User.email == idinfo["email"]).first()

  if user:
    # Link real Google sub if pre-seeded Admin logs in for the first time
    if user.sub == "temp-admin-sub" or user.sub == "pending_google_sub":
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
      latest_rejection = (
          db.query(AccessDecisionLog)
          .filter(
              AccessDecisionLog.user_sub == user.sub,
              AccessDecisionLog.decision == ApprovalStatusEnum.REJECTED,
          )
          .order_by(AccessDecisionLog.decided_at.desc())
          .first()
      )
      reason_text = (
          latest_rejection.feedback_reason
          if latest_rejection and latest_rejection.feedback_reason
          else "No specific reason provided."
      )
      return {
          "status": "REQUEST_REJECTED",
          "reason": reason_text,
          "message": f"Your access request was rejected. Reason: {reason_text}",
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


# 2. Submit Pop-up Request (Goes to Admin Dashboard as PENDING)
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
    print("REQUEST-ACCESS TOKEN ERROR:", str(e))
    raise HTTPException(status_code=401, detail=f"Invalid Google token: {str(e)}")

  if db.query(User).filter(User.email == idinfo["email"]).first():
    raise HTTPException(
        status_code=400, detail="Request already submitted for this email."
    )

  if db.query(User).filter(User.empid == data.empid).first():
    raise HTTPException(status_code=400, detail="Employee ID already exists.")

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


# 3. Admin Dashboard: Fetch All Pending Requests
@app.get("/admin/pending-users")
def get_pending_users(
    db: Session = Depends(get_db), admin: User = Depends(get_current_admin)
):
  users = (
      db.query(User)
      .filter(User.approval_status == ApprovalStatusEnum.PENDING)
      .all()
  )
  return [
      {
          "sub": u.sub,
          "name": u.name,
          "email": u.email,
          "empid": u.empid,
          "role": u.role.value if hasattr(u.role, "value") else u.role,
          "created_at": u.created_at,
      }
      for u in users
  ]


# 4. Admin Dashboard: Approve Request + Log + Email
@app.post("/admin/approve-user/{user_sub}")
def approve_user(
    user_sub: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
  user = db.query(User).filter(User.sub == user_sub).first()
  if not user:
    raise HTTPException(status_code=404, detail="User request not found")

  user.approval_status = ApprovalStatusEnum.APPROVED
  role_val = user.role.value if hasattr(user.role, "value") else user.role

  log_entry = AccessDecisionLog(
      user_sub=user.sub,
      reviewed_by_admin_sub=admin.sub,
      decision=ApprovalStatusEnum.APPROVED,
      feedback_reason="Approved by Admin",
  )
  db.add(log_entry)
  db.commit()

  background_tasks.add_task(
      send_approval_email, user.email, user.name, role_val
  )
  return {"message": f"{user.name} approved as {role_val}. Approval email sent."}


# 5. Admin Dashboard: Deny Request + Log Feedback + Email
@app.post("/admin/deny-user/{user_sub}")
def deny_user(
    user_sub: str,
    data: DenyUserRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
  if not data.reason.strip():
    raise HTTPException(status_code=400, detail="Rejection reason is required")

  user = db.query(User).filter(User.sub == user_sub).first()
  if not user:
    raise HTTPException(status_code=404, detail="User request not found")

  user.approval_status = ApprovalStatusEnum.REJECTED

  log_entry = AccessDecisionLog(
      user_sub=user.sub,
      reviewed_by_admin_sub=admin.sub,
      decision=ApprovalStatusEnum.REJECTED,
      feedback_reason=data.reason.strip(),
  )
  db.add(log_entry)
  db.commit()

  background_tasks.add_task(
      send_rejection_email, user.email, user.name, data.reason.strip()
  )
  return {"message": f"{user.name}'s request was rejected. Feedback email sent."}


# 6. Admin Dashboard: View Approval & Rejection History Log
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

# 7. EMPLOYEE: Raise a new ticket

@app.post("/tickets")
def create_ticket(
    data: TicketCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ):
    ticket = Ticket(
        title=data.title,
        description=data.description,
        category=data.category,
        priority=data.priority,
        created_by_id=current_user.sub,
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    return {"message": "Ticket created", "ticket_id": ticket.id}

# 8. ALL ROLES: View tickets filtered by role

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
    elif role_val == "SUPPORT":
        tickets = (
        db.query(Ticket)
        .filter(
        (Ticket.assigned_to_id == current_user.sub)
        | (Ticket.assigned_to_id.is_(None))
        )
        .order_by(Ticket.created_at.desc())
        .all()
        )
    else:
        tickets = (
        db.query(Ticket)
        .filter(Ticket.created_by_id == current_user.sub)
        .order_by(Ticket.created_at.desc())
        .all()
        )
    return [
    {
    "id": t.id,
    "title": t.title,
    "description": t.description,
    "category": t.category,
    "priority": t.priority,
    "status": t.status,
    "created_by": t.creator.name if t.creator else "Unknown",
    "assigned_to": t.assignee.name if t.assignee else "Unassigned",
    "assigned_to_sub": t.assigned_to_id,
    "created_at": t.created_at,
    }
    for t in tickets
    ]

# 9. ADMIN: Get all approved Support staff

@app.get("/admin/support-staff")
def get_support_staff(
    db: Session = Depends(get_db), admin: User = Depends(get_current_admin)
    ):
    staff = (
        db.query(User)
        .filter(
        User.role == "SUPPORT",
        User.approval_status == ApprovalStatusEnum.APPROVED,
    )
    .all()
    )
    return [{"sub": s.sub, "name": s.name, "empid": s.empid} for s in staff]

# 10. ADMIN: Assign a ticket to a Support user

@app.patch("/admin/tickets/{ticket_id}/assign")
def assign_ticket(
    ticket_id: int,
    data: TicketAssign,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
        ticket.assigned_to_id = data.support_user_sub
    if ticket.status == "OPEN":
        ticket.status = "IN_PROGRESS"
        db.commit()
        return {"message": "Ticket assigned successfully"}

# 11. SUPPORT / ADMIN: Update ticket status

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
        ticket.status = data.status
    if role_val == "SUPPORT" and ticket.assigned_to_id is None:
        ticket.assigned_to_id = current_user.sub
        db.commit()
        return {"message": f"Ticket marked as {data.status}"}