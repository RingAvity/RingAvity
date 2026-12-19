"""Authenticated upload/read surfaces. No model-facing confirmation endpoint."""
import asyncio
import shutil
from fastapi import APIRouter, Request, UploadFile, File
from ..auth import require_user, require_write
from .. import context, settings
from ..errors import AppError
from . import actions

router=APIRouter(prefix='/api/v1/studies/{study_id}/agent',tags=['RingAgent research actions'])

@router.get('/attachments')
def attachments(request:Request,study_id:str):
    return {'data':actions.attachments(require_user(request)['id'],study_id),'meta':{}}

@router.post('/attachments')
async def upload(request:Request,study_id:str,file:UploadFile=File(...)):
    owner=require_write(request)['id'];context.require_study(owner,study_id)
    if shutil.disk_usage(settings.DATA_ROOT).free<settings.DISK_HARD_FLOOR_GB*1024**3:
        raise AppError('DISK_LOW','存储空间低于上传水位',507)
    limit=min(settings.MAX_UPLOAD_BYTES,30_000_000);raw=bytearray()
    try:
        while chunk:=await file.read(512*1024):
            raw.extend(chunk)
            if len(raw)>limit:raise AppError('UPLOAD_TOO_LARGE','蛋白文件超过30MB上限',413)
        result=await asyncio.to_thread(actions.save_attachment,owner,study_id,file.filename,bytes(raw))
        return {'data':result,'meta':{}}
    finally:
        await file.close()
