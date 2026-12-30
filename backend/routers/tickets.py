from datetime import datetime, timedelta, timezone
import os
import shutil
from typing import Optional
import uuid

from database import get_db
from dependencies import (
    evaluate_sla_status,
    find_available_support_agent,
    get_current_admin,
    get_current_user,
)
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from models import Assigining, Categories, SlaStatusEnum, StatusEnum, Ticket, User
from schemas import OverdueReasonRequest, TicketAssign, TicketStatusUpdate
from sqlalchemy.orm import Session

router = APIRouter(tags=["Tickets & SLA"])

UPLOAD_DIR = "uploads"
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}


@router.post("/tickets")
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

  available_agent = find_available_support_agent(
      db, exclude_user_id=current_user.id
  )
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


@router.get("/tickets")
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


@router.patch("/admin/tickets/{ticket_id}/assign")
def assign_ticket(
    ticket_id: int,
    data: TicketAssign,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
  ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
  if not ticket:
    raise HTTPException(status_code=404, detail="Ticket not found")

  ticket.assigned_to_id = data.support_user_id
  ticket.status = StatusEnum.ASSIGNED

  assignment = (
      db.query(Assigining).filter(Assigining.ticket_id == ticket.id).first()
  )
  if not assignment:
    assignment = Assigining(
        ticket_id=ticket.id,
        category_id=ticket.category_id,
        user_id=ticket.user_id,
        assigned_to_id=data.support_user_id,
        status=StatusEnum.ASSIGNED,
        assigned_at=datetime.now(timezone.utc),
    )
    db.add(assignment)
  else:
    assignment.assigned_to_id = data.support_user_id
    assignment.status = StatusEnum.ASSIGNED
    assignment.assigned_at = datetime.now(timezone.utc)
    assignment.overdue_reason = None

  db.commit()
  return {"message": "Ticket assigned and SLA timer started."}


@router.patch("/tickets/{ticket_id}/status")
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

  if role_val == "SUPPORT":
    if (
        ticket.assigned_to_id is not None
        and int(ticket.assigned_to_id) != int(current_user.id)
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


@router.post("/tickets/{ticket_id}/overdue-reason")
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
  if (
      ticket.assigned_to_id is None
      or int(ticket.assigned_to_id) != int(current_user.id)
  ):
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
