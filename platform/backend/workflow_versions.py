"""Workspace-scoped research workflows and immutable prompt revisions."""
import json
from graphlib import CycleError, TopologicalSorter
from hashlib import sha256
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text


class Definition(BaseModel, extra="forbid"):
    name: str = Field(min_length=1, max_length=80)
    nodes: list[Literal["evidence", "prompt", "limitations"]] = Field(min_length=2, max_length=3)
    prompt: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def valid_pipeline(self):
        if not self.name.strip() or not self.prompt.strip():
            raise ValueError("Name and prompt must contain text")
        if self.nodes[0] != "evidence" or "prompt" not in self.nodes or len(set(self.nodes)) != len(self.nodes):
            raise ValueError("Start with evidence and include the prompt exactly once")
        return self


class GraphNode(BaseModel, extra="forbid"):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")
    kind: Literal["evidence", "prompt", "model", "limitations"]
    dependencies: list[str] = Field(default_factory=list, max_length=12)
    prompt: str | None = Field(default=None, max_length=2000)


MAX_MODEL_NODES = 3
RUN_MODES = ["deepseek_live", "replay"]


class GraphDefinition(BaseModel, extra="forbid"):
    name: str = Field(min_length=1, max_length=80)
    graph: list[GraphNode] = Field(min_length=2, max_length=12)
    # Every model node calls DeepSeek; the flag is kept so published definitions stay readable.
    allow_live: bool = True

    @model_validator(mode="after")
    def valid_graph(self):
        nodes = {node.id: node for node in self.graph}
        if not self.name.strip() or len(nodes) != len(self.graph):
            raise ValueError("Use a nonempty name and unique node identifiers")
        model_nodes = [node for node in self.graph if node.kind == "model"]
        if not model_nodes:
            raise ValueError("Include a model node")
        if len(model_nodes) > MAX_MODEL_NODES:
            raise ValueError("Graph workflows support at most 3 model nodes")
        for node in self.graph:
            deps = node.dependencies
            if len(set(deps)) != len(deps) or any(dependency not in nodes for dependency in deps):
                raise ValueError("Dependencies must be unique existing nodes")
            if node.kind == "evidence" and deps:
                raise ValueError("Evidence nodes have no dependencies")
            if node.kind == "prompt" and (not deps or not (node.prompt or "").strip()):
                raise ValueError("Prompt nodes require input and text")
            if node.kind != "prompt" and node.prompt is not None:
                raise ValueError("Only prompt nodes accept prompt text")
            if node.kind == "model" and (len(deps) != 1 or nodes[deps[0]].kind != "prompt"):
                raise ValueError("Model nodes require exactly one prompt node")
        try:
            tuple(TopologicalSorter({node.id: node.dependencies for node in self.graph}).static_order())
        except CycleError as error:
            raise ValueError("Workflow contains a dependency cycle") from error
        return self


def publish(db, space, user, definition):
    db.execute(text("SELECT id FROM workspaces WHERE id=:space FOR UPDATE"), dict(space=space))
    version = db.scalar(text("""
        SELECT coalesce(max(version), 0) + 1 FROM analysis_workflow_versions WHERE workspace_id=:space
    """), dict(space=space))
    identifier = db.scalar(text("""
        INSERT INTO analysis_workflow_versions (workspace_id, created_by, version, definition)
        VALUES (:space, :user, :version, CAST(:definition AS jsonb)) RETURNING id
    """), dict(space=space, user=user, version=version, definition=definition.model_dump_json()))
    return str(identifier)


def as_item(row):
    """Linear definitions have no model node and graphs over the node limit cannot run; both stay listed as retired."""
    defn = row.definition or {}
    graph = defn.get("graph") or []
    runnable = bool(graph) and len([n for n in graph if n.get("kind") == "model"]) <= MAX_MODEL_NODES
    return dict(id=str(row.id), version=row.version, engine="model-workflow",
                modes=list(RUN_MODES) if runnable else [], retired=not runnable, **defn)


def list_for_workspace(db, space):
    return [as_item(row) for row in db.execute(text("""
        SELECT id, version, definition FROM analysis_workflow_versions
        WHERE workspace_id=:space ORDER BY version DESC LIMIT 50
    """), dict(space=space))]


def get(db, space, identifier):
    try:
        identifier = UUID(identifier)
    except ValueError:
        return None
    row = db.execute(text("""
        SELECT id, version, definition FROM analysis_workflow_versions WHERE workspace_id=:space AND id=:id
    """), dict(space=space, id=identifier)).first()
    return as_item(row) if row else None


def execute_graph(workflow, inputs, run_model, check_live, on_progress=None):
    nodes = {node["id"]: node for node in workflow["graph"]}
    sequence = TopologicalSorter({key: node["dependencies"] for key, node in nodes.items()})
    evidence = {key: inputs[key] for key in ("instrument_id", "as_of", "dataset_sha256")}
    outputs = {}
    steps = []
    for key in sequence.static_order():
        if not check_live():
            raise ValueError("ANALYSIS_STOPPED")
        node = nodes[key]
        kind = node["kind"]
        if on_progress:
            on_progress('step.started', {'node_id': key, 'kind': kind})
        dependencies = {identifier: outputs[identifier] for identifier in node["dependencies"]}
        if kind == "evidence":
            result = evidence
        elif kind == "prompt":
            result = {"rendered_prompt": node["prompt"] + "\n" + json.dumps(dependencies, sort_keys=True)}
        elif kind == "model":
            rendered = next(iter(dependencies.values()))["rendered_prompt"]
            if len(rendered.encode("utf-8")) > 16000:
                raise ValueError("WORKFLOW_PROMPT_LIMIT")
            response = run_model(check_live, inputs["output_token_limit"],
                                 evidence={"kind": "workflow_prompt", "prompt": rendered}, node_id=key)
            if response.get("prompt_sha256") != sha256(rendered.encode("utf-8")).hexdigest():
                raise ValueError("WORKFLOW_PROMPT_MISMATCH")
            result = {k: response[k] for k in ("answer", "usage", "prompt_sha256", "external_calls")}
        else:
            result = {"limitations": ["LIVE_WORKFLOW_BOUNDED", "HISTORICAL_AVAILABILITY_UNVERIFIED", "NOT_INVESTMENT_ADVICE"]}
        outputs[key] = result
        steps.append({"id": key, "node": kind, "output": result})
        if on_progress:
            on_progress('step.completed', {'node_id': key, 'kind': kind})
    return {"mode": "deepseek_workflow", "steps": steps}
