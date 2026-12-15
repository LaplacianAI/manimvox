"""Sources of 3D assets for realistic shots (issue #91 phase 3b): Poly Haven, Smithsonian 3D, BodyParts3D, and
files already on this machine (a Fab or Megascans download). Each returns an `assets.Source`; `assets.plan` and
`assets.fetch` do the asking, downloading, checking and recording as for any other asset.

- Poly Haven (https://polyhaven.com/a/<id>): every asset is CC0. An HDRI is one .hdr file; a model is a .gltf
  with its .bin and textures, saved together in research/assets/<id>/. The API asks for a User-Agent naming the
  software (manimvox/<version>) and publishes an md5 for every file, which is checked.
- Smithsonian 3D (https://3d-api.si.edu/content/document/3d_package:<uuid>/<file>.glb): the API gives no licence,
  so the licence the model's page on 3d.si.edu shows must be stated (CC0-1.0 for most).
- BodyParts3D (bodyparts3d:<FMA id or English name>, such as bodyparts3d:heart): anatomy of an adult man, CC BY
  4.0, from the Database Center for Life Science. A part is many small OBJ meshes in one large zip; only those
  meshes are read from it (by range requests), joined and saved as one .glb (needs trimesh).
- A local file (a path that exists): copied in, with the licence stated; a .gltf brings the files it reads.
"""
from __future__ import annotations

import difflib
import http.client as http_client
import io
import json
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import TypeVar

POLYHAVEN_API = "https://api.polyhaven.com"
POLYHAVEN_RESOLUTIONS = ("1k", "2k", "4k", "8k", "16k")
BP3D = "https://dbarchive.biosciencedbc.jp/data/bodyparts3d/LATEST"
BP3D_ZIP = f"{BP3D}/partof_BP3D_4.0_obj_99.zip"  # the part-of tree: whole organs (heart, liver) and their parts
BP3D_FOLDER = "partof_BP3D_4.0_obj_99"
BP3D_CREDIT = "BodyParts3D, © The Database Center for Life Science licensed under CC Attribution 4.0 International"
BP3D_PAGE = "https://dbarchive.biosciencedbc.jp/en/bodyparts3d/lic.html"
SMITHSONIAN = "3d-api.si.edu"


def _assets():
    from . import assets

    return assets


def _safe_part(path: str) -> str:
    """A file a model brings along, relative to it: never absolute, never above it."""
    p = PurePosixPath(urllib.parse.unquote(path))
    if not path or p.is_absolute() or ".." in p.parts or any(c in path for c in "\\:") or not str(p).isprintable():
        raise _assets().AssetError(f"refused: the source names a file {path!r} outside the model's own folder")
    return p.as_posix()


# ---- Poly Haven ------------------------------------------------------------------------------------------------


def polyhaven(url: str, p: urllib.parse.ParseResult, resolution: str = "") -> object | None:
    a = _assets()
    if p.hostname not in ("polyhaven.com", "www.polyhaven.com"):
        return None
    m = re.fullmatch(r"/a/([A-Za-z0-9_-]+)/?", p.path)
    if not m:
        raise a.AssetError(f"not a Poly Haven asset page: {url} (use https://polyhaven.com/a/<id>)")
    aid = m.group(1)
    info = a._json(f"{POLYHAVEN_API}/info/{aid}", "Poly Haven")
    files = a._json(f"{POLYHAVEN_API}/files/{aid}", "Poly Haven")
    kind = info.get("type")
    name = a._one_line(info.get("name") or aid)
    authors = ", ".join(a._one_line(k) for k in (info.get("authors") or {})) or "Poly Haven"
    credit = f"\"{name}\" by {authors}, Poly Haven (CC0), https://polyhaven.com/a/{aid}"
    common = {"page": f"https://polyhaven.com/a/{aid}", "licence": "CC0-1.0", "title": name, "credit": credit,
              "site": "Poly Haven", "algo": "md5"}
    if kind == 0:  # an HDRI: one file
        res = resolution or "2k"
        f = ((files.get("hdri") or {}).get(res) or {}).get("hdr")
        if not f:
            have = ", ".join(files.get("hdri") or {}) or "none"
            raise a.AssetError(f"Poly Haven HDRI {aid} has no {res} .hdr (it has {have}); pass --resolution")
        return a.Source(url=f["url"], name=f"{aid}_{res}.hdr", size=f.get("size"), digest=f.get("md5", ""), **common)
    if kind == 2:  # a model: the .gltf, its .bin and its textures, in a folder of their own
        res = resolution or "1k"
        f = (((files.get("gltf") or {}).get(res) or {}).get("gltf"))
        if not f:
            have = ", ".join(files.get("gltf") or {}) or "none"
            raise a.AssetError(f"Poly Haven model {aid} has no {res} glTF (it has {have}); pass --resolution")
        parts = tuple(a.Part(_safe_part(rel), x["url"], x.get("size"), "md5", x.get("md5", ""))
                      for rel, x in sorted((f.get("include") or {}).items()))
        size = (f.get("size") or 0) + sum(x.size or 0 for x in parts)
        return a.Source(url=f["url"], name=f"{aid}_{res}.gltf", size=size, digest=f.get("md5", ""), parts=parts,
                        folder=aid, **common)
    raise a.AssetError(f"Poly Haven asset {aid} is a texture set; shots take an HDRI or a model (glTF)")


