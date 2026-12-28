"""
A login token whose user no longer exists must not act as another user.

chat_routes._resolve_feedback_user() used to fall back to user id 1, so a
token for a deleted account could read user 1's chats and save feedback in
their name.
"""
import pytest
from flask_jwt_extended import create_access_token

from app import create_app, db, limiter
from app.models import User
from app.models.chat import ChatSession


@pytest.fixture
def app():
    app = create_app('testing')
    limiter.enabled = False
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()
    limiter.enabled = True


def make_user(email):
    user = User(name=email.split("@")[0], email=email, role="admin", status="active", email_verified=True)
    user.set_password("password123")
    db.session.add(user)
    db.session.commit()
    return user


def bearer(user_id):
    return {"Authorization": f"Bearer {create_access_token(identity=str(user_id))}"}


def test_token_of_a_deleted_user_is_refused(app):
    first = make_user("first@example.com")          # user id 1
    gone = make_user("gone@example.com")
    db.session.add(ChatSession(session_id="s-private", title="First's private chat",
                               chat_history="[]", user_id=first.id))
    db.session.commit()
    token = bearer(gone.id)
    db.session.delete(gone)
    db.session.commit()

    client = app.test_client()
    sessions = client.get('/api/chat/sessions', headers=token)
    assert sessions.status_code == 401
    assert "First's private chat" not in sessions.get_data(as_text=True)

    feedback = client.post('/api/chat/feedback', headers=token,
                           json={"question": "q", "answer": "a", "feedback_type": "like"})
    assert feedback.status_code == 401


def test_a_real_user_still_sees_only_their_own_chats(app):
    first, second = make_user("first@example.com"), make_user("second@example.com")
    db.session.add(ChatSession(session_id="s-first", title="First's chat", chat_history="[]", user_id=first.id))
    db.session.commit()
    response = app.test_client().get('/api/chat/sessions', headers=bearer(second.id))
    assert response.status_code == 200
    assert "First's chat" not in response.get_data(as_text=True)
