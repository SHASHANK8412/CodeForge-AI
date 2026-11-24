from fastapi import APIRouter, HTTPException, Response, Depends, status
from backend.auth.schemas import (
    UserRegisterRequest,
    UserLoginRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ProfileUpdateRequest,
    ResetPasswordRequest,
)
from backend.auth.service import (
    authenticate_user,
    register_user,
    rename_user,
    set_password,
)
from backend.auth.security import create_access_token
from backend.auth.dependencies import get_current_user

router = APIRouter(prefix="/api/auth", tags=["Authentication & User Accounts"])


@router.post("/register", response_model=dict)
def register_endpoint(req: UserRegisterRequest, response: Response):
    """Registers a new user and returns signed JWT access token."""
    user = register_user(req.name, req.email, req.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email already exists."
        )

    token = create_access_token({"sub": user["id"], "email": user["email"]})
    response.set_cookie("aiforge_token", token, httponly=True, max_age=86400 * 7, samesite="lax")

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "created_at": user["created_at"]
        }
    }


@router.post("/login", response_model=dict)
def login_endpoint(req: UserLoginRequest, response: Response):
    """Authenticates user with email and password."""
    user = authenticate_user(req.email, req.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password."
        )

    token = create_access_token({"sub": user["id"], "email": user["email"]})
    response.set_cookie("aiforge_token", token, httponly=True, max_age=86400 * 7, samesite="lax")

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "created_at": user["created_at"]
        }
    }


@router.post("/logout")
def logout_endpoint(response: Response):
    """Logs out user and clears session cookie."""
    response.delete_cookie("aiforge_token")
    return {"message": "Logged out successfully."}


@router.get("/me")
def me_endpoint(current_user: dict = Depends(get_current_user)):
    """Returns profile for currently authenticated user."""
    return {
        "id": current_user["id"],
        "name": current_user["name"],
        "email": current_user["email"],
        "created_at": current_user.get("created_at")
    }


@router.put("/me")
def update_me_endpoint(req: ProfileUpdateRequest, current_user: dict = Depends(get_current_user)):
    """Changes the signed-in user's name."""
    if not req.name.strip() or not rename_user(current_user["id"], req.name):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The name could not be saved.")
    return {"id": current_user["id"], "name": req.name.strip(), "email": current_user["email"]}


@router.post("/change-password")
def change_password_endpoint(req: ChangePasswordRequest, current_user: dict = Depends(get_current_user)):
    """Changes the signed-in user's password; the current one must be given."""
    if not authenticate_user(current_user["email"], req.current_password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The current password is not correct.")
    set_password(current_user["email"], req.new_password)
    return {"success": True}


RESET_HELP = ("AIForge does not send email. To set a new password, run this on the computer AIForge runs on: "
              "python -m backend.auth.reset_password your-email")


@router.post("/forgot-password")
def forgot_password_endpoint(req: ForgotPasswordRequest):
    """How to reset a password (the same answer for every address: it does not reveal which accounts exist)."""
    return {"message": RESET_HELP}


@router.post("/reset-password")
def reset_password_endpoint(req: ResetPasswordRequest):
    """Resetting over the API is not implemented: there is no emailed token to verify. (It used to answer "updated".)"""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail=RESET_HELP)
