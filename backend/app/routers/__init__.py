"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import source_revisit
from app.routers import resource
from app.routers import sentiment_api

# source_revisit 含 /api/source/revisit 等静态路径，必须先于通用
# /api/{module}/{entry_id} 整数路径路由注册。
ROUTERS = [source_revisit, resource, sentiment_api]
