from database import get_db
from dependencies import get_current_admin
from email_utils import send_approval_email, send_rejection_email
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from models import AccessDecisionLog, ApprovalStatusEnum, User
from schemas import DenyUserRequest
from sqlalchemy.orm import Session

router = APIRouter(prefix="/admin", tags=["Admin Management"])


@router.get("/pending-users")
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


@router.post("/approve-user/{user_id}")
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


@router.post("/deny-user/{user_id}")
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


@router.get("/decision-logs")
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


@router.get("/users")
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


@router.patch("/users/{user_id}/toggle-active")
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


@router.delete("/users/{user_id}")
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


@router.get("/support-staff")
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
