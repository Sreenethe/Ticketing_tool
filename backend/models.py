
# import enum
# from sqlalchemy import Column, String, Boolean, DateTime, Enum, func, Integer,Text,ForeignKey
# from database import Base
# from datetime import datetime, timezone
# from typing import Optional
# from sqlalchemy import Boolean, DateTime
# from sqlalchemy.orm import  Mapped, mapped_column, relationship


# class RoleEnum(str, enum.Enum):
#     ADMIN = "ADMIN"
#     EMPLOYEE = "EMPLOYEE"
#     SUPPORT = "SUPPORT"

# class ApprovalStatusEnum(str, enum.Enum):
#     PENDING = "PENDING"
#     APPROVED = "APPROVED"
#     REJECTED = "REJECTED"

# class User(Base):
#     __tablename__ = "users"

#     sub = Column(String, primary_key=True, index=True)  # Unique Google ID
#     email = Column(String, unique=True, nullable=False)
#     email_verified = Column(Boolean, default=False)
#     name = Column(String)

#     # Onboarding & Role fields
#     empid = Column(String, unique=True, nullable=True)
#     role = Column(Enum(RoleEnum), default=RoleEnum.EMPLOYEE, nullable=False)
#     created_at: Mapped[datetime] = mapped_column(
#         DateTime, default=lambda: datetime.now(timezone.utc)
#     )
#     updated_at: Mapped[datetime] = mapped_column(
#         DateTime,
#         default=lambda: datetime.now(timezone.utc),
#         onupdate=lambda: datetime.now(timezone.utc),
#     )
#     last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

#     approval_status: Mapped[ApprovalStatusEnum] = mapped_column(
#         Enum(ApprovalStatusEnum), default=ApprovalStatusEnum.PENDING, nullable=False
#     )

# class Ticket(Base):
#   __tablename__ = "tickets"

#   id = Column(Integer, primary_key=True, index=True)
#   title = Column(String, nullable=False)
#   description = Column(Text, nullable=False)
#   category = Column(
#       String, default="General", nullable=False
#   )  # IT, HR, Hardware, Access
#   priority = Column(
#       String, default="MEDIUM", nullable=False
#   )  # LOW, MEDIUM, HIGH
#   status = Column(
#       String, default="OPEN", nullable=False
#   )  # OPEN, IN_PROGRESS, RESOLVED

#   created_by_id = Column(Integer, ForeignKey("users.sub"), nullable=False)
#   assigned_to_id = Column(Integer, ForeignKey("users.sub"), nullable=True)
#   created_at = Column(DateTime(timezone=True), server_default=func.now())

#   creator = relationship("User", foreign_keys=[created_by_id])
#   assignee = relationship("User", foreign_keys=[assigned_to_id])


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


class User(Base):
  __tablename__ = "users"

  sub = Column(String, primary_key=True, index=True)  # Unique Google ID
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
  last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

  approval_status: Mapped[ApprovalStatusEnum] = mapped_column(
      Enum(ApprovalStatusEnum),
      default=ApprovalStatusEnum.PENDING,
      nullable=False,
  )

  # Relationship to decision history
  decision_logs = relationship(
      "AccessDecisionLog",
      back_populates="user",
      foreign_keys="AccessDecisionLog.user_sub",
  )


class AccessDecisionLog(Base):
  __tablename__ = "access_decision_logs"

  id = Column(Integer, primary_key=True, index=True)
  user_sub = Column(String, ForeignKey("users.sub"), nullable=False)
  reviewed_by_admin_sub = Column(
      String, ForeignKey("users.sub"), nullable=False
  )
  decision = Column(Enum(ApprovalStatusEnum), nullable=False)  # APPROVED or REJECTED
  feedback_reason = Column(Text, nullable=True)  # Required when REJECTED
  decided_at = Column(DateTime(timezone=True), server_default=func.now())

  user = relationship(
      "User", back_populates="decision_logs", foreign_keys=[user_sub]
  )
  admin = relationship("User", foreign_keys=[reviewed_by_admin_sub])


class Ticket(Base):
  __tablename__ = "tickets"

  id = Column(Integer, primary_key=True, index=True)
  title = Column(String, nullable=False)
  description = Column(Text, nullable=False)
  category = Column(
      String, default="General", nullable=False
  )  # IT, HR, Hardware, Access
  priority = Column(
      String, default="MEDIUM", nullable=False
  )  # LOW, MEDIUM, HIGH
  status = Column(
      String, default="OPEN", nullable=False
  )  # OPEN, IN_PROGRESS, RESOLVED

  created_by_id = Column(String, ForeignKey("users.sub"), nullable=False)
  assigned_to_id = Column(String, ForeignKey("users.sub"), nullable=True)
  created_at = Column(DateTime(timezone=True), server_default=func.now())

  creator = relationship("User", foreign_keys=[created_by_id])
  assignee = relationship("User", foreign_keys=[assigned_to_id])
