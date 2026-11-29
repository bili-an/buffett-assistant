"""API 请求/响应模型。"""

from typing import List, Optional

from pydantic import BaseModel


class MessageItem(BaseModel):
    role: str
    content: str
    reasoning: Optional[str] = None


class ChatRequest(BaseModel):
    message: str
    thread_id: str = "default-thread"
    user_id: str = "local-user"
    org_id: str = "default-org"


class ChatWithFileRequest(BaseModel):
    message: str
    thread_id: str = "default-thread"
    user_id: str = "local-user"
    org_id: str = "default-org"
    file_id: Optional[str] = None


class ChatHistoryResponse(BaseModel):
    thread_id: str
    messages: List[MessageItem] = []


class ThreadInfo(BaseModel):
    thread_id: str
    last_message: Optional[str] = None


class FileAnalysisResponse(BaseModel):
    file_id: str
    filename: str
    file_type: str
    row_count: int
    columns: List[str]
    preview: str
    analysis_type: str
    code: Optional[str] = None
