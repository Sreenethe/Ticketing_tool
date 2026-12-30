from database import get_db
from dependencies import get_current_admin, get_current_user
from fastapi import APIRouter, Depends, HTTPException
from models import Categories, User
from schemas import CategoryCreate
from sqlalchemy.orm import Session

router = APIRouter(tags=["Categories & SLA"])


@router.get("/categories")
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


@router.post("/admin/categories")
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
