import asyncio
from fastapi import APIRouter,Request
from pydantic import BaseModel,ConfigDict,Field,StrictBool
from .auth import require_user,require_write
from . import boltz_prediction as prediction
router=APIRouter(prefix='/api/v1/studies/{study_id}/structure-predictions')

class LigandInput(BaseModel):
 model_config=ConfigDict(extra='forbid')
 smiles:str|None=Field(default=None,min_length=1,max_length=2000)
 ccd:str|None=Field(default=None,min_length=1,max_length=5)
 count:int=Field(default=1,ge=1,le=8)
 name:str|None=Field(default=None,max_length=120)

class EstimateRequest(BaseModel):
 model_config=ConfigDict(extra='forbid')
 variant_id:str|None=Field(default=None,min_length=1,max_length=128)
 oligomer_count:int=Field(default=1,ge=1,le=8)
 ligands:list[LigandInput]|None=Field(default=None,max_length=8)

class ConfirmRequest(BaseModel):
 model_config=ConfigDict(extra='forbid')
 confirm:StrictBool
 estimated_cost_usd:str=Field(min_length=1,max_length=32,pattern=r'^\d+(\.\d+)?$')
@router.get('')
def records(request:Request,study_id:str):return {'data':prediction.listing(require_user(request)['id'],study_id),'meta':{}}
@router.post('/estimate')
async def estimate(request:Request,study_id:str,body:EstimateRequest):
 owner=require_write(request)['id']
 ligands=[item.model_dump(exclude_none=True) for item in body.ligands] if body.ligands else None
 return {'data':await asyncio.to_thread(prediction.estimate,owner,study_id,body.variant_id,oligomer_count=body.oligomer_count,ligands=ligands),'meta':{}}
@router.post('/{identifier}:confirm')
async def confirm(request:Request,study_id:str,identifier:str,body:ConfirmRequest):
 owner=require_write(request)['id']
 return {'data':prediction.confirm(owner,study_id,identifier,body.estimated_cost_usd,body.confirm),'meta':{}}
@router.post('/predict')
async def predict(request:Request,study_id:str,body:EstimateRequest):
 owner=require_write(request)['id']
 ligands=[item.model_dump(exclude_none=True) for item in body.ligands] if body.ligands else None
 return {'data':await asyncio.to_thread(prediction.predict,owner,study_id,body.variant_id,oligomer_count=body.oligomer_count,ligands=ligands),'meta':{}}
@router.get('/{identifier}')
def status(request:Request,study_id:str,identifier:str):return {'data':prediction.get(require_user(request)['id'],study_id,identifier),'meta':{}}
