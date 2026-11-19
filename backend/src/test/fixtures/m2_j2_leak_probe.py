#!/usr/bin/env python3
"""M2-J2 合成泄露探针（仅测试夹具，不接触真实凭据）。

行为：读取一次 stdin，并原样写入 stdout 与 stderr，然后以 0 退出。
用途：证明夹具的凭据泄露检测会真实失败，且失败报告不会包含 sentinel 原文。
"""

import sys

payload = sys.stdin.read()
sys.stdout.write(payload)
sys.stderr.write(payload)
