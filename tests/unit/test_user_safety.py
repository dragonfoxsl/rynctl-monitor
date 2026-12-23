from fastapi.testclient import TestClient


def test_final_admin_cannot_be_demoted(client, auth_headers):
    res = client.put("/api/users/1", json={"role": "readonly"}, headers=auth_headers)
    assert res.status_code == 409
    assert "final admin" in res.json()["detail"].lower()


def test_admin_cannot_delete_own_account(client, auth_headers):
    res = client.delete("/api/users/1", headers=auth_headers)
    assert res.status_code == 409
    assert "own account" in res.json()["detail"].lower()


def _sign_in(app_ctx, username, password):
    # Each browser needs its own cookie jar, but startup must not run twice.
    browser = TestClient(app_ctx["client"].app)
    assert browser.post("/api/auth/login", json={"username": username, "password": password}).status_code == 200
    return browser


def _add_user(client, auth_headers):
    body = {"username": "bob", "password": "Str0ngPass!", "role": "rsync"}
    return client.post("/api/users", json=body, headers=auth_headers).json()["id"]


def test_password_change_signs_out_that_users_sessions(client, auth_headers, app_ctx):
    user_id = _add_user(client, auth_headers)
    bob = _sign_in(app_ctx, "bob", "Str0ngPass!")
    client.put(f"/api/users/{user_id}", json={"role": "readonly"}, headers=auth_headers)
    assert bob.get("/api/auth/me").status_code == 200

    client.put(f"/api/users/{user_id}", json={"password": "N3wPassword!"}, headers=auth_headers)
    assert bob.get("/api/auth/me").status_code == 401


def test_changing_your_own_password_keeps_only_this_session(client, auth_headers, app_ctx):
    other = _sign_in(app_ctx, "admin", "TestAdmin123!")
    client.put("/api/users/1", json={"password": "N3wPassword!"}, headers=auth_headers)
    assert client.get("/api/auth/me").status_code == 200
    assert other.get("/api/auth/me").status_code == 401


def test_deleting_a_user_keeps_their_jobs(client, auth_headers, db):
    user_id = _add_user(client, auth_headers)
    db.execute("INSERT INTO jobs (name, source, destination, created_by) VALUES ('j', '/a', '/b', ?)", (user_id,))
    db.commit()
    assert client.delete(f"/api/users/{user_id}", headers=auth_headers).status_code == 200
    assert [j["created_by"] for j in client.get("/api/jobs").json()] == [None]
