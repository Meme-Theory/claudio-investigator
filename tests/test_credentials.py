"""Signed labels and tags. The certificates are made here, so nothing expires with time."""

from __future__ import annotations

import datetime
import io
import json
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

av = pytest.importorskip("av")
c2pa = pytest.importorskip("c2pa")

from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature  # noqa: E402
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID  # noqa: E402

from investigator import credentials  # noqa: E402

FIXTURES = Path(__file__).with_name("fixtures")

GENERATED = {"action": "c2pa.created", "digitalSourceType": "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"}
WITH_AI_PARTS = {"action": "c2pa.created", "digitalSourceType": "http://cv.iptc.org/newscodes/digitalsourcetype/compositeWithTrainedAlgorithmicMedia"}
RECORDED = {"action": "c2pa.created", "digitalSourceType": "http://cv.iptc.org/newscodes/digitalsourcetype/digitalCapture"}


class Signer:
    """An authority with one customer, who signs files."""

    def __init__(self, customer: str, authority: str = "Some Authority", lasts=datetime.timedelta(days=30)) -> None:
        self.key, root_key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
        self.root = self._certificate(authority, root_key, authority, root_key, datetime.timedelta(days=3650))
        self.certificate = self._certificate(customer, self.key, authority, root_key, lasts)

    @staticmethod
    def _certificate(owner: str, key, issuer: str, issuer_key, lasts: datetime.timedelta) -> str:
        own = key is issuer_key
        today = datetime.datetime.now(datetime.UTC)
        usage = dict.fromkeys(["content_commitment", "key_encipherment", "data_encipherment", "key_agreement", "encipher_only", "decipher_only"], False)
        names = [x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, n), x509.NameAttribute(NameOID.COMMON_NAME, n)]) for n in (owner, issuer)]
        builder = (
            x509.CertificateBuilder(names[1], names[0], key.public_key(), x509.random_serial_number())
            .not_valid_before(today - datetime.timedelta(days=1))
            .not_valid_after(today + lasts)
            .add_extension(x509.BasicConstraints(ca=own, path_length=None), critical=True)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.KeyUsage(digital_signature=not own, key_cert_sign=own, crl_sign=own, **usage), critical=True)
        )
        if not own:
            builder = builder.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=False)
        return builder.sign(issuer_key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()

    def _sign(self, data: bytes) -> bytes:
        return b"".join(n.to_bytes(32, "big") for n in decode_dss_signature(self.key.sign(data, ec.ECDSA(hashes.SHA256()))))

    def write(self, path: Path, action: dict, *more: dict, content: bytes | None = None) -> Path:
        """A signed file: a second of silence, or this content. `more` goes into the label as it is."""
        plain, signed = io.BytesIO(content or b""), io.BytesIO()
        if content is None:
            with wave.open(plain, "wb") as f:
                f.setparams((1, 2, 44_100, 0, "NONE", ""))
                f.writeframes(bytes(2 * 44_100))
            plain.seek(0)
        kind = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".mp4": "video/mp4"}[path.suffix]
        actions = {"label": "c2pa.actions", "data": {"actions": [action]}}
        manifest = {"claim_generator_info": [{"name": "Some Program"}], "format": kind, "assertions": [actions, *more]}
        signer = c2pa.Signer.from_callback(self._sign, c2pa.C2paSigningAlg.ES256, self.certificate + self.root)
        c2pa.Builder(json.dumps(manifest)).sign(signer, kind, plain, signed)
        path.write_bytes(signed.getvalue())
        return path


@pytest.fixture
def trust(monkeypatch, tmp_path):
    """Replaces the lists of known signers and of services that date a signature."""

    def only(*signers: Signer, clocks: str = "") -> None:
        folder = tmp_path / "signers"
        folder.mkdir(exist_ok=True)
        (folder / "C2PA-TRUST-LIST.pem").write_text("".join(s.root for s in signers))
        (folder / "C2PA-TSA-TRUST-LIST.pem").write_text(clocks)
        (folder / "generators.pem").write_text("")
        monkeypatch.setattr(credentials, "SIGNERS", folder)
        credentials._context.cache_clear()

    yield only
    credentials._context.cache_clear()


def test_a_generators_own_label_settles_the_question(trust, tmp_path):
    google = Signer("Google LLC")
    trust(google)
    label = credentials.label(google.write(tmp_path / "a.wav", GENERATED))
    assert label == credentials.Label("generated", "Some Program", "Google LLC", genuine=True)
    assert label.settles
    assert label.summary() == "signed label by Google LLC (Some Program) says generated"


