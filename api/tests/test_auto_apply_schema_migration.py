"""自动投递旧表的增量字段迁移测试。"""
from sqlalchemy import create_engine, inspect, text

from app.core import database


def test_auto_apply_column_migration_is_complete_and_idempotent(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE auto_apply_batches ("
                "id INTEGER PRIMARY KEY, user_id INTEGER, status VARCHAR(32))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE auto_apply_batch_items ("
                "id INTEGER PRIMARY KEY, batch_id INTEGER, job_id INTEGER)"
            )
        )
    monkeypatch.setattr(database, "engine", engine)

    database._migrate_auto_apply_columns()
    database._migrate_auto_apply_columns()

    inspector = inspect(engine)
    batch_columns = {column["name"] for column in inspector.get_columns("auto_apply_batches")}
    item_columns = {
        column["name"] for column in inspector.get_columns("auto_apply_batch_items")
    }
    assert {
        "cancelled_count",
        "processed_count",
        "message_template",
        "current_job_id",
        "finished_at",
    }.issubset(batch_columns)
    assert {
        "contact_message",
        "message_source",
        "message_model",
        "message_edited",
        "message_generation_error",
    }.issubset(item_columns)
