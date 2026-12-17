from hashlib import sha256

import pytest
from pydantic import ValidationError

from workflow_versions import GraphDefinition, execute_graph


def test_graph_fans_out_and_runs_prompt_through_transport():
    workflow = GraphDefinition(name="Branch and merge", graph=[
        {"id": "model", "kind": "model", "dependencies": ["prompt"]},
        {"id": "prompt", "kind": "prompt", "dependencies": ["source", "scope"], "prompt": "Review the frozen evidence"},
        {"id": "scope", "kind": "limitations", "dependencies": ["source"]},
        {"id": "source", "kind": "evidence"},
    ])
    calls = []
    progress = []

    def transport(check_live, output_limit, evidence):
        assert check_live() and output_limit == 512
        calls.append(evidence["prompt"])
        return {
            "answer": "fixture",
            "usage": {},
            "external_calls": 0,
            "prompt_sha256": sha256(evidence["prompt"].encode()).hexdigest(),
        }

    result = execute_graph(workflow.model_dump(), {
        "instrument_id": "fixture", "as_of": "2024-01-01", "dataset_sha256": "example", "output_token_limit": 512,
    }, transport, lambda: True, lambda kind, payload: progress.append((kind, payload)))
    assert [step["id"] for step in result["steps"]] == ["source", "scope", "prompt", "model"]
    assert len(calls) == 1 and "HISTORICAL_AVAILABILITY_UNVERIFIED" in calls[0]
    assert len(progress) == 8
    assert progress[0] == ('step.started', {'node_id': 'source', 'kind': 'evidence'})
    assert progress[-1] == ('step.completed', {'node_id': 'model', 'kind': 'model'})


def test_graph_does_not_complete_failed_model():
    workflow = GraphDefinition(name='Failure', graph=[
        {'id': 'source', 'kind': 'evidence'},
        {'id': 'prompt', 'kind': 'prompt', 'dependencies': ['source'], 'prompt': 'Review'},
        {'id': 'model', 'kind': 'model', 'dependencies': ['prompt']},
    ])
    progress = []
    def fail(*args, **kwargs):
        raise ValueError('ENGINE_TIMEOUT')
    with pytest.raises(ValueError, match='ENGINE_TIMEOUT'):
        execute_graph(workflow.model_dump(), {
            'instrument_id': 'fixture', 'as_of': '2024-01-01', 'dataset_sha256': 'example', 'output_token_limit': 512,
        }, fail, lambda: True, lambda kind, payload: progress.append((kind, payload)))
    assert progress[-1] == ('step.started', {'node_id': 'model', 'kind': 'model'})


def test_graph_rejects_cycle():
    with pytest.raises(ValidationError, match="dependency cycle"):
        GraphDefinition(name="Cycle", graph=[
            {"id": "model", "kind": "model", "dependencies": ["prompt"]},
            {"id": "prompt", "kind": "prompt", "dependencies": ["model"], "prompt": "Review"},
        ])