def test_anyone_can_put_a_name_on_a_certificate(trust, tmp_path):
    trust(Signer("Google LLC"))
    label = credentials.label(Signer("Google LLC").write(tmp_path / "a.wav", GENERATED))
    assert label.says == "generated" and not label.settles
    assert "nothing shows that the certificate is genuine" in label.summary()
    assert "Google" not in label.for_the_record().summary(), "a record repeats no name that nobody has verified"


def test_a_labelling_service_only_passes_on_what_it_was_told(trust, tmp_path):
    service = Signer("Some Labelling Service", "Google LLC")  # the authority's name does not count
    trust(service)
    label = credentials.label(service.write(tmp_path / "a.wav", GENERATED))
    assert (label.signer, label.settles) == ("Some Labelling Service", False)
    assert "passing on what a user said" in label.problem


def test_a_damaged_label(trust, tmp_path):
    google = Signer("Google LLC")
    trust(google)
    path = google.write(tmp_path / "a.wav", GENERATED)
    content = bytearray(path.read_bytes())
    content[content.index(b"c2pa.claim") + 40] ^= 255
    path.write_bytes(content)
    label = credentials.label(path)
    assert label and not label.genuine and label.problem and not label.settles


def test_a_label_with_anything_in_it(trust, tmp_path):
    """The signing library refuses to write this, but anyone can edit the file afterwards."""
    trust(Signer("Google LLC"))
    path = Signer("Anyone").write(tmp_path / "a.wav", GENERATED, {"label": "c2pb.actions.x", "data": {"actions": None}})
    path.write_bytes(path.read_bytes().replace(b"c2pb.actions.x", b"c2pa.actions.x"))
    assert credentials.label(path).problem == "it is damaged"


def test_a_file_that_was_changed_after_signing(trust, tmp_path):
    google = Signer("Google LLC")
    trust(google)
    path = google.write(tmp_path / "a.wav", GENERATED)
    content = bytearray(path.read_bytes())
    content[content.index(b"data") + 1_000] ^= 1
    path.write_bytes(content)
    label = credentials.label(path)
    assert not label.settles
    assert "changed after it was signed" in label.problem


def test_a_dated_label_outlives_its_certificate(trust, monkeypatch):
    """The certificate behind this file lasted 20 seconds, and a public service dated the signature within them."""
    roots = (FIXTURES / "stamped.pem").read_text()
    monkeypatch.setattr(credentials, "GENERATORS", {"Some Generator"})
    trust(SimpleNamespace(root=roots), clocks=roots)
    assert credentials.label(FIXTURES / "stamped.png").problem == "it is about a film or a picture, whatever the sound is"
    trust(SimpleNamespace(root=roots))
    assert "certificate has expired" in credentials.label(FIXTURES / "stamped.png").problem


@pytest.mark.parametrize(("action", "says"), [(WITH_AI_PARTS, "partly generated"), (RECORDED, None)])
def test_labels_that_do_not_say_generated(trust, tmp_path, action, says):
    google = Signer("Google LLC")
    trust(google)
    label = credentials.label(google.write(tmp_path / "a.wav", action))
    assert (label.says, label.problem, label.settles) == (says, None, False)


def write_audio(path: Path, codec: str, **tags: str) -> Path:
    with av.open(str(path), "w") as out:
        out.metadata.update(tags)
        stream = out.add_stream(codec, rate=48_000, layout="stereo")
        frame = av.AudioFrame(format=stream.codec_context.format.name, layout="stereo", samples=48_000)
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        frame.sample_rate = 48_000
        frame.pts = 0
        for part in (frame, None):
            out.mux(stream.encode(part))
    return path


def write_film(path: Path, sound: bool) -> Path:
    with av.open(str(path), "w") as out:
        streams = [out.add_stream("mpeg4", rate=5)]
        streams[0].codec_context.width = streams[0].codec_context.height = 64
        streams[0].codec_context.pix_fmt = "yuv420p"
        frames = [[av.VideoFrame(64, 64, "yuv420p") for _ in range(10)]]
        if sound:
            streams.append(out.add_stream("aac", rate=48_000, layout="stereo"))
            silence = av.AudioFrame(format="fltp", layout="stereo", samples=96_000)
            silence.sample_rate = 48_000
            for plane in silence.planes:
                plane.update(bytes(plane.buffer_size))
            frames.append([silence])
        for stream, parts in zip(streams, frames, strict=True):
            for part in (*parts, None):
                out.mux(stream.encode(part))
    return path


