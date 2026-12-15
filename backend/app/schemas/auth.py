from pydantic import BaseModel, EmailStr, Field, field_validator


class UserRegister(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)

    @field_validator("password")
    @classmethod
    def enforce_bcrypt_limit(cls, password: str) -> str:
        if len(password.encode()) > 72:
            raise ValueError("Use a password no longer than 72 UTF-8 bytes.")
        return password


class UserLogin(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserRead(BaseModel):
    id: str
    email: EmailStr
    is_active: bool

    model_config = {"from_attributes": True}
