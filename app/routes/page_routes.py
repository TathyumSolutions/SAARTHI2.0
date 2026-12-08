"""
Main HTML Pages Routes
Serves the frontend HTML pages with navigation
"""
from flask import Blueprint, redirect, render_template

bp = Blueprint('pages', __name__)

# {{ asset_url('js/...') }} - cache-busted static URLs, for every template.
from app.utils.static_assets import asset_url_context  # noqa: E402
bp.app_context_processor(asset_url_context)

# Home/Dashboard

@bp.route('/')
def show_login_page():
    """
    When opening http://localhost:5000/, this forces the 
    login page to be the very first gatekeeper screen.
    """
    return render_template('saarthi_login.html')
@bp.route('/index')
def index():
    """Main dashboard page"""
    return render_template('index.html')


@bp.route('/settings')
def settings_page():
    """Settings page"""
    return render_template('settings.html')

@bp.route('/verify-email')
def verify_email_page():
    """Landing page for the signup verification email link"""
    return render_template('verify_email.html')

@bp.route('/api_mode')
def api_mode():
    """Old API Mode page: using Saarthi as a service now lives under
    Settings > Saarthi Gateway."""
    return redirect('/settings#gateway')

@bp.route('/gateway/docs')
def gateway_docs():
    """Saarthi Gateway REST API reference (OpenAPI, rendered by RapiDoc)."""
    return render_template('gateway_docs.html')

# Data Sources - Directory of all data sources visible to the current user
@bp.route('/data_sources')
def data_sources_page():
    """All Data Sources directory: databases, files, and API connectors the current user can see."""
    return render_template('data_sources.html')

# Query Logs - Every question that reached a data source, independent page (no longer a tab)
@bp.route('/query_logs')
def query_logs_page():
    """Query log directory: every logged chat query with its strategy, sources, and feedback."""
    return render_template('query_logs.html')

# Alerts & Subscriptions - Reports list (manage, run history) and the
# Management create/edit screen
@bp.route('/alerts')
def alerts_page():
    """Every alert and subscription the user can manage, with recent runs."""
    return render_template('alerts_manage.html')


@bp.route('/alerts/new')
def alerts_create_page():
    """Create (or, with ?id=, edit) an alert or subscription."""
    return render_template('alerts_create.html')

# LLM Calls - Every individual LLM invocation across the app, with token counts and cost
@bp.route('/llm_calls')
def llm_calls_page():
    """LLM call log: every LLM invocation with tokens/cost, grouped by purpose."""
    return render_template('llm_calls.html')

# Data Sources - Unstructured Data
@bp.route('/unstructured_data')
def unstructured_data():
    print( "Rendering unstructured_data.html" )
    """Main unstructured data upload page"""
    from app.services.ingestion.file_types import FILE_TYPE_EXTENSIONS
    return render_template('unstructured_data.html', file_type_extensions=FILE_TYPE_EXTENSIONS)

# Legacy routes (can be removed if not needed)
@bp.route('/unstructured-data/documents')
def documents():
    return render_template('unstructured/documents.html')

@bp.route('/unstructured-data/images')
def images():
    return render_template('unstructured/images.html')

@bp.route('/unstructured-data/videos')
def videos():
    return render_template('unstructured/videos.html')

@bp.route('/unstructured-data/audio')
def audio():
    return render_template('unstructured/audio.html')

@bp.route('/unstructured-data/email-archives')
def email_archives():
    return render_template('unstructured/email_archives.html')

# Data Sources - Database Connectors
@bp.route('/database/oracle')
def oracle():
    return render_template('databases/oracle.html')

@bp.route('/database/sap-hana')
def sap_hana():
    return render_template('databases/sap_hana.html')

@bp.route('/database/sap-erp')
def sap_erp():
    return render_template('databases/sap_erp.html')

@bp.route('/database/salesforce')
def salesforce():
    return render_template('databases/salesforce.html')

@bp.route('/database/microsoft-dynamics')
def microsoft_dynamics():
    return render_template('databases/microsoft_dynamics.html')

@bp.route('/database/postgresql')
def postgresql():
    return render_template('databases/postgresql.html')

@bp.route('/database/mysql')
def mysql():
    return render_template('databases/mysql.html')

@bp.route('/database/mongodb')
def mongodb():
    return render_template('databases/mongodb.html')

@bp.route('/database/snowflake')
def snowflake():
    return render_template('databases/snowflake.html')

@bp.route('/database/bigquery')
def bigquery():
    return render_template('databases/bigquery.html')

@bp.route('/database/redis')
def redis():
    return render_template('databases/redis.html')

@bp.route('/database/amazon-rds')
def amazon_rds():
    return render_template('databases/amazon_rds.html')

@bp.route('/database/azure-sql')
def azure_sql():
    return render_template('databases/azure_sql.html')

@bp.route('/database/teradata')
def teradata():
    return render_template('databases/teradata.html')

@bp.route('/database/cassandra')
def cassandra():
    return render_template('databases/cassandra.html')