# ---- Smithsonian 3D --------------------------------------------------------------------------------------------


def smithsonian(url: str, p: urllib.parse.ParseResult) -> object | None:
    a = _assets()
    if p.hostname != SMITHSONIAN:
        return None
    m = re.fullmatch(r"/content/document/3d_package:([0-9a-f-]{36})/([^/]+)", p.path)
    if not m:
        raise a.AssetError(f"not a Smithsonian 3D file URL: {url} (use the .glb link the API gives: "
                           "https://3d-api.si.edu/content/document/3d_package:<uuid>/<file>.glb)")
    return a.Source(url=url, name=urllib.parse.unquote(m.group(2)), page=url, site="Smithsonian 3D")


SMITHSONIAN_LICENCE = ("Smithsonian 3D's API does not say a model's licence: open the model's page on 3d.si.edu, and "
                       "if it shows CC0 pass --licence CC0-1.0 (tool: licence=\"CC0-1.0\"); if it shows any other "
                       "terms, the model cannot be used")


T = TypeVar("T")

# ---- BodyParts3D -----------------------------------------------------------------------------------------------


class _Ranged(io.RawIOBase):
    """A remote file read by HTTP range requests, so zipfile reads only the index and the members asked for."""

    def __init__(self, url: str):
        a = _assets()
        a.check_url(url)
        self.url, self.pos = url, 0
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": a.http.USER_AGENT})
        ranges, size = self._request(req, lambda r: (r.headers.get("Accept-Ranges"), r.headers.get("Content-Length")))
        if ranges != "bytes" or not (size or "").isdigit():
            raise a.AssetError(f"{url} cannot be read in parts (no range requests, or no size)")
        self.size = int(size)

    @staticmethod
    def _request(req, read: Callable[[object], T]) -> T:
        """One request and its reading, tried up to four times when the network fails (a dropped connection, a
        body cut short, a 5xx); any other refusal, and a certificate the system does not trust, stop at once."""
        a = _assets()
        last = ""
        for i in range(4):
            try:
                with a._open(req, timeout=60) as r:
                    return read(r)
            except urllib.error.HTTPError as e:
                if e.code not in a.http.RETRY_STATUS:
                    raise a.AssetError(f"{req.full_url} refused the request (HTTP {e.code})") from None
                last = f"HTTP {e.code}"
            except (OSError, http_client.HTTPException) as e:
                if hint := a.http.untrusted(e):
                    raise a.AssetError(f"{req.full_url}: {hint}") from None
                last = f"{type(e).__name__}: {e}"
            if i < 3:
                time.sleep(2**i)
        raise a.AssetError(f"{req.full_url} failed after 4 tries: {last}")

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = offset if whence == 0 else self.pos + offset if whence == 1 else self.size + offset
        return self.pos

    def readinto(self, buf):
        a = _assets()
        if self.pos >= self.size:
            return 0
        start, end = self.pos, min(self.size, self.pos + len(buf)) - 1
        req = urllib.request.Request(self.url, headers={"User-Agent": a.http.USER_AGENT,
                                                        "Range": f"bytes={start}-{end}"})

        def read(r) -> bytes:
            got = r.headers.get("Content-Range", "")
            if r.status != 206 or not got.startswith(f"bytes {start}-"):  # a server that ignored the range
                raise a.AssetError(f"{self.url} did not send the part asked for (HTTP {r.status}, Content-Range "
                                   f"{got or 'none'}), so it cannot be read in parts")
            data = r.read(end - start + 1)
            if len(data) != end - start + 1:
                raise http_client.IncompleteRead(data, end - start + 1 - len(data))
            return data

        data = self._request(req, read)
        buf[:len(data)] = data
        self.pos += len(data)
        return len(data)


