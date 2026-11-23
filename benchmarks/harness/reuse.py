"""``--reuse RESULTS.json``: take a segment's answer from an earlier run instead of paying for it again.

A segment is reused only when everything that could change its answer is the same as before:

- the same model label, and the same producer identity as served (for Ollama, the model's digest);
- the same prompt revision and digest, and the same decoding settings (batching bounds aside, since a
  segment is one request);
- the same request text (the segment's template with special terms protected) and the same glossary bytes;
- and the earlier answer was ``translated`` with Ayvu's strict check passed.

Anything else (a failure, a recovered answer, a changed segment or identity) is translated again. A report of
version 2 records each request's SHA-256 and the glossary's. A version 1 report does not, so its corpus is read
back from git at the report's commit and accepted only when its SHA-256 is the one the report names; when it
cannot be, nothing of that report is reused. Earlier text is read from the report and never sent anywhere.

The dry run cannot ask a server for the producer identity, so it matches by label, prompt, request and
glossary only, and says so; the run itself checks the whole identity.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Callable

from .chrf import sentence_chrf
from .corpus import Corpus, CorpusError, Segment, load_corpus
from .metrics import TRANSLATED, SegmentResult, glossary_adherence

REPORT_SCHEMA = "ayvu-provider-evaluation"
_IGNORED_PARAMETERS = ("batch_",)  # how units are grouped, not what a model is asked; a segment is one request
History = Callable[[str, str], bytes | None]  # (commit, repository path) -> the file's bytes, or None


class ReuseError(ValueError):
    """An earlier results file that cannot be read as one of this harness's reports."""


@dataclass(frozen=True)
class EarlierModel:
    run_id: str
    label: str
    identity: dict
    segments: dict[str, dict]
    requests: dict[str, str]  # segment id -> request SHA-256; empty when the corpus could not be verified
    glossary_sha256: str | None


def git_history(repository: Path) -> History:
    def read(commit: str, path: str) -> bytes | None:
        try:
            done = subprocess.run(["git", "-C", str(repository), "show", f"{commit}:{path}"], capture_output=True,
                                  timeout=30, check=True)
        except (OSError, subprocess.SubprocessError):
            return None
        return done.stdout
    return read


def _recovered_requests(data: dict, history: History) -> tuple[dict[str, str], str | None]:
    """A version 1 report's request hashes, from its corpus at its commit, when that corpus is the one it names."""
    commit = str(data.get("run", {}).get("ayvu_commit", ""))
    manifest = history(commit, "benchmarks/corpus/manifest.json") if commit and commit != "unknown" else None
    if manifest is None:
        return {}, None
    try:
        glossary_name = json.loads(manifest)["glossary"]
    except (ValueError, KeyError, TypeError):
        return {}, None
    glossary = history(commit, f"benchmarks/corpus/{glossary_name}")
    if glossary is None or hashlib.sha256(manifest + b"\0" + glossary).hexdigest() != data["corpus"].get("sha256"):
        return {}, None
    with tempfile.TemporaryDirectory(prefix="ayvu-eval-reuse-") as directory:
        (Path(directory) / "manifest.json").write_bytes(manifest)
        (Path(directory) / glossary_name).write_bytes(glossary)
        try:
            corpus = load_corpus(Path(directory))
        except (CorpusError, ValueError, KeyError):
            return {}, None
    return {segment.id: segment.request_sha256 for segment in corpus.segments}, corpus.glossary_sha256


def load_earlier(path: Path, history: History) -> tuple[list[EarlierModel], str | None]:
    """The models of one earlier report, and a note when none of its segments can be verified."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("schema") != REPORT_SCHEMA or data.get("version") not in (1, 2):
            raise ReuseError(f"{path} is not a results file of this harness")
        run_id = str(data["run"]["run_id"])
        if data["version"] == 1:
            requests, glossary = _recovered_requests(data, history)
        else:
            requests, glossary = None, data["corpus"].get("glossary_sha256")
        models = []
        for model in data["models"]:
            segments = {item["segment_id"]: item for item in model["segments"]}
            known = requests if requests is not None else {key: item.get("request_sha256") for key, item in segments.items()}
            models.append(EarlierModel(run_id, model["identity"]["spec"], model["identity"], segments,
                                       {key: value for key, value in known.items() if value}, glossary))
    except (OSError, ValueError, KeyError, TypeError) as error:
        if isinstance(error, ReuseError):
            raise
        raise ReuseError(f"{path} could not be read as a results file") from None
    note = None
    if data["version"] == 1 and not requests:
        note = f"{Path(path).name}: its corpus could not be verified at commit {data['run'].get('ayvu_commit')}; nothing of it is reused"
    return models, note


def _parameters(identity: dict) -> list:
    return sorted(item for item in identity.get("generation_parameters") or ()
                  if not str(item[0]).startswith(_IGNORED_PARAMETERS))


def same_identity(earlier: dict, current: dict, *, full: bool) -> bool:
    """``full`` adds what only a prepared model knows: the producer as served and the decoding settings."""
    if (earlier.get("prompt_revision"), earlier.get("prompt_digest")) != (
            current.get("prompt_revision"), current.get("prompt_digest")):
        return False
    return not full or (earlier.get("producer") == current.get("producer")
                        and _parameters(earlier) == _parameters(current))


def rescored(record: dict, segment: Segment, run_id: str) -> SegmentResult:
    """The earlier answer, measured again against this corpus's reference and glossary checks: an earlier
    score is never trusted, since a reference may have been reviewed since."""
    names = {item.name for item in fields(SegmentResult)}
    result = SegmentResult(**{key: value for key, value in record.items() if key in names})
    result.reference, result.reused_from = segment.reference, run_id
    result.request_sha256 = segment.request_sha256
    result.chrf = None if segment.reference is None else sentence_chrf(result.output_text or "", segment.reference)
    result.glossary_provider = result.glossary_final = None
    if segment.has_glossary_checks:
        result.glossary_provider = glossary_adherence(result.raw_text or "", segment.required, segment.forbidden)
        result.glossary_final = glossary_adherence(result.output_text or "", segment.required, segment.forbidden)
    return result


def find(earlier: list[EarlierModel], label: str, identity: dict, segment: Segment, corpus: Corpus, *,
         full: bool) -> tuple[EarlierModel, dict] | None:
    """The first earlier answer for this segment that may be reused, in the order the files were given."""
    for model in earlier:
        record = model.segments.get(segment.id)
        if (model.label != label or record is None or model.glossary_sha256 != corpus.glossary_sha256
                or model.requests.get(segment.id) != segment.request_sha256):
            continue
        if record.get("status") != TRANSLATED or record.get("strict_pass") is not True:
            continue
        if same_identity(model.identity, identity, full=full):
            return model, record
    return None


def reuser(earlier: list[EarlierModel], label: str, identity: dict, corpus: Corpus) -> Callable[[Segment], SegmentResult | None]:
    """``run_model``'s lookup for one prepared model: the full identity is checked."""
    def lookup(segment: Segment) -> SegmentResult | None:
        found = find(earlier, label, identity, segment, corpus, full=True)
        return None if found is None else rescored(found[1], segment, found[0].run_id)
    return lookup
