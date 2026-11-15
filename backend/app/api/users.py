from fastapi import APIRouter, Depends, HTTPException, Request, status
from slowapi import Limiter
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from typing import List

from app.db.session import get_db
from app.models import User, Department
from app.schemas import (
    InviteResponse,
    UserCreate,
    UserCreateResponse,
    UserResponse,
    UserUpdate,
)
from app.core.client_ip import rate_limit_key
from app.core.auth import (
    get_current_admin,
    get_current_staff,
    get_password_hash,
    revoke_user_sessions,
)
from app.services.admin_audit import record_admin_action
from app.services import staff_invite

router = APIRouter()
# Per-caller, not per-proxy -- see app/core/client_ip.py.
limiter = Limiter(key_func=rate_limit_key)


# Minimal response schema for staff assignment dropdown
from pydantic import BaseModel
from typing import Optional

class DepartmentMinimal(BaseModel):
    id: int
    name: str
    
    class Config:
        from_attributes = True

class StaffMemberResponse(BaseModel):
    id: int
    username: str
    full_name: str | None
    role: str
    departments: Optional[list[DepartmentMinimal]] = None
    
    class Config:
        from_attributes = True


@router.get("/staff", response_model=List[StaffMemberResponse])
async def list_staff_members(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_staff)
):
    """List staff and admin users for assignment (accessible by any staff user)"""
    result = await db.execute(
        select(User)
        .options(selectinload(User.departments))
        .where(User.role.in_(['staff', 'admin']), User.is_active == True)
        .order_by(User.full_name, User.username)
    )
    return result.scalars().all()


# GET /users/staff/public is deliberately gone.
#
# It served the full roster of every active staff and admin account --
# username, full name, and role -- to anyone who asked, with no auth. Its only
# caller was the resident portal, which loaded it to populate the "Assigned
# Staff" checkboxes on the public map, and its docstring said so: "for public
# filters".
#
# That filter is now staff-only, so the endpoint has no remaining purpose and
# is pure exposure. A username list is the first half of a credential-stuffing
# attempt, and `role` labelled which of those usernames were administrators.
#
# The staff map reads the authenticated /users/staff instead. If something ever
# genuinely needs to show residents who works for the town -- a "contact your
# department" page -- that wants names and job titles chosen for publication,
# not a dump of the login table.


@router.get("/", response_model=List[UserResponse])
async def list_users(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin)
):
    """List all users (admin only)"""
    result = await db.execute(
        select(User)
        .options(selectinload(User.departments))
        .order_by(User.created_at.desc())
    )
    return result.scalars().all()


@router.post("/", response_model=UserCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    user_data: UserCreate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin)
):
    """
    Create a new user (admin only).

    Users are created with email as their identifier and sign in through the
    town's identity provider (Entra ID, Auth0, Okta or OIDC) with that address.
    No password is set.

    With `send_invite` (the default) an invite email is queued once the
    account is saved. The response's `invite` says what happened to it:
    "queued", "skipped_email_off", "not_requested", or "queue_failed" (the
    account is saved; the worker could not be reached). Creation never waits
    on mail and never fails because of it.
    """
    from app.models import Department
    
    # Check for existing username
    result = await db.execute(select(User).where(User.username == user_data.username))
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username already exists"
        )
    
    # Check for existing email
    result = await db.execute(select(User).where(func.lower(User.email) == user_data.email.lower()))
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already exists"
        )
    
    # Create user without password - they'll authenticate via SSO
    user = User(
        username=user_data.username,
        email=user_data.email,
        full_name=user_data.full_name,
        hashed_password=None,  # No password for SSO users
        role=user_data.role.value,
        is_active=True
    )
    
    # Assign departments if provided
    if user_data.department_ids:
        result = await db.execute(
            select(Department).where(Department.id.in_(user_data.department_ids))
        )
        departments = result.scalars().all()
        user.departments = list(departments)
    
    db.add(user)
    await db.commit()

    # Who was given an account, and at what level. The role is the part that
    # matters: this is how somebody becomes an administrator.
    await record_admin_action(
        db, event_type="user_created", actor=_,
        details={"target_username": user.username, "role": user.role,
                 "department_ids": user_data.department_ids or []},
    )

    # Reload with departments relationship for response
    result = await db.execute(
        select(User)
        .where(User.id == user.id)
        .options(selectinload(User.departments))
    )
    created = result.scalar_one()

    # After the commit and the audit entry: the account exists whatever
    # happens to the email. queue_invite never raises.
    invite = staff_invite.NOT_REQUESTED
    if user_data.send_invite:
        invite = await staff_invite.queue_invite(db, created, _)

    response = UserCreateResponse.model_validate(created)
    response.invite = invite
    return response


