import logging
from datetime import datetime, timedelta, timezone

from neo4j import GraphDatabase
from sqlalchemy import func, select

from app.config import get_settings
from app.db import SessionLocal
from app.models import AppUser, AskMetric, Consultation, IngredientReview

log = logging.getLogger('uvicorn.error')
STAGES = {'state', 'intent', 'rewrite', 'reclassify', 'cypher', 'query', 'evidence', 'answer'}
OUTCOMES = {'ok': '成功', '澄清': '澄清', '无实体': '无实体', '领域拒答': '领域拒答'}


def record_ask(step, duration_ms, metrics):
    try:
        outcome = OUTCOMES.get(step, '失败')
        stage = None
        if outcome == '失败':
            stage = metrics.get('failed_stage')
            if stage not in STAGES:
                stage = {'白名单未过': 'cypher', '超条数上限': 'query', '执行失败': 'query'}.get(step, 'other')
        with SessionLocal.begin() as database:
            database.add(AskMetric(outcome=outcome, duration_ms=max(0, round(duration_ms)),
                                   failed_stage=stage, llm_calls=max(0, int(metrics.get('llm_calls', 0)))))
    except Exception as error:
        log.warning('ask metric unavailable: %s', type(error).__name__)


def coverage():
    settings = get_settings()
    try:
        with GraphDatabase.driver(settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password),
                                  connection_timeout=3, connection_acquisition_timeout=3,
                                  max_transaction_retry_time=0) as driver, driver.session() as session:
            return session.run('''MATCH (drug:Drug) WHERE coalesce(drug.quality,'') <> 'junk'
                WITH drug, EXISTS { MATCH (drug)-[:INTERACTS_WITH]-(:Drug) } AS direct,
                     EXISTS { MATCH (drug)-[:HAS_INGREDIENT {owner:'pharmkg-ingredient-v1',status:'verified'}]->(:Ingredient) } AS mapped
                RETURN count(*) AS total, sum(CASE WHEN direct THEN 1 ELSE 0 END) AS direct,
                       sum(CASE WHEN mapped THEN 1 ELSE 0 END) AS mapped''').single().data()
    except Exception as error:
        log.warning('coverage unavailable: %s', type(error).__name__)
        return None


def overview(database, days):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    grouped = database.execute(select(AskMetric.outcome, AskMetric.failed_stage, func.count(),
                                      func.sum(AskMetric.duration_ms), func.sum(AskMetric.llm_calls))
                               .where(AskMetric.created_at >= since)
                               .group_by(AskMetric.outcome, AskMetric.failed_stage))
    outcomes = dict.fromkeys([*OUTCOMES.values(), '失败'], 0)
    failures = {}
    elapsed = calls = 0
    for outcome, stage, count, duration, models in grouped:
        outcomes[outcome] += count
        elapsed += duration
        calls += models
        if stage:
            failures[stage] = count
    total = sum(outcomes.values())
    def count_where(condition):
        return database.scalar(select(func.count()).where(condition))

    return dict(days=days, total=total, outcomes=outcomes, failures=failures, llm_calls=calls,
                success_rate=round(100 * outcomes['成功'] / total, 2) if total else None,
                average_ms=round(elapsed / total) if total else None,
                pending_doctors=count_where((AppUser.doctor_status == 'pending') & AppUser.is_active),
                pending_ingredients=count_where(IngredientReview.status == 'pending'),
                pending_sync=count_where((IngredientReview.status == 'approved') & (IngredientReview.sync_status != 'synced')),
                consultations=dict(database.execute(select(Consultation.status, func.count()).group_by(Consultation.status)).all()),
                coverage=coverage())
