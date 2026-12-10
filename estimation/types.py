# MODULE: storage
# PURPOSE: Задаёт общие типы денежных и числовых величин, идентификаторов и областей оценки.
# DEPENDENCIES: Decimal, Pydantic.

from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import Field, StringConstraints

Identifier = Annotated[str, StringConstraints(min_length=1)]
NonNegative = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
Fraction = Annotated[Decimal, Field(ge=0, le=1, allow_inf_nan=False)]
Margin = Annotated[Decimal, Field(ge=0, lt=1, allow_inf_nan=False)]
Count = Annotated[int, Field(strict=True, ge=0)]


class Scope(StrEnum):
    PROJECT = "project"
    VERSION_WITH_SHARED = "version_with_shared"
    VERSION_ONLY = "version_only"