@router.post("/{user_id}/invite", response_model=InviteResponse)
# Below the route decorator, so the router registers the limited function (see
# gis.py). Per target account as well as per caller: an admin pressing the
# button repeatedly should not fill a colleague's inbox.
@limiter.limit("5/hour", key_func=lambda request: f"users:invite:{request.path_params.get('user_id')}")
@limiter.limit("30/hour")
async def resend_invite(
    request: Request,
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    """Send the invite email again (admin only, 5 per account per hour).

    The outcome of the send is recorded in the audit log by the worker as
    `staff_invite_sent` or `staff_invite_failed`.
    """
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This account is deactivated. Reactivate it before sending an invite.",
        )
    invite = await staff_invite.queue_invite(db, user, current_user)
    # That an admin asked for it, separately from whether it was delivered.
    await record_admin_action(
        db, event_type="staff_invite_requested", actor=current_user,
        details={**staff_invite.audit_details(user.id, user.email), "invite": invite},
    )
    return InviteResponse(invite=invite)


@router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin)
):
    """Get user by ID (admin only)"""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.put("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: int,
    user_data: UserUpdate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin)
):
    """Update user (admin only)"""
    # Departments loaded up front: assigning `user.departments` makes SQLAlchemy
    # read the old collection to diff it, and a lazy load inside an async
    # session raises (MissingGreenlet) -- every edit that touched departments,
    # which the edit form always sends, came back as a 500 "Request failed".
    result = await db.execute(
        select(User).where(User.id == user_id).options(selectinload(User.departments))
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    update_data = user_data.model_dump(exclude_unset=True)

    # Never leave the town without an active admin. Once an identity provider
    # is configured the bootstrap route is closed, so demoting or deactivating
    # the last admin -- yourself included -- locks everyone out of the admin
    # console with no way back short of editing the database.
    new_role = update_data.get("role")
    demoting = new_role is not None and getattr(new_role, "value", new_role) != "admin"
    deactivating = update_data.get("is_active") is False
    if user.role == "admin" and user.is_active and (demoting or deactivating):
        other_admins = await db.execute(
            select(func.count(User.id)).where(
                User.role == "admin", User.is_active == True, User.id != user.id  # noqa: E712
            )
        )
        if not other_admins.scalar():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot demote or deactivate the last active admin",
            )

    # Departments are a many-to-many relationship, not a column. The loop below
    # used to setattr "department_ids" straight onto the ORM object, which binds
    # a stray Python attribute and never touches the join table -- the request
    # returned 200 with the user's old departments and the edit silently
    # vanished. create_user always did this correctly; update_user did not.
    # Anything that narrows or removes access ends the account's open
    # sessions, so the change takes effect now rather than when the tokens the
    # user already holds run out (up to eight hours later). Decided before the
    # fields below are written, while the old values are still on the row.
    old_department_ids = {d.id for d in (user.departments or [])}
    role_changed = new_role is not None and getattr(new_role, "value", new_role) != user.role
    revoke = deactivating or role_changed

    department_ids = update_data.pop("department_ids", None)
    if department_ids is not None:
        result = await db.execute(
            select(Department).where(Department.id.in_(department_ids))
        )
        found = list(result.scalars().all())
        if len(found) != len(set(department_ids)):
            raise HTTPException(status_code=400, detail="One or more departments do not exist")
        # Assigned wholesale, so an empty list genuinely clears them.
        user.departments = found
        if not old_department_ids <= {d.id for d in found}:
            revoke = True  # removed from a department

    for field, value in update_data.items():
        if value is not None:
            if field == "role":
                value = value.value
            setattr(user, field, value)

    if revoke:
        revoke_user_sessions(user)

    await db.commit()
    await db.refresh(user)

    # Field names, not values. That an address changed is the audit record;
    # the address itself lives on the row and has its own retention.
    await record_admin_action(
        db, event_type="user_updated", actor=_,
        details={
            "target_username": user.username,
            "fields": sorted(update_data.keys()),
            # Except this one. A privilege change is the event, so the value
            # is the point of recording it.
            **({"role": user.role} if "role" in update_data else {}),
            **({"department_ids": department_ids} if department_ids is not None else {}),
        },
    )

    # Reloaded for the response, as create_user does: the commits above expire
    # the departments, and serialising them would lazy-load in async again.
    result = await db.execute(
        select(User).where(User.id == user.id).options(selectinload(User.departments))
    )
    return result.scalar_one()


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin)
):
    """Delete user (admin only)"""
    if current_user.id == user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete yourself"
        )
    
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    deleted_username, deleted_role = user.username, user.role
    # Comments and research access records point at the account; deleting it
    # would fail on those keys (a 500). Deactivating keeps the history.
    from sqlalchemy.exc import IntegrityError
    try:
        await db.delete(user)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="This account has activity on record. Deactivate it instead.")

    # Captured before the delete, because afterwards there is nothing to read
    # it off -- and an account disappearing with no record of who removed it
    # is the single worst gap this table had.
    await record_admin_action(
        db, event_type="user_deleted", actor=current_user,
        details={"target_username": deleted_username, "role": deleted_role},
    )


