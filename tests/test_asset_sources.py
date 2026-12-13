"""Asset sources for 3D shots (issue #91 phase 3b): Poly Haven, Smithsonian 3D, BodyParts3D and local files. The
network is never used: the sources' answers are the shapes their APIs gave on 2026-12-13."""
import dataclasses
import hashlib
import io
import json
import zipfile

import pytest

from manimvox import asset_sources as sources
from manimvox import assets
from manimvox.assets import AssetError


def _md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


BODY = {"https://dl.example/apple_1k.gltf": b'{"asset": {"version": "2.0"}}',
        "https://dl.example/apple.bin": b"buffer",
        "https://dl.example/apple_diff_1k.jpg": b"texture",
        "https://dl.example/sky_2k.hdr": b"#?RADIANCE sky"}
INFO = {"apple": {"name": "Food Apple 01", "authors": {"Oliver Harries": "All"}, "type": 2},
        "sky": {"name": "Sunset Sky", "authors": {"Greg Zaal": "Processing", "Dimitrios Savva": "Photography"},
                "type": 0},
        "bricks": {"name": "Bricks", "authors": {}, "type": 1}}
FILES = {
    "apple": {"gltf": {"1k": {"gltf": {
        "url": "https://dl.example/apple_1k.gltf", "size": 30, "md5": _md5(BODY["https://dl.example/apple_1k.gltf"]),
        "include": {"apple.bin": {"url": "https://dl.example/apple.bin", "size": 6, "md5": _md5(b"buffer")},
                    "textures/apple_diff_1k.jpg": {"url": "https://dl.example/apple_diff_1k.jpg", "size": 7,
                                                   "md5": _md5(b"texture")}}}}}},
    "sky": {"hdri": {"2k": {"hdr": {"url": "https://dl.example/sky_2k.hdr", "size": 14,
                                    "md5": _md5(BODY["https://dl.example/sky_2k.hdr"])}}}},
    "bricks": {},
}


@pytest.fixture
def web(monkeypatch):
    """Poly Haven's API and files, served from the dicts above; every URL is taken as public."""
    seen = []

    def api(url, service):
        kind, aid = url.removeprefix(sources.POLYHAVEN_API + "/").split("/")
        return json.loads(json.dumps((INFO if kind == "info" else FILES)[aid]))

    def download(url, dest):
        seen.append(url)
        dest.write_bytes(BODY[url])

    monkeypatch.setattr(assets, "_json", api)
    monkeypatch.setattr(assets, "check_url", lambda url: None)
    monkeypatch.setattr(assets, "_stream", download)
    return seen


def test_a_poly_haven_hdri_is_cc0_with_its_authors_credited(tmp_path, web):
    p = assets.plan(tmp_path, "https://polyhaven.com/a/sky")
    assert (p.file, p.licence, p.licence_basis) == ("research/assets/sky_2k.hdr", "CC0-1.0", "detected from Poly Haven")
    assert p.credit == "\"Sunset Sky\" by Greg Zaal, Dimitrios Savva, Poly Haven (CC0), https://polyhaven.com/a/sky"
    f = assets.fetch(tmp_path, p, lambda q: True)
    assert f.path.read_bytes() == b"#?RADIANCE sky"
    with pytest.raises(AssetError, match="has no 8k .hdr"):
        assets.plan(tmp_path, "https://polyhaven.com/a/sky", resolution="8k")


def test_a_poly_haven_model_comes_with_its_files_in_a_folder_of_its_own(tmp_path, web):
    p = assets.plan(tmp_path, "https://polyhaven.com/a/apple")
    assert p.file == "research/assets/apple/apple_1k.gltf" and len(p.parts) == 2
    assert "with 2 files it reads" in p.question()
    f = assets.fetch(tmp_path, p, lambda q: True)
    folder = tmp_path / "research" / "assets" / "apple"
    assert (folder / "apple.bin").read_bytes() == b"buffer"
    assert (folder / "textures" / "apple_diff_1k.jpg").read_bytes() == b"texture"
    (entry,) = assets.load(tmp_path)
    assert entry["parts"] == ["apple.bin", "textures/apple_diff_1k.jpg"] and entry["licence"] == "CC0-1.0"
    assert f.path.name == "apple_1k.gltf"
    again = assets.plan(tmp_path, "https://polyhaven.com/a/apple")
    assert again.present  # every file there, checksums matching: nothing to download


