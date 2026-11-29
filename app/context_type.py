from dataclasses import dataclass
from pydantic import BaseModel
@dataclass(frozen=True)          # ① 冻结的数据类
class MemoryContext(BaseModel):             # ② 上下文容器
    user_id: str = "local-user"  # ③ 用户标识，带默认值
    org_id: str = "default-org"  # ④ 组织标识，带默认值