from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def import_models() -> None:
    import app.models.audit_log  # noqa: F401
    import app.models.chat  # noqa: F401
    import app.models.document  # noqa: F401
    import app.models.document_job  # noqa: F401
    import app.models.feedback  # noqa: F401
    import app.models.kb_admin  # noqa: F401
    import app.models.knowledge_base  # noqa: F401
    import app.models.user  # noqa: F401
