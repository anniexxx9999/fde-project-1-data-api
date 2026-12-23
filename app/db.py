"""数据库连接与配置读取模块。"""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def get_database_url() -> str:
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise RuntimeError("环境变量 DATABASE_URL 未配置，请检查 .env 或云平台配置")
    return db_url


def get_api_key() -> str:
    api_key = os.getenv("API_KEY")
    if not api_key:
        raise RuntimeError("环境变量 API_KEY 未配置，请检查 .env 或云平台配置")
    return api_key


@contextmanager
def get_db_cursor() -> Iterator[psycopg.Cursor]:
    """每次请求获取连接并返回字典游标（dict_row），查询结果直接是 dict，方便转 JSON。"""
    with psycopg.connect(get_database_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            yield cur
