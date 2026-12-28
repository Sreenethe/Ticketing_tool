from database import engine, SessionLocal, Base
from models import User, RoleEnum

def init():
    # Creates all tables defined in models.py
    Base.metadata.create_all(bind=engine)
    print("Database and tables created successfully.")

    # Seed your initial Admin email
    db = SessionLocal()
    try:
        admin_email = "sreenethe13@gmail.com"  # <-- Update this
        existing_admin = db.query(User).filter(User.email == admin_email).first()
        
        if not existing_admin:
            admin_user = User(
                sub="temp-admin-sub",
                email=admin_email,
                email_verified=True,
                name="System Admin",
                empid="ADMIN001",
                role=RoleEnum.ADMIN,
                approval_status="APPROVED", 
            )
            db.add(admin_user)
            db.commit()
            print(f"Seeded initial admin: {admin_email}")
        else:
            print("Admin user already exists.")
    finally:
        db.close()

if __name__ == "__main__":
    init()