"""
Saarthi Gateway REST API (/api/v1/*) - Saarthi as a service for outside
systems. Authenticate with a Gateway API key (Settings > Saarthi Gateway)
sent as `Authorization: Bearer sg_...`; the app's own login token is also
accepted. Every endpoint is a thin wrapper over
app/services/gateway/service.py, which the MCP server shares.

The docstrings are the OpenAPI reference shown in Settings > Saarthi
Gateway > REST API (served from /apispec_1.json by flasgger).
"""
from flask import Blueprint, jsonify, request, send_file

from app import limiter
from app.services.gateway import service as gateway
from app.utils.gateway_auth import (
    GATEWAY_RATE_LIMIT, current_principal, gateway_auth_required, gateway_rate_key,
)

bp = Blueprint('api_v1', __name__, url_prefix='/api/v1')

_XLSX_MIMETYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


@bp.errorhandler(gateway.GatewayError)
def _gateway_error(e):
    return jsonify({"error": e.message}), e.status


@bp.route('/chat', methods=['POST'])
@limiter.limit("20 per minute", key_func=gateway_rate_key)
@gateway_auth_required
def chat():
    """Ask a question
    ---
    summary: Ask a natural-language question over your data sources
    description: Answers a question with the same router, guardrails and model selection as the Saarthi app. Returns the answer, optional SQL, table data, chart metadata, insights and reasoning steps. When the answer has two or more rows, result_id can be passed to the results endpoints for every row or an Excel download. Requires the 'query' scope.
    tags:
      - Chat
    security:
      - Bearer: []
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
              description: Natural language question (at most 4000 characters).
            model:
              type: string
              description: Optional model to use. Defaults to the main model selected in Settings > Model Selection.
              example: api://gpt-4o
            session_id:
              type: string
              description: Optional session ID; send the one a previous answer returned to continue that conversation.
              example: external-123
            chat_history:
              type: array
              description: "Optional prior messages, each with role (user or assistant) and content. When left out and session_id is sent, that session's stored turns are used."
              items:
                type: object
            system_instructions:
              type: string
              description: Optional extra instructions for this answer, added to your Settings > Query Instructions.
        examples:
          application/json:
            query: "Show revenue by region for last quarter."
            session_id: "external-123"
    responses:
      200:
        description: The answer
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
            query_code:
              type: string
              description: The Query Logs entry for this question.
            session_id:
              type: string
            model:
              type: string
            result_id:
              type: string
              description: Id of the saved full result (null when fewer than 2 rows). Kept for 7 days.
            result_row_count:
              type: integer
      400:
        description: Validation error, e.g. query is missing
      401:
        description: Missing, invalid, revoked or expired API key
      403:
        description: The API key lacks the 'query' scope
      429:
        description: Rate limit exceeded
    """
    data = request.get_json(silent=True) or {}
    try:
        result = gateway.ask_question(
            current_principal(),
            data.get('query'),
            channel=gateway.CHANNEL_API,
            model=data.get('model'),
            session_id=data.get('session_id'),
            chat_history=data.get('chat_history'),
            system_instructions=data.get('system_instructions') or '',
        )
    except gateway.GatewayError:
        raise
    except Exception as e:
        print(f"Error in /api/v1/chat: {e}")
        return jsonify({"error": "An internal error occurred while processing the chat query."}), 500
    return jsonify(result)


@bp.route('/datasources', methods=['GET'])
@limiter.limit(GATEWAY_RATE_LIMIT, key_func=gateway_rate_key)
@gateway_auth_required
def list_datasources():
    """List data sources
    ---
    summary: List the data sources you can query
    description: Databases, spreadsheets, files, REST API integrations and MCP servers visible to the key's owner (their own plus any shared with them). Requires the 'read' scope.
    tags:
      - Data Sources
    security:
      - Bearer: []
    parameters:
      - in: query
        name: type
        type: string
        enum: [database, file, api, mcp]
        required: false
        description: Only this type of data source.
    responses:
      200:
        description: The data sources
        schema:
          type: object
          properties:
            datasources:
              type: array
              items:
                type: object
            count:
              type: integer
    """
    items = gateway.list_data_sources(current_principal(), request.args.get('type'))
    return jsonify({"datasources": items, "count": len(items)})


@bp.route('/datasources/<string:datasource_type>/<int:datasource_id>', methods=['GET'])
@limiter.limit(GATEWAY_RATE_LIMIT, key_func=gateway_rate_key)
@gateway_auth_required
def describe_datasource(datasource_type, datasource_id):
    """Describe a data source
    ---
    summary: What Saarthi knows about one data source
    description: Its tables and columns, documents, or tools - the same metadata the AI router uses to answer questions. Requires the 'read' scope.
    tags:
      - Data Sources
    security:
      - Bearer: []
    parameters:
      - in: path
        name: datasource_type
        type: string
        enum: [database, file, api, mcp]
        required: true
      - in: path
        name: datasource_id
        type: integer
        required: true
    responses:
      200:
        description: The data source's metadata summary
      404:
        description: Not found, or not visible to the key's owner
    """
    return jsonify(gateway.describe_data_source(current_principal(), datasource_type, datasource_id))


@bp.route('/results/<string:result_id>/rows', methods=['GET'])
@limiter.limit(GATEWAY_RATE_LIMIT, key_func=gateway_rate_key)
@gateway_auth_required
def result_rows(result_id):
    """Result rows
    ---
    summary: Every row behind an answer, a page at a time
    description: Pass the result_id an answer returned. Requires the 'read' scope.
    tags:
      - Results
    security:
      - Bearer: []
    parameters:
      - in: path
        name: result_id
        type: string
        required: true
      - in: query
        name: offset
        type: integer
        default: 0
      - in: query
        name: limit
        type: integer
        default: 200
        description: At most 1000.
    responses:
      200:
        description: "{columns, rows, offset, limit, row_count, has_more}"
      404:
        description: Expired (after 7 days) or not the caller's
    """
    return jsonify(gateway.get_result_rows(
        current_principal(), result_id,
        offset=request.args.get('offset', 0), limit=request.args.get('limit', 200),
    ))


@bp.route('/results/<string:result_id>/export', methods=['GET'])
@limiter.limit(GATEWAY_RATE_LIMIT, key_func=gateway_rate_key)
@gateway_auth_required
def result_export(result_id):
    """Export a result
    ---
    summary: Download every row behind an answer as Excel
    description: Requires the 'export' scope.
    tags:
      - Results
    security:
      - Bearer: []
    produces:
      - application/vnd.openxmlformats-officedocument.spreadsheetml.sheet
    parameters:
      - in: path
        name: result_id
        type: string
        required: true
    responses:
      200:
        description: .xlsx file
      404:
        description: Expired (after 7 days) or not the caller's
    """
    workbook, filename = gateway.export_result(current_principal(), result_id)
    return send_file(workbook, mimetype=_XLSX_MIMETYPE, as_attachment=True, download_name=filename)
