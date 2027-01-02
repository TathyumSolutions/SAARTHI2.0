"""
Database Models

3 logical databases (see config/config.py SQLALCHEMY_BINDS):
  - core:      Company, User, ResourceMapping, AuditLog, GuardrailPolicy,
    GuardrailProvider, GatewayApiKey
  - resources: DatabaseConnection, ApiConnector, McpConnector, FileResource
  - workspace: ChatSession, ModelConfiguration, ResponseFeedback, QueryLog,
    LLMCallLog, ScheduledJob, ScheduledJobRun, GuardrailEvent,
    GuardrailUsage, SharePointAccount, and the Evaluator tables
    (app/models/evaluator.py)

The router config (which datasources/tables/tools a user's smart router
considers) used to be a persisted RouterConfig row per user here. It's
now computed live on every call (see automated_metamind.generate_router_
config()) straight from DatabaseConnection/ApiConnector/FileResource -
those are the single source of truth for MetaMind data, not a separate
cached table.
"""
from .company import Company
from .user import User
from .resource_mapping import ResourceMapping
from .audit_log import AuditLog
from .gateway_api_key import GatewayApiKey

from .database_connection import DatabaseConnection
from .api_connector import ApiConnector
from .mcp_connector import McpConnector
from .file_resource import FileResource

from .chat import ChatSession, ChatMessage
from .model_config import ModelConfiguration
from .user_model_pipeline import UserModelPipeline
from .feedback import ResponseFeedback
from .query_log import QueryLog
from .llm_call_log import LLMCallLog
from .model_routing import ModelRoutingSettings, ApprovedModel, RoutingTestCase, RoutingTestResult
from .scheduled_job import ScheduledJob, ScheduledJobRun
from .guardrail_policy import GuardrailPolicy
from .guardrail_provider import GuardrailProvider
from .guardrail_event import GuardrailEvent
from .guardrail_usage import GuardrailUsage
from .sharepoint_account import SharePointAccount
from .evaluation import (EvalEvaluator, EvalEvaluatorVersion, EvalDataset, EvalDatasetVersion, EvalSuite,
                         EvalSuiteVersion, EvalRun, EvalResult, EvalTrace, EvalJudgeCache, EvalSchedule,
                         EvalCIToken, EvalBudget)

__all__ = [
    'Company',
    'User',
    'ResourceMapping',
    'AuditLog',
    'GatewayApiKey',
    'DatabaseConnection',
    'ApiConnector',
    'McpConnector',
    'FileResource',
    'ChatSession',
    'ChatMessage',
    'ModelConfiguration',
    'ResponseFeedback',
    'QueryLog',
    'LLMCallLog',
    'ModelRoutingSettings',
    'ApprovedModel',
    'RoutingTestCase',
    'RoutingTestResult',
    'ScheduledJob',
    'ScheduledJobRun',
    'GuardrailPolicy',
    'GuardrailProvider',
    'GuardrailEvent',
    'GuardrailUsage',
    'SharePointAccount',
    'EvalEvaluator', 'EvalEvaluatorVersion', 'EvalDataset', 'EvalDatasetVersion', 'EvalSuite',
    'EvalSuiteVersion', 'EvalRun', 'EvalResult', 'EvalTrace', 'EvalJudgeCache', 'EvalSchedule',
    'EvalCIToken', 'EvalBudget',
]
