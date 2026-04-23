from pydantic import BaseModel


class SearchRequest(BaseModel):
    query: str
    finalidade: str | None = None
    search_type: str | None = None  # CPF | EMAIL | PHONE | NAME
