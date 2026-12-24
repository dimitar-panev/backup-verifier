from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, Field


class ResticTarget(BaseModel):
    name: str
    type: Literal["restic"]
    repo_path: str
    password_env: str
    max_rpo_hours: int = Field(default=24, gt=0)
    expected_file: str


class TableExpectation(BaseModel):
    table: str = Field(..., min_length=1)
    min_rows: int = Field(default=1, ge=0)


class PostgresTarget(BaseModel):
    name: str
    type: Literal["postgres"]
    backup_path: str
    password_env: str
    max_rpo_hours: int = Field(default=24, gt=0)
    pg_host: str = "127.0.0.1"
    pg_port: int = Field(default=5432, ge=1, le=65535)
    pg_user: str = "postgres"
    pg_database: str = "postgres"
    expected_tables: list[TableExpectation] = Field(..., min_length=1)


BackupTarget = Annotated[ResticTarget | PostgresTarget, Field(discriminator="type")]


class Settings(BaseModel):
    version: str
    targets: list[BackupTarget]


def load_config(config_path: Path) -> Settings:
    """Loads and validates the YAML configuration file using Pydantic."""
    if not config_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")

    with open(config_path, "r") as f:
        raw_data = yaml.safe_load(f)

    return Settings(**raw_data)
