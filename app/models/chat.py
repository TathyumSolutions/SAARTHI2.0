"""
Chat Session Model.

Replaces the old raw-SQL `chat_sessions` table that lived in a separate
saarthi_chats_db (accessed via ad-hoc psycopg2 in chat_routes.py) with no
tenant tagging. There was also a second, entirely unused SQLAlchemy
ChatSession/ChatMessage pair with a per-message granular design that
nothing ever actually wrote to - dropped in favor of the one design that's
actually used: one row per session holding the rendered chat history.
"""
from app import db
from datetime import datetime


class ChatSession(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'chat_sessions'

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String(255), unique=True, nullable=False, index=True)
    title = db.Column(db.String(255), nullable=False)
    chat_history = db.Column(db.Text, nullable=False)

    company_code = db.Column(db.String(50), nullable=True, index=True)
    user_id = db.Column(db.Integer, nullable=False, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'session_id': self.session_id,
            'title': self.title,
            'chat_history': self.chat_history,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }


class ChatMessage(db.Model):
    """One turn of a chat, kept so a follow-up question can be read in the
    light of the ones before it (see app/services/conversation_context.py).

    ChatSession.chat_history above is the rendered HTML the chat page
    redraws from - it can't be fed back to a model. These rows are the
    plain-text record: the user's question in the stand-alone form it was
    answered in, and for an answer a short summary
    (answer text, the SQL that ran, the result's columns and first rows).

    Rows are keyed on (session_id, user_id): a chat id is only ever read
    back for the user who wrote it, so one user can never pull another
    user's conversation into their prompt by guessing a session id.
    """
    __bind_key__ = 'workspace'
    __tablename__ = 'chat_messages'

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String(255), nullable=False, index=True)
    user_id = db.Column(db.Integer, nullable=False, index=True)
    company_code = db.Column(db.String(50), nullable=True, index=True)

    role = db.Column(db.String(20), nullable=False)  # 'user' | 'assistant'
    # User turns: the question as it was answered - after guardrail cleaning
    # and the follow-up rewrite - not the raw text typed (the chat page's
    # own HTML history keeps that for display).
    content = db.Column(db.Text, nullable=False)
    query_code = db.Column(db.String(64), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