def test_a_file_a_model_reads_that_went_missing_is_fetched_again_alone(tmp_path, web):
    assets.fetch(tmp_path, assets.plan(tmp_path, "https://polyhaven.com/a/apple"), lambda q: True)
    texture = tmp_path / "research/assets/apple/textures/apple_diff_1k.jpg"
    texture.unlink()
    web.clear()
    p = assets.plan(tmp_path, "https://polyhaven.com/a/apple")
    assert not p.present
    assets.fetch(tmp_path, p, lambda q: True)
    assert texture.read_bytes() == b"texture" and web == ["https://dl.example/apple_diff_1k.jpg"]
    texture.write_bytes(b"edited")  # one that is there and different is named, not replaced
    with pytest.raises(AssetError, match="apple/textures/apple_diff_1k.jpg already exists and is not the file"):
        assets.plan(tmp_path, "https://polyhaven.com/a/apple")


def test_a_poly_haven_model_with_no_published_checksums_is_still_found_already_here(tmp_path, web, monkeypatch):
    files = json.loads(json.dumps(FILES))
    entry = files["apple"]["gltf"]["1k"]["gltf"]
    entry.pop("md5")
    for part in entry["include"].values():
        part.pop("md5")
    monkeypatch.setitem(FILES, "apple", files["apple"])
    assets.fetch(tmp_path, assets.plan(tmp_path, "https://polyhaven.com/a/apple"), lambda q: True)
    assert assets.plan(tmp_path, "https://polyhaven.com/a/apple").present
    (tmp_path / "research/assets/apple/apple.bin").unlink()
    p = assets.plan(tmp_path, "https://polyhaven.com/a/apple")
    assert not p.present
    assets.fetch(tmp_path, p, lambda q: True)
    assert (tmp_path / "research/assets/apple/apple.bin").read_bytes() == b"buffer"


def test_a_resolution_is_a_poly_haven_size_for_poly_haven_only(tmp_path, web, bp3d):
    with pytest.raises(AssetError, match=r"--resolution '3k' picks a Poly Haven size: 1k, 2k"):
        assets.plan(tmp_path, "https://polyhaven.com/a/sky", resolution="3k")
    with pytest.raises(AssetError, match="BodyParts3D has no sizes"):
        assets.plan(bp3d, "bodyparts3d:heart", resolution="4k")


def test_a_poly_haven_file_that_is_not_what_it_says_is_not_kept(tmp_path, web, monkeypatch):
    monkeypatch.setattr(assets, "_stream", lambda url, dest: dest.write_bytes(b"tampered"))
    p = assets.plan(tmp_path, "https://polyhaven.com/a/apple")
    with pytest.raises(AssetError, match="checksum mismatch"):
        assets.fetch(tmp_path, p, lambda q: True)
    assert not list((tmp_path / "research" / "assets" / "apple").rglob("*.part"))


def test_poly_haven_refuses_a_texture_set_and_a_file_outside_the_models_folder(tmp_path, web):
    with pytest.raises(AssetError, match="is a texture set"):
        assets.plan(tmp_path, "https://polyhaven.com/a/bricks")
    with pytest.raises(AssetError, match="not a Poly Haven asset page"):
        assets.plan(tmp_path, "https://polyhaven.com/hdris")
    FILES["apple"]["gltf"]["1k"]["gltf"]["include"]["../../evil.bin"] = {"url": "https://dl.example/apple.bin"}
    try:
        with pytest.raises(AssetError, match="outside the model's own folder"):
            assets.plan(tmp_path, "https://polyhaven.com/a/apple")
    finally:
        del FILES["apple"]["gltf"]["1k"]["gltf"]["include"]["../../evil.bin"]


SMITH = "https://3d-api.si.edu/content/document/3d_package:8af238d7-2601-4bd8-ba8c-c534794e7335/mandible-low.glb"


def test_a_smithsonian_model_needs_its_licence_stated(tmp_path, web):
    with pytest.raises(AssetError, match="open the model's page on 3d.si.edu"):
        assets.plan(tmp_path, SMITH)
    p = assets.plan(tmp_path, SMITH, licence="CC0-1.0")
    assert (p.file, p.licence_basis) == ("research/assets/mandible-low.glb", "stated by the agent")
    with pytest.raises(AssetError, match="not a Smithsonian 3D file URL"):
        assets.plan(tmp_path, "https://3d-api.si.edu/api/v1.0/content/file/search")


