"""Antigravity 无头后台工人（agy -p）：脱离主会话输入队列独立执行世界/关系任务。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from .store import ROOT, atomic_write, locked, read_text

WORKER_TIMEOUT_SECONDS = 900
STRIPPED_HOST_ENV = (
    'ANTIGRAVITY_CONVERSATION_ID',
    'CLAUDE_CODE_SESSION_ID',
    'CODEX_THREAD_ID',
    'CODEX_SESSION_ID',
    'CAMPAIGN_HOOKS',
    'CAMPAIGN_HOST',
)


def find_agy_bin():
    """查找本地 agy 可执行文件；支持 CAMPAIGN_AGY_BIN 覆盖以便测试。"""
    if override := os.environ.get('CAMPAIGN_AGY_BIN'):
        p = Path(override)
        return str(p) if p.is_file() and os.access(p, os.X_OK) else None
    if found := shutil.which('agy'):
        return found
    candidate = Path.home() / '.local' / 'bin' / 'agy'
    return str(candidate) if candidate.is_file() and os.access(candidate, os.X_OK) else None


def pid_alive(host_agent_id):
    """若 host_agent_id 为 agy-pid-<pid>，检查本地进程是否仍在运行；否则返回 None。"""
    text = str(host_agent_id or '')
    if not text.startswith('agy-pid-'):
        return None
    try:
        pid = int(text.removeprefix('agy-pid-'))
    except ValueError:
        return False
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def build_worker_prompt(rec, base_prompt):
    """构造无头 agy 提示词：明确角色文档、tools/.venv/bin/campaign 路径与回执。"""
    agent_type = rec.get('agent_type') or 'world-planner'
    child = rec.get('session') or ''
    role_name = rec.get('role') or '世界'
    key = rec.get('key') or ''
    return (
        f'请先阅读 docs/agents/{agent_type}.md 并严格按其规范执行。\n'
        f'所有战役命令一律使用 tools/.venv/bin/campaign（每条命令显式设置 '
        f'CAMPAIGN_SESSION={child} CAMPAIGN_ROLE={role_name}），不写游戏事件，不改动无关文件。\n\n'
        f'{base_prompt}\n\n'
        f'完成后务必执行 tools/.venv/bin/campaign task done {key}，然后只回复「已登记」。'
    )


def _child_env(root, session_id, role_name):
    env = {k: v for k, v in os.environ.items() if k not in STRIPPED_HOST_ENV}
    env['CAMPAIGN_ROOT'] = str(root)
    env['CAMPAIGN_SESSION'] = session_id
    env['CAMPAIGN_ROLE'] = role_name
    env['PYTHONUNBUFFERED'] = '1'
    local_bin = str(Path.home() / '.local' / 'bin')
    path_parts = [p for p in env.get('PATH', '').split(os.pathsep) if p]
    if local_bin not in path_parts:
        env['PATH'] = os.pathsep.join([local_bin, *path_parts])
    return env


def _release_if_incomplete(tasks_path, key, token, reason):
    if not tasks_path.exists():
        return
    with locked():
        data = json.loads(read_text(tasks_path) or '{}')
        rec = data.get(key)
        if not rec or rec.get('token') != token or rec.get('status') == 'done':
            return
        rec['status'] = 'released'
        rec['last_error'] = reason
        atomic_write(tasks_path, json.dumps(data, ensure_ascii=False))


def run_spec(spec_path):
    """在独立进程内运行一次 agy -p，未正常 task done 时自动释放任务锁。"""
    spec = json.loads(Path(spec_path).read_text(encoding='utf-8'))
    root = Path(spec.get('root') or ROOT)
    tasks_path = root / '.session' / 'prep-tasks.json'
    key = spec['key']
    token = spec['token']
    cmd = [
        spec['agy_bin'],
        '--dangerously-skip-permissions',
        '--effort', spec.get('effort') or 'low',
        '--output-format', 'text',
        f"-p={spec['prompt']}",
    ]
    env = _child_env(root, spec['session'], spec['role'])
    timeout = int(spec.get('timeout_seconds') or WORKER_TIMEOUT_SECONDS)
    reason = ''
    code = 1
    try:
        proc = subprocess.run(cmd, cwd=str(root), env=env, stdin=subprocess.DEVNULL, timeout=timeout, check=False)
        code = proc.returncode
        if code != 0:
            reason = f'agy 退出码 {code}'
        else:
            reason = 'agy 退出但未执行 task done'
    except subprocess.TimeoutExpired:
        reason = f'agy 运行超时（>{timeout}s）'
    except OSError as exc:
        reason = f'启动 agy 失败：{exc}'
    _release_if_incomplete(tasks_path, key, token, reason)
    print(f'[agy-worker] key={key} exit={code}', flush=True)
    return code


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        sys.stderr.write('用法：python -m campaign_engine.agy_worker <spec.json>\n')
        return 2
    return run_spec(args[0])


if __name__ == '__main__':
    raise SystemExit(main())
