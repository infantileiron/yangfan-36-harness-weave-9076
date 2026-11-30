from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints
from typing import Annotated, Literal

from src.constants.workflow import Decision

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
SampleId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Request):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class Import(Request):
    name: Name
    csv: Annotated[str, StringConstraints(min_length=1, max_length=1_000_000)]


class RunRequest(Request):
    dataset_id: Annotated[str, StringConstraints(min_length=36, max_length=36)]
    label: Name
    parameter: FiniteFloat


class LabelEntry(Request):
    sample_id: SampleId
    fault: Literal[0, 1]


class LabelsRequest(Request):
    labels: Annotated[list[LabelEntry], Field(min_length=1, max_length=5000)]


class RecalibrateRequest(Request):
    label: Name | None = None
    labels: Annotated[list[LabelEntry], Field(max_length=5000)] = Field(default_factory=list)


class ReviewRequest(Request):
    decision: Decision
    samples: Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=120)]], Field(max_length=500)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]
