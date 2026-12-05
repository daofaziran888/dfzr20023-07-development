"""业务路由汇总。

鱼苗入场核销路由含 ``/api/fry-entry/<资源>`` 这类两段路径，必须排在通用资源
路由的 ``/api/{module}/{entry_id}`` 之前注册，否则字面量段会被当成 entry_id
并触发 int 校验 422。
"""
from __future__ import annotations

from app.routers import fry_entry as fry_entry_router
from app.routers import resource
from app.routers import cross_module

ROUTERS = [fry_entry_router, resource, cross_module]

# Export resource router for backward compatibility
router = resource.router
