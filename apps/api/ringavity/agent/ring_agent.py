"""One OpenAI Agents SDK researcher with bounded tools and private SQLite memory."""
from __future__ import annotations
import asyncio,anyio,json,os,re,time,traceback,httpx,sys
from contextlib import suppress,asynccontextmanager
from agents import Agent,Runner,RunConfig,ModelSettings,SQLiteSession
from agents.models.openai_responses import OpenAIResponsesModel
from openai import AsyncOpenAI
from openai.types.shared import Reasoning
from .. import settings,context
from ..errors import AppError
from ..token_rate import Meter
from . import actions,skills,store
from .tools import ResearchRun,build_tools,compact

ACTIVE={}
SLOTS=asyncio.Semaphore(2)
MAX_TURNS=24
SUMMARY_AFTER_REQUESTS=22
RUN_TIMEOUT=900
SUMMARY_RESERVE=120


def model_settings():
    effort=os.environ.get('RINGAGENT_REASONING_EFFORT','xhigh').strip().lower()
    if effort not in {'low','medium','high','xhigh','max'}:effort='xhigh'
    try:budget=int(os.environ.get('RINGAGENT_MAX_OUTPUT_TOKENS','32000'))
    except ValueError:budget=32000
    budget=max(1000,min(budget,32000))
    return ModelSettings(store=False,parallel_tool_calls=False,max_tokens=budget,reasoning=Reasoning(effort=effort,summary='auto'))

@asynccontextmanager
async def sdk_client():
    client=AsyncOpenAI(api_key=settings.OPENAI_API_KEY,timeout=httpx.Timeout(300,connect=15,pool=15),max_retries=0)
    opened=await client.__aenter__()
    try:yield opened
    finally:
        # AnyIO timeouts repeatedly cancel awaits; give SDK transport cleanup
        # a bounded shield so cancellation cannot leave an upstream stream alive.
        with anyio.move_on_after(3,shield=True):await client.__aexit__(*sys.exc_info())

def terminal_event(run, value, name='done'):
    """Terminal delivery must not wait for a disconnected or stalled consumer."""
    if run.events.full():
        with suppress(asyncio.QueueEmpty):run.events.get_nowait()
    run.events.put_nowait((name,value))


def usage_snapshot(result, started):
    actual=getattr(getattr(result,'context_wrapper',None),'usage',None)
    configured=model_settings()
    value={key:getattr(actual,key,0) for key in ('requests','input_tokens','output_tokens','total_tokens')} | {
        'elapsed_ms':round((time.monotonic()-started)*1000),
        'reasoning_effort':configured.reasoning.effort,'max_output_tokens':configured.max_tokens}
    for field,detail in (('reasoning_tokens','output_tokens_details'),('cached_tokens','input_tokens_details'),('cache_write_tokens','input_tokens_details')):
        details=getattr(actual,detail,None)
        count=details.get(field) if isinstance(details,dict) else getattr(details,field,None)
        if count is not None:value[field]=count
    return value


def bounded_prompt(prompt, started, meter=None):
    """Reserve a final model response; never restart a run to get a summary."""
    def resolve(wrapper, agent):
        if meter and wrapper.usage.requests:
            meter.settle(wrapper.usage)
            meter.reserve(40000)
        summarize=(getattr(getattr(wrapper,'context',None),'loop_detected',False) or wrapper.usage.requests>=SUMMARY_AFTER_REQUESTS or
                   time.monotonic()-started>=RUN_TIMEOUT-SUMMARY_RESERVE)
        agent.model_settings.tool_choice='none' if summarize else 'auto'
        return prompt+('\n本轮工具预算已结束。只根据已取得事实简洁总结结果、缺口与下一步；不得声称未完成计算已成功。' if summarize else
                       '\n本轮最多22次模型查询用于工具研究，之后必须总结。相同错误不要反复重试；需选择对象时明确请求选择。')
    return resolve


def write_diagnostic(run, exc):
    message=str(exc)
    if settings.OPENAI_API_KEY:message=message.replace(settings.OPENAI_API_KEY,'[redacted]')
    message=re.sub(r'sk-[A-Za-z0-9_-]+','[redacted]',message)
    message=re.sub(r'https?://\S+','[url]',message)
    diagnostic={'type':type(exc).__name__,'status':getattr(exc,'status_code',None),'message':message[:450],
                'frames':[{'file':os.path.basename(f.filename),'line':f.lineno,'function':f.name} for f in traceback.extract_tb(exc.__traceback__)[-5:]]}
    target=settings.DATA_ROOT/'agent-diagnostics';target.mkdir(parents=True,mode=0o700,exist_ok=True)
    path=target/(run.run_id+'.json');path.write_text(json.dumps(diagnostic),encoding='utf-8');path.chmod(0o600)


