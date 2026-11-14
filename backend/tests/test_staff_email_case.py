"""Staff accounts typed with capitals ("Sfarrell@town.gov") could never sign
in: the identity provider's address arrives lowercased and sign-in compared
exactly. Addresses are now lowercased on save, and sign-in matches without
regard to case so accounts saved before the fix work too."""

import inspect

from app.schemas import UserCreate, UserUpdate


def test_new_account_email_is_saved_lowercase():
    u = UserCreate(username="susan", email="  Sfarrell@StaffordNJ.gov ")
    assert u.email == "sfarrell@staffordnj.gov"


def test_edited_email_is_saved_lowercase():
    assert UserUpdate(email="Kames@StaffordNJ.gov").email == "kames@staffordnj.gov"
    assert UserUpdate().email is None


def test_sign_in_and_duplicate_checks_ignore_case():
    from app.api import auth, users, provisioning
    for mod in (auth, users, provisioning):
        src = inspect.getsource(mod)
        assert "User.email ==" not in src, f"{mod.__name__} compares email case-sensitively"