# Database Connections Management
@bp.route('/database_connections')
def database_connections():
    """Database connections management page"""
    return render_template('database_connections.html')


# Spreadsheet (Excel/CSV) Data Sources - a distinct 4th data source category,
# backed by the same DatabaseConnection(type='Excel') rows and /api/databases/excel
# endpoint as before, just no longer mixed into the generic Database Connections page.
@bp.route('/spreadsheets')
def spreadsheets_page():
    """Spreadsheet (Excel/CSV) data sources management page"""
    return render_template('spreadsheets.html')


@bp.route('/build_warehouse')
def build_warehouse_page():
    """Build Warehouse page"""
    return render_template('build_warehouse.html')


@bp.route('/warehouse/mapping')
def warehouse_mapping_page():
    """Column mapping/transformation editor for one warehouse table - opened
    from the Build Warehouse page as its own page/tab (?table=...&target_connection_id=...)."""
    return render_template('warehouse_mapping.html')


@bp.route('/model_selection')
def model_selection_page():
    """Model Selection page"""
    return render_template('model_selection.html')

#API integration
@bp.route('/api_connectors/rest_apis')
def rest_apis_page():
    print("Rendering rest_apis fields")
    return render_template('api_connectors/rest_apis.html')

# AI Models
@bp.route('/models/claude-sonnet')
def claude_sonnet():
    return render_template('models/claude_sonnet.html')

@bp.route('/models/gpt4-turbo')
def gpt4_turbo():
    return render_template('models/gpt4_turbo.html')

@bp.route('/models/llama')
def llama():
    return render_template('models/llama.html')

@bp.route('/models/gemini-pro')
def gemini_pro():
    return render_template('models/gemini_pro.html')

@bp.route('/models/mixtral')
def mixtral():
    return render_template('models/mixtral.html')

@bp.route('/models/configure-new')
def configure_new_model():
    return render_template('models/configure_new.html')

# Active Connections
@bp.route('/connections/sap-hana-prod')
def sap_hana_prod():
    return render_template('connections/sap_hana_prod.html')

@bp.route('/connections/oracle-erp')
def oracle_erp():
    return render_template('connections/oracle_erp.html')

@bp.route('/connections/salesforce-crm')
def salesforce_crm():
    return render_template('connections/salesforce_crm.html')

@bp.route('/connections/postgresql-main')
def postgresql_main():
    return render_template('connections/postgresql_main.html')

@bp.route('/connections/mongodb-analytics')
def mongodb_analytics():
    return render_template('connections/mongodb_analytics.html')

@bp.route('/connections/configure-new')
def configure_new_connection():
    return render_template('connections/configure_new.html')

# Management
@bp.route('/management/role-management')
def role_management():
    return render_template('management/role_management.html')

@bp.route('/management/user-groups')
def user_groups():
    return render_template('management/user_groups.html')

@bp.route('/management/permissions')
def permissions():
    return render_template('management/permissions.html')

@bp.route('/management/audit-logs')
def audit_logs():
    return render_template('management/audit_logs.html')

@bp.route('/management/system-logs')
def system_logs():
    return render_template('management/system_logs.html')

@bp.route('/management/power-automate')
def power_automate():
    return render_template('management/power_automate.html')

@bp.route('/management/pending-approvals')
def pending_approvals_page():
    """Company admin screen to approve/reject employees requesting to join with their company_code"""
    return render_template('management/pending_approvals.html')

@bp.route('/platform/companies')
def platform_companies_page():
    """Superadmin-only screen to provision new companies"""
    return render_template('management/platform_companies.html')

@bp.route('/management/rpa-workflows')
def rpa_workflows():
    return render_template('management/rpa_workflows.html')


@bp.route('/resource_mapping')
def resource_mapping_page():
    return render_template('resource_mapping.html')

@bp.route('/management/guardrails')
def guardrails_page():
    """Admin screen for Guardrails & Governance: hallucination control,
    PII protection, language safety, prompt safety and the cloud guardrail
    providers (AWS / Azure / GCP) that can run those checks - see
    app/routes/guardrail_routes.py."""
    return render_template('management/guardrails.html')

@bp.route('/llm_mapping')
def llm_mapping_page():
    """Admin screen to allocate a company's Model Configurations (Configure
    New Model, under AI & Models) to specific employees, with an optional
    daily budget - the LLM-only counterpart of Resource Mapping, built on
    the same /api/resource-mapping endpoints filtered to resource_type='llm'."""
    return render_template('llm_mapping.html')

# API Connectors
@bp.route('/api-connectors/rest-apis')
def rest_apis():
    return render_template('api_connectors/rest_apis.html')

@bp.route('/api-connectors/graphql')
def graphql():
    return render_template('api_connectors/graphql.html')

@bp.route('/api-connectors/webhooks')
def webhooks():
    return render_template('api_connectors/webhooks.html')

@bp.route('/api-connectors/zapier')
def zapier():
    return render_template('api_connectors/zapier.html')

@bp.route('/api-connectors/custom-workflows')
def custom_workflows():
    return render_template('api_connectors/custom_workflows.html')
