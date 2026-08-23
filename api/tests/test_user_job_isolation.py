"""岗位主数据与用户可见关系的隔离检查。"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1.jobs import delete_job, list_jobs
from app.core.database import Base
from app.models import Job, User, UserJob


def _job(title: str, source_id: str) -> Job:
    return Job(
        title=title,
        source="zhipin",
        source_job_id=source_id,
        source_url=f"https://example.test/{source_id}",
        status="ACTIVE",
        is_active=True,
    )


def test_job_pool_isolated_and_shared_master_is_safe():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        alice = User(username="alice", password_hash="x")
        bob = User(username="bob", password_hash="x")
        session.add_all([alice, bob])
        session.flush()
        alice_only = _job("Alice 岗位", "alice-1")
        bob_only = _job("Bob 岗位", "bob-1")
        shared = _job("共享主数据岗位", "shared-1")
        session.add_all([alice_only, bob_only, shared])
        session.flush()
        session.add_all(
            [
                UserJob(user_id=alice.id, job_id=alice_only.id),
                UserJob(user_id=alice.id, job_id=shared.id),
                UserJob(user_id=bob.id, job_id=bob_only.id),
                UserJob(user_id=bob.id, job_id=shared.id),
            ]
        )
        session.commit()

        alice_result = list_jobs(keyword=None, page=1, page_size=10, db=session, current_user=alice)
        bob_result = list_jobs(keyword=None, page=1, page_size=10, db=session, current_user=bob)
        assert {row.id for row in alice_result["items"]} == {alice_only.id, shared.id}
        assert {row.id for row in bob_result["items"]} == {bob_only.id, shared.id}

        delete_job(alice_only.id, db=session, current_user=alice)
        assert list_jobs(keyword=None, page=1, page_size=10, db=session, current_user=alice)["total"] == 1
        assert list_jobs(keyword=None, page=1, page_size=10, db=session, current_user=bob)["total"] == 2
    finally:
        session.close()
