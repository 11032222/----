"""简历删除与文件文本提取回归检查。"""

import tempfile
from pathlib import Path

from docx import Document
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1.resumes import delete_resume
from app.core.database import Base
from app.models import Application, CandidateProfile, Job, Resume, User
from app.services.resume_parse_service import extract_text


def test_delete_resume_detaches_history_and_promotes_replacement():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    with tempfile.TemporaryDirectory() as temp_dir:
        try:
            user = User(username="resume-delete", password_hash="x")
            session.add(user)
            session.flush()
            old_path = Path(temp_dir) / "old.pdf"
            old_path.write_bytes(b"file")
            old = Resume(
                user_id=user.id,
                file_name="old.pdf",
                file_path=str(old_path),
                file_type="pdf",
                parse_status="SUCCESS",
                is_active=True,
            )
            replacement = Resume(
                user_id=user.id,
                file_name="new.pdf",
                file_path=str(Path(temp_dir) / "new.pdf"),
                file_type="pdf",
                parse_status="SUCCESS",
                is_active=False,
            )
            job = Job(title="测试岗位", source="mock", source_job_id="resume-delete-job")
            session.add_all([old, replacement, job])
            session.flush()
            profile = CandidateProfile(user_id=user.id, resume_id=old.id, is_current=True)
            application = Application(user_id=user.id, job_id=job.id, resume_id=old.id)
            session.add_all([profile, application])
            session.commit()

            delete_resume(old.id, db=session, current_user=user)
            session.expire_all()
            assert session.get(Resume, old.id) is None
            assert session.get(CandidateProfile, profile.id).resume_id is None
            assert session.get(Application, application.id).resume_id is None
            assert session.get(Resume, replacement.id).is_active is True
            assert not old_path.exists()
        finally:
            session.close()


def test_docx_table_text_is_extracted():
    with tempfile.TemporaryDirectory() as temp_dir:
        path = Path(temp_dir) / "resume.docx"
        document = Document()
        document.add_paragraph("张三")
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "求职意向"
        table.cell(0, 1).text = "后端工程师"
        document.save(path)
        text = extract_text(str(path), "docx")
        assert "张三" in text
        assert "后端工程师" in text
