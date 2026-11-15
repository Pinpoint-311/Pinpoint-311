"""
Comments API for two-way communication on service requests
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List

from app.db.session import get_db
from app.models import Department, RequestAccessGrant, RequestAuditLog, RequestComment, User
from app.schemas import RequestCommentCreate, RequestCommentResponse
from app.core.auth import get_current_user, get_current_staff
from app.api.scoping import scoped_request
from app.services.enqueue import enqueue

router = APIRouter(prefix="/api/requests", tags=["comments"])


@router.get("/{request_id}/comments", response_model=List[RequestCommentResponse])
async def get_comments(
    request_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Get all comments for a service request (staff/admin, own departments).

    Includes INTERNAL notes, which is why the department scope matters here as
    much as on the request itself: without it any staffer could read the
    internal discussion on another department's report by walking the integer
    ids, which are sequential.
    """
    request = await scoped_request(db, current_user, record_id=request_id)
    if not request:
        raise HTTPException(status_code=404, detail="Service request not found")
    
    # Get comments
    result = await db.execute(
        select(RequestComment)
        .where(RequestComment.service_request_id == request_id)
        .order_by(RequestComment.created_at.asc())
    )
    comments = result.scalars().all()
    
    return comments


@router.post("/{request_id}/comments", response_model=RequestCommentResponse)
async def create_comment(
    request_id: int,
    comment_data: RequestCommentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Add a comment to a service request (staff/admin, own departments)"""
    request = await scoped_request(db, current_user, record_id=request_id)
    if not request:
        raise HTTPException(status_code=404, detail="Service request not found")
    
    # @ tags: internal notes only -- a public reply goes to the resident, and
    # tagging staff on it would email them a reply that was not for them.
    tagged_users, tagged_departments = [], []
    if comment_data.mention_user_ids or comment_data.mention_department_ids:
        if comment_data.visibility.value != "internal":
            raise HTTPException(status_code=400, detail="Tags work in internal notes only.")
        user_ids = set(comment_data.mention_user_ids)
        dept_ids = set(comment_data.mention_department_ids)
        if user_ids:
            tagged_users = (await db.execute(
                select(User).where(User.id.in_(user_ids)).where(User.is_active == True)
                .where(User.role.in_(["staff", "admin"]))
            )).scalars().all()
        if dept_ids:
            tagged_departments = (await db.execute(
                select(Department).where(Department.id.in_(dept_ids))
            )).scalars().all()
        if len(tagged_users) != len(user_ids) or len(tagged_departments) != len(dept_ids):
            raise HTTPException(status_code=400, detail="Unknown person or department.")

    # Create comment
    comment = RequestComment(
        service_request_id=request_id,
        user_id=current_user.id,
        username=current_user.username,
        content=comment_data.content,
        visibility=comment_data.visibility.value
    )
    
    db.add(comment)
    if tagged_users or tagged_departments:
        await db.flush()
        existing = (await db.execute(
            select(RequestAccessGrant.user_id, RequestAccessGrant.department_id)
            .where(RequestAccessGrant.service_request_id == request_id)
        )).all()
        have_users = {u for u, _ in existing if u}
        have_depts = {d for _, d in existing if d}
        for u in tagged_users:
            if u.id not in have_users:
                db.add(RequestAccessGrant(service_request_id=request_id, user_id=u.id,
                                          comment_id=comment.id, granted_by=current_user.username))
        for d in tagged_departments:
            if d.id not in have_depts:
                db.add(RequestAccessGrant(service_request_id=request_id, department_id=d.id,
                                          comment_id=comment.id, granted_by=current_user.username))

    # Same timeline entry as the public path. `new_value` carries the
    # visibility rather than the text: an internal note is a different event to
    # a reply the resident can read, and the timeline is shown to both.
    #
    # The comment body stays in request_comments, which is what the retention
    # policy scrubs. The audit trail is append-only, so a copy here would be a
    # copy the scrub cannot reach.
    db.add(RequestAuditLog(
        service_request_id=request_id,
        action="comment_added",
        new_value=comment_data.visibility.value,
        actor_type="staff",
        actor_name=current_user.username,
        extra_data=({
            "tagged_users": [u.username for u in tagged_users],
            "tagged_departments": [d.name for d in tagged_departments],
        } if (tagged_users or tagged_departments) else None),
    ))
    await db.commit()
    await db.refresh(comment)

    # Everything below is enqueued, never called: the comment is committed, and
    # a broker that is unreachable must cost a notification rather than turn a
    # saved comment into a 500 that invites the author to post it twice.
    #
    # Send notification to resident if comment is public/external
    if comment_data.visibility.value == "external":
        from app.tasks.service_requests import send_comment_notification_task
        enqueue(
            send_comment_notification_task,
            request_id,
            current_user.full_name or current_user.username,
            comment_data.content
        )

        # Mirror the comment to linked govtech platforms
        from app.tasks.integrations import push_comment_to_integrations
        enqueue(push_comment_to_integrations, comment.id)

    # Who hears about a staff comment depends on who it is for. A public reply
    # is for the resident, who is emailed above; staff are not. An internal
    # note is for the people working the request: the assignee and the
    # department, never the commenter, and not the admins or the last person
    # to touch it. Each person's notification settings still apply.
    # Anyone tagged is emailed too, whatever their settings say: a tag is
    # addressed to them.
    if comment_data.visibility.value == "internal":
        from app.tasks.service_requests import notify_staff_of_activity
        enqueue(notify_staff_of_activity, request_id, "comments",
                actor=current_user.username, audience="department",
                tagged_user_ids=[u.id for u in tagged_users],
                tagged_department_ids=[d.id for d in tagged_departments])

    return comment


@router.delete("/{request_id}/comments/{comment_id}")
async def delete_comment(
    request_id: int,
    comment_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a comment (only owner or admin can delete)"""
    result = await db.execute(
        select(RequestComment)
        .where(RequestComment.id == comment_id)
        .where(RequestComment.service_request_id == request_id)
    )
    comment = result.scalar_one_or_none()
    
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")
    
    # Check authorization: only comment owner or admin can delete
    if comment.user_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Not authorized to delete this comment")
    
    await db.delete(comment)
    await db.commit()
    
    return {"message": "Comment deleted"}