def _text(url: str) -> str:
    a = _assets()
    return a.http.request("BodyParts3D", "GET", url, headers={}, timeout=60, opener=a._open,
                          resumable=False).decode("utf-8-sig")


def _table(url: str, header: tuple[str, ...]) -> list[list[str]]:
    """The rows of one of BodyParts3D's tab-separated lists, after checking its header is the one expected."""
    lines = [ln for ln in _text(url).splitlines() if ln.strip() and not ln.startswith("#")]
    got = tuple(c.strip().lower() for c in lines[0].split("\t"))[:len(header)] if lines else ()
    if got != header:
        raise _assets().AssetError(f"{url} is not laid out as expected (columns {got}, not {header}); "
                                   "BodyParts3D may have changed its lists")
    return [[c.strip() for c in ln.split("\t")] for ln in lines[1:] if ln.count("\t") >= len(header) - 1]


def bodyparts3d(spec: str) -> object:
    """The part `spec` names (bodyparts3d:FMA7088 or bodyparts3d:heart), found in the part-of tree's lists; its
    meshes' sizes come from the zip's index, read without the zip."""
    import zipfile

    a = _assets()
    _trimesh()  # before the lists are read and the user is asked: without it the part cannot be built
    want = spec.partition(":")[2].strip()
    if not want:
        raise a.AssetError("name a part: bodyparts3d:<FMA id or English name>, such as bodyparts3d:heart")
    concepts = {}  # FMA id -> English name
    for line in _table(f"{BP3D}/partof_parts_list_e.txt", ("concept id", "representation id", "en")):
        concepts[line[0]] = line[2]
    key = want.upper().replace(" ", "")
    key = f"FMA{key}" if key.isdigit() else key
    named = [k for k, v in concepts.items() if v.lower() == want.lower()]
    if key not in concepts and len(named) > 1:
        raise a.AssetError(f"BodyParts3D has {len(named)} parts named {want!r} ({', '.join(named)}); "
                           "name one by its FMA id, such as bodyparts3d:" + named[0])
    fma = key if key in concepts else (named[0] if named else None)
    if fma is None:
        names = {v.lower(): v for v in concepts.values()}
        close = [v for v in concepts.values() if want.lower() in v.lower()][:8] or [
            names[n] for n in difflib.get_close_matches(want.lower(), names, n=5, cutoff=0.75)]
        hint = f" (did you mean: {', '.join(close)}?)" if close else ""
        raise a.AssetError(f"BodyParts3D has no part {want!r}{hint}; name one from {BP3D}/partof_parts_list_e.txt")
    elements = sorted({cols[2] for cols in _table(f"{BP3D}/partof_element_parts.txt",
                                                    ("concept id", "name", "element file id")) if cols[0] == fma})
    if not elements:
        raise a.AssetError(f"BodyParts3D has no meshes for {fma} ({concepts[fma]})")
    with zipfile.ZipFile(io.BufferedReader(_Ranged(BP3D_ZIP), 1 << 16)) as z:
        infos = {i.filename: i for i in z.infolist()}
    members = [f"{BP3D_FOLDER}/{e}.obj" for e in elements if f"{BP3D_FOLDER}/{e}.obj" in infos]
    if not members:
        raise a.AssetError(f"BodyParts3D's archive holds none of the meshes of {fma} ({concepts[fma]})")
    name = re.sub(r"[^a-z0-9]+", "_", concepts[fma].lower()).strip("_") or fma.lower()

    def make(dest: Path) -> None:
        _bp3d_glb(members, dest)

    return a.Source(url=f"bodyparts3d:{fma}", name=f"bodyparts3d_{name}.glb", page=BP3D_PAGE,
                    size=sum(infos[m].compress_size for m in members), licence="CC-BY-4.0",
                    title=concepts[fma], credit=f"{concepts[fma]}: {BP3D_CREDIT}", site="BodyParts3D", make=make)


