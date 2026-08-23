"""AgentTask 状态链路的离线检查。"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import User
from app.services.agent_service import create_task, set_status


def test_task_moves_from_queued_to_success():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        user = User(username="task-test", password_hash="x")
        session.add(user)
        session.commit()
        task = create_task(session, user.id, "JOB_SEARCH")
        assert task.status == "CREATED"
        task = set_status(session, task, "QUEUED")
        task = set_status(session, task, "RUNNING", progress=10)
        assert task.started_at is not None
        task = set_status(session, task, "SUCCESS", progress=100)
        assert task.finished_at is not None
    finally:
        session.close()
