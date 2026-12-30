"""
Chat API Routes
Handles conversational interface for data queries
"""
from flask import Blueprint, request, jsonify
from flask import Response, stream_with_context
from flask_jwt_extended import jwt_required, get_jwt_identity, verify_jwt_in_request
import queue
import json
from app import db, limiter
from app.services.llm_service import LLMService
from flask import Response, stream_with_context, request
from app.services.stream_manager import stream_manager
from app.models.model_config import ModelConfiguration
from app.models.feedback import ResponseFeedback
from app.models.query_log import QueryLog
from app.models.user import User
from app.models.chat import ChatSession
from app.services.router_service import RouterService
from app.services.guardrails.pipeline import run_guarded
from app.services.visual_bundle import attach_visual_bundle
from app.services.conversation_context import (
    delete_session_messages, load_recent_turns, record_exchange,
)
from app.services.user_messages import contact_admin_message
from app.routes.model_config_routes import _resolve_company_context
from app.utils.auth_helpers import get_current_user
from app.services.audit_service import log_event
from app.services.session_resource_service import (
    SessionAccessError, add_session_resources, delete_session_resource,
    delete_session_resources, get_owned_session, list_session_resources,
)

bp = Blueprint('chat', __name__, url_prefix='/api/chat')


def _resolve_feedback_user():
    """The user the login token belongs to, or None.

    There is no fallback: a token whose user no longer exists (or cannot be
    read) must not act as somebody else - callers answer 401 on None."""
    try:
        verify_jwt_in_request(optional=True)
        jwt_identity = get_jwt_identity()
        if jwt_identity:
            return db.session.get(User, int(jwt_identity))
    except Exception:
        pass
    return None


def _resolve_router_snapshot(router_decision: str, user_id: int):
    try:
        from app.services.automated_metamind import generate_router_config
        # Just attaching a snapshot to a feedback record - no need to
        # re-scan the live database for this, cached schema_metadata is fine.
        menu = generate_router_config(user_id, use_cached_metadata=True)
        if not menu:
            return None

        decision = (router_decision or '').upper()
        data_sources = menu.get('routing_menu', {}).get('datasources', {})
        return data_sources.get(decision)
    except Exception as exc:
        print(f"⚠️ Could not attach metamind info to feedback: {exc}")
        return None


@bp.route('/feedback', methods=['POST'])
@jwt_required()
def submit_feedback():
    data = request.get_json() or {}

    if data.get('feedback_type') not in ('like', 'dislike'):
        return jsonify({'error': 'feedback_type must be like or dislike'}), 400
    if not data.get('question') or not data.get('answer'):
        return jsonify({'error': 'question and answer are required'}), 400

    current_user = _resolve_feedback_user()
    if not current_user:
        return jsonify({'error': 'No authenticated user found for feedback'}), 401

    try:
        fb = ResponseFeedback(
            user_id=current_user.id,
            company_code=current_user.company_code,
            query_code=data.get('query_code'),
            question=data.get('question'),
            answer=data.get('answer'),
            sql_query=data.get('sql_query'),
            router_decision=data.get('router_decision'),
            feedback_type=data.get('feedback_type'),
            remarks=data.get('remarks'),
            metamind_snapshot=_resolve_router_snapshot(data.get('router_decision'), current_user.id)
        )
        db.session.add(fb)

        # Mirror the rating onto the Queries log row this answer came from
        # (if the caller sent one) - this is what lets the Queries section
        # filter by accepted/rejected, and what the self-learning reuse
        # match in router_service.py looks for (only ever reuses
        # a query that was explicitly liked here).
        query_code = data.get('query_code')
        if query_code:
            logged_query = QueryLog.query.filter_by(query_code=query_code).first()
            if logged_query:
                logged_query.feedback_type = data.get('feedback_type')
                logged_query.remarks = data.get('remarks')

        db.session.commit()
        return jsonify({'status': 'success'}), 200
    except Exception as exc:
        db.session.rollback()
        print(f"Feedback save failed: {exc}")
        return jsonify({'error': 'Failed to save feedback'}), 500


