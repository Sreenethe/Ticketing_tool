# from ast import In
from datetime import datetime, timezone
import enum
from typing import Optional
from database import Base
from sqlalchemy import Boolean, Column, DateTime, Enum, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship


class RoleEnum(str, enum.Enum):
  ADMIN = "ADMIN"
  EMPLOYEE = "EMPLOYEE"
  SUPPORT = "SUPPORT"


class ApprovalStatusEnum(str, enum.Enum):
  PENDING = "PENDING"
  APPROVED = "APPROVED"
  REJECTED = "REJECTED"

class StatusEnum(str, enum.Enum):
  PENDING = "PENDING"
  ASSIGNED = "ASSIGNED"
  IN_PROGRESS = "IN_PROGRESS"
  COMPLETED = "COMPLETED"

class SlaStatusEnum(str, enum.Enum):
  IN_TIME = "IN_TIME"
  OVERDUE = "OVERDUE"

class User(Base):
  __tablename__ = "users"

  id = Column(Integer, primary_key=True, index=True)
  sub = Column(String, index=True)  # Unique Google ID
  email = Column(String, unique=True, nullable=False)
  email_verified = Column(Boolean, default=False)
  name = Column(String)

  # Onboarding & Role fields
  empid = Column(String, unique=True, nullable=True)
  role = Column(Enum(RoleEnum), default=RoleEnum.EMPLOYEE, nullable=False)
  created_at: Mapped[datetime] = mapped_column(
      DateTime, default=lambda: datetime.now(timezone.utc)
  )
  updated_at: Mapped[datetime] = mapped_column(
      DateTime,
      default=lambda: datetime.now(timezone.utc),
      onupdate=lambda: datetime.now(timezone.utc),
  )

  approval_status: Mapped[ApprovalStatusEnum] = mapped_column(
      Enum(ApprovalStatusEnum),
      default=ApprovalStatusEnum.PENDING,
      nullable=False,
  )

  is_active = Column(Boolean, default=True, nullable=False)
  is_deleted= Column(Boolean, default=False, nullable=False)

  # Relationship to decision history
  decision_logs = relationship(
      "AccessDecisionLog",
      back_populates="user",
      foreign_keys="AccessDecisionLog.user_id",
  )


class AccessDecisionLog(Base):
  __tablename__ = "access_decision_logs"

  id = Column(Integer, primary_key=True, index=True)
  user_id = Column(String, ForeignKey("users.id"), nullable=False)
  reviewed_by_admin_id = Column(
      String, ForeignKey("users.id"), nullable=False
  )
  decision = Column(Enum(ApprovalStatusEnum), nullable=False)  # APPROVED or REJECTED
  feedback_reason = Column(Text, nullable=True)  # Required when REJECTED
  decided_at = Column(DateTime(timezone=True), server_default=func.now())

  user = relationship(
      "User", back_populates="decision_logs", foreign_keys=[user_id]
  )
  admin = relationship("User", foreign_keys=[reviewed_by_admin_id])


class Ticket(Base):
  __tablename__ = "tickets"

  id = Column(Integer, primary_key=True, index=True)
  subject = Column(String, nullable=False)
  description = Column(Text, nullable=False)
  image_path = Column(String, nullable=True)
  category_id = Column(String, ForeignKey("categories.id"),default="General", nullable=False)  
  status: Mapped[StatusEnum] = mapped_column(
        Enum(StatusEnum),
        default=StatusEnum.PENDING,
        nullable=False,
    )  

  user_id = Column(String, ForeignKey("users.id"), nullable=False)
  assigned_to_id = Column(String, ForeignKey("users.id"), nullable=True)
  created_at = Column(DateTime(timezone=True), server_default=func.now())

  creator = relationship("User", foreign_keys=[user_id])
  assignee = relationship("User", foreign_keys=[assigned_to_id])
  category = relationship("Categories", foreign_keys=[category_id])

class Categories(Base):
  __tablename__ = "categories"

  id = Column(Integer,primary_key=True, index=True)
  category_name = Column(String, nullable=False)
  duration_hours= Column(Text, nullable=False)
  is_active= Column(Boolean, default=True, nullable=False)

  created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc)
    )
  updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

class Assigining(Base):
  __tablename__ = "assigining"
  
  id = Column(Integer,primary_key=True, index=True)
  ticket_id = Column(String, ForeignKey("tickets.id"),default="General", nullable=False)  
  category_id = Column(String, ForeignKey("categories.id"),default="General", nullable=False)  
  user_id = Column(String, ForeignKey("users.id"), nullable=False)
  assigned_to_id = Column(String, ForeignKey("users.id"), nullable=True)
  status: Mapped[StatusEnum] = mapped_column(
          Enum(StatusEnum),
          default=StatusEnum.PENDING,
          nullable=False, )

  assigned_at: Mapped[datetime] = mapped_column(
      DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
  )
  overdue_reason = Column(Text, nullable=True)
  completed_at: Mapped[Optional[datetime]] = mapped_column(
      DateTime(timezone=True), nullable=True
  )
  # Stores IN_TIME or OVERDUE once completed (or dynamically evaluated)
  completion_time: Mapped[Optional[SlaStatusEnum]] = mapped_column(
      Enum(SlaStatusEnum), nullable=True
  )   

  ticket= relationship("Ticket", foreign_keys=[ticket_id])
  category = relationship("Categories", foreign_keys=[category_id])
  creator = relationship("User", foreign_keys=[user_id])
  assignee = relationship("User", foreign_keys=[assigned_to_id])


  

