"""M2-D7: 自建PGID只读状态观察器 (observer-only) — v1.

Owner: DeepSeek Harness.  task_id m2-d7-group-observer-deepseek-20261112.
tree .worktrees/m2-d7-observer-deepseek; branch codex/harness-m2-d7-group-observer;
base ed6a1fa0b2e6bf0b4c48f08d12a1b4d383a6b961.

本模块是 W3 group-observer 的**独立 fallback 实现**（W3 真实端已返回
执行 blocked 终态，本机无双写）。它只做一件事：对“调用方自己创建”的
进程组（PGID）做一次**只读** ps 观察，返回该组在观察瞬间的成员/存活/
僵尸计数。它**永不对被观察组发送 signal / poll / wait / kill**，也从不
暗示“组已消失”（即使 live_count==0）。

严格遵循共享契约 m2-owned-group-observer-contract-20261112.md：
  - observe_owned_group(pgid: int) -> dict
  - 入口门槛：pgid 必须是精确正 int、>1 且不等于 os.getpgrp()
    （即不能是本进程所在组）；否则在启动任何 ps 之前固定抛出
    TypeError / ValueError。
  - 本模块不认证任意外来 PGID；测试只传自身 Popen(start_new_session=True)
    保存的 PGID（有完整生命周期证据）。
  - 唯一实际查询命令：['/bin/ps','-g',str(pgid),'-o','pid=,pgid=,state=']
    无 shell、不加 args/command/env/user 字段、不 -a/-e/-E。
  - 通过只读复用 J6 run_leaf_fixture 运行该短 metadata 命令，
    timeout_seconds=1, max_bytes=16384；它只负责这次 ps 子进程的有界
    排空/kill/wait。当前辅助不对被观察组发任何 signal/poll/wait/kill，
    不改变 SIGCHLD 配置。
  - 完整可用判定（全满足才出 observed，否则 unknown）：
      ps 实际 wait 成功、未超时、exit0、stdout 未截断、无 stderr、
      严格 ASCII、每非空行恰 3 列，PID/PGID 精确正 decimal（PID 不重复）
      且 PGID 全等于目标，state 首字符属于 IRSTUZ。
  - 任何不匹配/未知状态/错误/空输出/exit非0/超时/截断 => unknown，
    counts 必须 None，绝不虚报 0。
  - observed 固定字段：status='observed',
    member_count/live_count/zombie_count 为 int；live 含 I/R/S/T/U（不仅 R），
    Z 为 zombie。unknown 固定 status='unknown'，其余 None。
  - 不返回 raw 行 / PID 列表 / 命令 / env；无 group_absent /
    wholeTreeReclaimed 字段；live0 也不等价于组消失。
  - 安全错误不回显输入或底层正文。

范围限制（执行卡 + 契约）：本卡只授权“自己创建一个 synthetic leaf group
+ 一个短 ps 辅助”，不生子孙、不运行 J7 故障进程树、不服务浏览器/JS/旧
runner、不安装下载/改锁模型/.env/秘密/账本/真实数据/付费，端口
8080/8081/8116/5186 不动。SIGCHLD 不修改。
"""

from __future__ import annotations

import os

from .m2_leaf_capture import run_leaf_fixture

__all__ = ["observe_owned_group", "UNKNOWN_STATES", "LIVE_STATES"]

# state 首字符白名单（去空格即 IRSTUZ）。
_UNIT_STATES = frozenset("IRSTUZ")
LIVE_STATES = frozenset("IRSTU")   # I/R/S/T/U 视为存活
UNKNOWN_STATES = frozenset()       # 无“未知但存活”语义；任何非白名单 => unknown

_PS_ARGV_PREFIX = ["/bin/ps", "-g"]
_PS_FIELDS = "pid=,pgid=,state="

_TIMEOUT_SECONDS = 1.0
_MAX_BYTES = 16384

# 只接受 0..127 的严格 ASCII（无高位、无控制字符，\t 也不允许）。
_ASCII_OK = frozenset(range(0, 128))


def _validate_pgid(pgid: int) -> None:
    """入口门槛：任何 ps 启动前调用；否则固定 TypeError / ValueError。"""
    if type(pgid) is not int:
        raise TypeError("pgid must be an exact positive int")
    if pgid <= 1:
        raise ValueError("pgid must be > 1")
    if pgid == os.getpgrp():
        # 不允许观察本进程所在组：本模块只读且不持有该组生命周期证据。
        raise ValueError("pgid must not equal the caller's own process group")


def _safe_ascii_token(text: str) -> bool:
    """严格 ASCII 判定：每个码点都在 0..127。"""
    for ch in text:
        if ord(ch) not in _ASCII_OK:
            return False
    return True


