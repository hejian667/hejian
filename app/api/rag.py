"""本地 RAG 搜索与问答 API。"""

from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.services.rag_service import IndexUnavailable, answer, retrieve

router = APIRouter(prefix="/api/v2/rag", tags=["本地知识检索"])
QueryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: QueryText
    top_k: int = Field(default=5, ge=1, le=20)


class AnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: QueryText


@router.post("/search")
def search(data: SearchRequest):
    try:
        return retrieve(data.query, top_k=data.top_k)
    except IndexUnavailable as error:
        raise HTTPException(503, str(error)) from error


@router.post("/answer")
def respond(data: AnswerRequest):
    return answer(data.query)
