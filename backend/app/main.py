"""FastAPI 应用入口。

提供三类接口：

* ``/`` 与 ``/health``——**骨架自检**：Neo4j 与 PostgreSQL 两个库都能连上才算就绪；
* ``/auth/*``——**L7** 注册 / 登录 / 当前用户（JWT + bcrypt，决策 #24）；
* ``/conversations/*``——**L7 最小版** 会话与消息，L5 的每一轮从这里落库（§6.1 第 ⑥ 步）。

启动：
    cd backend
    uvicorn app.main:app --reload --port 8000

验证：
    浏览器打开 http://localhost:8000/docs
    或执行          curl http://localhost:8000/health
"""

from typing import Any, Dict

from fastapi import FastAPI
from neo4j import GraphDatabase
from sqlalchemy import create_engine, text

from app.config import get_settings
from app.routers import ask as ask_router
from app.routers import admin as admin_router
from app.routers import ingredient_review as ingredient_review_router
from app.routers import auth as auth_router
from app.routers import conversations as conversations_router
from app.routers import consultations as consultations_router
from app.routers import graph_browse as graph_router
from app.routers import medicine_box as medicine_box_router
from app.routers import medication_records as medication_records_router
from app.routers import quality as quality_router
from app.routers import query as query_router

#: 健康检查里**每个数据库**的探测预算（秒）。
#:
#: 为什么必须显式设超时：驱动与连接池的默认值都很宽松
#: （Neo4j 建连 30s + 连接池等待 60s + 事务重试 30s；libpq 则完全不限），
#: 数据库不可达时 ``/health`` 会挂住好几分钟。**健康检查挂住比返回 degraded 更糟**
#: ——调用方（前端探活、容器 healthcheck、演示脚本）会被一起拖死，
#: 而且现象是"页面卡住"而不是"明确报错"，很难排查。
#:
#: 取值依据（数据库指向无进程监听的端口，实测）：
#:
#:     timeout   Neo4j   PostgreSQL(localhost)   PostgreSQL(127.0.0.1)
#:       1.0s    1.00s          4.13s                  —
#:       2.0s    2.00s          4.00s                2.00s
#:       3.0s    2.00s          6.00s                3.00s
#:
#: 两点结论：① Neo4j 驱动自己有 2s 上限，再调大没用；
#: ② **`localhost` 会解析出 IPv6 + IPv4 两个地址，超时按地址各付一次**，
#: 所以 ``config.py`` 里数据库 host 一律默认 ``127.0.0.1`` 而非 ``localhost``。
#:
#: 因此最坏情况 ≈ 2 × 2.0s = 4s（两个库依次探测），数据库正常时约 1s。
HEALTH_PROBE_TIMEOUT = 2.0

app = FastAPI(
    title="智能用药系统 API",
    description="基于 AI 与知识图谱的智能用药系统的设计与实现",
    version="0.2.0",
)

app.include_router(auth_router.router)
app.include_router(admin_router.router)
app.include_router(ingredient_review_router.router)
app.include_router(conversations_router.router)
app.include_router(consultations_router.router)
app.include_router(medicine_box_router.router)
app.include_router(medication_records_router.router)
app.include_router(ask_router.router)
app.include_router(quality_router.router)
app.include_router(query_router.router)
app.include_router(graph_router.router)


@app.on_event("startup")
def _warn_if_jwt_missing() -> None:
    """缺 ``JWT_SECRET`` 时**大声警告**，但不阻止启动。

    为什么不直接拒绝启动：``/health`` 是"数据库通不通"的探针，
    它不该因为一个认证配置缺失就变成不可用（容器 healthcheck 会跟着一起挂）。
    真正的硬失败放在**签发令牌那一刻**（`security.create_access_token`），
    那里报错信息最准确、也离问题最近。
    """
    if not get_settings().jwt_configured:
        print("⚠️  JWT_SECRET 未设置：/auth/register 与 /auth/login 会返回 500。")
        print("    补法：在 .env 里加一行 JWT_SECRET=<随机串>；")
        print("    生成：python -c \"import secrets; print(secrets.token_hex(32))\"")


@app.get("/", summary="根路径")
def root() -> Dict[str, str]:
    return {"service": "smartmed", "docs": "/docs", "health": "/health"}


def _probe_neo4j(settings) -> Dict[str, Any]:
    """探测 Neo4j 是否可查询，顺带取节点数。

    刻意不抛异常：失败原因写进返回值，让调用方能一眼看出是哪一侧断了。
    """
    status: Dict[str, Any] = {"ok": False, "uri": settings.neo4j_uri}
    driver = None
    try:
        driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
            # 单次建立连接的上限
            connection_timeout=HEALTH_PROBE_TIMEOUT,
            # 从连接池取连接的等待上限
            connection_acquisition_timeout=HEALTH_PROBE_TIMEOUT,
            # 不重试：健康检查要的是"此刻通不通"。默认会重试 30 秒，
            # 那 30 秒里即使服务其实已经好了也照样被判成不可用，没有意义。
            max_transaction_retry_time=0,
        )
        with driver.session() as session:
            record = session.run("MATCH (n) RETURN count(n) AS c").single()
            status["nodes"] = record["c"] if record else 0
        status["ok"] = True
    except Exception as exc:  # noqa: BLE001 —— 健康检查要吞掉所有异常
        status["error"] = "{0}: {1}".format(type(exc).__name__, exc)
    finally:
        if driver is not None:
            driver.close()
    return status


def _probe_postgres(settings) -> Dict[str, Any]:
    """探测 PostgreSQL 是否可连接。失败原因同样写进返回值而不抛出。"""
    status: Dict[str, Any] = {"ok": False, "database": settings.postgres_db}
    engine = None
    try:
        engine = create_engine(
            settings.postgres_dsn,
            pool_pre_ping=True,
            # libpq 的 connect_timeout 只接受整数秒
            connect_args={"connect_timeout": int(HEALTH_PROBE_TIMEOUT)},
        )
        with engine.connect() as conn:
            version = conn.execute(text("SELECT version()")).scalar()
        status["ok"] = True
        status["version"] = str(version).split(",")[0][:60]
    except Exception as exc:  # noqa: BLE001
        status["error"] = "{0}: {1}".format(type(exc).__name__, exc)
    finally:
        if engine is not None:
            engine.dispose()
    return status


@app.get("/health", summary="健康检查：验证 Neo4j 与 PostgreSQL 是否连通")
def health() -> Dict[str, Any]:
    """分别探测两个数据库。

    刻意不抛异常：即使某个库连不上也返回 200，把失败原因写在响应体里，
    这样前端和自测脚本能一眼看出是哪一侧断了，而不是只拿到一个 500。

    **无论数据库通不通，本接口都在 HEALTH_PROBE_TIMEOUT 的量级内返回。**
    """
    settings = get_settings()

    neo4j_status = _probe_neo4j(settings)
    pg_status = _probe_postgres(settings)

    both_ok = bool(neo4j_status["ok"] and pg_status["ok"])
    return {
        "status": "ok" if both_ok else "degraded",
        "neo4j": neo4j_status,
        "postgres": pg_status,
    }
