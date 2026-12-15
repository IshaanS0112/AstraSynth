import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Float, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base

if TYPE_CHECKING:
    from app.models.mission import Mission

class RoverConfig(Base):
    __tablename__ = "rover_configs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    battery_capacity_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    max_traversable_slope_deg: Mapped[float] = mapped_column(Float, nullable=False)
    energy_per_meter_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    payload_mass_kg: Mapped[float] = mapped_column(Float, default=0.0)



class RoverState(Base):
    __tablename__ = "rover_states"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mission_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("missions.id"), nullable=False)
    rover_config_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rover_configs.id"), nullable=False)

    position_x: Mapped[float] = mapped_column(Float, nullable=False)
    position_y: Mapped[float] = mapped_column(Float, nullable=False)
    orientation_deg: Mapped[float] = mapped_column(Float, default=0.0)
    battery_level_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="NOMINAL")

    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    mission: Mapped["Mission"] = relationship()
    config: Mapped[RoverConfig] = relationship()

