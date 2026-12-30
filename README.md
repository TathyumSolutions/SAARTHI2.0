# Saarthi Enterprise API

Enterprise Data Intelligence Platform - Flask API Backend

## 🚀 Overview

Saarthi is an enterprise-grade data intelligence platform that enables natural language querying across multiple data sources using AI/LLM technology. This Flask API provides the backend infrastructure for the platform.

sudo apt-get update && sudo apt-get install -y postgresql postgresql-contrib && sudo service postgresql start && sudo -u postgres psql -c "CREATE DATABASE myflaskdb;" && sudo -u postgres psql -c "CREATE USER myflaskuser WITH PASSWORD 'mypassword123';" && sudo -u postgres psql -c "GRANT ALL PRIVILEGES ON DATABASE myflaskdb TO myflaskuser;" && sudo -u postgres psql -c "ALTER DATABASE myflaskdb OWNER TO myflaskuser;" && sudo sed -i 's/local   all             all                                     peer/local   all             all                                     md5/' /etc/postgresql/*/main/pg_hba.conf && sudo service postgresql restart && pip install psycopg2-binary flask && echo "PostgreSQL setup complete!"

## 📁 Project Structure

```
saarthi_enterprise_api/
├── app/
│   ├── __init__.py                 # Flask app factory
│   ├── api/
│   │   ├── __init__.py
│   │   └── routes/ 
            ├── api_routes.py       # API routes       # API route modules
│   │       ├── auth_routes.py      # Authentication endpoints
│   │       ├── workspace_routes.py # Workspace management
│   │       ├── llm_routes.py       # LLM provider management
│   │       ├── database_routes.py  # Database connections
│   │       ├── query_routes.py     # Query execution
│   │       ├── datasource_routes.py # Data source management
│   │       ├── analytics_routes.py  # Analytics & insights
│   │       ├── chat_routes.py      # Conversational interface
│   │       ├── history_routes.py   # Activity & audit logs
│   │       ├── export_routes.py    # Data export
│   │       ├── model_config_routes.py # Model configuration
│   │       └── user_routes.py      # User management
│   ├── models/                     # Database models
│   │   ├── user.py
│   │   ├── workspace.py
│   │   ├── database_connection.py
│   │   ├── datasource.py
│   │   ├── query.py
│   │   ├── chat.py
│   │   ├── analytics.py
│   │   ├── model_config.py
│   │   └── audit.py
│   ├── services/                   # Business logic
│   │   ├── llm_service.py #rag code
│   │   ├── database_service.py
│   │   └── export_service.py
│   │   ├──api_db_init_.py
|   |   ├── stream_manager.py #chain  of thoughts
│   │   ├──api_services.py #api code
│   │   ├──router_service.py #routing to the specific datasource code
|   |   └── databridge_services.py#sql agents
|   |        ├──__init__.py
|   |        ├──agent_nodes.py
|   |        ├──agent_routes.py
|   |        ├──agent_state.py
|   |        ├──agent_tools.py
|   |        ├──langgraph_agent.py
|   |        ├── metamind.py
|   |        ├──sap_schema_with_sap_comments.json
|   |        └── agents
|   |             ├──__init__.py
|   |             ├──data_insight_generator_agent.py
|   |             ├──data_visualizer_agent.py
|   |             ├──error_diagnosis_agent.py
|   |             ├──query_formatter_agent.py
|   |             ├──query_sense_agent.py
|   |             ├──query_simplifier_agent.py
|   |             ├──query_validator_agent.py
|   |             ├──sql_generator_agent.py
|   |
|   |          
│   ├── utils/                      # Utilities
│   │   ├── decorators.py
│   │   ├── validators.py
│   │   └── helpers.py
│   ├── static/                     # Static files
│   └── templates/                  # HTML templates
│       └── index.html              # Main application UI
├── config/
│   └── config.py                   # Configuration settings
├── tests/                          # Test suite
├── requirements.txt                # Python dependencies
├── .env.example                    # Environment variables template
├── run.py                          # Application entry point
└── README.md                       # This file
```

## 🔧 Installation

### Prerequisites
- Python 3.9+
- PostgreSQL 13+
- Redis (for caching)
- MongoDB (optional, for document storage)
- Docker Desktop** (Required to run the core database and AI stack)

### Setup Steps

1. **Clone the repository**
```bash
git clone <repository-url>
cd saarthi_enterprise_api
```

2. **Create virtual environment**
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

3. **Install dependencies**
```bash
pip install -r requirements.txt
```

4. **Configure environment**
```bash
cp .env.example .env
# Edit .env with your configuration
```

5. **Initialize database**
```bash
flask db init
flask db migrate
flask db upgrade
```

6. **Run the application**
```bash
python run.py
```

The API will be available at `http://localhost:5000`

## 📚 API Documentation

### Base URL
```
http://localhost:5000/api
```

### Authentication
All protected endpoints require a JWT token in the Authorization header:
```
Authorization: Bearer <your-jwt-token>
```

### Key Endpoints

#### Authentication
- `POST /api/auth/login` - User login
- `POST /api/auth/register` - User registration
- `POST /api/auth/logout` - User logout
- `GET /api/auth/profile` - Get user profile

#### Workspaces
- `GET /api/workspaces` - List all workspaces
- `POST /api/workspaces` - Create new workspace
- `GET /api/workspaces/{id}` - Get workspace details
- `PUT /api/workspaces/{id}` - Update workspace
- `DELETE /api/workspaces/{id}` - Delete workspace

#### LLM Management
- `GET /api/llm/providers` - Get available LLM providers
- `GET /api/llm/models` - Get available models
- `POST /api/llm/models/active` - Set active model
- `GET /api/llm/config` - Get LLM configuration
- `POST /api/llm/test` - Test LLM connection

#### Database Connections
- `GET /api/databases` - List database connections
- `POST /api/databases` - Create new connection
- `POST /api/databases/{id}/test` - Test connection
- `GET /api/databases/{id}/schema` - Get database schema
- `GET /api/databases/{id}/tables` - List tables

#### Query Execution
- `POST /api/queries/execute` - Execute natural language query
- `POST /api/queries/sql` - Execute raw SQL
- `POST /api/queries/translate` - Translate NL to SQL
- `GET /api/queries/history` - Get query history
- `POST /api/queries/saved` - Save query

#### Chat Interface
- `GET /api/chat/sessions` - List chat sessions
- `POST /api/chat/sessions` - Create chat session
- `POST /api/chat/message` - Send message
- `POST /api/chat/stream` - Stream response (SSE)

#### Analytics
- `GET /api/analytics/dashboard` - Get dashboard data
- `POST /api/analytics/insights` - Generate AI insights
- `POST /api/analytics/charts` - Create visualization
- `POST /api/analytics/reports` - Generate report

#### Export
- `POST /api/export/csv` - Export to CSV
- `POST /api/export/excel` - Export to Excel
- `POST /api/export/pdf` - Export to PDF
- `POST /api/export/schedule` - Schedule recurring export

## 🔐 Security

### Authentication
- JWT-based authentication
- Token expiration: 1 hour (configurable)
- Refresh token support

### Authorization
- Role-based access control (RBAC)
- Roles: Admin, Editor, Viewer, Analyst
- Workspace-level permissions

### Data Protection
- Database credentials encrypted at rest
- API keys stored securely
- SQL injection prevention
- Input validation and sanitization

## 🌐 Environment Variables

Key environment variables (see `.env.example`):

```env
# Flask
SECRET_KEY=your-secret-key
FLASK_ENV=development

# Database (base connection - the app derives its 3 logical databases,
# saarthi_core_db/saarthi_resources_db/saarthi_workspace_db, from this)
DATABASE_URL=postgresql://user:pass@localhost/postgres

# JWT
JWT_SECRET_KEY=your-jwt-secret

# LLM Providers
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4o             # main GPT model
OPENAI_MINI_MODEL=gpt-4o-mini   # small/fast GPT model
OPENAI_REASONING_EFFORT=        # "none" for GPT-6 style reasoning models
ANTHROPIC_API_KEY=sk-ant-...
AZURE_OPENAI_KEY=...
```

## 🧪 Testing

All test cases and their results are in **`docs/Saarthi_Feature_Test_Coverage.xlsx`**
(sheets **README** and **Test Cases**). Each row names one test, the code it
checks, and a **Status**: `P` passed, `F` failed, `C` cannot test (Details says why).

### Final steps

**1. Get the latest code**

```bash
git pull origin claude/intelligent-babbage-dzo8rx
```

**2. (Optional) AI tests:** add your key to `.env`. Without it, AI rows stay `C`.

```bash
OPENAI_API_KEY=sk-...
```

**3. Run every test.** Either in Docker (nothing else to install; PostgreSQL, Redis, Qdrant and the browser are included):

```bash
docker compose build tests
```
```bash
docker compose run --rm tests
```

Or on your PC (needs Python 3.13, PostgreSQL, and Qdrant for the document tests):

```bash
pip install -r requirements.txt -r tests/e2e/requirements.txt
```
```bash
python -m playwright install chromium
```
```bash
python -m pytest tests --junitxml=test-results.xml
```

**4. Write the results into the Excel** (close the workbook first). In Docker, start the command with `docker compose run --rm tests`.

```bash
python scripts/coverage_workbook/record_results.py --junit test-results.xml --keep-screenshots docs/test_screenshots
```

**5. Read the results:** open the Excel. The README sheet has the counts. On Test Cases, filter **Status = F**:
- **Details** gives the error; browser rows link their screenshot.
- **Test** is the test to open (`file::test_name`).
- **Code tested** lists the app functions involved.

**6. Next cycles: run only some cases.** On Test Cases, set **Run in this cycle** to `Y` on the rows you want, save, close, then run:

```bash
python scripts/coverage_workbook/run_cycle.py
```

Or pick by feature without opening Excel:

```bash
python scripts/coverage_workbook/run_cycle.py --select F07,F12
```

**7. One test file or one test**

```bash
python -m pytest tests/test_warehouse.py
```
```bash
python -m pytest "tests/test_warehouse.py::test_execution_is_safe"
```

More detail:
- `scripts/coverage_workbook/README.md`: the workbook columns and options.
- `tests/README_DOCKER.md`: running in Docker.
- `tests/eval/README.md`: the question-bank (AI answer) runs.
- `docs/TESTING_NOTES.md`: the features list and the bugs found.

## 📊 Database Schema

### Main Tables
- `users` - User accounts
- `workspaces` - Workspace organization
- `database_connections` - Database configurations
- `datasources` - External data sources
- `queries` - Query execution history
- `saved_queries` - Reusable queries
- `chat_sessions` - Chat conversations
- `chat_messages` - Individual messages
- `charts` - Visualization configurations
- `reports` - Analytics reports
- `model_configurations` - LLM settings
- `audit_logs` - Compliance tracking
- `activities` - User activity tracking

## 🚢 Deployment

The easiest way to spin up the entire Saarthi platform infrastructure (Flask web server, PostgreSQL, MongoDB, Redis, Qdrant, and Ollama) is using Docker Compose.

1. **Build and Launch the Containers**
   Make sure Docker Desktop is running on your machine, then run:
   ```bash
   docker-compose build --no-cache
   docker-compose up -d
    
   docker exec -it saarthi20-db-1 psql -U saarthi -d postgres -c "CREATE DATABASE databrige_db;"
   🔑 **Note for Testing:**
   To test and save the new database "databridge_db" in the UI, please find the credentials in the `metamind.py` file located at:
  `app/services/databridge_services/metamind.py`
   

2. **🧠 Local LLM Models (Ollama)**
   The `ollama-init` service pulls and warms local models automatically as
   part of `docker-compose up` - no manual `ollama pull` needed. By default
   it only pulls one small model (`llama2:7b`) so a fresh setup stays fast
   and light on disk.

   To pull additional/different local models instead, set `OLLAMA_MODELS`
   in your `.env` file (space-separated tags), e.g.:
   ```env
   OLLAMA_MODELS=llama2:7b mistral:7b codellama:7b
   ```
   Then re-run `docker-compose up -d` - `ollama-init` will pull and warm
   exactly that list.

### Docker
```bash
docker build -t saarthi-api .
docker run -p 5000:5000 saarthi-api
```

### Production Checklist
- [ ] Set `FLASK_ENV=production`
- [ ] Use strong `SECRET_KEY` and `JWT_SECRET_KEY`
- [ ] Configure production database
- [ ] Set up Redis for caching
- [ ] Enable HTTPS
- [ ] Configure CORS properly
- [ ] Set up monitoring and logging
- [ ] Configure rate limiting
- [ ] Set up backup strategy

## 📝 Development

### Code Style
- Follow PEP 8 guidelines
- Use type hints where appropriate
- Write docstrings for functions
- Keep functions small and focused

### Git Workflow
1. Create feature branch from `main`
2. Make changes with descriptive commits
3. Write/update tests
4. Submit pull request
5. Code review and merge

## 🔄 API Response Format

### Success Response
```json
{
  "status": "success",
  "data": { ... },
  "message": "Operation completed",
  "timestamp": "2024-01-22T10:30:00Z"
}
```

### Error Response
```json
{
  "status": "error",
  "error": "Error message",
  "timestamp": "2024-01-22T10:30:00Z"
}
```

## 🤝 Contributing

Contributions are welcome! Please:
1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests
5. Submit a pull request

## 📄 License

[Your License Here]

## 📞 Support

For support, email: support@saarthi.com
Documentation: https://docs.saarthi.com
hello 



****************************************************
-- =========================================================
-- 1) Connect to PostgreSQL server
-- =========================================================
-- psql "postgresql://saarthi:password@db:5432/postgres"

-- =========================================================
-- 2) Switch to each database
-- =========================================================
-- \c saarthi_core_db
-- \c saarthi_resources_db
-- \c saarthi_workspace_db

-- =========================================================
-- 3) Show all tables in current database
-- =========================================================
SELECT table_schema, table_name
FROM information_schema.tables
WHERE table_schema = 'public'
ORDER BY table_name;

-- =========================================================
-- 4) Select all rows from all tables in each database
-- =========================================================

-- CORE DB
SELECT * FROM users;
SELECT * FROM companies;
SELECT * FROM audit_logs;
SELECT * FROM resource_mapping;

-- RESOURCES DB
SELECT * FROM database_connections;
SELECT * FROM files;
SELECT * FROM api_connectors;

-- WORKSPACE DB
SELECT * FROM chat_sessions;
SELECT * FROM query_logs;
SELECT * FROM response_feedback;
SELECT * FROM llm_call_logs;
SELECT * FROM model_configurations;
SELECT * FROM user_model_pipelines;

-- =========================================================
-- 5) Delete all rows in safe order
-- =========================================================

-- CORE DB
DELETE FROM resource_mapping;
DELETE FROM audit_logs;
DELETE FROM users;
DELETE FROM companies;

-- RESOURCES DB
DELETE FROM database_connections;
DELETE FROM files;
DELETE FROM api_connectors;

-- WORKSPACE DB
DELETE FROM llm_call_logs;
DELETE FROM query_logs;
DELETE FROM response_feedback;
DELETE FROM chat_sessions;
DELETE FROM model_configurations;
DELETE FROM user_model_pipelines;

-- =========================================================
-- 6) Faster full cleanup alternative
-- =========================================================
-- Use this instead of DELETE if you want to wipe all data quickly.

-- CORE DB:
-- TRUNCATE TABLE resource_mapping, audit_logs, users, companies RESTART IDENTITY CASCADE;

-- RESOURCES DB:
-- TRUNCATE TABLE database_connections, files, api_connectors RESTART IDENTITY CASCADE;

-- WORKSPACE DB:
-- TRUNCATE TABLE llm_call_logs, query_logs, response_feedback, chat_sessions,
-- model_configurations, user_model_pipelines
-- RESTART IDENTITY CASCADE;


	host.docker.internal lending_demo_db saarthi 5434 password