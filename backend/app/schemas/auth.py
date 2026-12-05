from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    """Credentials submitted to authenticate a user."""

    email: str = Field(
        min_length=3,
        max_length=320,
    )
    password: str = Field(
        min_length=1,
        max_length=128,
    )


class TokenResponse(BaseModel):
    """JWT access-token response."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserRead(BaseModel):
    """Public representation of an authenticated user."""

    id: str
    email: str
    role: str
    is_active: bool