def test_a_local_file_is_copied_in_with_its_licence_and_a_gltf_brings_its_files(tmp_path):
    downloads = tmp_path / "Downloads"
    (downloads / "tex").mkdir(parents=True)
    (downloads / "rock.bin").write_bytes(b"buf")
    (downloads / "tex" / "rock.png").write_bytes(b"png")
    gltf = {"asset": {"version": "2.0"}, "buffers": [{"uri": "rock.bin"}], "images": [{"uri": "tex/rock.png"},
                                                                                      {"uri": "data:x"}]}
    (downloads / "rock.gltf").write_text(json.dumps(gltf))
    root = tmp_path / "project"
    with pytest.raises(AssetError, match="the licence is unknown"):
        assets.plan(root, str(downloads / "rock.gltf"))
    p = assets.plan(root, str(downloads / "rock.gltf"), licence="CC-BY-4.0", credit="Rock by Quixel")
    assert p.question().startswith("Copy rock.gltf with 2 files it reads")
    assets.fetch(root, p, lambda q: True)
    folder = root / "research" / "assets" / "rock"
    assert (folder / "rock.gltf").is_file() and (folder / "tex" / "rock.png").read_bytes() == b"png"
    (entry,) = assets.load(root)
    assert entry["url"] == "local:rock.gltf" and str(downloads) not in json.dumps(entry)  # no path from this machine
    assert assets.plan(root, str(downloads / "rock.gltf"), licence="CC-BY-4.0").present
    (downloads / "lost.gltf").write_text(json.dumps({"buffers": [{"uri": "gone.bin"}]}))
    with pytest.raises(AssetError, match="'gone.bin', which is not beside it"):
        assets.plan(root, str(downloads / "lost.gltf"), licence="CC0-1.0")


