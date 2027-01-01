from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

Role = Literal["owner", "administrator", "engineer", "viewer"]
InviteRole = Literal["administrator", "engineer", "viewer"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProfileEdit(Input):
    display_name: Name


class WorkspaceEdit(Input):
    name: Name


class WorkspaceCreate(WorkspaceEdit):
    request_key: UUID | None = None


class RoleEdit(Input):
    role: Role


class InviteEdit(Input):
    role: InviteRole


class InviteClaim(Input):
    code: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]


class Profile(BaseModel):
    id: UUID
    display_name: str


class Workspace(BaseModel):
    id: UUID
    name: str
    role: Literal["owner", "administrator", "engineer", "viewer", "demo"]


class SessionInfo(BaseModel):
    kind: Literal["private", "demo"]
    expires_at: int
    profile: Profile | None
    workspaces: list[Workspace]


class PublicConfig(BaseModel):
    issuer: str | None
    publishable_key: str | None


class GuestAdmission(BaseModel):
    token: str
    workspace_id: UUID
    expires_at: int


class Invitation(BaseModel):
    code: str
    expires_at: int


class Member(Profile):
    role: Role


class AuditEvent(BaseModel):
    id: UUID
    occurred_at: int
    request_id: UUID
    actor_id: UUID | None
    target_id: UUID | None
    action: str
