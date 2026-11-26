"""Authentication endpoints: register (students), login, logout, current user."""
from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import DEFAULT_PROGRAM
from ..database import get_db
from ..errors import ApiError
from ..models import User, UserRole
from ..schemas import LoginRequest, RegisterRequest, UserOut
from ..security import get_current_user, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


def create_user(db: Session, payload: RegisterRequest, role: UserRole) -> User:
    email = payload.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        raise ApiError(status.HTTP_409_CONFLICT, "email_taken", "An account with that email already exists.")
    user = User(
        full_name=payload.full_name.strip(),
        email=email,
        password_hash=hash_password(payload.password),
        role=role,
        program=payload.program.strip() or DEFAULT_PROGRAM,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register_student(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    """Self-registration is only for students; professors are created by an admin."""
    user = create_user(db, payload, UserRole.STUDENT)
    request.session["user_id"] = user.id
    return user


@router.post("/login", response_model=UserOut)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email.strip().lower()))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise ApiError(status.HTTP_401_UNAUTHORIZED, "invalid_credentials", "Wrong email or password.")
    request.session["user_id"] = user.id
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request):
    request.session.clear()


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user
