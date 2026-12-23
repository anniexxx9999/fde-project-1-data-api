"""Pydantic 请求与响应数据模型（负责自动入参校验和生成 /docs 接口文档）。"""

from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel, Field


class RegionMetricItem(BaseModel):
    customer_state: str = Field(..., description="巴西州简称，如 SP、RJ")
    order_count: int = Field(..., description="有效已签收订单数（按 order_id 去重）")
    item_sales: float = Field(..., description="纯商品销售额（price 汇总）")
    gmv: float = Field(..., description="买家实付 GMV（price + freight_value）")
    avg_delivery_days: Optional[float] = Field(None, description="平均签收耗时（天），已排除无签收时间的脏单")


class TopRegionsResponse(BaseModel):
    start_date: Optional[date]
    end_date: Optional[date]
    limit: int
    metric_rule: str
    data: list[RegionMetricItem]


class MonthlyRetentionItem(BaseModel):
    order_month: str = Field(..., description="下单月份 YYYY-MM")
    total_customers: int = Field(..., description="当月有效下单独立客户数（按 customer_unique_id）")
    repeat_customers: int = Field(..., description="当月有效下单 >= 2 次的客户数")
    retention_rate_pct: float = Field(..., description="当月复购率（%）")


class RetentionResponse(BaseModel):
    start_date: Optional[date]
    end_date: Optional[date]
    overall_total_customers: int
    overall_repeat_customers: int
    overall_retention_rate_pct: float
    metric_rule: str
    monthly: list[MonthlyRetentionItem]


class DelayedOrdersSearchRequest(BaseModel):
    customer_state: Optional[str] = Field(None, min_length=2, max_length=2, description="2 位州简称，如 SP")
    start_date: Optional[date] = Field(None, description="下单起始日期，格式 YYYY-MM-DD")
    end_date: Optional[date] = Field(None, description="下单截止日期，格式 YYYY-MM-DD")
    min_delay_days: float = Field(1.0, ge=0, description="最小延迟天数，默认 >= 1 天")
    page: int = Field(1, ge=1, description="页码，从 1 开始")
    page_size: int = Field(20, ge=1, le=100, description="每页条数，1–100")


class DelayedOrderItem(BaseModel):
    order_id: str
    customer_state: str
    order_purchase_timestamp: str
    order_estimated_delivery_date: str
    order_delivered_customer_date: str
    delay_days: float
    order_gmv: float


class DelayedOrdersSearchResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[DelayedOrderItem]
