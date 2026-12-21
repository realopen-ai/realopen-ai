"""Video generation input shared by Studio and the native host bridge."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Generate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1, max_length=2000)
    image: str | None = Field(default=None, max_length=28_000_000)
    image_id: UUID | None = None
    model: str | None = Field(default=None, max_length=100)
    seconds: int = Field(default=2, ge=1, le=30, strict=True)
    seed: int | None = Field(default=None, ge=0, le=2**32 - 1)

    @model_validator(mode="after")
    def valid(self):
        if not self.prompt.strip() or (self.image is None) == (self.image_id is None):
            raise ValueError("Choose one starting image and describe its motion")
        return self
