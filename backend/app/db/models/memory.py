from uuid import UUID

from sqlalchemy import JSON, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models.enums import FactCategory


class PersistentFact(Base):
    __tablename__ = "persistent_facts"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    fact_text: Mapped[str] = mapped_column(Text)
    shopping_filter: Mapped[dict[str, str] | None] = mapped_column(JSON)
    category: Mapped[FactCategory] = mapped_column(default=FactCategory.other)