# POST /users/{id}/reset-password is deliberately gone.
#
# It took the new password as a *query parameter*, so every reset wrote the
# password in clear text into the access log, the reverse proxy log, any CDN
# in front of it, the browser history, and the Referer header of the next
# request. Nothing called it -- the admin console has always used the JSON
# variant below -- so it was an unused endpoint whose only effect was to make
# a password disclosure one curl command away.


from pydantic import BaseModel

class PasswordResetRequest(BaseModel):
    new_password: str


@router.post("/{user_id}/reset-password-json", response_model=UserResponse)
async def reset_password_json(
    user_id: int,
    data: PasswordResetRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin)
):
    """Reset user password via JSON body (admin only)"""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    user.hashed_password = get_password_hash(data.new_password)
    # A reset is what an admin does when an account may be compromised.
    revoke_user_sessions(user)
    await db.commit()
    await db.refresh(user)

    # That it happened and to whom. The password itself is not in `details`
    # and `safe_details` would strip it if a future caller passed it.
    await record_admin_action(
        db, event_type="user_password_reset", actor=_,
        details={"target_username": user.username},
    )
    return user


@router.post("/{user_id}/revoke-sessions", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_sessions(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    """Sign a user out everywhere (admin only).

    Every token the account holds stops working on its next request; the user
    signs in again to continue. For a lost device or a suspected compromise
    where the account itself should stay active.
    """
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    target_username = user.username
    revoke_user_sessions(user)
    await db.commit()
    await record_admin_action(
        db, event_type="user_sessions_revoked", actor=current_user,
        details={"target_username": target_username},
    )


# ============ Notification Preferences ============
from app.schemas import NotificationPreferencesUpdate


class NotificationPreferencesResponse(BaseModel):
    email_new_requests: bool = True
    email_status_changes: bool = True
    email_comments: bool = True
    email_assigned_only: bool = False
    sms_new_requests: bool = False
    sms_status_changes: bool = False
    phone: Optional[str] = None
    
    class Config:
        from_attributes = True


@router.get("/me/notification-preferences", response_model=NotificationPreferencesResponse)
async def get_my_notification_preferences(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Get current user's notification preferences"""
    prefs = current_user.notification_preferences or {}
    return NotificationPreferencesResponse(
        email_new_requests=prefs.get("email_new_requests", True),
        email_status_changes=prefs.get("email_status_changes", True),
        email_comments=prefs.get("email_comments", True),
        email_assigned_only=prefs.get("email_assigned_only", False),
        sms_new_requests=prefs.get("sms_new_requests", False),
        sms_status_changes=prefs.get("sms_status_changes", False),
        phone=current_user.phone
    )


@router.put("/me/notification-preferences", response_model=NotificationPreferencesResponse)
async def update_my_notification_preferences(
    prefs: NotificationPreferencesUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Update current user's notification preferences"""
    # A NEW dict. Changing the stored one in place and assigning it back is
    # the same object to SQLAlchemy, whose plain JSON column does not track
    # mutation -- so every save after the first wrote nothing, and the
    # toggles were back where they were on the next visit.
    current_prefs = dict(current_user.notification_preferences or {})

    # Update only the fields that were provided
    update_data = prefs.model_dump(exclude_unset=True, exclude={"phone"})
    for key, value in update_data.items():
        if value is not None:
            current_prefs[key] = value

    current_user.notification_preferences = current_prefs

    # The phone when it was sent at all; an empty value clears it (it used to
    # be impossible to remove a number once entered).
    if "phone" in prefs.model_fields_set:
        current_user.phone = (prefs.phone or "").strip() or None
    
    await db.commit()
    await db.refresh(current_user)
    
    return NotificationPreferencesResponse(
        email_new_requests=current_prefs.get("email_new_requests", True),
        email_status_changes=current_prefs.get("email_status_changes", True),
        email_comments=current_prefs.get("email_comments", True),
        email_assigned_only=current_prefs.get("email_assigned_only", False),
        sms_new_requests=current_prefs.get("sms_new_requests", False),
        sms_status_changes=current_prefs.get("sms_status_changes", False),
        phone=current_user.phone
    )


