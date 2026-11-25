"""M4 fixture transport. Java owns task state and the effect of a user decision."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import re
import uuid
from urllib.parse import urlsplit

from app.integration.business_client import (
    BusinessAccessError,
    BusinessNotFoundError,
    BusinessServerError,
    BusinessValidationError,
    GOVERNED_CRUD_TOOLS,
    JavaBusinessClient,
)

TOOL_NAME = 'learning.task.update'
BASE = '/api/harness/business/task-actions'
CRUD_BASE = '/api/harness/business/crud/actions'
ACTION_ID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
STATUSES = {'WAITING_CONFIRMATION', 'WAITING_AUTHORIZATION', 'READY', 'RUNNING', 'SUCCEEDED', 'FAILED', 'REJECTED'}

TASK_STATUS_ZH = {
    'TODO': '待完成',
    'COMPLETED': '已完成',
    'DEFERRED': '已延期',
    'SKIPPED': '已跳过',
}
WEEKEND_ZH = {
    'MORE': '周末多学',
    'SAME': '周末与平日相同',
    'LESS': '周末少学',
}
PRIVACY_ZH = {
    'NORMAL': '普通（允许 AI 分析）',
    'SENSITIVE': '敏感（脱敏处理）',
    'LOCAL_ONLY': '仅本地（不发送给云端模型）',
}
CATEGORY_ZH = {
    'LEARNING_MATERIAL': '学习资料',
    'PERSONAL_NOTE': '个人笔记',
    'SYLLABUS': '课程大纲',
    'REFERENCE': '参考文档',
}
AUTOMATION_TYPE_ZH = {
    'AUTHORIZED_PLAN_ADJUSTMENT': '智能微调学习计划',
    'OVERDUE_NODE_ROLLOVER': '逾期路线节点自动顺延',
    'QUIZ_GENERATION_RETRY': '测验生成失败自动重试',
    'WEAKNESS_REVIEW_REMINDER': '薄弱知识点复习提醒',
    'ARTIFACT_REVIEW_REMINDER': '实践成果验收提醒',
}


class FixtureTaskActions:
    def __init__(self, client: JavaBusinessClient):
        target = urlsplit(client.base_url)
        if target.scheme != 'http' or target.hostname not in ('127.0.0.1', '::1') or target.port in (None, 8080, 8081, 8116, 5186):
            raise ValueError('M4 requires a dedicated loopback Java fixture')
        self.client = client
        self._local_actions: dict[str, dict] = {}
        self._human_overlays: dict[str, dict] = {}

    def preview(
        self,
        token: str,
        session_id: str,
        turn_id: str,
        arguments: dict,
        tool_name: str = TOOL_NAME,
    ) -> dict:
        encoded = json.dumps([session_id, turn_id, tool_name, arguments], sort_keys=True, separators=(',', ':')).encode()
        operation_id = (
            'm4-task:' + hashlib.sha256(json.dumps([session_id, turn_id, arguments], sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            if tool_name == TOOL_NAME
            else 'm5-act:' + hashlib.sha256(encoded).hexdigest()
        )
        try:
            action = self.client._request(
                'POST',
                CRUD_BASE + '/preview',
                token,
                {'toolName': tool_name, 'arguments': arguments, 'idempotencyKey': operation_id},
            )
            return {**self._view(action), 'operationId': operation_id}
        except BusinessNotFoundError:
            pass

        return self._preview_fallback(token, operation_id, tool_name, arguments)

    def _preview_fallback(self, token: str, operation_id: str, tool_name: str, arguments: dict) -> dict:
        if tool_name == TOOL_NAME:
            prepared_args, overlay = self._prepare_task_update_fallback(token, arguments)
            action = self.client._request(
                'POST',
                BASE + '/preview',
                token,
                {'arguments': prepared_args, 'idempotencyKey': operation_id},
            )
            if isinstance(action, dict) and action.get('actionId') and overlay:
                self._human_overlays[str(action['actionId'])] = overlay
                action = {**action, **overlay}
            return {**self._view(action), 'operationId': operation_id}

        # Fallback human-friendly preview for other UPDATE / DELETE tools on a pre-M5 JVM
        overlay, normalized_args = self._build_fallback_human_spec(token, tool_name, arguments)
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(minutes=15)).strftime('%Y-%m-%dT%H:%M:%SZ')
        action_id = str(uuid.uuid4())
        execution_id = str(uuid.uuid4())
        record = {
            'actionId': action_id,
            'executionId': execution_id,
            'toolName': tool_name,
            'status': 'WAITING_CONFIRMATION',
            'arguments': normalized_args,
            'expiresAt': expires,
            **overlay,
        }
        self._local_actions[action_id] = record
        return {**self._view(record), 'operationId': operation_id}

    def _prepare_task_update_fallback(self, token: str, arguments: dict) -> tuple[dict, dict]:
        args = dict(arguments)
        task_id = str(args.get('taskId') or '').strip()
        matched_task = None
        if task_id and hasattr(self.client, '_request'):
            try:
                tasks = self.client._request('GET', '/api/learning-tasks', token)
                if isinstance(tasks, list):
                    matched_task = next((t for t in tasks if isinstance(t, dict) and t.get('id') == task_id), None)
            except Exception:
                matched_task = None

        if matched_task is not None and 'expectedVersion' not in args:
            args['expectedVersion'] = int(matched_task.get('version', 1))

        status_raw = str(args.get('status') or 'COMPLETED')
        if status_raw == 'DEFERRED' and not args.get('scheduledDate'):
            args['scheduledDate'] = (date.today() + timedelta(days=1)).isoformat()
        if status_raw in ('DEFERRED', 'SKIPPED') and not args.get('reason'):
            args['reason'] = '用户通过智能助手确认调整'

        if matched_task is None:
            return args, {}

        title = str(matched_task.get('title') or '学习任务')
        prev_status_zh = TASK_STATUS_ZH.get(str(matched_task.get('status') or 'TODO'), '待完成')
        next_status_zh = TASK_STATUS_ZH.get(status_raw, status_raw)
        changes = [{'label': '任务状态', 'before': prev_status_zh, 'after': next_status_zh}]
        if args.get('scheduledDate') and args.get('scheduledDate') != matched_task.get('scheduledDate'):
            changes.append({
                'label': '计划日期',
                'before': str(matched_task.get('scheduledDate') or '未设置'),
                'after': str(args['scheduledDate']),
            })
        if args.get('actualMinutes') is not None:
            changes.append({'label': '实际用时', 'after': f"{args['actualMinutes']} 分钟"})
        if args.get('reason'):
            changes.append({'label': '备注说明', 'after': str(args['reason'])})

        if status_raw == 'COMPLETED':
            summary = (
                f"把任务《{title}》标记为已完成（用时 {args['actualMinutes']} 分钟）"
                if args.get('actualMinutes') is not None
                else f"把任务《{title}》标记为已完成"
            )
        elif status_raw == 'DEFERRED':
            summary = f"把任务《{title}》延期到 {args.get('scheduledDate')}"
        elif status_raw == 'SKIPPED':
            summary = f"跳过学习任务《{title}》"
        else:
            summary = f"修改学习任务《{title}》"

        overlay = {
            'actionKind': 'UPDATE',
            'cardTitle': '修改学习任务',
            'targetTitle': title,
            'summary': summary,
            'displayChanges': changes,
            'confirmText': '确认修改',
            'rejectText': '取消',
        }
        return args, overlay

    def _build_fallback_human_spec(self, token: str, tool_name: str, arguments: dict) -> tuple[dict, dict]:
        args = dict(arguments)
        is_delete = tool_name.endswith('.delete')
        action_kind = 'DELETE' if is_delete else 'UPDATE'
        confirm_text = '确认删除' if is_delete else '确认修改'
        changes: list[dict] = []
        target_title = ''
        card_title = '删除确认' if is_delete else '修改确认'
        summary = ''

        if tool_name in ('learning.goal.update', 'learning.goal.delete'):
            goal_id = str(args.get('goalId') or '')
            goals = self.client._request('GET', '/api/learning-goals', token)
            goal = next((g for g in (goals if isinstance(goals, list) else []) if g.get('id') == goal_id), None)
            if not goal:
                raise BusinessNotFoundError('学习目标不存在')
            target_title = str(goal.get('title') or '学习目标')
            if is_delete:
                card_title = '删除学习目标'
                summary = f'删除学习目标《{target_title}》'
                changes.append({'label': '目标名称', 'before': target_title, 'after': '将被永久移除'})
            else:
                card_title = '修改学习目标'
                summary = f'修改学习目标《{target_title}》'
                if args.get('title') and args['title'] != target_title:
                    changes.append({'label': '目标名称', 'before': target_title, 'after': str(args['title'])})
                if args.get('targetDate') and args['targetDate'] != goal.get('targetDate'):
                    changes.append({'label': '目标完成日期', 'before': str(goal.get('targetDate')), 'after': str(args['targetDate'])})
                if args.get('weeklyStudyHours') is not None:
                    changes.append({'label': '每周学习时长', 'before': f"{goal.get('weeklyStudyHours')} 小时", 'after': f"{args['weeklyStudyHours']} 小时"})
        elif tool_name == 'settings.learning.update':
            card_title = '修改学习偏好设置'
            target_title = '个人学习偏好'
            daily = args.get('dailyStudyLimitMinutes')
            summary = f'将每日学习时长调整为 {daily} 分钟' if daily is not None else '修改个人学习偏好设置'
            if daily is not None:
                changes.append({'label': '每日学习时长上限', 'after': f'{daily} 分钟'})
            if args.get('weekendPreference'):
                changes.append({'label': '周末学习安排', 'after': WEEKEND_ZH.get(str(args['weekendPreference']), str(args['weekendPreference']))})
            if args.get('defaultPrivacyLevel'):
                changes.append({'label': '默认资料隐私级别', 'after': PRIVACY_ZH.get(str(args['defaultPrivacyLevel']), str(args['defaultPrivacyLevel']))})
        elif tool_name == 'schedule.refresh':
            today_str = date.today().isoformat()
            from_d = str(args.get('from') or today_str)
            to_d = str(args.get('to') or (date.today() + timedelta(days=6)).isoformat())
            args['from'] = from_d
            args['to'] = to_d
            card_title = '重排学习日程'
            target_title = f'{from_d} 至 {to_d} 日程'
            summary = f'重新编排 {from_d} 至 {to_d} 的学习路线日程'
            changes.append({'label': '重排日期范围', 'before': '原日程安排', 'after': f'{from_d} 至 {to_d}'})
        elif tool_name in ('automation.rule.update', 'automation.rule.delete'):
            rule_id = str(args.get('ruleId') or '')
            rules = self.client._request('GET', '/api/assistant-automation/rules', token)
            rule = next((r for r in (rules if isinstance(rules, list) else []) if r.get('id') == rule_id), None)
            if not rule:
                raise BusinessNotFoundError('自动化规则不存在')
            target_title = AUTOMATION_TYPE_ZH.get(str(rule.get('type')), str(rule.get('type')))
            if is_delete:
                card_title = '删除自动化规则'
                summary = f'删除自动化规则《{target_title}》'
                changes.append({'label': '自动化规则', 'before': target_title, 'after': '将被永久移除'})
            else:
                card_title = '修改自动化规则'
                summary = f'修改自动化规则《{target_title}》'
                if 'enabled' in args:
                    changes.append({'label': '规则状态', 'after': '已启用' if args['enabled'] else '已暂停'})
                if args.get('localTime'):
                    changes.append({'label': '执行时间', 'before': str(rule.get('localTime')), 'after': str(args['localTime'])})
        elif tool_name == 'automation.settings.update':
            paused = bool(args.get('paused', False))
            card_title = '修改自动化总开关'
            target_title = '全局主动自动化'
            summary = '暂停全局主动学习自动化任务' if paused else '开启全局主动学习自动化任务'
            changes.append({'label': '全局主动自动化', 'after': '已暂停' if paused else '运行中'})
        else:
            target_title = str(args.get('title') or tool_name)
            summary = f"{'删除' if is_delete else '修改'}《{target_title}》"
            changes.append({'label': '操作内容', 'after': summary})

        overlay = {
            'actionKind': action_kind,
            'cardTitle': card_title,
            'targetTitle': target_title,
            'summary': summary,
            'displayChanges': changes,
            'confirmText': confirm_text,
            'rejectText': '取消',
        }
        return overlay, args

    def read(self, token: str, action_id: str) -> dict:
        if not ACTION_ID.fullmatch(action_id):
            raise BusinessAccessError('invalid task action id')
        if action_id in self._local_actions:
            return self._view(self._local_actions[action_id], action_id)
        try:
            raw = self.client._request('GET', CRUD_BASE + '/' + action_id, token)
        except BusinessNotFoundError:
            raw = self.client._request('GET', self._path(action_id), token)
        if isinstance(raw, dict) and action_id in self._human_overlays:
            raw = {**raw, **self._human_overlays[action_id]}
        return self._view(raw, action_id)

    def decide(self, token: str, action_id: str, decision: str) -> dict:
        if decision not in ('confirm', 'reject'):
            raise BusinessAccessError('invalid task action decision')
        if not ACTION_ID.fullmatch(action_id):
            raise BusinessAccessError('invalid task action id')
        if action_id in self._local_actions:
            return self._decide_local_fallback(token, action_id, decision)
        try:
            action = self.client._request('POST', f'{CRUD_BASE}/{action_id}/{decision}', token)
        except BusinessNotFoundError:
            action = self.client._request('POST', self._path(action_id) + '/' + decision, token)
        if isinstance(action, dict) and action_id in self._human_overlays:
            action = {**action, **self._human_overlays[action_id]}
        return self._view(action, action_id)

    def _decide_local_fallback(self, token: str, action_id: str, decision: str) -> dict:
        record = self._local_actions[action_id]
        if decision == 'reject':
            record['status'] = 'REJECTED'
            return self._view(record, action_id)

        tool_name = record['toolName']
        args = record['arguments']
        try:
            if tool_name == 'learning.goal.update':
                goal_id = str(args['goalId'])
                goals = self.client._request('GET', '/api/learning-goals', token)
                goal = next((g for g in (goals if isinstance(goals, list) else []) if g.get('id') == goal_id), {})
                res = self.client._request(
                    'PATCH',
                    f'/api/learning-goals/{goal_id}',
                    token,
                    {
                        'title': str(args.get('title') or goal.get('title') or ''),
                        'targetDate': str(args.get('targetDate') or goal.get('targetDate') or ''),
                        'weeklyStudyHours': int(args.get('weeklyStudyHours') or goal.get('weeklyStudyHours') or 8),
                    },
                )
            elif tool_name == 'settings.learning.update':
                try:
                    curr = self.client._request('GET', '/api/user-settings', token)
                except Exception:
                    curr = {}
                curr_dict = curr if isinstance(curr, dict) else {}
                slots = curr_dict.get('weeklyAvailability') or [
                    {'dayOfWeek': 'MONDAY', 'startTime': '19:00', 'endTime': '21:00'}
                ]
                res = self.client._request(
                    'PUT',
                    '/api/user-settings',
                    token,
                    {
                        'timeZone': str(args.get('timeZone') or curr_dict.get('timeZone') or 'Asia/Shanghai'),
                        'dailyStudyLimitMinutes': int(args.get('dailyStudyLimitMinutes') or curr_dict.get('dailyStudyLimitMinutes') or 60),
                        'weekendPreference': str(args.get('weekendPreference') or curr_dict.get('weekendPreference') or 'SAME'),
                        'defaultPrivacyLevel': str(args.get('defaultPrivacyLevel') or curr_dict.get('defaultPrivacyLevel') or 'NORMAL'),
                        'weeklyAvailability': slots,
                    },
                )
            elif tool_name == 'schedule.refresh':
                res = self.client._request(
                    'POST',
                    '/api/roadmaps/current/schedule/refresh',
                    token,
                    {'from': str(args['from']), 'to': str(args['to'])},
                )
            elif tool_name == 'automation.rule.update':
                rule_id = str(args['ruleId'])
                res = self.client._request('PATCH', f'/api/assistant-automation/rules/{rule_id}', token, args)
            elif tool_name == 'automation.rule.delete':
                rule_id = str(args['ruleId'])
                self.client._request('DELETE', f'/api/assistant-automation/rules/{rule_id}', token)
                res = {'id': rule_id, 'title': record.get('targetTitle', ''), 'deleted': True}
            elif tool_name == 'automation.settings.update':
                res = self.client._request(
                    'PUT',
                    '/api/assistant-automation/settings',
                    token,
                    {'paused': bool(args.get('paused', False))},
                )
            else:
                raise BusinessValidationError(f'请重启 Java 后端以启用 {tool_name} 持久化接口')
            record['status'] = 'SUCCEEDED'
            record['result'] = res if isinstance(res, dict) else {'status': 'COMPLETED'}
        except Exception as exc:
            record['status'] = 'FAILED'
            record['error'] = str(exc)
        return self._view(record, action_id)

    @staticmethod
    def _path(action_id: str) -> str:
        if not ACTION_ID.fullmatch(action_id):
            raise BusinessAccessError('invalid task action id')
        return BASE + '/' + action_id

    @staticmethod
    def _view(action: dict | list, expected_id: str | None = None) -> dict:
        if (not isinstance(action, dict)
                or action.get('toolName') not in GOVERNED_CRUD_TOOLS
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
        raw_args = action['arguments']
        if action.get('toolName') == TOOL_NAME:
            args = {
                key: raw_args[key]
                for key in ('taskId', 'expectedVersion', 'status', 'scheduledDate', 'reason', 'actualMinutes', 'title', 'estimatedMinutes', 'knowledgePoint')
                if key in raw_args and raw_args[key] is not None
            }
        else:
            args = {k: v for k, v in raw_args.items() if k != '_display' and v is not None}
        view: dict = {
            'actionId': action['actionId'],
            'executionId': action['executionId'],
            'toolName': action['toolName'],
            'summary': action['summary'],
            'status': status,
            'arguments': args,
            'expiresAt': action['expiresAt'],
        }
        for human_key in ('actionKind', 'cardTitle', 'targetTitle', 'confirmText', 'rejectText'):
            val = action.get(human_key)
            if isinstance(val, str) and val.strip():
                view[human_key] = val.strip()
        raw_changes = action.get('displayChanges')
        if isinstance(raw_changes, list):
            clean_changes = []
            for row in raw_changes:
                if isinstance(row, dict) and isinstance(row.get('label'), str) and isinstance(row.get('after'), str):
                    item = {'label': row['label'], 'after': row['after']}
                    if isinstance(row.get('before'), str) and row['before']:
                        item['before'] = row['before']
                    clean_changes.append(item)
            if clean_changes:
                view['displayChanges'] = clean_changes
        raw_result = action.get('result')
        if isinstance(raw_result, dict):
            result_view = {
                key: raw_result[key]
                for key in ('id', 'title', 'name', 'status', 'version', 'scheduledDate', 'completedAt', 'actualMinutes', 'deleted', 'dailyStudyLimitMinutes', 'weeklyStudyHours')
                if key in raw_result
            }
            if result_view:
                view['result'] = result_view
        raw_error = action.get('error')
        if isinstance(raw_error, str) and raw_error.strip():
            view['error'] = raw_error.strip()[:500]
        return view