def _rock(folder, buf=b"buf"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scene.bin").write_bytes(buf)
    (folder / "scene.gltf").write_text(json.dumps({"buffers": [{"uri": "scene.bin"}], "note": buf.decode()}))
    return str(folder / "scene.gltf")


def test_a_changed_local_file_of_the_same_name_is_not_taken_for_the_one_already_there(tmp_path):
    root = tmp_path / "project"
    first = _rock(tmp_path / "a")
    assets.fetch(root, assets.plan(root, first, licence="CC0-1.0"), lambda q: True)
    assert assets.plan(root, first, licence="CC0-1.0").present
    (tmp_path / "a" / "scene.bin").write_bytes(b"edited")  # the model changed after it was copied
    with pytest.raises(AssetError, match="scene/scene.bin already exists and is not the file scene.gltf reads"):
        assets.plan(root, first, licence="CC0-1.0")
    other = _rock(tmp_path / "b", b"other")  # another model that happens to share the name
    with pytest.raises(AssetError, match="already exists and is not this file"):
        assets.plan(root, other, licence="CC0-1.0")
    p = assets.plan(root, other, licence="CC0-1.0", name="scene_b.gltf")  # in a folder of its own
    assets.fetch(root, p, lambda q: True)
    assert (root / "research/assets/scene_b/scene.bin").read_bytes() == b"other"
    assert (root / "research/assets/scene/scene.bin").read_bytes() == b"buf"  # the first is untouched


def test_a_file_another_asset_left_in_the_folder_is_never_replaced(tmp_path):
    root = tmp_path / "project"
    folder = root / "research/assets/scene"
    folder.mkdir(parents=True)
    (folder / "scene.bin").write_bytes(b"not ours")
    with pytest.raises(AssetError, match="scene/scene.bin already exists and is not the file scene.gltf reads"):
        assets.plan(root, _rock(tmp_path / "a"), licence="CC0-1.0")
    assert (folder / "scene.bin").read_bytes() == b"not ours"


def test_when_the_main_file_fails_the_files_it_reads_are_not_left_behind(tmp_path):
    root = tmp_path / "project"
    p = assets.plan(root, _rock(tmp_path / "a"), licence="CC0-1.0")

    def broken(dest):
        raise AssetError("the copy failed")

    with pytest.raises(AssetError, match="the copy failed"):
        assets.fetch(root, dataclasses.replace(p, make=broken), lambda q: True)
    assert not any((root / "research/assets/scene").iterdir())


def test_a_gltf_cannot_read_a_file_outside_its_folder_through_a_link(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("key")
    model = tmp_path / "model"
    model.mkdir()
    (model / "tex.png").symlink_to(secret)
    (model / "m.gltf").write_text(json.dumps({"images": [{"uri": "tex.png"}]}))
    with pytest.raises(AssetError, match="'tex.png', which leads outside its folder"):
        assets.plan(tmp_path / "project", str(model / "m.gltf"), licence="CC0-1.0")


def test_only_a_model_an_hdri_or_an_image_is_copied_from_this_machine(tmp_path, monkeypatch):
    (tmp_path / "secrets.json").write_text("{}")
    (tmp_path / "heart").write_text("x")
    monkeypatch.chdir(tmp_path)
    for path in ("secrets.json", "heart"):
        with pytest.raises(AssetError, match="only a model, an HDRI or an image is copied"):
            assets.plan(tmp_path / "project", path, licence="CC0-1.0")


def test_a_gltf_that_reads_a_file_from_the_web_says_so(tmp_path):
    (tmp_path / "m.gltf").write_text(json.dumps({"images": [{"uri": "https://cdn.example/x.png"}]}))
    with pytest.raises(AssetError, match="reads 'https://cdn.example/x.png' from the web"):
        assets.plan(tmp_path / "project", str(tmp_path / "m.gltf"), licence="CC0-1.0")


def test_a_path_that_is_not_a_file_is_still_a_url(tmp_path):
    assert sources.local("bodyparts3d:heart") is None and sources.local("https://x.org/a.glb") is None
    assert sources.local(str(tmp_path / "nothing.glb")) is None


PARTS = "concept id\trepresentation id\ten\nFMA7088\tBP9305\theart\nFMA7197\tBP9334\tliver\n"
ELEMENTS = "concept id\tname\telement file id\nFMA7088\theart\tFJ1\nFMA7088\theart\tFJ2\nFMA7197\tliver\tFJ9\n"


def _obj(z0: float) -> str:  # a small triangle, Z up, in millimetres, as BodyParts3D's meshes are
    return f"# BodyParts3D\nv 0 0 {z0}\nv 10 0 {z0}\nv 0 0 {z0 + 20}\nf 1 2 3\n"


@pytest.fixture
def bp3d(tmp_path, monkeypatch):
    archive = tmp_path / "bp3d.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(f"{sources.BP3D_FOLDER}/FJ1.obj", _obj(1250))
        z.writestr(f"{sources.BP3D_FOLDER}/FJ2.obj", _obj(1270))
    monkeypatch.setattr(sources, "_text", lambda url: PARTS if url.endswith("parts_list_e.txt") else ELEMENTS)
    monkeypatch.setattr(sources, "_Ranged", lambda url: io.FileIO(archive))
    return tmp_path / "project"


def test_a_bodyparts3d_part_is_found_by_name_or_fma_id_and_credited(bp3d):
    p = assets.plan(bp3d, "bodyparts3d:heart")
    assert (p.file, p.licence, p.licence_basis) == ("research/assets/bodyparts3d_heart.glb", "CC-BY-4.0",
                                                    "detected from BodyParts3D")
    assert p.credit == f"heart: {sources.BP3D_CREDIT}"
    assert assets.plan(bp3d, "bodyparts3d:FMA7088").file == p.file
    assert "from BodyParts3D" in p.question()
    with pytest.raises(AssetError, match=r"no part 'hear'.*did you mean: heart"):
        assets.plan(bp3d, "bodyparts3d:hear")
    with pytest.raises(AssetError, match=r"no part 'hart'.*did you mean: heart"):  # a misspelling, too
        assets.plan(bp3d, "bodyparts3d:hart")
    with pytest.raises(AssetError, match="holds none of the meshes"):
        assets.plan(bp3d, "bodyparts3d:liver")


def test_a_bare_fma_number_names_a_part_and_a_changed_list_is_said_plainly(bp3d, monkeypatch):
    assert assets.plan(bp3d, "bodyparts3d:7088").file == "research/assets/bodyparts3d_heart.glb"
    assert assets.plan(bp3d, "bodyparts3d: fma7088 ").file == "research/assets/bodyparts3d_heart.glb"
    monkeypatch.setattr(sources, "_text", lambda url: "id\tlabel\nFMA7088\theart\n")
    with pytest.raises(AssetError, match="is not laid out as expected"):
        assets.plan(bp3d, "bodyparts3d:heart")


def test_a_name_two_bodyparts3d_parts_share_asks_for_the_fma_id(bp3d, monkeypatch):
    twins = PARTS + "FMA9999\tBP1\theart\n"
    monkeypatch.setattr(sources, "_text", lambda url: twins if url.endswith("parts_list_e.txt") else ELEMENTS)
    with pytest.raises(AssetError, match=r"2 parts named 'heart' \(FMA7088, FMA9999\)"):
        assets.plan(bp3d, "bodyparts3d:heart")
    assert assets.plan(bp3d, "bodyparts3d:FMA7088").file == "research/assets/bodyparts3d_heart.glb"


def test_without_trimesh_bodyparts3d_stops_before_reading_or_asking(bp3d, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "trimesh", None)
    monkeypatch.setattr(sources, "_text", lambda url: pytest.fail("read the lists"))
    with pytest.raises(AssetError, match=r"needs trimesh: install manimvox\[trimesh\]"):
        assets.plan(bp3d, "bodyparts3d:heart")


def test_a_list_with_a_byte_order_mark_or_a_comment_still_reads(bp3d, monkeypatch):
    def text(url):
        body = PARTS if url.endswith("parts_list_e.txt") else ELEMENTS
        return "# BodyParts3D 4.0\n\n" + body

    monkeypatch.setattr(sources, "_text", text)
    assert assets.plan(bp3d, "bodyparts3d:heart").file == "research/assets/bodyparts3d_heart.glb"


def test_bodyparts3d_lists_are_decoded_without_a_byte_order_mark(monkeypatch):
    monkeypatch.setattr(assets, "_open", lambda req, timeout: io.BytesIO(b"\xef\xbb\xbf" + PARTS.encode()))
    assert sources._text(f"{sources.BP3D}/partof_parts_list_e.txt") == PARTS


def test_a_bodyparts3d_mesh_changed_on_disk_is_not_taken_for_the_recorded_one(bp3d):
    pytest.importorskip("trimesh")
    f = assets.fetch(bp3d, assets.plan(bp3d, "bodyparts3d:heart"), lambda q: True)
    f.path.write_bytes(b"edited")
    with pytest.raises(AssetError, match="already exists and is not this file"):
        assets.plan(bp3d, "bodyparts3d:heart")


def test_a_bodyparts3d_part_is_its_meshes_joined_into_one_standing_glb(bp3d):
    trimesh = pytest.importorskip("trimesh")
    f = assets.fetch(bp3d, assets.plan(bp3d, "bodyparts3d:heart"), lambda q: True)
    mesh = trimesh.load(f.path, force="mesh")
    assert len(mesh.faces) == 2
    lo, hi = mesh.bounds
    assert hi[1] - lo[1] == pytest.approx(40) and lo[1] == pytest.approx(1250)  # Z up became glTF's Y up
    assert assets.plan(bp3d, "bodyparts3d:heart").present  # recorded: not built again
    facts = (bp3d / "FACTS.md").read_text()
    assert "CC-BY-4.0" in facts and "The Database Center for Life Science" in facts


def test_bodyparts3ds_lists_are_read_over_https_with_our_user_agent(monkeypatch):
    seen = []

    def opener(req, timeout):
        seen.append(req)
        return io.BytesIO(PARTS.encode())

    monkeypatch.setattr(assets, "_open", opener)
    assert sources._text(f"{sources.BP3D}/partof_parts_list_e.txt") == PARTS
    assert seen[0].get_header("User-agent").startswith("manimvox/")


def _untrusted():
    import ssl
    import urllib.error

    e = ssl.SSLCertVerificationError(1, "certificate verify failed")
    e.verify_message = "unable to get local issuer certificate"
    return urllib.error.URLError(e)


def test_a_certificate_python_does_not_trust_is_not_retried_and_says_how_to_fix_it(tmp_path, monkeypatch):
    calls = []

    def opener(req, timeout):
        calls.append(req.full_url)
        raise _untrusted()

    monkeypatch.setattr(assets, "_open", opener)
    with pytest.raises(Exception, match=r"does not trust the server's certificate \(unable to get local issuer certificate\)") as e:
        sources._text(f"{sources.BP3D}/partof_parts_list_e.txt")
    assert len(calls) == 1 and "lines already spoken" not in str(e.value)
    with pytest.raises(AssetError, match="does not trust"):
        sources._Ranged(sources.BP3D_ZIP)
    with pytest.raises(AssetError, match="download failed: this computer does not trust"):
        assets._stream("https://dl.example/a.glb", tmp_path / "a.glb")


class _Reply(io.BytesIO):
    def __init__(self, body=b"", status=200, **headers):
        super().__init__(body)
        self.status, self.headers = status, headers


def _server(monkeypatch, replies):
    """assets._open answering a HEAD with the zip's size, then each GET with the next of `replies`."""
    blob = bytes(range(256)) * 4
    calls = []

    def opener(req, timeout):
        calls.append(req)
        if req.get_method() == "HEAD":
            return _Reply(**{"Accept-Ranges": "bytes", "Content-Length": str(len(blob))})
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        start, end = (int(n) for n in req.get_header("Range")[6:].split("-"))
        return reply(blob, start, end)

    monkeypatch.setattr(assets, "_open", opener)
    monkeypatch.setattr(sources.time, "sleep", lambda s: None)
    return blob, calls


def _part(blob, start, end):
    return _Reply(blob[start:end + 1], 206, **{"Content-Range": f"bytes {start}-{end}/{len(blob)}"})


def test_a_ranged_read_gets_the_bytes_it_asked_for_and_survives_a_dropped_connection(monkeypatch):
    import http.client

    def cut(blob, start, end):
        return _Reply(blob[start:start + 3], 206, **{"Content-Range": f"bytes {start}-{end}/{len(blob)}"})

    blob, calls = _server(monkeypatch, [http.client.RemoteDisconnected("gone"), cut, _part])
    r = sources._Ranged(sources.BP3D_ZIP)
    r.seek(100)
    assert r.read(50) == blob[100:150] and len(calls) == 4  # the HEAD, a reset, a short body, then the part


def test_a_server_that_ignores_the_range_is_refused_not_read_from_the_start(monkeypatch):
    _server(monkeypatch, [lambda blob, start, end: _Reply(blob, 200)])
    r = sources._Ranged(sources.BP3D_ZIP)
    r.seek(100)
    with pytest.raises(AssetError, match=r"did not send the part asked for \(HTTP 200"):
        r.read(50)


def test_a_server_that_gives_no_size_is_refused_plainly(monkeypatch):
    monkeypatch.setattr(assets, "_open", lambda req, timeout: _Reply(**{"Accept-Ranges": "bytes"}))
    with pytest.raises(AssetError, match="cannot be read in parts"):
        sources._Ranged(sources.BP3D_ZIP)


def test_a_ranged_read_the_server_refuses_is_not_retried(monkeypatch):
    import urllib.error

    _, calls = _server(monkeypatch, [urllib.error.HTTPError(sources.BP3D_ZIP, 404, "gone", {}, None)])
    with pytest.raises(AssetError, match=r"refused the request \(HTTP 404\)"):
        sources._Ranged(sources.BP3D_ZIP).read(10)
    assert len(calls) == 2
    _, calls = _server(monkeypatch, [ConnectionResetError()] * 4)
    with pytest.raises(AssetError, match="failed after 4 tries: ConnectionResetError"):
        sources._Ranged(sources.BP3D_ZIP).read(10)


def test_an_untrusted_certificate_without_a_verify_message_still_gets_the_hint():
    import ssl
    import urllib.error

    from manimvox.voice import http

    bare = urllib.error.URLError(ssl.SSLCertVerificationError("certificate is not trusted"))
    assert "does not trust the server's certificate (certificate is not trusted)" in http.untrusted(bare)


def test_https_trusts_the_systems_certificates_not_only_pythons_file():
    import truststore

    from manimvox.voice import http

    assert isinstance(http.TLS, truststore.SSLContext) and http.TLS.check_hostname
    handlers = [h for h in assets._open.__self__.handlers if isinstance(h, assets._PublicHTTPS)]
    assert handlers and handlers[0]._context is http.TLS


def test_the_tool_and_the_command_take_a_resolution(tmp_path, web, monkeypatch, capsys):
    from manimvox import tools
    from manimvox.cli import main

    (tmp_path / "series.json").write_text(json.dumps({"series": "x"}))
    r = tools.fetch_asset(str(tmp_path), "https://polyhaven.com/a/sky", resolution="2k")
    assert not r.ok and "sky_2k.hdr" in r.ask
    monkeypatch.chdir(tmp_path)
    assert main(["assets", "add", "https://polyhaven.com/a/apple", "--yes"]) == 0
    assert "with the 2 files it reads beside it" in capsys.readouterr().out