def _parse_ps_rows(stdout: str, pgid: int):
    """解析 ps 文本输出；返回 (member_count, live_count, zombie_count) 或
    在任一完整性规则不满足时返回 None（=> unknown）。

    调用方已先行验证 stdout 为严格 ASCII。每个非空行必须是恰好 3 个由
    空白分隔的字段：PID PGID state（state 可含尾随空格，取其首字符）。
    """
    rows = []
    for raw in stdout.split("\n"):
        line = raw.strip()
        if line == "":
            continue
        # 恰好 3 列（仅空白分隔，不含前导/尾随残留）。
        parts = line.split()
        if len(parts) != 3:
            return None
        pid_s, pgid_s, state_s = parts
        # PID / PGID 必须精确正 decimal。
        if not pid_s.isdigit() or not pgid_s.isdigit():
            return None
        try:
            pid = int(pid_s)
            row_pgid = int(pgid_s)
        except ValueError:
            return None
        if pid < 1 or row_pgid < 1:
            return None
        # PGID 必须全等目标。
        if row_pgid != pgid:
            return None
        # state 首字符必须属于 IRSTUZ 白名单。
        state_ch = state_s[0] if state_s else ""
        if state_ch not in _UNIT_STATES:
            return None
        rows.append((pid, row_pgid, state_ch))

    if not rows:
        # 空输出（命令成功但无成员）按 unknown 处理，绝不虚报 0。
        return None

    # PID 不重复。
    pids = [r[0] for r in rows]
    if len(set(pids)) != len(pids):
        return None

    member_count = len(rows)
    live_count = sum(1 for r in rows if r[2] in LIVE_STATES)
    zombie_count = sum(1 for r in rows if r[2] == "Z")
    return member_count, live_count, zombie_count


def observe_owned_group(pgid: int) -> dict:
    """对调用方自己创建的 PGID 做一次只读 ps 观察。

    返回固定字段 dict：
      - 完整可用 -> status='observed', member_count/live_count/zombie_count int
      - 任何异常/不完整 -> status='unknown', 其余计数 None（绝不虚报 0）
    不返回 raw 行 / PID 列表 / 命令 / env；无 group_absent /
    wholeTreeReclaimed 字段。
    """
    # 入口门槛：在启动任何 ps 之前校验。
    try:
        _validate_pgid(pgid)
    except (TypeError, ValueError):
        raise

    argv = _PS_ARGV_PREFIX + [str(pgid), "-o", _PS_FIELDS]
    try:
        result = run_leaf_fixture(
            argv, timeout_seconds=_TIMEOUT_SECONDS, max_bytes=_MAX_BYTES
        )
    except Exception:
        # run_leaf_fixture 失败（spawn/read/wait 任一）——安全错误不回显
        # 输入或底层正文；诚实 unknown，不构造任何观察结论。
        return {
            "status": "unknown",
            "member_count": None,
            "live_count": None,
            "zombie_count": None,
        }

    if type(result) is not dict:
        return _unknown()
    if (type(result.get("returncode")) is not int
            or result["returncode"] != 0
            or result.get("timed_out") is not False
            or result.get("waited") is not True):
        return _unknown()

    def complete_snapshot(snapshot):
        if type(snapshot) is not dict or type(snapshot.get("data")) is not bytes:
            return False
        for name in ("total_bytes", "retained_bytes", "dropped_bytes"):
            if type(snapshot.get(name)) is not int or snapshot[name] < 0:
                return False
        return (snapshot["dropped_bytes"] == 0
                and snapshot["retained_bytes"] == snapshot["total_bytes"]
                and snapshot["total_bytes"] == len(snapshot["data"])
                and len(snapshot["data"]) <= _MAX_BYTES)

    stdout_snap, stderr_snap = result.get("stdout"), result.get("stderr")
    if not complete_snapshot(stdout_snap) or not complete_snapshot(stderr_snap):
        return _unknown()
    if stderr_snap["total_bytes"] != 0:
        return _unknown()
    try:
        text = stdout_snap["data"].decode("ascii")
    except UnicodeDecodeError:
        return _unknown()

    parsed = _parse_ps_rows(text, pgid)
    if parsed is None:
        return _unknown()

    member_count, live_count, zombie_count = parsed
    return {
        "status": "observed",
        "member_count": int(member_count),
        "live_count": int(live_count),
        "zombie_count": int(zombie_count),
    }


def _unknown() -> dict:
    return {
        "status": "unknown",
        "member_count": None,
        "live_count": None,
        "zombie_count": None,
    }