def _trimesh():
    try:
        import trimesh
    except ImportError:
        raise _assets().AssetError("BodyParts3D parts are OBJ meshes joined into a .glb, which needs trimesh: "
                                   "install manimvox[trimesh] (ask the user first)") from None
    return trimesh


def _bp3d_glb(members: list[str], dest: Path) -> None:
    """Read the meshes from the zip, join them and save one .glb. BodyParts3D is in millimetres with Z up; glTF
    is Y up, so the body is turned to stand as glTF expects (the shot scales it whatever its units)."""
    import zipfile

    import numpy as np

    trimesh = _trimesh()
    meshes = []
    with zipfile.ZipFile(io.BufferedReader(_Ranged(BP3D_ZIP), 1 << 16)) as z:
        for m in members:
            mesh = trimesh.load(io.BytesIO(z.read(m)), file_type="obj", force="mesh", process=False)
            if len(mesh.faces):
                meshes.append(mesh)
    if not meshes:
        raise _assets().AssetError("the BodyParts3D meshes were empty")
    body = trimesh.util.concatenate(meshes)
    body.apply_transform(trimesh.transformations.rotation_matrix(np.radians(-90), (1, 0, 0)))
    body.export(dest, file_type="glb")


# ---- a local file ----------------------------------------------------------------------------------------------


LOCAL_SUFFIXES = frozenset({".glb", ".gltf", ".obj", ".stl", ".ply", ".fbx", ".usd", ".usda", ".usdc", ".usdz",
                            ".hdr", ".exr", ".bvh", ".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"})


def local(path: str) -> object | None:
    """A file on this machine (a Fab or Megascans download, a model you made), or None if `path` is not one. A
    .gltf brings the files it reads (its buffers and images, relative to it), saved beside it in a folder."""
    a = _assets()
    if re.match(r"[A-Za-z][A-Za-z0-9+.-]+:", path):  # a URL or a source such as bodyparts3d: (C:\\ is a path)
        return None
    src = Path(path).expanduser()
    if not src.is_file():
        return None
    if src.suffix.lower() not in LOCAL_SUFFIXES:
        raise a.AssetError(f"only a model, an HDRI or an image is copied from this machine "
                           f"({', '.join(sorted(LOCAL_SUFFIXES))}), not {src.name}")
    src = src.resolve()
    parts = []
    if src.suffix.lower() == ".gltf":
        try:
            data = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise a.AssetError(f"{src.name} is not a readable glTF: {e}") from None
        for item in [*(data.get("buffers") or []), *(data.get("images") or [])]:
            uri = item.get("uri") if isinstance(item, dict) else None
            if not isinstance(uri, str) or uri.startswith("data:"):
                continue
            if re.match(r"[A-Za-z][A-Za-z0-9+.-]*://", uri):
                raise a.AssetError(f"{src.name} reads {uri!r} from the web; download it beside the model and "
                                   "point the glTF at the local file")
            rel = _safe_part(uri)
            part = (src.parent / rel).resolve()
            if not part.is_relative_to(src.parent):  # a link that leads out of the model's folder
                raise a.AssetError(f"refused: {src.name} reads {uri!r}, which leads outside its folder")
            if not part.is_file():
                raise a.AssetError(f"{src.name} reads {uri!r}, which is not beside it")
            parts.append(a.Part(rel, part.as_uri(), part.stat().st_size, "sha256", a.file_digest(part)))

    def make(dest: Path) -> None:
        shutil.copyfile(src, dest)

    size = src.stat().st_size + sum(x.size or 0 for x in parts)
    return a.Source(url=f"local:{src.name}", name=src.name, size=size, site="this machine", make=make,
                    algo="sha256", digest=a.file_digest(src),
                    parts=tuple(parts), folder=src.stem if parts else "")