@bp.route('/feedback/<string:query_code>', methods=['PUT'])
@jwt_required()
def upsert_feedback(query_code):
    """
    Add or edit the self-learning feedback on an already-logged query, from
    the Settings > Self-Learning > Feedback & Queries list. Upserts the
    ResponseFeedback row for this query_code (edits it in place if one
    already exists, rather than piling up duplicates the way the chat
    thumbs-up/down flow does) and mirrors the result onto QueryLog, same as
    submit_feedback above, so both tables stay in sync.
    """
    data = request.get_json() or {}
    feedback_type = data.get('feedback_type')
    if feedback_type not in ('like', 'dislike'):
        return jsonify({'error': 'feedback_type must be like or dislike'}), 400
    remarks = data.get('remarks')

    logged_query = QueryLog.query.filter_by(query_code=query_code).first()
    if not logged_query:
        return jsonify({'error': 'Query not found'}), 404

    current_user = _resolve_feedback_user()
    if not current_user:
        return jsonify({'error': 'No authenticated user found for feedback'}), 401

    try:
        fb = (ResponseFeedback.query
              .filter_by(query_code=query_code)
              .order_by(ResponseFeedback.created_at.desc())
              .first())
        if fb:
            fb.feedback_type = feedback_type
            fb.remarks = remarks
        else:
            fb = ResponseFeedback(
                user_id=current_user.id,
                company_code=current_user.company_code,
                query_code=query_code,
                question=logged_query.question,
                answer=logged_query.answer or '',
                sql_query=logged_query.main_query,
                router_decision=logged_query.router_decision,
                feedback_type=feedback_type,
                remarks=remarks,
                metamind_snapshot=_resolve_router_snapshot(logged_query.router_decision, current_user.id)
            )
            db.session.add(fb)

        logged_query.feedback_type = feedback_type
        logged_query.remarks = remarks

        db.session.commit()
        return jsonify({'status': 'success', 'query': logged_query.to_dict()}), 200
    except Exception as exc:
        db.session.rollback()
        print(f"Feedback update failed: {exc}")
        return jsonify({'error': 'Failed to update feedback'}), 500


@bp.route('/feedback/<string:query_code>', methods=['DELETE'])
@jwt_required()
def delete_feedback(query_code):
    """Clear self-learning feedback from a query - removes its
    ResponseFeedback row(s) and clears the mirrored fields on QueryLog, so
    the query goes back to showing as Unrated everywhere."""
    logged_query = QueryLog.query.filter_by(query_code=query_code).first()
    if not logged_query:
        return jsonify({'error': 'Query not found'}), 404

    try:
        ResponseFeedback.query.filter_by(query_code=query_code).delete()
        logged_query.feedback_type = None
        logged_query.remarks = None
        db.session.commit()
        return jsonify({'status': 'success', 'query': logged_query.to_dict()}), 200
    except Exception as exc:
        db.session.rollback()
        print(f"Feedback delete failed: {exc}")
        return jsonify({'error': 'Failed to delete feedback'}), 500


@bp.route('/sessions', methods=['GET'])
@jwt_required()
def get_chat_sessions():
    """
    Get the current user's chat sessions, ordered chronologically. Chat
    history is personal, not a shared company resource - each user only
    ever sees their own sessions here regardless of company.
    Response: { "sessions": [{session_id, title, updated_at}] }
    """
    current_user = _resolve_feedback_user()
    if not current_user:
        return jsonify({"error": "Authentication required"}), 401
    try:
        sessions = (
            ChatSession.query
            .filter_by(user_id=current_user.id)
            .order_by(ChatSession.updated_at.desc())
            .all()
        )
        return jsonify({"sessions": [
            {"session_id": s.session_id, "title": s.title, "updated_at": s.updated_at.isoformat() if s.updated_at else None}
            for s in sessions
        ]})
    except Exception as e:
        db.session.rollback()
        print(f"Error fetching chat sessions: {e}")
        return jsonify({"error": "Failed to load chat sessions"}), 500

@bp.route('/sessions', methods=['POST'])
@jwt_required()
def create_chat_session():
    """
    Save or update a chat session's visual layout HTML string.
    Request body: { "session_id": "...", "title": "...", "chat_history": "..." }
    """
    current_user = _resolve_feedback_user()
    if not current_user:
        return jsonify({"error": "Authentication required"}), 401

    data = request.get_json() or {}
    session_id = data.get('session_id')
    title = data.get('title', 'New Chat Session')
    chat_history = data.get('chat_history', '')

    if not session_id:
        return jsonify({"error": "Session ID token required"}), 400

    try:
        session = ChatSession.query.filter_by(session_id=session_id).first()
        if session and session.user_id != current_user.id:
            return jsonify({"error": "Session not found"}), 404

        if session:
            session.title = title
            session.chat_history = chat_history
        else:
            session = ChatSession(
                session_id=session_id,
                title=title,
                chat_history=chat_history,
                company_code=current_user.company_code,
                user_id=current_user.id,
            )
            db.session.add(session)
        db.session.commit()
        return jsonify({"status": "success", "message": "Session saved persistently"})
    except Exception as e:
        db.session.rollback()
        print(f"Error saving chat history log: {e}")
        return jsonify({"error": "Failed to update persistent history trail"}), 500

