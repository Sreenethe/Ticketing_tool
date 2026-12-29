# from database import engine, SessionLocal, Base
# from models import User, RoleEnum

# def init():
#     # Creates all tables defined in models.py
#     Base.metadata.create_all(bind=engine)
#     print("Database and tables created successfully.")

#     # Seed your initial Admin email
#     db = SessionLocal()
#     try:
#         admin_email = "sreenethe13@gmail.com"  # <-- Update this
#         existing_admin = db.query(User).filter(User.email == admin_email).first()
        
#         if not existing_admin:
#             admin_user = User(
#                 sub="temp-admin-sub",
#                 email=admin_email,
#                 email_verified=True,
#                 name="System Admin",
#                 empid="ADMIN001",
#                 role=RoleEnum.ADMIN,
#                 approval_status="APPROVED", 
#             )
#             db.add(admin_user)
#             db.commit()
#             print(f"Seeded initial admin: {admin_email}")
#         else:
#             print("Admin user already exists.")
#     finally:
#         db.close()

# if __name__ == "__main__":
#     init()


from database import Base, SessionLocal, engine
from models import ApprovalStatusEnum, Categories, RoleEnum, User

Base.metadata.create_all(bind=engine)
print("Database and tables created successfully.")

def init():
  db = SessionLocal()
  try:
    # 1. Seed initial Admin user
    admin_email = "sreenethe13@gmail.com"  # Replace with your Admin Gmail if different
    existing_admin = db.query(User).filter(User.email == admin_email).first()
    if not existing_admin:
      admin = User(
          sub="temp-admin-sub",
          email=admin_email,
          email_verified=True,
          name="System Admin",
          empid="EMP001",
          role=RoleEnum.ADMIN,
          approval_status=ApprovalStatusEnum.APPROVED,
          is_active=True,
          is_deleted=False,
      )
      db.add(admin)

    # 2. Seed initial Ticket Categories with SLA duration (in hours)
    default_categories = [
        {"category_name": "Network & VPN", "duration_hours": 1},
        {"category_name": "Hardware & Laptop", "duration_hours": 24},
        {"category_name": "Software & Access", "duration_hours": 3},
        {"category_name": "Email & Collaboration", "duration_hours": 2},
        {"category_name": "General IT Support", "duration_hours": 48},
    ]

    for item in default_categories:
      exists = (
          db.query(Categories)
          .filter(Categories.category_name == item["category_name"])
          .first()
      )
      if not exists:
        db.add(
            Categories(
                category_name=item["category_name"],
                duration_hours=item["duration_hours"],
                is_active=True,
            )
        )

    db.commit()
    print("Admin user and default categories seeded successfully.")
  finally:
    db.close()

if __name__ == "__main__":
  init()
