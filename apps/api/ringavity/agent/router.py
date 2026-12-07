"""Authenticated SSE research workspace API; never exposes provider credentials."""
import asyncio,json
from contextlib import suppress
from fastapi import APIRouter,Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel,Field,ConfigDict
from ..auth import require_user,require_write
from . import ring_agent,store

router=APIRouter(prefix='/api/v1/studies/{study_id}/agent')
class Input(BaseModel):
    model_config=ConfigDict(extra='forbid')
    message:str=Field(min_length=1,max_length=8000)
    session_id:str|None=Field(default=None,max_length=100)

@router.get('/sessions')
def sessions(request:Request,study_id:str):
    return {'data':store.sessions(require_user(request)['id'],study_id),'meta':{}}

@router.get('/sessions/{session_id}')
def history(request:Request,study_id:str,session_id:str):
    return {'data':store.history(require_user(request)['id'],study_id,session_id),'meta':{}}

@router.post('/runs/{run_id}:cancel')
async def cancel(request:Request,study_id:str,run_id:str):
    return {'data':ring_agent.cancel(require_write(request)['id'],study_id,run_id),'meta':{}}

@router.get('/runs/{run_id}')
def status(request:Request,study_id:str,run_id:str):
    return {'data':store.public_status(require_user(request)['id'],study_id,run_id),'meta':{}}

@router.post('/runs')
async def run(request:Request,study_id:str,body:Input):
    owner=require_write(request)['id']
    record,execution,task=await ring_agent.begin(owner,study_id,body.message,'English' if request.headers.get('accept-language','').startswith('en') else '中文',body.session_id)
    def event(name,value):return 'event: '+name+'\ndata: '+json.dumps(value,ensure_ascii=False)+'\n\n'
    async def output():
        yield event('run',record)
        try:
            while True:
                if await request.is_disconnected():break
                try:name,data=await asyncio.wait_for(execution.events.get(),timeout=1)
                except asyncio.TimeoutError:
                    if task.done() and execution.events.empty():
                        # A task that failed before sending events still has a durable
                        # status; clients must receive an explicit terminal boundary.
                        state=store.public_status(owner,study_id,record['run_id'])
                        yield event('done',{'run_id':record['run_id'],'status':state['status'],
                                            'error_code':state['error_code'],'usage':state['usage']})
                        break
                    yield ': heartbeat\n\n';continue
                yield event(name,data)
                if name=='done':break
        finally:
            if not task.done():
                execution.cancelled.set();task.cancel()
                with suppress(Exception,asyncio.CancelledError):await asyncio.wait_for(task,timeout=4)
    return StreamingResponse(output(),media_type='text/event-stream',headers={'X-Accel-Buffering':'no','Cache-Control':'no-store'})