@bp.route('/sessions/<string:session_id>', methods=['GET'])
@jwt_required()
def get_chat_session(session_id):
    """
    Get a specific chat session's layout logs to rebuild the workspace window.
    """
    current_user = _resolve_feedback_user()
    if not current_user:
        return jsonify({"error": "Authentication required"}), 401
    try:
        session = ChatSession.query.filter_by(session_id=session_id).first()
        if not session or session.user_id != current_user.id:
            return jsonify({"error": "Historical trail item not found"}), 404
        return jsonify({"session": session.to_dict()})
    except Exception as e:
        print(f"Error viewing single chat trace: {e}")
        return jsonify({"error": "Failed to open conversation node"}), 500

@bp.route('/sessions/<string:session_id>', methods=['DELETE'])
@jwt_required()
def delete_chat_session(session_id):
    """
    Delete a chat session permanently.
    """
    current_user = _resolve_feedback_user()
    if not current_user:
        return jsonify({"error": "Authentication required"}), 401
    try:
        session = ChatSession.query.filter_by(session_id=session_id).first()
        if not session or session.user_id != current_user.id:
            return jsonify({"error": "Session not found"}), 404

        # Files/spreadsheets attached in this chat live only as long as the
        # chat does - delete them, with all their metadata, first.
        deleted_attachments = delete_session_resources(session_id, current_user.id)
        delete_session_messages(session_id, current_user.id)

        db.session.delete(session)
        db.session.commit()

        log_event('chat_session_deleted', company_code=current_user.company_code, user_id=current_user.id,
                   details={'session_id': session_id, 'deleted_attachments': deleted_attachments})
        return jsonify({"status": "success", "message": "Session deleted from audit records"})
    except Exception as e:
        db.session.rollback()
        print(f"Error removing audit target frame: {e}")
        return jsonify({"error": "Failed to drop session tracking state"}), 500

@bp.route('/sessions/<string:session_id>/resources', methods=['GET'])
@jwt_required()
def list_chat_session_resources(session_id):
    """
    Files/spreadsheets attached in this chat (the attach (+) button), with
    their processing status - the chips shown above the chat input.
    Response: { "resources": [{kind, id, name, status, error_message, process_url}] }
    """
    current_user = get_current_user()
    if not current_user:
        return jsonify({"error": "Authentication required"}), 401
    try:
        get_owned_session(session_id, current_user)
    except SessionAccessError:
        return jsonify({"error": "Session not found"}), 404
    return jsonify({"resources": list_session_resources(session_id, current_user)})


@bp.route('/sessions/<string:session_id>/resources', methods=['POST'])
@jwt_required()
@limiter.limit("20 per minute")
def upload_chat_session_resources(session_id):
    """
    Attaches local files to this chat only (see
    app/services/session_resource_service.py). Documents (pdf/docx/txt/md)
    and spreadsheets (xlsx/xls/csv) are stored exactly like Knowledge Base
    uploads, but scoped to this user + this chat. Each returned attachment
    carries the process_url the client calls next to index it - the same
    Process endpoint Knowledge Base uploads use.
    Request: multipart/form-data with one or more 'files'
    Response: { "resources": [...] }
    """
    current_user = get_current_user()
    if not current_user:
        return jsonify({"error": "Authentication required"}), 401
    if not session_id or len(session_id) > 255:
        return jsonify({"error": "Invalid session id"}), 400
    try:
        added = add_session_resources(session_id, current_user, request.files.getlist('files'))
        return jsonify({"resources": added}), 201
    except SessionAccessError:
        return jsonify({"error": "Session not found"}), 404
    except ValueError as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        db.session.rollback()
        print(f"Error attaching files to chat {session_id}: {e}")
        return jsonify({"error": "Could not attach the file. Please try again."}), 500


