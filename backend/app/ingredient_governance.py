"""后台审核到 Neo4j 的受控桥接；图谱失败不回滚已记录的批准决定。"""
from pathlib import Path
import logging
import sys

from neo4j import GraphDatabase
from sqlalchemy import func, select, update

from app.config import get_settings
from app.db import SessionLocal
from app.models import IngredientReview

SCRIPTS = Path(__file__).resolve().parents[2] / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
from ddinter_io import load_mapping, load_records  # noqa: E402
from ingredient_governance import MappingError, sync_approved, validate_formula

log = logging.getLogger('uvicorn.error')


class EvidenceUnavailable(Exception):
    pass


class GraphUnavailable(Exception):
    pass


def load_evidence():
    try:
        return load_mapping(), load_records()
    except (OSError, KeyError, ValueError) as exc:
        raise EvidenceUnavailable('服务器缺少可读取的本地 DDInter 原始数据，暂时无法核验；请检查数据文件后重试') from exc


def validate_record(row):
    mapping, records = load_evidence()
    return validate_formula(row, mapping, records)


def write_to_graph(row, *, apply=True):
    mapping, records = load_evidence()
    settings = get_settings()
    connection = GraphDatabase.driver(settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password),
                                      connection_timeout=4, connection_acquisition_timeout=4,
                                      max_transaction_retry_time=0)
    try:
        with connection.session() as session:
            execute = session.execute_write if apply else session.execute_read
            execute(sync_approved, row, mapping, records, apply)
    except MappingError:
        raise
    except Exception as exc:
        log.warning('ingredient graph sync unavailable: %s', type(exc).__name__)
        raise GraphUnavailable('图谱暂不可用，请检查 Neo4j 连接后重试') from exc
    finally:
        connection.close()


def approved_mapping_rows():
    with SessionLocal() as db:
        rows = db.scalars(select(IngredientReview).where(IngredientReview.status == 'approved').order_by(IngredientReview.id)).all()
        return [dict(drug=row.drug, components=row.components, complete=row.complete,
                     ingredient=row.ingredient, english=row.english,
                     ddinter_id=row.ddinter_id, source=row.source, status='verified') for row in rows]


def mark_governance_synced(rows):
    with SessionLocal.begin() as db:
        db.execute(update(IngredientReview).where(IngredientReview.status == 'approved',
                   IngredientReview.drug.in_([row['drug'] for row in rows])).values(
            sync_status='synced', synced_at=func.now(), sync_error=None))


def baseline_rows():
    import csv
    path = Path(__file__).resolve().parents[2] / 'data' / 'processed' / 'ingredient_review.csv'
    try:
        with path.open(encoding='utf-8-sig', newline='') as source:
            return [row for row in csv.DictReader(source) if row['status'] == 'verified']
    except OSError as exc:
        raise EvidenceUnavailable('本地基线成分清单不可读，暂时无法核验') from exc


def verified_csv_drugs():
    return {row['drug'].strip() for row in baseline_rows()}
