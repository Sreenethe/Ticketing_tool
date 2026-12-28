
# from datetime import datetime, timezone
# from typing import Optional
# from sqlalchemy import Boolean, DateTime,String, Column, create_engine
# from sqlalchemy.orm import  Mapped, mapped_column,declarative_base

# engine = create_engine("sqlite:///requirement.db", echo=True)

# Base = declarative_base()

# class User(Base):
#     __tablename__ = "users"

#     sub = Column(String, primary_key=True)  # Unique Google User ID
#     email = Column(String, unique=True, nullable=False)
#     email_verified = Column(Boolean, default=False)
#     name = Column(String)
#     # Custom application fields
#     # dept = Column(String, nullable=True)
#     empid = Column(String, unique=True, nullable=True)
#     dept = Column(String, default="employee", nullable=False)  # 'admin', 'employee', 'support'
#     created_at: Mapped[datetime] = mapped_column(
#         DateTime, default=lambda: datetime.now(timezone.utc)
#     )
#     updated_at: Mapped[datetime] = mapped_column(
#         DateTime,
#         default=lambda: datetime.now(timezone.utc),
#         onupdate=lambda: datetime.now(timezone.utc),
#     )
#     last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

# if __name__ == "__main__":
#     Base.metadata.create_all(engine)
#     print("Database and tables created successfully!")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

DATABASE_URL = "sqlite:///./ticketing.db"

# check_same_thread=False is required for SQLite in multi-threaded web apps
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