@bp.route('/sessions/<string:session_id>/resources/<string:kind>/<string:resource_id>', methods=['DELETE'])
@jwt_required()
def delete_chat_session_resource(session_id, kind, resource_id):
    """Removes one attachment (kind 'file' or 'spreadsheet') from this chat."""
    current_user = get_current_user()
    if not current_user:
        return jsonify({"error": "Authentication required"}), 401
    try:
        if not delete_session_resource(session_id, current_user, kind, resource_id):
            return jsonify({"error": "Attachment not found"}), 404
        return jsonify({"status": "success"})
    except Exception as e:
        db.session.rollback()
        print(f"Error removing attachment {kind}/{resource_id} from chat {session_id}: {e}")
        return jsonify({"error": "Could not remove the attachment. Please try again."}), 500


# @bp.route('/sessions', methods=['GET'])
# @jwt_required()
# def get_chat_sessions():
#     """
#     Get all chat sessions
#     Query params: workspace_id
#     Response: { "sessions": [{id, title, last_message_at, message_count}] }
#     """
#     # TODO: Implement get chat sessions logic
#     pass

# @bp.route('/sessions', methods=['POST'])
# @jwt_required()
# def create_chat_session():
#     """
#     Create new chat session
#     Request: { "title": "Sales Analysis", "workspace_id": 1 }
#     Response: { "session": {...} }
#     """
#     # TODO: Implement create session logic
#     pass

# @bp.route('/sessions/<int:session_id>', methods=['GET'])
# @jwt_required()
# def get_chat_session(session_id):
#     """
#     Get chat session with messages
#     Response: { "session": {...}, "messages": [...] }
#     """
#     # TODO: Implement get session details
#     pass

# @bp.route('/sessions/<int:session_id>', methods=['DELETE'])
# @jwt_required()
# def delete_chat_session(session_id):
#     """
#     Delete chat session
#     Response: { "message": "Session deleted" }
#     """
#     # TODO: Implement delete session logic
#     pass

#@bp.route('/message', methods=['POST'])
#@jwt_required()
#def send_message():
#    """
#    Send message in chat
#    Request: { "session_id": 1, "message": "Show me revenue trends", "mode": "query/chat" }
#    Response: { "response": "...", "query_result": {...}, "suggestions": [...] }
#    """
    # Implement send message logic
#    pass

@bp.route('/sessions/<int:session_id>/messages', methods=['GET'])
@jwt_required()
def get_messages(session_id):
    """
    Get messages for session
    Query params: limit, offset
    Response: { "messages": [{id, role, content, timestamp, query_result}] }
    """
    # TODO: Implement get messages logic
    pass

@bp.route('/suggestions', methods=['POST'])
@jwt_required()
def get_suggestions():
    """
    Get query suggestions based on context
    Request: { "partial_query": "Show me", "database_id": 1 }
    Response: { "suggestions": ["Show me top customers", "Show me revenue trends"] }

    No AI call: suggestions come from this user's own earlier questions,
    then from the data sources they can see (database and spreadsheet
    tables, documents), and finally a few general starters - filtered by
    what has been typed so far.
    """
    current_user = get_current_user()
    if not current_user:
        return jsonify({"error": "Authentication required", "suggestions": []}), 401
    data = request.get_json(silent=True) or {}
    partial = str(data.get('partial_query') or '').strip()
    try:
        limit = max(1, min(int(data.get('limit') or 8), 20))
    except (TypeError, ValueError):
        limit = 8
    database_id = data.get('database_id')
    return jsonify({"suggestions": build_suggestions(current_user, partial, limit, database_id)})


GENERAL_STARTERS = (
    "What data sources can I ask about?",
    "Show me a summary of my data",
    "Show me the latest records",
    "How many records do we have in total?",
)


