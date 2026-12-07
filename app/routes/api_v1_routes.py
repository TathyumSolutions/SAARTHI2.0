from flask import Blueprint, request, jsonify
from app.services.router_service import RouterService
from app.services.guardrails.pipeline import run_guarded
from app.services.visual_bundle import attach_visual_bundle
from flask_jwt_extended import jwt_required
from app import limiter
from app.utils.auth_helpers import get_current_user
from app.services.model_selection_service import get_user_main_model

bp = Blueprint('api_v1', __name__, url_prefix='/api/v1')
router_service = RouterService()

@bp.route('/chat', methods=['POST'])
@jwt_required()
@limiter.limit("20 per minute")
def chat():
    """Chat endpoint
    ---
    summary: Chat query endpoint
    description: Handle a chat query and return LLM results, optional SQL, table data, chart metadata, insights, and reasoning steps.
    tags:
      - Chat
    consumes:
      - application/json
    produces:
      - application/json
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required:
            - query
          properties:
            query:
              type: string
              description: Natural language question or prompt to send to the router service.
            model:
              type: string
              description: Optional model to use for the response. Defaults to the main model selected in Settings > Model Selection.
              example: api://gpt-4o
            session_id:
              type: string
              description: Optional session ID for conversation context.
              example: external-123
            chat_history:
              type: array
              description: Optional prior chat messages for context.
              items:
                type: object
            system_instructions:
              type: string
              description: Optional custom persona/formatting instructions to apply to this response.
        examples:
          application/json:
            query: "Show revenue by region for last quarter."
            model: "ollama://llama2:7b"
            session_id: "external-123"
            chat_history:
              - role: "user"
                content: "What's revenue?"
    responses:
      200:
        description: Successful chat response
        schema:
          type: object
          properties:
            answer:
              type: string
            sql:
              type: string
            table:
              type: array
              items:
                type: object
            chart:
              type: object
            insights:
              type: array
              items:
                type: string
            steps:
              type: array
              items:
                type: string
        examples:
          application/json:
            answer: "Here is the result..."
            sql: "SELECT ..."
            table: []
            chart: {}
            insights: []
            steps: []
      400:
        description: Validation error when query is missing
        schema:
          type: object
          properties:
            error:
              type: string
        examples:
          application/json:
            error: "query is required"
      500:
        description: Internal server error
        schema:
          type: object
          properties:
            error:
              type: string
        examples:
          application/json:
            error: "An internal error occurred while processing the chat query."
    """
    data = request.get_json(silent=True) or {}
    query = data.get('query')
    if not query:
        return jsonify({"error": "query is required"}), 400

    session_id = data.get('session_id', 1)
    chat_history = data.get('chat_history')
    system_instructions = data.get('system_instructions', '')

    current_user = get_current_user()
    user_id = current_user.id if current_user else 1
    if current_user:
        system_instructions = current_user.effective_query_instructions(system_instructions)

    # No model in the request -> the one selected in Settings > Model
    # Selection, not a hard-coded local Llama.
    model = data.get('model') or get_user_main_model(user_id)
    if not model:
        return jsonify({"error": "No model given and none is selected in Settings > Model Selection."}), 400
    # The saved key for a configured api:// model, as the chat route does.
    from app.routes.chat_routes import resolve_model_credentials
    custom_key, _ = resolve_model_credentials(
        model, (current_user.company_code if current_user else None) or 'default_company'
    )

    try:
        response = run_guarded(
            router_service,
            query,
            channel="api",
            user=current_user,
            model_name=model,
            session_id=session_id,
            custom_key=custom_key,
            chat_history=chat_history,
            system_instructions=system_instructions,
            company_code=current_user.company_code if current_user else None,
            user_id=user_id,
        )

        # chart.bundle describes an interactive view of `table` - see
        # API_DOCUMENTATION.md ("Visual bundle").
        attach_visual_bundle(response, query, system_instructions)

        return jsonify({
            "answer": response.get("answer"),
            "sql": response.get("sql"),
            "table": response.get("table", []),
            "chart": response.get("chart", {}),
            "insights": response.get("insights", []),
            "steps": response.get("steps", []),
            "guardrails": response.get("guardrails"),
        })
    except Exception as e:
        print(f"Error in /api/v1/chat: {e}")
        return jsonify({
            "error": "An internal error occurred while processing the chat query."
        }), 500
