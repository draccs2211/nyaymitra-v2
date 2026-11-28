"""
Firm admin screen API: summary + usage, member activity, cancel / replace invites.
SQLite + fake Redis, mocked LLMs. Run: pytest tests/test_firm_admin.py -v
"""
from backend.database.models import Invite, QueryLog, User
from tests.test_approval_api import client  # noqa: F401  (fixture)
from tests.test_auth_b2b import admin, bearer, invite, register  # noqa: F401  (fixture + helpers)


def join(client, admin_token, email, role="associate"):
    token = invite(client, admin_token, email, role).json()["invite_token"]
    r = register(client, email, invite_token=token)
    assert r.status_code == 200
    return r.json()["access_token"]


def user_id(client, email):
    with client.Session() as db:
        return db.query(User).filter(User.email == email).one().id


class TestSummary:
    def test_summary_and_usage(self, client, admin):
        join(client, admin, "a1@firm.co")
        with client.Session() as db:
            db.add_all([QueryLog(user_id=user_id(client, "a1@firm.co"), tokens_used=1200),
                        QueryLog(user_id=user_id(client, "admin@firm.co"), tokens_used=300)])
            db.commit()
        s = client.get("/api/firms/me", headers=bearer(admin)).json()
        assert s["name"] == "Firm X"
        assert s["members"] == 2 and s["active_members"] == 2
        assert s["tokens_used_today"] == 1500 and s["queries_today"] == 2
        assert s["daily_token_budget"] > 0

    def test_admin_only(self, client, admin):
        associate = join(client, admin, "a1@firm.co")
        assert client.get("/api/firms/me", headers=bearer(associate)).status_code == 403
        assert client.get("/api/firms/me", headers=client.headers_for("solo")).status_code == 403


class TestMembers:
    def test_activity_columns(self, client, admin):
        join(client, admin, "a1@firm.co")
        with client.Session() as db:
            db.add(QueryLog(user_id=user_id(client, "a1@firm.co"), tokens_used=10))
            db.commit()
        rows = {r["email"]: r for r in client.get("/api/firms/users", headers=bearer(admin)).json()}
        assert rows["a1@firm.co"]["queries_30d"] == 1 and rows["a1@firm.co"]["last_active"]
        assert rows["admin@firm.co"]["queries_30d"] == 0 and rows["admin@firm.co"]["last_active"] is None


class TestInvites:
    def test_cancel_open_invite(self, client, admin):
        body = invite(client, admin, "new@firm.co").json()
        [row] = client.get("/api/firms/invites", headers=bearer(admin)).json()
        assert client.delete(f"/api/firms/invites/{row['id']}", headers=bearer(admin)).status_code == 204
        assert client.get("/api/firms/invites", headers=bearer(admin)).json() == []
        # the cancelled code no longer works
        assert register(client, "new@firm.co", invite_token=body["invite_token"]).status_code in (400, 403)

    def test_cannot_cancel_used_or_other_firms_invite(self, client, admin):
        join(client, admin, "a1@firm.co")
        [used] = client.get("/api/firms/invites", headers=bearer(admin)).json()
        assert client.delete(f"/api/firms/invites/{used['id']}", headers=bearer(admin)).status_code == 409
        other = register(client, "boss@other.co", firm_name="Other").json()["access_token"]
        assert client.delete(f"/api/firms/invites/{used['id']}", headers=bearer(other)).status_code == 404

    def test_reinvite_replaces_open_invite(self, client, admin):
        first = invite(client, admin, "new@firm.co").json()["invite_token"]
        second = invite(client, admin, "new@firm.co", role="senior").json()["invite_token"]
        rows = client.get("/api/firms/invites", headers=bearer(admin)).json()
        assert [(r["email"], r["role"], r["status"]) for r in rows] == [("new@firm.co", "senior", "open")]
        assert register(client, "new@firm.co", invite_token=first).status_code in (400, 403)
        r = register(client, "new@firm.co", invite_token=second)
        assert r.status_code == 200 and r.json()["user_role"] == "senior"
        with client.Session() as db:
            assert db.query(Invite).filter(Invite.email == "new@firm.co").count() == 1
