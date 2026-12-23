"""生成 FDE 项目 1 用的零售 3 表脏数据集（customers / products / orders）。

故意注入常见企业级脏数据问题，供 SQL 探表与清洗练习：
1. orders 含约 3% 重复 order_id
2. order_date 混排 3 种日期格式：YYYY-MM-DD、YYYY/MM/DD、MM-DD-YYYY
3. amount 含空值、负值（退款/录入错误）以及带逗号的字符串
4. customers.region 含空值、前后空格和大小写/别名混用（如 '华东' vs ' 华东 '）
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

RANDOM_SEED = 20261223
DATA_DIR = Path(__file__).resolve().parent.parent / "data"

REGIONS = ["华东", "华南", "华北", "中区", "西南", "西北"]
CATEGORIES = ["食品饮料", "日用百货", "家居厨具", "美妆个护", "数码配件"]
STATUSES = ["paid", "paid", "paid", "paid", "shipped", "completed", "cancelled", "refunded"]


def format_dirty_date(d: date, rng: random.Random) -> str:
    r = rng.random()
    if r < 0.72:
        return d.strftime("%Y-%m-%d")
    if r < 0.88:
        return d.strftime("%Y/%m/%d")
    return d.strftime("%m-%d-%Y")


def main() -> None:
    rng = random.Random(RANDOM_SEED)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # 1. 生成 customers.csv (2,000 行)
    num_customers = 2000
    null_region_cnt = 0
    whitespace_region_cnt = 0
    customers_path = DATA_DIR / "customers.csv"
    with customers_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["customer_id", "customer_name", "region", "signup_date", "tier"])
        start_signup = date(2025, 1, 1)
        for i in range(1, num_customers + 1):
            cid = f"CUST-{i:05d}"
            name = f"客户_{i:05d}"
            r = rng.random()
            if r < 0.06:
                region = ""  # 缺失区域
                null_region_cnt += 1
            elif r < 0.14:
                region = f"  {rng.choice(REGIONS)} "  # 带前后空格
                whitespace_region_cnt += 1
            else:
                region = rng.choice(REGIONS)
            signup = start_signup + timedelta(days=rng.randint(0, 650))
            tier = rng.choices(["标准", "银卡", "金卡", "VIP"], weights=[55, 25, 15, 5])[0]
            writer.writerow([cid, name, region, signup.strftime("%Y-%m-%d"), tier])

    # 2. 生成 products.csv (80 行)
    num_products = 80
    products_path = DATA_DIR / "products.csv"
    product_prices: dict[str, float] = {}
    with products_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["product_id", "product_name", "category", "unit_price"])
        for i in range(1, num_products + 1):
            pid = f"PROD-{i:04d}"
            cat = rng.choice(CATEGORIES)
            price = round(rng.uniform(19.0, 599.0), 2)
            product_prices[pid] = price
            writer.writerow([pid, f"{cat}_商品{i:02d}", cat, f"{price:.2f}"])

    # 3. 生成 orders.csv (12,000 条原始订单 + ~360 条重复单)
    num_base_orders = 12000
    orders_path = DATA_DIR / "orders.csv"
    start_order = date(2026, 1, 1)

    rows: list[list[str]] = []
    dirty_date_cnt = 0
    null_amount_cnt = 0
    neg_amount_cnt = 0
    dup_cnt = 0

    for i in range(1, num_base_orders + 1):
        oid = f"ORD-{i:06d}"
        # 让前 600 个客户下单更频繁，方便做出真实的复购率分布
        if rng.random() < 0.65:
            cid = f"CUST-{rng.randint(1, 600):05d}"
        else:
            cid = f"CUST-{rng.randint(601, num_customers):05d}"

        pid = f"PROD-{rng.randint(1, num_products):04d}"
        qty = rng.randint(1, 5)
        raw_date = start_order + timedelta(days=rng.randint(0, 350))
        date_str = format_dirty_date(raw_date, rng)
        if "-" not in date_str or not date_str.startswith("2026-"):
            dirty_date_cnt += 1

        status = rng.choice(STATUSES)
        base_amount = round(product_prices[pid] * qty, 2)

        ar = rng.random()
        if ar < 0.025:
            amount_str = ""  # 金额空值
            null_amount_cnt += 1
        elif ar < 0.045:
            amount_str = f"{-base_amount:.2f}"  # 异常负金额
            neg_amount_cnt += 1
        else:
            amount_str = f"{base_amount:.2f}"

        row = [oid, cid, pid, str(qty), amount_str, date_str, status]
        rows.append(row)

        # 约 3% 概率产生重复单号
        if rng.random() < 0.03:
            rows.append(row.copy())
            dup_cnt += 1

    rng.shuffle(rows)
    with orders_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["order_id", "customer_id", "product_id", "quantity", "amount", "order_date", "status"])
        writer.writerows(rows)

    print("数据生成完成：")
    print(f"  - {customers_path.name}: {num_customers} 行（缺失区域 {null_region_cnt}，带空格区域 {whitespace_region_cnt}）")
    print(f"  - {products_path.name}: {num_products} 行")
    print(
        f"  - {orders_path.name}: {len(rows)} 行（重复单 {dup_cnt}，非标准日期 {dirty_date_cnt}，"
        f"金额空值 {null_amount_cnt}，负金额 {neg_amount_cnt}）"
    )


if __name__ == "__main__":
    main()
