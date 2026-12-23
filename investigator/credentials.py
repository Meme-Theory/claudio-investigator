"""What a file says about its own origin: signed content credentials, and plain tags.

Some generators put a signed label (a C2PA manifest) into the files they hand out. The signature shows
who made the label and that the file has not been changed since. Anyone can make a certificate with
any name on it, so a signature counts only if it leads to a certificate in signers/. And labelling
services on the official trust list sign what their users tell them, so only a generator's own label
settles that a file was generated.

Converting or editing a file usually drops the label. No label means nothing.

Everything is read on this machine. Suno's public checker reads the same label, but Suno's terms let
it keep what is uploaded there.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path
from typing import Any

import av
import c2pa

SIGNERS = Path(__file__).with_name("signers")

# Companies that generate music, as named in their certificates
GENERATORS = {"Google LLC", "OpenAI OpCo, LLC", "Producer.ai", "Stability AI US Services Corporation"}


def one_line(text: str) -> str:
    """Text from a file without line breaks and the codes that a terminal would obey.

    Bytes that are not UTF-8 arrive here as surrogates. Most are Western European letters in old tags.
    """
    text = re.sub("[\ud800-\udfff]", lambda m: bytes([ord(m[0]) & 0xFF]).decode("cp1252", "replace"), text)
    return re.sub(r"[\s\x00-\x1f\x7f-\x9f]+", " ", text).strip()


# ---------- signed labels ----------


@dataclass(frozen=True)
class Label:
    says: str | None  # "generated", "partly generated", or None if it does not mention AI
    software: str  # the program that wrote it
    signer: str  # the organisation named in the certificate
    genuine: bool  # the file is as it was signed, and the certificate is one we know
    problem: str | None = None  # why the label cannot be relied on, or None

    @property
    def settles(self) -> bool:
        """The generator itself says that it made this file."""
        return self.says == "generated" and self.problem is None

    def summary(self) -> str:
        says = f"says {self.says}" if self.says else "does not mention AI"
        doubt = f", but {self.problem}" if self.problem else ""
        return f"signed label by {self.signer} ({self.software}) {says}{doubt}"

    def for_the_record(self) -> Label:
        """Without names, unless a known generator signed. Whoever made the file can have written anything there."""
        known = self.genuine and self.signer in GENERATORS
        return self if known else replace(self, software="program not verified", signer="somebody other than the known generators")


@cache
def _context() -> c2pa.Context:
    signers = "\n".join((SIGNERS / name).read_text() for name in ("C2PA-TRUST-LIST.pem", "generators.pem"))
    # Certificates last a year or so. A label stays valid after that if someone trusted has dated it.
    clocks = {"trust_kind": "tsa", "trust_anchors": (SIGNERS / "C2PA-TSA-TRUST-LIST.pem").read_text()}
    offline = {"remote_manifest_fetch": False, "ocsp_fetch": False}
    return c2pa.Context.from_dict({"trust": {"trust_anchors": signers, "anchors": [clocks]}, "verify": offline})


def label(path: str | Path) -> Label | None:
    """The signed label in a file, or None if it has none. Ogg and WebM files cannot carry one."""
    damaged = Label(None, "unknown program", "an unknown signer", genuine=False, problem="it is damaged")
    context = _context()
    try:
        with open(path, "rb") as f:
            reader = c2pa.Reader.try_create(f, context=context)
            found = json.loads(reader.json()) if reader else None
    except c2pa.C2paError.NotSupported:
        return None
    except c2pa.C2paError:
        return damaged
    try:
        return _read(found, _is_sound(path)) if found else None
    except (AttributeError, KeyError, TypeError):  # anyone can write a label, with anything in it
        return damaged


def _is_sound(path: str | Path) -> bool:
    """Whether a file is a recording, and not a film or a picture. Covers have no frame rate."""
    try:
        with av.open(str(path)) as container:
            return bool(container.streams.audio) and not any(s.average_rate for s in container.streams.video)
    except av.FFmpegError:
        return False


def _read(found: dict[str, Any], is_sound: bool) -> Label:
    manifest = found["manifests"][found["active_manifest"]]
    program = (manifest.get("claim_generator_info") or [{}])[0].get("name") or manifest.get("claim_generator")
    signer = (manifest.get("signature_info") or {}).get("issuer") or "an unknown signer"
    codes = {status["code"] for status in found.get("validation_status") or []}
    if any("mismatch" in code for code in codes):
        problem = "the file was changed after it was signed"
    elif "signingCredential.expired" in codes:
        problem = "its certificate has expired and nothing shows that it was signed before that"
    elif found["validation_state"] == "Invalid":
        problem = f"it is not valid ({', '.join(sorted(codes))})"
    elif found["validation_state"] != "Trusted":
        problem = "nothing shows that the certificate is genuine"
    elif signer not in GENERATORS:
        problem = "the signer may only be passing on what a user said"
    elif not is_sound:
        problem = "it is about a film or a picture, whatever the sound is"
    else:
        problem = None
    return Label(_says(found, manifest), one_line(program or "unknown program"), one_line(signer), found["validation_state"] == "Trusted", problem)


def _says(found: dict[str, Any], active: dict[str, Any]) -> str | None:
    """"Generated" if the file itself was created by a model, "partly generated" if a model had a part in it."""
    if any(action == "c2pa.created" and source == "trainedAlgorithmicMedia" for action, source in _actions(active)):
        return "generated"
    ai = ("trainedAlgorithmicMedia", "compositeWithTrainedAlgorithmicMedia")
    if any(source in ai for manifest in found["manifests"].values() for _, source in _actions(manifest)):
        return "partly generated"
    return None


def _actions(manifest: dict[str, Any]) -> list[tuple[str, str]]:
    """What was done to the file, and with what kind of source."""
    return [
        (action.get("action", ""), action.get("digitalSourceType", "").rsplit("/", 1)[-1])
        for assertion in manifest.get("assertions", [])
        if assertion["label"].startswith("c2pa.actions")
        for action in assertion["data"].get("actions", [])
    ]


# ---------- plain tags ----------

# Tags that generators write into their files, and what to call them. Anyone can edit a tag, so it is a
# hint and no more.
GENERATOR_TAGS = {
    "comment": (r"made with suno", 'the comment "made with suno"'),
    "artist": (r"udio(?: v[\d.]+)?$", "Udio as its artist"),
    "aigc": (r'.*"Label"\s*:\s*"1"', "the mark that China requires on generated files"),
}


@dataclass(frozen=True)
class Tags:
    title: str | None = None
    isrc: str | None = None
    generator: str | None = None  # what points to a generator
    seconds: float | None = None  # length, if there is sound


def tags(path: str | Path) -> Tags:
    """What the file says it is. Empty if it cannot be read."""
    try:
        with av.open(str(path)) as container:
            found = dict(container.metadata)
            for stream in container.streams.audio[:1]:
                found |= stream.metadata
            seconds = container.duration / av.time_base if container.duration and container.streams.audio else None
    except (av.FFmpegError, OSError):
        return Tags()
    found = {name.lower(): value.strip() for name, value in found.items()}
    generator = next(
        (words for name, (pattern, words) in GENERATOR_TAGS.items() if re.match(pattern, found.get(name, ""), re.IGNORECASE | re.DOTALL)),
        None,
    )
    isrc = (found.get("isrc") or found.get("tsrc") or "").replace("-", "").upper()
    return Tags(one_line(found.get("title", "")) or None, isrc or None, generator, seconds)
