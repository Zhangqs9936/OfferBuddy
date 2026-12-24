"""Evaluation-only successful-call replay and explicit failed-attempt ledger.

No changes to application LLM implementation. Keys include exact prompts and
provider/model. Reuse is for continuing a run, never for measured latency.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evaluation.common import attempted_json, digest


class RecordedModel:
    def __init__(self, llm, directory):
        self.inner = llm
        self.directory = Path(directory)
        self.model, self.provider = llm.model, llm.provider

    def chat_json(self, system, user, **kwargs):
        key = digest([self.provider, self.model, system, user])
        def validate(value):
            if not isinstance(value, dict):
                raise ValueError("JSON object required")
        return attempted_json(self.inner, system, user, self.directory / key, validate)

    def chat_json_many(self, calls):
        with ThreadPoolExecutor(max_workers=min(4, max(1, len(calls)))) as pool:
            jobs = [pool.submit(self.chat_json, *call) for call in calls]
            return [job.result() for job in jobs]
