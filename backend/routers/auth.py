from database import get_db
from dependencies import (
    GOOGLE_CLIENT_ID,
    create_session_jwt,
    get_current_user,
    get_latest_rejection_reason,
)
from fastapi import APIRouter, Depends, HTTPException
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from models import ApprovalStatusEnum, User
from schemas import AccessRequestPayload, GoogleAuthRequest
from sqlalchemy.orm import Session

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.get("/me")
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


@router.post("/google")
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


@router.post("/request-access")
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

  new_request = User(
      sub=idinfo["sub"],
      email=idinfo["email"],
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
