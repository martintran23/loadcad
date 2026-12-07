"""Request models for the local API. Field names follow CONTEXT.md section 6."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from loadcad.validation import require_phase1_force_direction

Finite = Annotated[float, Field(allow_inf_nan=False)]


class HoleModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    leg: Literal["vertical", "horizontal"]
    diameter_mm: Finite = Field(gt=0)
    center_across_width_mm: Finite
    center_along_leg_mm: Finite


class GeometryModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    length_mm: Finite = Field(gt=0)
    height_mm: Finite = Field(gt=0)
    width_mm: Finite = Field(gt=0)
    thickness_mm: Finite = Field(gt=0)
    fillet_radius_mm: Finite = Field(gt=0)
    holes: list[HoleModel] = Field(default_factory=list, max_length=8)


class BoundaryModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["encastre_mounting_face"]
    face_role: Literal["mounting_outer"]
    dofs: list[int]

    @field_validator("dofs")
    @classmethod
    def fixed_translations(cls, value: list[int]) -> list[int]:
        if value != [1, 2, 3]:
            raise ValueError("only translations 1, 2, and 3 may be fixed")
        return value


class LoadModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    type: Literal["normal_pressure_on_face"]
    face_role: Literal["horizontal_top"]
    force_n: Finite = Field(gt=0, alias="force_N")
    direction: list[Finite] = Field(min_length=3, max_length=3)
    gravity: Literal[False]

    @field_validator("direction")
    @classmethod
    def downward(cls, value: list[float]) -> list[float]:
        require_phase1_force_direction((value[0], value[1], value[2]))
        return value


class DesignRequestModel(BaseModel):
    """Product request. `search` stays null; this API runs one solve."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    part_family: Literal["l_bracket"]
    geometry: GeometryModel
    material_id: str = Field(min_length=1, max_length=80)
    load_case: LoadModel
    boundary_condition: BoundaryModel
    target_safety_factor: Finite = Field(gt=0)
    search: None = None
    notes: str = Field(default="", max_length=2000)


class BeamRequestModel(BaseModel):
    """Benchmark cantilever. It is not a second product part family."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: Literal[1]
    length_mm: Finite = Field(gt=0)
    width_mm: Finite = Field(gt=0)
    height_mm: Finite = Field(gt=0)
    force_n: Finite = Field(gt=0, alias="force_N")
    element_size_mm: Finite = Field(ge=1, le=20)
    direction: list[Finite] = Field(min_length=3, max_length=3)
    notes: str = Field(default="", max_length=2000)

    @field_validator("direction")
    @classmethod
    def downward(cls, value: list[float]) -> list[float]:
        require_phase1_force_direction((value[0], value[1], value[2]))
        return value
