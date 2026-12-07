"""One real SDK query-only smoke; run in a separate process, never in the API worker.

Usage: python -m ringavity.agent.query_smoke --study-id <engineering-study-id>
Uses the existing server environment. It cannot submit compute or accept variants.
The conversation and tool audit remain in the supplied private engineering Study.
"""
from __future__ import annotations
import argparse
import asyncio
import json
import time

from .. import settings
from ..db import one
from . import ring_agent, skills, store


async def smoke(study_id):
    study = one('SELECT owner_id FROM studies WHERE id=?', (study_id,))
    if not study:
        raise ValueError('Engineering Study not found')
    original = ring_agent.build_tools
    # This process exposes precisely one read-only tool, with no cloud compute tool.
    ring_agent.build_tools = lambda allowed: original({'get_study_context'})
    ring_agent.instructions = lambda message, value, language: ([],
        skills.system_prompt() + '\n本轮是工程查询验收。必须调用 get_study_context 一次，'
        '再根据实际返回结果用一句中文说明当前研究目标。不得调用其他工具。')
    store.ensure_schema()
    started = time.monotonic()
    record, run, task = await ring_agent.begin(study['owner_id'], study_id,
        '[工程查询验收] 读取当前研究上下文并说明目标产物', '中文')
    events = []

    async def collect():
        while True:
            name, value = await run.events.get()
            events.append((name, value))
            if name == 'done': break

    try:
        await asyncio.wait_for(asyncio.gather(task, collect()), timeout=195)
    finally:
        if not task.done():
            run.cancelled.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    state = store.status(study['owner_id'], study_id, record['run_id'])
    calls = [value for name, value in events if name == 'tool_result']
    result = {'study_id': study_id, 'run_id': record['run_id'],
              'session_id': record['session_id'], 'status': state['status'],
              'context_tool_completed': any(value.get('name') == 'get_study_context' and
                                            value.get('status') == 'completed' for value in calls),
              'text_delta_events': sum(name == 'text_delta' for name, _ in events),
              'elapsed_ms': round((time.monotonic() - started) * 1000),
              'usage': json.loads(state['usage_json']), 'error_code': state['error_code']}
    result['passed'] = result['status'] == 'completed' and result['context_tool_completed'] and result['text_delta_events'] > 0
    target = settings.DATA_ROOT / 'agent-diagnostics'
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    report = target / ('query-smoke-' + record['run_id'] + '.json')
    report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    report.chmod(0o600)
    print(json.dumps(result, ensure_ascii=False))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study-id', required=True)
    args = parser.parse_args()
    raise SystemExit(0 if asyncio.run(smoke(args.study_id))['passed'] else 1)
