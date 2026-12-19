"""Compact, owner-scoped projections over existing studies. No duplicate chat store."""
from contextlib import closing
import json
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from .auth import require_user, require_write
from .context import require_study
from .db import all_rows, encode, get_db, now, one
from .agent import store
from .errors import AppError

router = APIRouter(prefix="/api/v1/workspace")

def ensure_schema():
    with closing(get_db()) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS workspace_boards(
            study_id TEXT NOT NULL REFERENCES studies(id) ON DELETE CASCADE, owner_id TEXT NOT NULL REFERENCES users(id),
            revision INTEGER NOT NULL, version INTEGER NOT NULL, data TEXT NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY(study_id,owner_id))""")
        db.commit()

def reply(value):
    return {"data": value, "meta": {}}

@router.get("/projects")
def projects(request: Request):
    owner = require_user(request)["id"]
    return reply(all_rows("""
        SELECT s.id, s.title, max(s.updated_at, coalesce(max(c.updated_at),'')) AS updated_at,
          count(c.id) AS threads
        FROM studies s LEFT JOIN ringagent_sessions c
          ON c.study_id=s.id AND c.owner_id=s.owner_id
        WHERE s.owner_id=? GROUP BY s.id ORDER BY updated_at DESC LIMIT 200
        """, (owner,)))

@router.get("/projects/{study_id}")
def snapshot(request: Request, study_id: str, session: str | None = None):
    owner = require_user(request)["id"]
    study = require_study(owner, study_id)
    sessions = store.sessions(owner, study_id)
    current = session or (sessions[0]["id"] if sessions else None)
    board=one("SELECT revision,version,data FROM workspace_boards WHERE study_id=? AND owner_id=?",(study_id,owner))
    return reply({"id":study_id, "title":study["title"], "sessions":sessions,
        "board":dict(json.loads(board["data"]),revision=board["revision"],version=board["version"]) if board else None,
        "thread":store.history(owner, study_id, current) if current else None})


class Reference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str = Field(pattern="^(compound|substrate|route|enzyme|paper|file)$")
    id: str = Field(min_length=1,max_length=180,pattern=r"^[^\s<>]+$")
    name: str = Field(min_length=1,max_length=450)
    url: str | None = Field(default=None,max_length=1024,pattern=r"^https://[^\s]+$")
    detail: str | None = Field(default=None,max_length=560)
    target: str | None = Field(default=None,max_length=180)
    smiles: str | None = Field(default=None,max_length=2048)


class Board(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0,strict=True)
    version: int = Field(ge=0,strict=True)
    note: str = Field(default="",max_length=1200)
    records: list[Reference] = Field(max_length=18)


@router.post("/projects/{study_id}/board")
def save_board(request:Request, study_id:str, body:Board):
    """A versioned selection of user references; never treated as verified scientific results."""
    owner=require_write(request)["id"]
    keys={(r.kind,r.id) for r in body.records}
    if len(keys)!=len(body.records) or any(sum(r.kind==k for r in body.records)>1 for k in ("compound","route","enzyme")):
        raise AppError("DUPLICATE_REFERENCE","存在重复或冲突的条目",422)
    if any(r.kind=="route" and ("compound",r.target) not in keys for r in body.records):
        raise AppError("STALE_PATH","请重新选择与当前目标关联的路径",422)
    with closing(get_db()) as db:
        db.execute("BEGIN IMMEDIATE")
        require_study(owner,study_id,db)
        revision=db.execute("SELECT revision FROM study_contexts WHERE study_id=?",(study_id,)).fetchone()
        current=db.execute("SELECT version FROM workspace_boards WHERE study_id=? AND owner_id=?",(study_id,owner)).fetchone()
        if (revision[0] if revision else 0)!=body.revision or (current[0] if current else 0)!=body.version:
            raise AppError("BOARD_CONFLICT","其他窗口已修改研究，请重新载入后合并。",409)
        db.execute("""INSERT INTO workspace_boards VALUES(?,?,?,?,?,?)
            ON CONFLICT(study_id,owner_id) DO UPDATE SET revision=excluded.revision,
            version=excluded.version,data=excluded.data,updated_at=excluded.updated_at""",
            (study_id,owner,body.revision,body.version+1,
             encode(body.model_dump(exclude={"version","revision"},exclude_none=True)),now()))
        db.commit()
    return reply({"version":body.version+1,"revision":body.revision})