def build_suggestions(user, partial='', limit=8, database_id=None):
    from app.models.database_connection import DatabaseConnection
    from app.models.file_resource import FileResource
    from app.models.resource_mapping import ResourceMapping
    from app.models.resource_scope import visibility_filter

    candidates = []
    # 1. Questions this user asked before, newest first.
    for (question,) in (db.session.query(QueryLog.question)
                        .filter(QueryLog.user_id == user.id, QueryLog.question.isnot(None))
                        .order_by(QueryLog.id.desc()).limit(200)):
        candidates.append(question.strip())

    granted = {}
    for m in ResourceMapping.query.filter_by(user_id=user.id).all():
        granted.setdefault(m.resource_type, set()).add(m.resource_id)

    # 2. Tables of the databases and spreadsheets this user can see.
    connections = DatabaseConnection.query.filter(
        visibility_filter(DatabaseConnection, user.id, granted.get('database'))).all()
    for conn in connections:
        if database_id and str(conn.id) != str(database_id):
            continue
        tables = list((conn.schema_metadata or {}).keys())[:10] if isinstance(conn.schema_metadata, dict) else []
        for table in tables or [conn.name]:
            label = str(table).replace('_', ' ')
            candidates += [f"Show me the top 10 {label}", f"How many {label} are there?",
                           f"Show me {label} by month"]

    # 3. Documents this user can see.
    for doc in FileResource.query.filter(
            visibility_filter(FileResource, user.id, granted.get('file'))).limit(20).all():
        if doc.file_name and not doc.file_name.lower().endswith(('.csv', '.xlsx', '.xls')):
            candidates.append(f"Summarise {doc.file_name}")

    candidates += list(GENERAL_STARTERS)

    seen, out = set(), []
    needle = partial.lower()
    for text in candidates:
        key = text.lower()
        if not text or key in seen or (needle and needle not in key):
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= limit:
            return out
    # Nothing matched what was typed: complete it with the general starters.
    if needle and not out:
        for text in GENERAL_STARTERS:
            rest = text[len(partial):] if text.lower().startswith(needle) else ''
            out.append(partial + rest if rest else f"{partial} {text[0].lower()}{text[1:]}")
    return out[:limit]

@bp.route('/stream', methods=['POST'])
@jwt_required()
def stream_message():
    """
    Stream chat response (Server-Sent Events)
    Request: { "session_id": 1, "message": "..." }
    Response: SSE stream
    """
    # TODO: Implement streaming logic
    pass


def resolve_model_credentials(model_name, company_code, custom_key='', model_base_url='', user_id=None):
    """
    The saved API key and base URL for a model, from its ModelConfiguration,
    unless the request already supplied them. Returns (custom_key,
    model_base_url).

    The browser never holds a model's key (ModelConfiguration.to_dict()
    leaves it out), so the key is always looked up here, for any model id.
    A key is only taken from a configuration this user saved, or one an
    admin granted to them in Resource Mapping (resource_type 'llm') - being
    in the same company is not enough, and another company's row is never
    used. The base URL (not a secret) may still come from any row with that
    model id, as before.
    """
    if not model_name:
        return custom_key, model_base_url
    config_rows = ModelConfiguration.query.filter_by(model=model_name).all()
    if not config_rows:
        return custom_key, model_base_url

    def settings_of(row):
        return row.settings if isinstance(row.settings, dict) else {}

    own = [r for r in config_rows if user_id is not None and r.user_id == user_id]
    granted_ids = set()
    if user_id is not None:
        from app.models.resource_mapping import ResourceMapping
        granted_ids = {m.resource_id for m in ResourceMapping.query.filter_by(
            resource_type='llm', user_id=user_id).all()}
    shared = [r for r in config_rows if r.id in granted_ids]
    trusted = own + [r for r in shared if r not in own]

    if not custom_key:
        for row in trusted:
            if settings_of(row).get('custom_key'):
                custom_key = settings_of(row)['custom_key']
                break
    if not model_base_url:
        for row in trusted + [r for r in config_rows if r not in trusted]:
            if settings_of(row).get('base_url'):
                model_base_url = settings_of(row)['base_url']
                break

    return custom_key, model_base_url


llm_service = LLMService()
router_service = RouterService()

