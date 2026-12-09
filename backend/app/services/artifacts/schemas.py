"""Artifact edit contracts shared by HTTP routes and agent tools."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.artifacts.limits import MAX_SOURCE


class SectionEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    section_id: str = Field(min_length=1, max_length=128)
    operation: Literal["replace", "delete"] = "replace"
    content: str | None = Field(default=None, min_length=1, max_length=MAX_SOURCE)

    @model_validator(mode="after")
    def validate_operation(self):
        if self.operation == "delete":
            if self.content is not None:
                raise ValueError("Delete operations must omit content")
        elif self.content is None or not self.content.strip():
            raise ValueError("Replace operations require nonempty content")
        return self


class UpdateArtifact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    changes: list[SectionEdit] = Field(min_length=1, max_length=20)


class RestoreArtifact(BaseModel):
    expected_version: int = Field(ge=1)
    version: int = Field(ge=1)
