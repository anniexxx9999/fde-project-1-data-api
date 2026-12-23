"""Olist 零售订单数据 API（FDE 实战项目 1）。

启动命令：
    uv run uvicorn app.main:app --reload --port 8000
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query

from app.db import get_api_key, get_db_cursor
from app.schemas import (
    DelayedOrderItem,
    DelayedOrdersSearchRequest,
    DelayedOrdersSearchResponse,
    MonthlyRetentionItem,
    RegionMetricItem,
    RetentionResponse,
    TopRegionsResponse,
)

app = FastAPI(
    title="Olist 零售订单数据 API（FDE 项目 1）",
    description="基于 Olist 真实多表脏数据，经 SQL 清洗后提供区域排行、真实复购率与延迟履约明细查询。",
    version="0.1.0",
)


def verify_api_key(x_api_key: Optional[str] = Header(default=None, alias="X-API-Key")) -> None:
    """简单 API Key 鉴权：请求头缺 X-API-Key 或不匹配时返回 401。"""
    expected = get_api_key()
    if not x_api_key or x_api_key != expected:
        raise HTTPException(status_code=401, detail="无效或缺失 X-API-Key 请求头")


@app.get("/health", tags=["系统"])
def health_check() -> dict:
    """健康检查接口（无需鉴权），顺便验证数据库连接是否正常。"""
    with get_db_cursor() as cur:
        cur.execute("SELECT COUNT(*) AS order_rows FROM raw_orders")
        row = cur.fetchone()
    return {"status": "ok", "raw_orders_count": row["order_rows"]}


@app.get(
    "/metrics/top-regions",
    response_model=TopRegionsResponse,
    dependencies=[Depends(verify_api_key)],
    tags=["核心业务指标"],
)
def get_top_regions(
    start_date: Optional[date] = Query(default=None, description="下单起始日期 YYYY-MM-DD"),
    end_date: Optional[date] = Query(default=None, description="下单截止日期 YYYY-MM-DD"),
    limit: int = Query(default=10, ge=1, le=27, description="返回 Top N 个州"),
) -> TopRegionsResponse:
    """接口 1：各州有效 GMV、订单数与平均签收耗时排行。

    实战避坑点：
    1. 一个 order_id 在 raw_order_items 里可能有多行商品明细，必须先按订单粒度汇总（CTE），
       再关联客户表按州汇总，否则平均送达天数会被多件商品订单重复加权！
    2. 过滤掉 2 条 order_status='delivered' 但签收时间为空的脏订单，避免计算天数出错。
    """
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=400, detail="start_date 不能晚于 end_date")

    sql_query = """
    WITH order_level AS (
        SELECT
            o.order_id,
            o.customer_id,
            NULLIF(o.order_purchase_timestamp, '')::TIMESTAMP AS purchase_ts,
            NULLIF(o.order_delivered_customer_date, '')::TIMESTAMP AS delivered_ts,
            COALESCE(SUM(NULLIF(oi.price, '')::NUMERIC), 0) AS item_sales,
            COALESCE(SUM(NULLIF(oi.price, '')::NUMERIC + NULLIF(oi.freight_value, '')::NUMERIC), 0) AS order_gmv
        FROM raw_orders o
        JOIN raw_order_items oi ON oi.order_id = o.order_id
        WHERE o.order_status = 'delivered'
          AND (%s::DATE IS NULL OR NULLIF(o.order_purchase_timestamp, '')::DATE >= %s::DATE)
          AND (%s::DATE IS NULL OR NULLIF(o.order_purchase_timestamp, '')::DATE <= %s::DATE)
        GROUP BY o.order_id, o.customer_id, o.order_purchase_timestamp, o.order_delivered_customer_date
    )
    SELECT
        COALESCE(NULLIF(TRIM(c.customer_state), ''), 'UNKNOWN') AS customer_state,
        COUNT(DISTINCT ol.order_id) AS order_count,
        ROUND(SUM(ol.item_sales), 2)::FLOAT AS item_sales,
        ROUND(SUM(ol.order_gmv), 2)::FLOAT AS gmv,
        ROUND(
            AVG(
                CASE
                    WHEN ol.delivered_ts IS NOT NULL AND ol.purchase_ts IS NOT NULL
                    THEN EXTRACT(EPOCH FROM (ol.delivered_ts - ol.purchase_ts)) / 86400.0
                END
            )::NUMERIC,
            2
        )::FLOAT AS avg_delivery_days
    FROM order_level ol
    JOIN raw_customers c ON c.customer_id = ol.customer_id
    GROUP BY 1
    ORDER BY gmv DESC
    LIMIT %s;
    """

    with get_db_cursor() as cur:
        cur.execute(sql_query, (start_date, start_date, end_date, end_date, limit))
        rows = cur.fetchall()

    return TopRegionsResponse(
        start_date=start_date,
        end_date=end_date,
        limit=limit,
        metric_rule="仅统计 order_status='delivered'；GMV=price+freight_value；平均送达天数已剔除签收时间为空的脏单",
        data=[RegionMetricItem(**r) for r in rows],
    )


@app.get(
    "/metrics/retention",
    response_model=RetentionResponse,
    dependencies=[Depends(verify_api_key)],
    tags=["核心业务指标"],
)
def get_retention(
    start_date: Optional[date] = Query(default=None, description="下单起始日期 YYYY-MM-DD"),
    end_date: Optional[date] = Query(default=None, description="下单截止日期 YYYY-MM-DD"),
) -> RetentionResponse:
    """接口 2：基于 customer_unique_id 计算统计期整体复购率与按月复购率。"""
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=400, detail="start_date 不能晚于 end_date")

    overall_sql = """
    WITH cust_orders AS (
        SELECT
            c.customer_unique_id,
            COUNT(DISTINCT o.order_id) AS order_cnt
        FROM raw_orders o
        JOIN raw_customers c ON c.customer_id = o.customer_id
        WHERE o.order_status = 'delivered'
          AND (%s::DATE IS NULL OR NULLIF(o.order_purchase_timestamp, '')::DATE >= %s::DATE)
          AND (%s::DATE IS NULL OR NULLIF(o.order_purchase_timestamp, '')::DATE <= %s::DATE)
        GROUP BY c.customer_unique_id
    )
    SELECT
        COUNT(*) AS total_customers,
        COUNT(*) FILTER (WHERE order_cnt >= 2) AS repeat_customers
    FROM cust_orders;
    """

    monthly_sql = """
    WITH monthly_cust AS (
        SELECT
            TO_CHAR(NULLIF(o.order_purchase_timestamp, '')::TIMESTAMP, 'YYYY-MM') AS order_month,
            c.customer_unique_id,
            COUNT(DISTINCT o.order_id) AS order_cnt
        FROM raw_orders o
        JOIN raw_customers c ON c.customer_id = o.customer_id
        WHERE o.order_status = 'delivered'
          AND NULLIF(o.order_purchase_timestamp, '') IS NOT NULL
          AND (%s::DATE IS NULL OR NULLIF(o.order_purchase_timestamp, '')::DATE >= %s::DATE)
          AND (%s::DATE IS NULL OR NULLIF(o.order_purchase_timestamp, '')::DATE <= %s::DATE)
        GROUP BY 1, 2
    )
    SELECT
        order_month,
        COUNT(*) AS total_customers,
        COUNT(*) FILTER (WHERE order_cnt >= 2) AS repeat_customers,
        ROUND(
            100.0 * COUNT(*) FILTER (WHERE order_cnt >= 2) / NULLIF(COUNT(*), 0),
            2
        )::FLOAT AS retention_rate_pct
    FROM monthly_cust
    GROUP BY order_month
    ORDER BY order_month;
    """

    params = (start_date, start_date, end_date, end_date)
    with get_db_cursor() as cur:
        cur.execute(overall_sql, params)
        overall = cur.fetchone()
        cur.execute(monthly_sql, params)
        monthly_rows = cur.fetchall()

    total_c = int(overall["total_customers"] or 0)
    repeat_c = int(overall["repeat_customers"] or 0)
    overall_rate = round(100.0 * repeat_c / total_c, 2) if total_c > 0 else 0.0

    return RetentionResponse(
        start_date=start_date,
        end_date=end_date,
        overall_total_customers=total_c,
        overall_repeat_customers=repeat_c,
        overall_retention_rate_pct=overall_rate,
        metric_rule="仅统计 order_status='delivered'；基于 customer_unique_id，复购率=下单>=2次客户数/总下单客户数",
        monthly=[MonthlyRetentionItem(**r) for r in monthly_rows],
    )


@app.post(
    "/orders/delayed-search",
    response_model=DelayedOrdersSearchResponse,
    dependencies=[Depends(verify_api_key)],
    tags=["明细查询"],
)
def search_delayed_orders(req: DelayedOrdersSearchRequest) -> DelayedOrdersSearchResponse:
    """接口 3：多条件组合查询延迟签收订单明细（带分页与参数校验）。"""
    if req.start_date and req.end_date and req.start_date > req.end_date:
        raise HTTPException(status_code=400, detail="start_date 不能晚于 end_date")

    state_filter = req.customer_state.upper() if req.customer_state else None
    offset = (req.page - 1) * req.page_size

    base_cte = """
    WITH delayed_orders AS (
        SELECT
            o.order_id,
            COALESCE(NULLIF(TRIM(c.customer_state), ''), 'UNKNOWN') AS customer_state,
            o.order_purchase_timestamp,
            o.order_estimated_delivery_date,
            o.order_delivered_customer_date,
            ROUND(
                (
                    EXTRACT(
                        EPOCH FROM (
                            NULLIF(o.order_delivered_customer_date, '')::TIMESTAMP
                            - NULLIF(o.order_estimated_delivery_date, '')::TIMESTAMP
                        )
                    ) / 86400.0
                )::NUMERIC,
                2
            )::FLOAT AS delay_days,
            ROUND(
                COALESCE(SUM(NULLIF(oi.price, '')::NUMERIC + NULLIF(oi.freight_value, '')::NUMERIC), 0),
                2
            )::FLOAT AS order_gmv
        FROM raw_orders o
        JOIN raw_customers c ON c.customer_id = o.customer_id
        JOIN raw_order_items oi ON oi.order_id = o.order_id
        WHERE o.order_status = 'delivered'
          AND NULLIF(o.order_delivered_customer_date, '') IS NOT NULL
          AND NULLIF(o.order_estimated_delivery_date, '') IS NOT NULL
          AND (%s::TEXT IS NULL OR UPPER(TRIM(c.customer_state)) = %s::TEXT)
          AND (%s::DATE IS NULL OR NULLIF(o.order_purchase_timestamp, '')::DATE >= %s::DATE)
          AND (%s::DATE IS NULL OR NULLIF(o.order_purchase_timestamp, '')::DATE <= %s::DATE)
        GROUP BY
            o.order_id,
            c.customer_state,
            o.order_purchase_timestamp,
            o.order_estimated_delivery_date,
            o.order_delivered_customer_date
        HAVING (
            EXTRACT(
                EPOCH FROM (
                    NULLIF(o.order_delivered_customer_date, '')::TIMESTAMP
                    - NULLIF(o.order_estimated_delivery_date, '')::TIMESTAMP
                )
            ) / 86400.0
        ) >= %s
    )
    """

    filter_params = (
        state_filter,
        state_filter,
        req.start_date,
        req.start_date,
        req.end_date,
        req.end_date,
        req.min_delay_days,
    )

    with get_db_cursor() as cur:
        cur.execute(base_cte + "SELECT COUNT(*) AS total FROM delayed_orders;", filter_params)
        total = int(cur.fetchone()["total"])

        cur.execute(
            base_cte + "SELECT * FROM delayed_orders ORDER BY delay_days DESC LIMIT %s OFFSET %s;",
            filter_params + (req.page_size, offset),
        )
        rows = cur.fetchall()

    return DelayedOrdersSearchResponse(
        total=total,
        page=req.page,
        page_size=req.page_size,
        items=[DelayedOrderItem(**r) for r in rows],
    )
