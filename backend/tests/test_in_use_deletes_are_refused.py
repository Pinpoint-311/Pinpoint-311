"""Deleting a department or account that is still in use is a 409 that says
what to do, never a 500 from the foreign key."""
import types

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.api import departments as departments_api
from app.api import users as users_api


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def scalar(self):
        return self.value


class _DB:
    def __init__(self, target, counts=(0, 0), fail_commit=False):
        self.target, self.counts, self.fail_commit = target, list(counts), fail_commit
        self.deleted, self.rolled_back = [], False

    async def execute(self, statement):
        if "count(" in str(statement):
            return _Result(self.counts.pop(0))
        return _Result(self.target)

    async def delete(self, obj):
        self.deleted.append(obj)

    async def commit(self):
        if self.fail_commit:
            raise IntegrityError("DELETE", {}, Exception("fk"))

    async def rollback(self):
        self.rolled_back = True


ADMIN = types.SimpleNamespace(id=1, username="admin", role="admin")


@pytest.mark.asyncio
async def test_a_department_with_categories_or_requests_is_not_deleted():
    db = _DB(types.SimpleNamespace(id=4, name="Parks"), counts=(2, 31))
    with pytest.raises(HTTPException) as err:
        await departments_api.delete_department(4, db=db, _=ADMIN)
    assert err.value.status_code == 409
    assert "2 categories" in err.value.detail and "31 requests" in err.value.detail
    assert db.deleted == []


@pytest.mark.asyncio
async def test_an_account_with_history_is_a_409_and_rolled_back():
    db = _DB(types.SimpleNamespace(id=5, username="jo", role="staff"), fail_commit=True)
    with pytest.raises(HTTPException) as err:
        await users_api.delete_user(5, db=db, current_user=ADMIN)
    assert err.value.status_code == 409 and "Deactivate" in err.value.detail
    assert db.rolled_back
