"""Authenticated shared small-reference queries; no network or paid tasks."""
import asyncio
from fastapi import APIRouter,Request
from pydantic import BaseModel,Field
from .auth import require_user
from .errors import AppError
from . import reference_local
router=APIRouter(prefix='/api/v1/reference')

@router.get('/plant-ontology')
async def ontology(request:Request,q:str=''):
    require_user(request)
    try:value=await asyncio.to_thread(reference_local.plant_terms,q)
    except reference_local.ReferenceError:raise AppError('REFERENCE_UNAVAILABLE','本地组织术语库暂不可用',503) from None
    return {'data':value,'meta':{}}

class ProteinEvidence(BaseModel):
    accession:str=Field(pattern=r'^[A-Z0-9]{6,10}(?:-\d+)?$')
    sequence:str=Field(min_length=1,max_length=12000,pattern=r'^[ACDEFGHIKLMNPQRSTVWYXBZUOJ]+$')
    pdb_ids:list[str]=Field(default_factory=list,max_length=12)

@router.post('/protein-evidence')
async def protein(request:Request,body:ProteinEvidence):
    require_user(request)
    try:
        sites=await asyncio.to_thread(reference_local.catalytic_sites,body.accession,body.sequence)
        pdb=await asyncio.to_thread(reference_local.pdb_chains,body.pdb_ids,body.sequence)
    except reference_local.ReferenceError:raise AppError('REFERENCE_UNAVAILABLE','本地蛋白参考库暂不可用',503) from None
    return {'data':{'accession':body.accession,'catalytic_sites':sites,'pdb_sequences':pdb},'meta':{}}