def error_code(exc):
    name=type(exc).__name__;status=getattr(exc,'status_code',None)
    if isinstance(exc,(TimeoutError,asyncio.TimeoutError)) or name=='APITimeoutError':return 'AGENT_TIMEOUT'
    if name=='MaxTurnsExceeded':return 'AGENT_TURN_LIMIT'
    if status in (401,403):return 'AGENT_PROVIDER_AUTH'
    if status==429:return 'AGENT_PROVIDER_RATE_LIMIT'
    if name=='APIConnectionError' or isinstance(status,int) and status>=500:return 'AGENT_PROVIDER_UNAVAILABLE'
    return 'AGENT_REQUEST_FAILED'


async def settle_result(result):
    """Use SDK cancellation/draining before closing its SQLite session."""
    if result is None:return
    result.cancel()
    async def drain():
        async for _ in result.stream_events():pass
    with suppress(Exception,asyncio.CancelledError):
        with anyio.move_on_after(3,shield=True):await asyncio.wait_for(drain(),timeout=3)

def finish_task(run, task):
    """Reconcile tasks cancelled before perform() gets its first event-loop turn."""
    if ACTIVE.pop(run.run_id,None) is None:return
    if task.cancelled():
        store.update(run.run_id,'cancelled',error='RUN_CANCELLED')
        terminal_event(run,{'run_id':run.run_id,'status':'cancelled'})
    else:
        error=task.exception()
        if error is not None:
            store.update(run.run_id,'failed',error='AGENT_REQUEST_FAILED')
            terminal_event(run,{'run_id':run.run_id,'status':'failed'})

def slim_context(value):
    return compact({key:value.get(key) for key in ('study_id','revision','target_compound','plant_organism','selected_route_id',
        'terminal_reaction_id','substrate_ids','enzyme_id','structure_id','variant_ids','docking_job_ids','selected_residues')})

def instructions(message,value,language):
    selected=skills.select_skills(message,value)
    presentation='\n\n最终界面呈现约定：工具结果已由平台渲染卡片。最终自然语言只给简洁结论、证据缺口和下一步，不再输出JSON对象、research_summary对象或代码围栏。Skill中的JSON Schema约束工具数据，不是最终回复格式。'
    return selected,skills.system_prompt()+'\n\n当前Study（数据库事实）\n'+json.dumps(slim_context(value),ensure_ascii=False)+'\n\n输出语言：'+language+'\n\n'+ '\n\n'.join(skills.load_skill(name) for name in selected)+presentation

