from pydantic import BaseModel, ConfigDict, Field

NAME_PATTERN = r"^[a-z][a-z0-9_]{1,40}$"
VERSION_PATTERN = r"^\d+\.\d+\.\d+$"


class SchemaRef(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    name: str = Field(pattern=NAME_PATTERN)
    schema_path: str = Field(alias="schema", min_length=1)
    schema_version: str = Field(pattern=VERSION_PATTERN)


class SeedConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generator: str = "generator.py"
    default_rows: int = Field(default=5000, ge=1, le=1_000_000)


class PackManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_version: str = Field(alias="api_version", pattern=r"^1$")
    name: str = Field(pattern=NAME_PATTERN)
    version: str = Field(pattern=VERSION_PATTERN)
    description: str = Field(min_length=10, max_length=200)
    domain: str = Field(pattern=NAME_PATTERN)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    event_types: list[SchemaRef] = Field(min_length=1)
    entity_types: list[SchemaRef] = Field(default_factory=list)
    seed: SeedConfig = Field(default_factory=SeedConfig)