@pytest.mark.parametrize("sound", [True, False])
def test_a_label_on_a_film_says_nothing_about_its_sound(trust, tmp_path, sound):
    google = Signer("Google LLC")
    trust(google)
    film = write_film(tmp_path / "film.mp4", sound)
    label = credentials.label(google.write(tmp_path / "a.mp4", GENERATED, content=film.read_bytes()))
    assert (label.says, label.settles) == ("generated", False)
    assert "about a film" in label.problem
    assert (credentials.tags(film).seconds is not None) == sound


def test_a_cover_does_not_make_a_film(trust, tmp_path):
    google = Signer("Google LLC")
    trust(google)
    picture = b"\0image/png\0\x03\0" + (FIXTURES / "stamped.png").read_bytes()
    frame = b"APIC" + len(picture).to_bytes(4, "big") + b"\0\0" + picture
    size = bytes(len(frame) >> shift & 127 for shift in (21, 14, 7, 0))
    song = write_audio(tmp_path / "song.mp3", "libmp3lame").read_bytes()
    content = b"ID3\x03\0\0" + size + frame + song[song.index(b"\xff\xfb") :]
    path = google.write(tmp_path / "a.mp3", GENERATED, content=content)
    with av.open(str(path)) as container:
        assert len(container.streams.video) == 1
    assert credentials.label(path).settles


@pytest.mark.parametrize(("name", "codec"), [("a.mp3", "libmp3lame"), ("a.flac", "flac"), ("a.ogg", "libopus"), ("a.txt", None)])
def test_files_without_a_label(tmp_path, name, codec):
    path = write_audio(tmp_path / name, codec) if codec else tmp_path / name
    if codec is None:
        path.write_text("not audio")
    assert credentials.label(path) is None


def test_tags(tmp_path):
    path = write_audio(tmp_path / "a.mp3", "libmp3lame", title="Night Drive", artist="Some Name", ISRC="US-S1Z-24-00001")
    tags = credentials.tags(path)
    assert (tags.title, tags.isrc, tags.generator) == ("Night Drive", "USS1Z2400001", None)
    assert tags.seconds == pytest.approx(1, abs=0.1)
    assert credentials.tags(tmp_path / "missing.mp3") == credentials.Tags()


def test_tags_that_are_not_utf_8(tmp_path):
    title = "Caf\u00e9 Ol\u00e9".encode("latin-1") + b"\0\0"
    info = b"INFOINAM" + len(title).to_bytes(4, "little") + title
    path = tmp_path / "a.wav"
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 44_100, 0, "NONE", ""))
        f.writeframes(bytes(2 * 44_100))
    content = path.read_bytes()[8:] + b"LIST" + len(info).to_bytes(4, "little") + info
    path.write_bytes(b"RIFF" + len(content).to_bytes(4, "little") + content)
    assert credentials.tags(path).title == "Caf\u00e9 Ol\u00e9"
    assert credentials.one_line("a\ud83d b\udce9").encode() == b"a= b\xc3\xa9", "always text that can be printed"


def test_text_from_a_file_cannot_break_the_output(trust, tmp_path):
    path = write_audio(tmp_path / "a.mp3", "libmp3lame", title="Night\n::error::Drive\x1b[31m")
    assert credentials.tags(path).title == "Night ::error::Drive [31m"
    label = credentials.label(Signer("Google\nLLC\x1b[2J").write(tmp_path / "a.wav", GENERATED))
    assert label.signer == "Google LLC [2J" and not label.settles


@pytest.mark.parametrize(
    ("tag", "words"),
    [
        ({"comment": "made with suno; id=0123"}, 'the comment "made with suno"'),
        ({"artist": "Udio v1.5"}, "Udio as its artist"),
        ({"AIGC": '{"Label":"1","ContentProducer":"x"}'}, "the mark that China requires on generated files"),
        ({"comment": "not made with suno", "artist": "Udio Fans"}, None),
    ],
)
def test_tags_that_point_to_a_generator(tmp_path, tag, words):
    assert credentials.tags(write_audio(tmp_path / "a.flac", "flac", **tag)).generator == words


def test_the_signers_in_this_repository_can_be_read():
    found = {path.name: x509.load_pem_x509_certificates(path.read_bytes()) for path in credentials.SIGNERS.glob("*.pem")}
    assert {name for name, certificates in found.items() if certificates} == {"C2PA-TRUST-LIST.pem", "C2PA-TSA-TRUST-LIST.pem", "generators.pem"}
    credentials._context.cache_clear()
    assert credentials._context()