async def perform(run,message,prompt,session_id,selected_skills,meter=None):
    text='';reasoning_summary='';result=None;memory=None;started=time.monotonic()
    try:
        with anyio.fail_after(RUN_TIMEOUT):
            async with SLOTS:
                if run.cancelled.is_set():raise asyncio.CancelledError()
                memory_dir=settings.DATA_ROOT/'db/agent-memory';memory_dir.mkdir(parents=True,exist_ok=True,mode=0o700)
                memory=SQLiteSession(run.owner_id+':'+run.study_id+':'+session_id,str(memory_dir/'sessions.sqlite'),session_settings={'limit':16})
                store.update(run.run_id,'running')
                async with sdk_client() as client:
                    allowed={'get_study_context','get_research_records'} | skills.WORKSPACE_TOOLS
                    for skill in selected_skills:allowed.update(skills.SKILLS[skill]['tools'])
                    agent=Agent(name='RingAgent',instructions=bounded_prompt(prompt,started,meter),reset_tool_choice=False,
                        model=OpenAIResponsesModel(model=settings.OPENAI_MODEL,openai_client=client),
                        tools=build_tools(allowed),model_settings=model_settings())
                    result=Runner.run_streamed(agent,message,context=run,session=memory,max_turns=MAX_TURNS,
                        run_config=RunConfig(tracing_disabled=os.environ.get('RINGAGENT_TRACING','false').lower()!='true',trace_include_sensitive_data=False))
                    try:
                        async for event in result.stream_events():
                            if run.cancelled.is_set():raise asyncio.CancelledError()
                            if event.type=='raw_response_event' and event.data.type=='response.output_text.delta':
                                delta=event.data.delta;text+=delta
                                await run.events.put(('text_delta',{'delta':delta}))
                            elif event.type=='raw_response_event' and event.data.type=='response.reasoning_summary_text.delta':
                                # Only the provider's public summary, never hidden
                                # reasoning, encrypted reasoning or raw tool input.
                                delta=event.data.delta[:max(0,30000-len(reasoning_summary))]
                                if delta:
                                    reasoning_summary+=delta
                                    await run.events.put(('reasoning_delta',{'delta':delta}))
                    except BaseException:
                        await settle_result(result)
                        raise
        if not text and isinstance(getattr(result,'final_output',None),str):
            text=result.final_output
            if text:terminal_event(run,{'delta':text},'text_delta')
        usage=usage_snapshot(result,started)
        # A view-refresh failure must not turn a completed model run into a failure.
        with suppress(Exception):
            terminal_event(run,context.get_context(run.owner_id,actions.target_study(run)),'context')
        store.update(run.run_id,'completed',usage=usage,text=text,reasoning_summary=reasoning_summary)
        terminal_event(run,{'run_id':run.run_id,'status':'completed','usage':usage})
    except asyncio.CancelledError:
        store.update(run.run_id,'cancelled',usage=usage_snapshot(result,started),error='RUN_CANCELLED',text=text or None,reasoning_summary=reasoning_summary)
        terminal_event(run,{'run_id':run.run_id,'status':'cancelled'})
    except Exception as exc:
        code=error_code(exc)
        with suppress(Exception):write_diagnostic(run,exc)
        usage=usage_snapshot(result,started)
        store.update(run.run_id,'failed',usage=usage,error=code,text=text or None,reasoning_summary=reasoning_summary)
        terminal_event(run,{'code':code,'message':'本轮研究未完成，已保存工具结果；可在当前会话继续未完成工作','recoverable':True},'error')
        terminal_event(run,{'run_id':run.run_id,'status':'failed','error_code':code,'usage':usage})
    finally:
        if meter:
            with suppress(Exception):
                if result is None:meter.refund()
                else:meter.settle(usage_snapshot(result,started))
        if memory is not None:
            with suppress(Exception):memory.close()
        ACTIVE.pop(run.run_id,None)

async def begin(owner_id,study_id,message,language,session_id=None):
    if not settings.OPENAI_API_KEY:raise AppError('AI_NOT_CONFIGURED','研究智能体尚未配置',503)
    actions.ensure_schema()
    value=context.get_context(owner_id,study_id)
    selected,prompt=instructions(message,value,language)
    recovery=store.recovery_summary(owner_id,study_id,session_id)
    meter=Meter('account:'+owner_id)
    meter.reserve(40000)
    try:
        record=store.begin(owner_id,study_id,message,selected,settings.OPENAI_MODEL,session_id)
    except Exception:
        meter.refund()
        raise
    configured=model_settings()
    record.update(model=settings.OPENAI_MODEL,reasoning_effort=configured.reasoning.effort,max_output_tokens=configured.max_tokens)
    run=ResearchRun(owner_id,study_id,record['run_id'],language,asyncio.Queue(maxsize=128),asyncio.Event())
    # Resolve the persisted session target without moving its origin/audit identity.
    try:
        target=actions.target_study(run)
        if target!=study_id:
            selected,prompt=instructions(message,context.get_context(owner_id,target),language)
            from ..db import write,encode
            write('UPDATE ringagent_runs SET skill_ids_json=? WHERE id=?',(encode(selected),run.run_id))
            record['skill_ids']=selected
    except Exception:
        meter.refund()
        store.update(run.run_id,'failed',error='AGENT_CONTEXT_UNAVAILABLE')
        raise
    if recovery:prompt+='\n\n上一轮恢复边界（只读审计，不自动重放）\n'+json.dumps(recovery,ensure_ascii=False)
    task=asyncio.create_task(perform(run,message,prompt,record['session_id'],selected,meter))
    ACTIVE[run.run_id]=(run,task)
    task.add_done_callback(lambda finished:finish_task(run,finished))
    task.add_done_callback(lambda finished:meter.refund() if finished.cancelled() else None)
    return record,run,task

def cancel(owner_id,study_id,run_id):
    row=store.status(owner_id,study_id,run_id)
    active=ACTIVE.get(run_id)
    if active:
        store.update(run_id,'cancelling')
        active[0].cancelled.set();active[1].cancel()
    elif row['status'] in ('queued','running','cancelling'):
        store.update(run_id,'interrupted',error='RUN_NOT_ACTIVE')
        row['status']='interrupted'
    return {'run_id':run_id,'status':'cancelling' if active else row['status']}
