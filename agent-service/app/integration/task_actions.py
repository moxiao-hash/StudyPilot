"""M4 fixture transport. Java owns task state and the effect of a user decision."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import re
from urllib.parse import urlsplit

from app.integration.business_client import BusinessAccessError, BusinessServerError, JavaBusinessClient

TOOL_NAME = 'learning.task.update'
BASE = '/api/harness/business/task-actions'
ACTION_ID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
STATUSES = {'WAITING_CONFIRMATION', 'WAITING_AUTHORIZATION', 'READY', 'RUNNING', 'SUCCEEDED', 'FAILED', 'REJECTED'}


class FixtureTaskActions:
    def __init__(self, client: JavaBusinessClient):
        target = urlsplit(client.base_url)
        if target.scheme != 'http' or target.hostname not in ('127.0.0.1', '::1') or target.port in (None, 8080, 8081, 8116, 5186):
            raise ValueError('M4 requires a dedicated loopback Java fixture')
        self.client = client

    def preview(self, token: str, session_id: str, turn_id: str, arguments: dict) -> dict:
        encoded = json.dumps([session_id, turn_id, arguments], sort_keys=True, separators=(',', ':')).encode()
        operation_id = 'm4-task:' + hashlib.sha256(encoded).hexdigest()
        action = self.client._request('POST', BASE + '/preview', token,
                                      {'arguments': arguments, 'idempotencyKey': operation_id})
        return {**self._view(action), 'operationId': operation_id}

    def read(self, token: str, action_id: str) -> dict:
        return self._view(self.client._request('GET', self._path(action_id), token), action_id)

    def decide(self, token: str, action_id: str, decision: str) -> dict:
        if decision not in ('confirm', 'reject'):
            raise BusinessAccessError('invalid task action decision')
        action = self.client._request('POST', self._path(action_id) + '/' + decision, token)
        return self._view(action, action_id)

    @staticmethod
    def _path(action_id: str) -> str:
        if not ACTION_ID.fullmatch(action_id):
            raise BusinessAccessError('invalid task action id')
        return BASE + '/' + action_id

    @staticmethod
    def _view(action: dict | list, expected_id: str | None = None) -> dict:
        if (not isinstance(action, dict) or action.get('toolName') != TOOL_NAME
                or not ACTION_ID.fullmatch(str(action.get('actionId', '')))
                or not ACTION_ID.fullmatch(str(action.get('executionId', '')))
                or (expected_id and action['actionId'] != expected_id)
                or action.get('status') not in STATUSES or not isinstance(action.get('summary'), str)
                or not isinstance(action.get('arguments'), dict)):
            raise BusinessServerError('invalid Java task action')
        try:
            expiry = datetime.fromisoformat(action['expiresAt'])
            expired = expiry < datetime.now(timezone.utc)
        except (ValueError, KeyError, TypeError) as exc:
            raise BusinessServerError('invalid Java task action expiry') from exc
        status = action['status']
        if status in ('WAITING_CONFIRMATION', 'WAITING_AUTHORIZATION') and expired:
            status = 'EXPIRED'
        args = {
            key: action['arguments'][key]
            for key in ('taskId', 'expectedVersion', 'status', 'scheduledDate', 'reason', 'actualMinutes')
            if key in action['arguments'] and action['arguments'][key] is not None
        }
        view = {
            'actionId': action['actionId'],
            'executionId': action['executionId'],
            'summary': action['summary'],
            'status': status,
            'arguments': args,
            'expiresAt': action['expiresAt'],
        }
        raw_result = action.get('result')
        if isinstance(raw_result, dict):
            result_view = {
                key: raw_result[key]
                for key in ('id', 'title', 'status', 'version', 'scheduledDate', 'completedAt', 'actualMinutes')
                if key in raw_result
            }
            if result_view:
                view['result'] = result_view
        raw_error = action.get('error')
        if isinstance(raw_error, str) and raw_error.strip():
            view['error'] = raw_error.strip()[:500]
        return view
