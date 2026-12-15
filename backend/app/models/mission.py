import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String, Float, Integer, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.enums import MissionStatus

if TYPE_CHECKING:  # avoids a circular import at runtime
    from app.models.path import RoverPath
    from app.models.report import MissionRiskReport


class Mission(Base):
    __tablename__ = "missions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    terrain_image_path: Mapped[str] = mapped_column(String(500), nullable=False)
    terrain_source: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(30), nullable=False, default=MissionStatus.PENDING)

    # V3: Mission parameters
    objectives: Mapped[dict | None] = mapped_column(JSONB)
    constraints: Mapped[dict | None] = mapped_column(JSONB)
    power_budget_wh: Mapped[float | None] = mapped_column(Float)
    time_budget_s: Mapped[float | None] = mapped_column(Float)
    risk_tolerance: Mapped[float | None] = mapped_column(Float)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    terrain_analysis: Mapped["TerrainAnalysis | None"] = relationship(
        back_populates="mission", uselist=False, cascade="all, delete-orphan"
    )
    paths: Mapped[list["RoverPath"]] = relationship(
        back_populates="mission", cascade="all, delete-orphan", order_by="RoverPath.planned_at"
    )
    reports: Mapped[list["MissionRiskReport"]] = relationship(
        back_populates="mission",
        cascade="all, delete-orphan",
        order_by="MissionRiskReport.generated_at",
    )


class TerrainAnalysis(Base):
    # ... (keep existing fields)
    mission: Mapped[Mission] = relationship(back_populates="terrain_analysis")


class ScienceTarget(Base):
    __tablename__ = "science_targets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mission_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("missions.id"), nullable=False)

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    pos_x: Mapped[float] = mapped_column(Float, nullable=False)
    pos_y: Mapped[float] = mapped_column(Float, nullable=False)
    scientific_value: Mapped[float] = mapped_column(Float, default=0.5)
    priority: Mapped[int] = mapped_column(Integer, default=1)
    observation_duration_s: Mapped[float] = mapped_column(Float, default=1800.0)

    mission: Mapped[Mission] = relationship()

