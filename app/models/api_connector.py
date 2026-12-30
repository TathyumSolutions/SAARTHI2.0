"""
API Connector Model - a registered external REST API tool
(API Integrations page). Replaces the old raw-SQL `registered_tools`
table that lived in a separate saarthi_api_db with no tenant tagging.
"""
from app import db
from app.models.resource_scope import ResourceScopeMixin
from datetime import datetime

# Individual accounts all carry this stand-in company code; it is not a
# real company, so their APIs are owned by the person who created them.
NO_COMPANY_CODES = ('', 'default_company')


def owner_key_of(company_code, user_id):
    """Who owns an API: the creator's company, or - for an individual
    account with no real company - the creator alone. API names are unique
    per owner, so two companies may both have a 'rates_api'."""
    code = str(company_code or '').strip()
    return code if code not in NO_COMPANY_CODES else f'user:{user_id}'


class ApiConnector(ResourceScopeMixin, db.Model):
    __bind_key__ = 'resources'
    __tablename__ = 'api_connectors'

    id = db.Column(db.Integer, primary_key=True)
    integration_name = db.Column(db.String(100), nullable=False, index=True)
    base_url = db.Column(db.Text, nullable=False)
    endpoint = db.Column(db.Text, nullable=False)
    method = db.Column(db.String(10), nullable=False, default='GET')
    auth_type = db.Column(db.String(50), nullable=False, default='No Auth')
    api_token = db.Column(db.Text)
    api_description = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), default='Active')

    # AI-visible summary of what metamind actually feeds the router for
    # this tool (redacted description) - see automated_metamind.py's
    # introspect_api_db(). Kept separate from api_description so it always
    # reflects exactly what the router sees, redaction included.
    metamind_summary = db.Column(db.Text, nullable=True)

    company_code = db.Column(db.String(50), nullable=True, index=True)
    created_by_user_id = db.Column(db.Integer, nullable=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self, include_token=False):
        data = {
            'id': self.id,
            'integration_name': self.integration_name,
            'base_url': self.base_url,
            'endpoint': self.endpoint,
            'method': self.method,
            'auth_type': self.auth_type,
            'api_description': self.api_description,
            'status': self.status,
            'metamind_summary': self.metamind_summary,
            'company_code': self.company_code,
            'created_by_user_id': self.created_by_user_id,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }
        data['api_token'] = self.api_token if include_token else ('********' if self.api_token else None)
        return data


# The SQL form of owner_key_of(): one name per company (or per individual
# account). Existing databases get this index, in place of the old
# server-wide unique name, from db_bootstrap.scope_api_names_per_company().
OWNER_KEY_SQL = ("COALESCE(NULLIF(NULLIF(company_code, ''), 'default_company'), "
                 "'user:' || CAST(created_by_user_id AS VARCHAR(20)))")
OWNER_NAME_INDEX = 'uq_api_connectors_owner_name'
db.Index(OWNER_NAME_INDEX, db.text(OWNER_KEY_SQL), ApiConnector.integration_name, unique=True)

