"""将 data/ 下的 5 份 Olist CSV 作为原始表（raw_*）导入 Postgres。

设计思路（真实 FDE 常用的 ELT 模式）：
1. 读取 .env 中的 DATABASE_URL，不把数据库密码写死在代码里。
2. 用 utf-8-sig 打开 CSV（自动剥离 Windows/Excel 常见的 UTF-8 BOM 头），动态读取表头建表。
3. 所有字段先统一存为 TEXT（先保真落地，避免脏日期/空数字导致导数中断，进库后再用 SQL 清洗）。
4. 使用 Postgres 原生 COPY 流式导入（34 万行几秒即可完成，比逐行 INSERT 快百倍）。
5. 导完立即查 COUNT(*) 核对实际落库行数。

运行方式：
    uv run python scripts/load_olist.py
"""

from __future__ import annotations

import csv
import os
from pathlib import Path

import psycopg
from psycopg import sql
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

CSV_FILES = {
    "raw_orders": DATA_DIR / "olist_orders_dataset.csv",
    "raw_order_items": DATA_DIR / "olist_order_items_dataset.csv",
    "raw_customers": DATA_DIR / "olist_customers_dataset.csv",
    "raw_products": DATA_DIR / "olist_products_dataset.csv",
    "raw_category_translation": DATA_DIR / "product_category_name_translation.csv",
}


def read_csv_headers(csv_path: Path) -> list[str]:
    """读取 CSV 第一行作为列名；utf-8-sig 会自动去掉文件开头的 BOM 隐形字符。"""
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        headers = next(reader)
    return [h.strip() for h in headers]


def create_raw_table(cur: psycopg.Cursor, table_name: str, columns: list[str]) -> None:
    """重建原始表：所有列均为 TEXT，使用 psycopg.sql.Identifier 防止 SQL 注入或特殊字符报错。"""
    cur.execute(
        sql.SQL("DROP TABLE IF EXISTS {}").format(sql.Identifier(table_name))
    )
    col_defs = sql.SQL(", ").join(
        sql.SQL("{} TEXT").format(sql.Identifier(col)) for col in columns
    )
    cur.execute(
        sql.SQL("CREATE TABLE {} ({})").format(sql.Identifier(table_name), col_defs)
    )


def copy_csv_to_table(cur: psycopg.Cursor, table_name: str, csv_path: Path) -> int:
    """通过 Postgres COPY 协议把整个 CSV 流式灌入目标表，并返回最终行数。"""
    copy_stmt = sql.SQL(
        "COPY {} FROM STDIN WITH (FORMAT csv, HEADER true)"
    ).format(sql.Identifier(table_name))

    # 同样用 utf-8-sig 读取，确保传给 Postgres 的首行表头不含 BOM 字符
    with csv_path.open("r", encoding="utf-8-sig") as f:
        with cur.copy(copy_stmt) as copy:
            while chunk := f.read(65536):  # 每次读 64KB，省内存
                copy.write(chunk)

    cur.execute(sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier(table_name)))
    return int(cur.fetchone()[0])


def main() -> None:
    # 1. 加载本地 .env 环境变量
    load_dotenv(ROOT / ".env")
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise RuntimeError("未找到 DATABASE_URL，请确认项目根目录存在 .env 文件")

    # 2. 连接 Postgres 并依次建表 + 导数
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            for table_name, csv_path in CSV_FILES.items():
                if not csv_path.exists():
                    raise FileNotFoundError(f"找不到数据文件：{csv_path}")

                headers = read_csv_headers(csv_path)
                create_raw_table(cur, table_name, headers)
                row_count = copy_csv_to_table(cur, table_name, csv_path)
                print(f"[OK] {table_name:<26} 导入 {row_count:>7} 行（{len(headers)} 列）")

        # 3. 全部成功后再统一提交事务；中间任何一步报错会自动回滚
        conn.commit()

    print("\n全部 5 张 Olist 原始表导入完成！")


if __name__ == "__main__":
    main()