@bp.route('/message', methods=['POST'])
@jwt_required()
@limiter.limit("20 per minute")
def send_message():
    """
    Send message in chat
    Request: { "session_id": 1, "message": "What is in the document?", "mode": "chat" ,model_name": "llama3" }
    """
    data = request.get_json()
    user_query = data.get('message')
    session_id = data.get('session_id', 1) # Default to 1 if not provided
    model_name = data.get('model_name')

    stream_manager.start_new_query(session_id)

    custom_key = data.get('custom_key', '')
    model_base_url = data.get('model_base_url', '')
    system_instructions = data.get('system_instructions', '')

    if not user_query:
        return jsonify({"error": "Message is required"}), 400
    
    if not model_name:
        return jsonify({"error": "No valid LLM model selected. Please select a model from the dropdown."}), 400
    
    company_ctx = _resolve_company_context()

    custom_key, model_base_url = resolve_model_credentials(
        model_name, company_ctx['company_code'], custom_key, model_base_url,
        user_id=company_ctx.get('user_id'),
    )

    # Why this question is being asked: Q a regular chat question (default),
    # A or S when an alert or subscription is being set up. Stored on the
    # QueryLog row - see RouterService.get_smart_response.
    run_type = str(data.get('run_type') or 'Q').upper()
    if run_type not in ('Q', 'A', 'S'):
        return jsonify({"error": "run_type must be Q, A or S"}), 400

    try:
        # STEP 1: Get the answer from your RAG logic in LLMService
        # We will build 'answer_from_docs' in the next step
        #ai_response = llm_service.answer_from_docs(user_query)
        current_user = _resolve_feedback_user()
        user_id = current_user.id if current_user else 1
        company_code = current_user.company_code if current_user else None
        if current_user:
            system_instructions = current_user.effective_query_instructions(system_instructions)

        # A daily budget an admin set on this model (Resource Mapping) is
        # checked before anything is sent to the AI.
        from app.services.model_config_access_service import budget_exceeded_message
        budget_message = budget_exceeded_message(current_user.id, model_name) if current_user else None
        if budget_message:
            return jsonify({"status": "budget_exceeded", "error": budget_message,
                            "response": {"answer": budget_message, "router_decision": "BUDGET"},
                            "session_id": session_id, "suggestions": []}), 429

        # Earlier turns of this chat, read server-side and only for this
        # user - so a follow-up ("and for 2023?") is answered in context.
        chat_history = load_recent_turns(session_id, user_id) if current_user else []

        # Guardrails & Governance (Management > Guardrails & Governance)
        # wrap the answer pipeline: input checks, fact checks, PII and
        # language masking, per the company's policy.
        ai_response = run_guarded(
            router_service,
            user_query,
            channel="chat",
            user=current_user,
            session_id=session_id,
            model_name=model_name,
            custom_key=custom_key,
            system_instructions=system_instructions,
            company_code=company_code,
            user_id=user_id,
            run_type=run_type,
            chat_history=chat_history,
        )

        # The interactive visual pane (tabs, slicers, measure toggle) is
        # described from the final, already-masked table - for every track.
        attach_visual_bundle(ai_response, user_query, system_instructions)

        # Keep the full result set so the chat can show a readable slice
        # (top 5 bars / first rows) and still offer every record as Excel.
        if isinstance(ai_response, dict) and ai_response.get("table"):
            try:
                from app.services.result_export_service import save_result_export
                export = save_result_export(ai_response.get("table"), user_id, user_query)
                if export:
                    ai_response["export"] = export
            except Exception as e:
                print(f"⚠️ Could not save result export: {e}")

        if current_user:
            record_exchange(session_id, user_id, company_code, user_query, ai_response)

        # STEP 2: Return the response in the format the frontend expects
        return jsonify({
            "status": "success",
            "response": ai_response,
            "session_id": session_id,
            "query_result": {}, # Placeholder for structured data if needed
            "suggestions": []
        })

    except Exception as e:
        print(f"Error in chat route: {str(e)}")
        return jsonify({"error": contact_admin_message()}), 500
    

@bp.route('/stream_steps', methods=['GET'])
@jwt_required(locations=["query_string"])
def stream_steps():
    session_id = str(request.args.get('session_id', '1'))

    # The frontend opens this connection BEFORE sending the actual chat
    # request (it gates the POST on this stream's onopen firing), so this
    # is the true start of a new query - clearing history here, before
    # listen() below flushes whatever's currently buffered, is what stops
    # a fresh connection from immediately replaying the previous query's
    # steps. Clearing only in the /message handler (still done, as a
    # backstop for any caller that isn't this SSE flow) was always too
    # late: that runs only after this connection already flushed the old
    # history into the new listener's queue.
    stream_manager.start_new_query(session_id)

    def generate():
        q = stream_manager.listen(session_id)
        try:
            # Send a byte immediately so the browser's EventSource fires
            # `onopen` right away, instead of waiting on the first real step
            # (or up to 5s for a heartbeat). The frontend gates sending the
            # chat request on this connection actually being open, so any
            # delay here directly delays - and can bunch up - live steps.
            yield f"data: {json.dumps({'connected': True})}\n\n"

            while True:
                try:
                    payload = q.get(timeout=5)
                    
                    # FIX: Always yield the payload to the browser FIRST
                    yield f"data: {json.dumps(payload)}\n\n"
                    
                    # Now it is safe to break; the browser already has the data
                    if payload.get("step") == "DONE":
                        break 
                except queue.Empty:
                    yield f"data: {json.dumps({'heartbeat': True})}\n\n"
        finally:
            stream_manager.stop_listening(session_id, q)
            print(f"DEBUG: Streaming session {session_id} closed.")
            
    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no'
        }
    )


    
 
    