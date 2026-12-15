"""Real files an explainer needs (a model, a scan, a dataset, an image), fetched with their licence recorded.

`plan` works out what would be fetched and whether its licence allows the use, without downloading the file;
`fetch` downloads it after consent and writes research/assets.json and a FACTS.md entry.
"""

from __future__ import annotations

import datetime
import html
import http.client as http_client
import ipaddress
import json
import os
import re
import shutil
import socket
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .voice import http
from .voice.download import file_digest

ASSETS_DIR = "research/assets"
ASSETS_JSON = "research/assets.json"
ARCHIVES = (".zip", ".tar.gz", ".tgz", ".tar", ".tar.bz2", ".tar.xz", ".7z")


class AssetError(ValueError):
    """An asset cannot be fetched or recorded. The message says why and what to pass."""


# ---- licences -------------------------------------------------------------------------------------------------

# canonical SPDX-style id -> aliases, all compared after normalising case and separators
_ALLOWED = {
    "CC0-1.0": ("cc0", "cc0-1.0", "cc-zero", "cc0-1", "creative-commons-zero"),
    "PDM-1.0": ("pdm", "pdm-1.0", "cc-pdm", "public-domain-mark", "public-domain-mark-1.0"),
    "PD": ("pd", "public-domain", "publicdomain", "public-domain-dedication", "pd-us", "pd-old", "pd-usgov",
           "pd-art", "pd-self", "us-government-work", "pd-usgov-nasa"),
    "MIT": ("mit", "mit-license", "the-mit-license"),
    "BSD-2-Clause": ("bsd-2-clause", "bsd-2", "bsd-2-clause-license", "simplified-bsd", "freebsd"),
    "BSD-3-Clause": ("bsd-3-clause", "bsd-3", "bsd-3-clause-license", "new-bsd", "modified-bsd"),
    "Apache-2.0": ("apache-2.0", "apache-2", "apache-license-2.0", "apache-license-version-2.0", "apache2"),
    "ISC": ("isc", "isc-license"),
    "Unlicense": ("unlicense", "the-unlicense"),
    "ODC-By-1.0": ("odc-by", "odc-by-1.0", "odc-attribution", "open-data-commons-attribution-license"),
    "ODbL-1.0": ("odbl", "odbl-1.0", "open-database-license", "open-data-commons-open-database-license"),
    "PDDL-1.0": ("pddl", "pddl-1.0", "open-data-commons-public-domain-dedication-and-license"),
    "OGL-UK-3.0": ("ogl", "ogl-uk-3.0", "ogl-3.0", "open-government-licence", "open-government-licence-v3.0",
                   "open-government-licence-3.0", "uk-ogl"),
    "OGL-Canada-2.0": ("ogl-canada-2.0", "open-government-licence-canada"),
    "etalab-2.0": ("etalab-2.0", "etalab", "licence-ouverte-2.0"),
}
_ALIAS = {a: spdx for spdx, names in _ALLOWED.items() for a in names}

_CC_URL = re.compile(r"creativecommons\.org/(licenses|publicdomain)/([a-z-]+)/(\d(?:\.\d)?)", re.IGNORECASE)
_CC_TEXT = re.compile(r"^cc-by((?:-(?:nc|sa|nd))*)(?:-(\d(?:\.\d)?))?(?:-([a-z]{2,3}))?$")


@dataclass(frozen=True)
class Licence:
    id: str  # canonical, e.g. CC-BY-4.0; "" when unknown
    kind: str  # "free", "nc" (non-commercial), "nd" (no derivatives) or "unknown"
    stated: str = ""  # the text it was read from


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", text.lower()).strip("-")


def normalise(text: str) -> Licence:
    """Read a licence from an id ("CC-BY-4.0"), a name ("CC BY-SA 3.0") or a URL."""
    raw = (text or "").strip()
    if not raw:
        return Licence("", "unknown", raw)
    m = _CC_URL.search(raw)
    if m:
        group, kind, version = m.group(1).lower(), m.group(2).lower(), m.group(3)
        if group == "publicdomain":
            return Licence({"zero": "CC0-1.0", "mark": "PDM-1.0"}.get(kind, ""), "free" if kind in ("zero", "mark")
                           else "unknown", raw)
        raw_slug = f"cc-{kind}-{version}"
    else:
        raw_slug = _slug(raw)
    raw_slug = re.sub(r"-(international|unported|generic|universal)$", "", re.sub(r"^cc(?=by)", "cc-", raw_slug))
    if raw_slug in _ALIAS:
        return Licence(_ALIAS[raw_slug], "free", raw)
    m = _CC_TEXT.match(raw_slug)
    if m:
        mods = [x for x in m.group(1).split("-") if x]
        version, port = m.group(2), m.group(3)
        cid = "-".join(["CC-BY", *(x.upper() for x in mods)] + ([version] if version else [])
                       + ([port.upper()] if port else []))
        kind = "nd" if "nd" in mods else "nc" if "nc" in mods else "free"
        return Licence(cid, kind, raw)
    return Licence("", "unknown", raw)


def decide(lic: Licence, non_commercial: bool = False) -> None:
    """Raise AssetError unless the licence allows the use."""
    shown = lic.stated or "nothing"
    if lic.kind == "free":
        return
    if lic.kind == "nd":
        raise AssetError(
            f"refused: {lic.id} (no derivatives). Cutting, simplifying or recolouring a model is a derivative, "
            "so a no-derivatives file cannot go in a video; find one under CC BY, CC BY-SA, CC0 or public domain")
    if lic.kind == "nc":
        if non_commercial:
            return
        raise AssetError(
            f"refused: {lic.id} is non-commercial. If the video will never be used commercially and the user "
            "agrees, pass --non-commercial (tool: non_commercial=true); FACTS.md then records the limit")
    raise AssetError(
        f"refused: the licence is unknown ({shown!r} is not one manimvox accepts). Pass --licence ID with the "
        "licence the source states (public domain, CC0, CC BY, CC BY-SA, MIT, BSD, Apache-2.0, ISC, ODC-By, ODbL, "
        "PDDL or OGL); if there is none, or it is all rights reserved, the file cannot be used")


# ---- sources --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Part:
    """A file an asset brings along (a glTF's .bin or texture), saved at `path` relative to the asset's file."""
    path: str
    url: str  # https, or file: for a local copy
    size: int | None = None
    algo: str = ""
    digest: str = ""


@dataclass(frozen=True)
class Source:
    url: str  # where the bytes come from
    name: str  # file name to save as
    page: str = ""  # the record or file page
    size: int | None = None
    algo: str = ""  # checksum the source publishes: md5, sha1
    digest: str = ""
    licence: str = ""  # as the source publishes it
    title: str = ""
    credit: str = ""  # built from what the source publishes
    site: str = ""  # "Zenodo", "Wikimedia Commons", "Poly Haven", ... or ""
    parts: tuple[Part, ...] = ()  # files that go beside it (a glTF's .bin and textures)
    folder: str = ""  # a folder of its own in research/assets/, for an asset of several files
    make: Callable[[Path], None] | None = field(default=None, compare=False, repr=False)  # writes it, not `url`
    recipe: str = ""  # for a model made from a recipe (make:NAME): what it is made from, so a change rebuilds it
    doing: str = ""  # what making it does, for the question: "Run the Python script ... in Blender"


def _json(url: str, service: str):
    body = http.request(service, "GET", url, headers={"Accept": "application/json"}, timeout=30, opener=_open,
                        resumable=False)
    try:
        return json.loads(body)
    except ValueError:
        raise AssetError(f"{service} sent something that is not JSON: {url}") from None


_TALK = re.compile(r"\s*\(?\s*<a[^>]*User_talk:[^>]*>.*?</a>\s*\)?", re.DOTALL)


def _artist(text: str) -> str:
    """A Commons Artist field as plain text, without the "(talk)" or "(leave a reply)" link a signature adds."""
    return _strip_html(_TALK.sub("", text or ""))


def _one_line(text: str) -> str:
    """Text on one line: control characters, line breaks and runs of space become one space. Remote metadata and
    agent arguments end up in FACTS.md, where a line break would start a line the writer did not intend."""
    return re.sub(r"\s+", " ", "".join(c if c.isprintable() else " " for c in text or "")).strip()


def _strip_html(text: str) -> str:
    return _one_line(html.unescape(re.sub(r"<[^>]+>", " ", text or "")))


_ZENODO = re.compile(r"^/(?:records?|api/records)/(\d+)(?:/files/(.+?)(?:/content)?)?/?$")


def _zenodo(url: str, p: urllib.parse.ParseResult) -> Source | None:
    if p.hostname not in ("zenodo.org", "www.zenodo.org"):
        return None
    m = _ZENODO.match(urllib.parse.unquote(p.path))
    if not m:
        raise AssetError(f"not a Zenodo record or file URL: {url} (use https://zenodo.org/records/<id>[/files/<name>])")
    rec, key = m.group(1), m.group(2)
    data = _json(f"https://zenodo.org/api/records/{rec}", "Zenodo")
    meta = data.get("metadata") or {}
    files = data.get("files") or []
    if key is None:
        if len(files) != 1:
            names = ", ".join(f["key"] for f in files[:12]) + (", ..." if len(files) > 12 else "")
            raise AssetError(f"Zenodo record {rec} has {len(files)} files ({names}); "
                             f"use the file's URL: https://zenodo.org/records/{rec}/files/<name>")
        key = files[0]["key"]
    f = next((x for x in files if x.get("key") == key), None)
    if f is None:
        raise AssetError(f"Zenodo record {rec} has no file {key!r}")
    algo, _, digest = (f.get("checksum") or "").partition(":")
    lic = (meta.get("license") or {}).get("id", "")
    title = _strip_html(meta.get("title", ""))
    names = [_one_line(c["name"]) for c in meta.get("creators") or [] if _one_line(c.get("name") or "")]
    year = (meta.get("publication_date") or "")[:4]
    doi = _one_line(data.get("doi") or meta.get("doi") or "")
    where = f"https://doi.org/{doi}" if doi else f"https://zenodo.org/records/{rec}"
    credit = _credit("; ".join(names) or "Unknown author", title, year, "Zenodo", where)
    return Source(
        url=(f.get("links") or {}).get("self") or f"https://zenodo.org/records/{rec}/files/{key}?download=1",
        name=key, page=f"https://zenodo.org/records/{rec}", size=f.get("size"), algo=algo.lower(), digest=digest,
        licence=lic, title=title, credit=credit, site="Zenodo")


def _credit(author: str, title: str, year: str, site: str, where: str) -> str:
    """Author, "Title" (year), Site, where."""
    head = f"{author}, \"{title}\"" if title else author
    return ", ".join([f"{head} ({year})" if year else head, site, where])


def _commons_title(p: urllib.parse.ParseResult) -> str | None:
    path = urllib.parse.unquote(p.path)
    if p.hostname == "commons.wikimedia.org" and path.startswith("/wiki/File:"):
        return path[len("/wiki/"):]
    if p.hostname == "upload.wikimedia.org" and path.startswith("/wikipedia/commons/") and "/thumb/" not in path:
        return "File:" + path.rsplit("/", 1)[1]
    return None


def _wikimedia(url: str, p: urllib.parse.ParseResult) -> Source | None:
    title = _commons_title(p)
    if title is None:
        return None
    q = urllib.parse.urlencode({"action": "query", "titles": title.replace("_", " "), "prop": "imageinfo",
                                "iiprop": "url|size|sha1|extmetadata", "format": "json", "formatversion": "2"})
    data = _json(f"https://commons.wikimedia.org/w/api.php?{q}", "Wikimedia Commons")
    pages = (data.get("query") or {}).get("pages") or []
    info = (pages[0].get("imageinfo") or [None])[0] if pages else None
    if not info:
        raise AssetError(f"Wikimedia Commons has no file {title!r}")
    ext = info.get("extmetadata") or {}

    def val(k: str) -> str:
        return _strip_html((ext.get(k) or {}).get("value", ""))

    lic = val("LicenseShortName") or val("License")
    artist = _artist((ext.get("Artist") or {}).get("value", "")) or val("Credit") or "Unknown author"
    name = title.split(":", 1)[1].replace(" ", "_")
    page = f"https://commons.wikimedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'), safe=':')}"
    date = val("DateTimeOriginal") or val("DateTime")
    year = (re.search(r"\b(1[5-9]\d\d|20\d\d)\b", date) or [""])[0] if date else ""
    credit = _credit(artist, name.rsplit(".", 1)[0].replace("_", " "), year, "Wikimedia Commons", page)
    return Source(url=info["url"], name=name, page=page, size=info.get("size"), algo="sha1",
                  digest=info.get("sha1", ""), licence=lic, title=title, credit=credit, site="Wikimedia Commons")


# IPv6 ranges that carry an IPv4 address inside them: the embedded address is the one that is reached
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_6TO4 = ipaddress.ip_network("2002::/16")


def _ip_public(text: str) -> bool:
    """Whether an IP address is on the public internet, judging an IPv4 address carried inside IPv6 by itself."""
    ip = ipaddress.ip_address(text.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return _ip_public(str(ip.ipv4_mapped))
        if ip in _NAT64:
            return _ip_public(str(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)))
        if ip.sixtofour is not None:
            return _ip_public(str(ip.sixtofour))
    return ip.is_global


def _public(host: str | None) -> bool:
    """Whether host is a public address, or a name whose every address is public. A name that does not resolve is
    refused. The address actually connected to is checked again (_PublicHTTPSConnection), so a name that resolves
    differently the second time gains nothing."""
    if not host:
        return False
    try:
        return _ip_public(host.strip("[]"))
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None)
    except (OSError, UnicodeError):
        return False
    return bool(infos) and all(_ip_public(i[4][0]) for i in infos)


def check_url(url: str) -> None:
    """Assets come only from public https hosts: never plain http, loopback, link-local or a private network."""
    p = urllib.parse.urlparse(url)
    if p.scheme != "https":
        raise AssetError(f"only https URLs are fetched: {url}")
    if not _public(p.hostname):
        raise AssetError(f"only public hosts that resolve are fetched, not {p.hostname}: {url}")


class _PublicRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to another public https URL, so a redirect cannot get round check_url."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(urllib.parse.urljoin(req.full_url, newurl))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _PublicHTTPSConnection(http_client.HTTPSConnection):
    """Checks the address it actually connected to, which is the one that counts: a host name can resolve to a
    public address for check_url and to a private one a moment later. Through a proxy the user set (HTTPS_PROXY)
    the proxy makes the connection, and the proxy is trusted."""

    def connect(self):
        super().connect()
        if self._tunnel_host:
            return
        peer = self.sock.getpeername()[0]
        if not _ip_public(peer):
            self.close()
            raise AssetError(f"only public hosts are fetched: {self.host} connected to {peer}")


class _PublicHTTPS(urllib.request.HTTPSHandler):
    def https_open(self, req):  # as the standard handler does (Python 3.11 also passes check_hostname)
        extra = {"check_hostname": self._check_hostname} if hasattr(self, "_check_hostname") else {}
        return self.do_open(_PublicHTTPSConnection, req, context=self._context, **extra)


# every request for an asset, its API metadata included, goes through this opener
_open = urllib.request.build_opener(_PublicRedirects, _PublicHTTPS(context=http.TLS)).open


def resolve(url: str, resolution: str = "") -> Source:
    """What `url` is: for Zenodo, Wikimedia Commons, Poly Haven and Smithsonian 3D from their API or URL,
    otherwise just the URL."""
    from . import asset_sources as sources

    check_url(url)
    p = urllib.parse.urlparse(url)
    found = _zenodo(url, p) or _wikimedia(url, p) or sources.polyhaven(url, p, resolution) or \
        sources.smithsonian(url, p)
    if found:
        return found
    name = urllib.parse.unquote(p.path.rstrip("/").rsplit("/", 1)[-1])
    return Source(url=url, name=name, page=url)


# ---- plan and fetch -------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    url: str
    download_url: str
    file: str  # relative to the project root
    size: int | None
    licence: str  # canonical id
    licence_stated: str  # what the caller passed
    licence_detected: str  # what the source publishes
    licence_basis: str  # "detected from Zenodo", "stated by the agent", ...
    credit: str
    non_commercial: bool
    algo: str = ""
    digest: str = ""
    page: str = ""
    present: bool = False  # the same file is already there: nothing to download
    parts: tuple[Part, ...] = ()
    make: Callable[[Path], None] | None = field(default=None, compare=False, repr=False)
    site: str = ""
    recipe: str = ""
    doing: str = ""
    replace: bool = False  # a model made from a recipe that has changed since: built again over the last one

    def question(self) -> str:
        size = f", {_megabytes(self.size)}" if self.size else ""
        nc = " (non-commercial use only)" if self.non_commercial else ""
        files = f" with {len(self.parts)} files it reads" if self.parts else ""
        if self.recipe:
            again = " again, as its recipe changed," if self.replace else ""
            what = f"{self.doing} to make {self.url}{again} and save it as {self.file}?"
        elif self.site == "this machine":
            what = f"Copy {self.url.removeprefix('local:')}{files}{size} into the project as {self.file}?"
        elif self.make is not None:
            what = f"Download {self.url} from {self.site}{size} and save it as {self.file}?"
        else:
            what = f"Download {self.url}{files}{size} to {self.file}?"
        return f"{what} Licence {self.licence}{nc}, {self.licence_basis}. Credit: {self.credit}"


def _megabytes(n: int) -> str:
    return f"{n / 1e6:.1f} MB" if n >= 100_000 else f"{n / 1e3:.1f} kB" if n >= 1000 else f"{n} bytes"


def _safe_name(name: str) -> str:
    name = (name or "").strip()
    if (not name or name in (".", "..") or "/" in name or "\\" in name or name.startswith(".")
            or len(name) > 200 or not name.isprintable()):
        raise AssetError(f"cannot save as {name!r}: pass --name with a plain file name (no folders)")
    return name


def plan(root: Path, url: str, licence: str = "", credit: str = "", name: str = "",
         non_commercial: bool = False, resolution: str = "") -> Plan:
    """Look up the source, check the licence and the destination. Reads the source's API; never the file. `url`
    is a URL, bodyparts3d:<part>, or a file on this machine; `resolution` picks a Poly Haven size (1k, 2k, ...)."""
    from . import asset_sources as sources

    if resolution and resolution not in sources.POLYHAVEN_RESOLUTIONS:
        raise AssetError(f"--resolution {resolution!r} picks a Poly Haven size: "
                         f"{', '.join(sources.POLYHAVEN_RESOLUTIONS)}")
    if url.startswith("bodyparts3d:"):
        src = sources.bodyparts3d(url)
    elif url.startswith("make:"):
        from .shots.makers import source as made

        src = made(root, url)
    else:
        src = sources.local(url) or resolve(url, resolution)
    detected = normalise(src.licence) if src.licence else None
    stated = normalise(licence) if licence else None
    if detected is not None and stated is not None and src.recipe and src.site == "Blender":
        detected = None  # the project's own model: --licence says what the recipe's licence is, and wins
    if detected is not None:
        if stated is not None and stated.id != detected.id:
            raise AssetError(
                f"refused: --licence {licence!r} contradicts the {src.site} record, which says "
                f"{src.licence!r}. Leave --licence out to use the published one")
        lic, basis = detected, (f"stated in {src.page}" if src.recipe and src.site == "Blender"
                                else f"detected from {src.site}")
        if not detected.id:
            raise AssetError(f"refused: {src.site} publishes the licence {src.licence!r}, which manimvox does not "
                             "accept (public domain, CC0, CC BY, CC BY-SA, MIT, BSD, Apache-2.0, ISC, ODC-By, ODbL, "
                             "PDDL and OGL are); find another file")
    elif stated is not None:
        lic, basis = stated, "stated by the agent"
    else:
        lic, basis = Licence("", "unknown"), ""
    if lic.kind == "unknown" and src.site == "Smithsonian 3D":
        raise AssetError(f"refused: {sources.SMITHSONIAN_LICENCE}")
    decide(lic, non_commercial)
    if resolution and src.site != "Poly Haven":
        raise AssetError(f"--resolution picks a Poly Haven size; {src.site or 'this source'} has no sizes")
    fname = _safe_name(name or src.name)
    folder = Path(fname).stem if name and src.folder else src.folder  # --name gives a folder of its own too
    rel = f"{ASSETS_DIR}/{folder}/{fname}" if folder else f"{ASSETS_DIR}/{fname}"
    dest = root / rel
    # a file built or copied by manimvox records its canonical source (bodyparts3d:FMA7088, local:<name>)
    record_url = src.url if src.make is not None else url
    present = False

    def kept(path: Path, x: Part) -> bool:  # a file it reads with no published checksum: recorded with the asset
        return _same(path, x) or (not x.digest and recorded and path.is_file())

    recorded = replace = False
    if dest.exists() and src.recipe:  # made by manimvox: the same recipe is there, or a changed one is built again
        digest = file_digest(dest)
        ours = [e for e in load(root) if e.get("file") == rel and e.get("url") == record_url]
        # which recipe made the file there: the recorded one, or one whose rebuild put it in place and was cut short
        # before it was recorded (pending); present when that is this recipe, else built again
        made_by = [e.get("recipe") for e in ours if e.get("sha256") == digest]
        made_by += [e.get("pending_recipe") for e in ours if e.get("pending") == digest]
        if made_by:
            present = src.recipe in made_by
        elif any(e.get("recipe") == src.recipe for e in ours):  # this recipe's model, edited by hand since: kept
            present = True
        else:
            raise AssetError(f"{rel} already exists and is not the model {record_url} made (no record of it in "
                             f"{ASSETS_JSON}, or changed by hand since another recipe made it): delete it to build "
                             "the model there, or pass --name to save it under another name")
        replace = not present
    elif dest.exists():
        digest = file_digest(dest)
        recorded = any(e.get("file") == rel and e.get("url") == record_url and e.get("sha256") == digest
                       for e in load(root))
        if src.digest:  # the same file by its checksum; a file it reads that went missing is fetched again
            same = bool(src.algo) and file_digest(dest, src.algo) == src.digest
        else:  # no checksum to compare (a mesh built from BodyParts3D): this source was recorded as this file
            same = recorded
        if not same:
            raise AssetError(f"{rel} already exists and is not this file; pass --name to save it under another name")
        present = all(kept(dest.parent / x.path, x) for x in src.parts)
    for x in src.parts:
        if (dest.parent / x.path).exists() and not kept(dest.parent / x.path, x):
            raise AssetError(f"{rel.rsplit('/', 1)[0]}/{x.path} already exists and is not the file {fname} reads; "
                             "pass --name to save it in a folder of its own")
    # a file built or copied by manimvox records its canonical source (bodyparts3d:FMA7088, local:<name>)
    return Plan(url=record_url, download_url=src.url, file=rel, size=src.size,
                licence=lic.id, licence_stated=licence,
                licence_detected=src.licence, licence_basis=basis,
                credit=_one_line(credit) or src.credit or f"{src.page or url} ({lic.id})",
                non_commercial=lic.kind == "nc", algo=src.algo, digest=src.digest, page=src.page, present=present,
                parts=src.parts, make=src.make, site=src.site, recipe=src.recipe, doing=src.doing,
                replace=replace)


def _same(path: Path, x: Part) -> bool:
    return path.is_file() and bool(x.digest) and file_digest(path, x.algo) == x.digest


def _fetch_parts(folder: Path, parts: tuple[Part, ...], download: Callable[[str, Path], None],
                 written: list[Path]) -> None:
    """Put the files an asset reads beside it: downloaded (with their checksum verified) or copied from this
    machine. Each is written by its own temporary name, so one that is there is whole; one already there is kept
    if it is the same file and never replaced if it is not. Each file written is added to `written`."""
    for x in parts:
        dest = folder / x.path
        if not dest.resolve().is_relative_to(folder.resolve()):
            raise AssetError(f"refused: {x.path!r} is outside the asset's folder")
        if dest.exists():
            if _same(dest, x) or not x.digest:  # plan kept one with no checksum only when the asset is recorded
                continue
            raise AssetError(f"{dest.name} is already in {folder.name}/ and is not the file this asset reads; "
                             "pass --name to save it in a folder of its own")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        try:
            if x.url.startswith("file:"):
                shutil.copyfile(urllib.request.url2pathname(urllib.parse.urlparse(x.url).path), tmp)
            else:
                check_url(x.url)
                download(x.url, tmp)
                if x.digest and file_digest(tmp, x.algo) != x.digest:
                    raise AssetError(f"checksum mismatch for {x.url}: the {x.algo} of the download is not the one "
                                     "the source publishes; the file was discarded")
            if dest.exists():
                raise AssetError(f"{dest.name} appeared in {folder.name}/ while downloading")
            os.replace(tmp, dest)
            written.append(dest)
        finally:
            tmp.unlink(missing_ok=True)


def _stream(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": http.USER_AGENT})
    try:
        with _open(req, timeout=60) as r, open(dest, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
    except OSError as e:
        raise AssetError(f"download failed: {http.untrusted(e) or f'{type(e).__name__}: {e}'}") from None


@dataclass(frozen=True)
class Fetched:
    plan: Plan
    path: Path
    sha256: str
    bytes: int
    archive: bool


def fetch(root: Path, p: Plan, confirm: Callable[[str], bool], download: Callable[[str, Path], None] | None = None,
          today: datetime.date | None = None) -> Fetched:
    """Ask, download, verify the published checksum, then record the asset. Nothing is kept on a mismatch."""
    dest = root / p.file
    if not p.present:
        if not confirm(p.question()):
            raise AssetError(f"not {'built' if p.recipe else 'downloaded'}: {p.question()} Ask the user, then rerun "
                             "with --yes")
        if p.make is None:
            check_url(p.download_url)  # the API's file link obeys the same rule as the page the user named
        dest.parent.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        part = dest.with_name(dest.name + ".part")
        done = False
        try:
            _fetch_parts(dest.parent, p.parts, download or _stream, written)
            # the main file already there and whole (only a file it reads was missing) is kept, not fetched again
            # (with no checksum, plan let it be only when this source was recorded as it)
            if p.replace or not (dest.exists() and (not p.digest or file_digest(dest, p.algo) == p.digest)):
                (p.make or (lambda d: (download or _stream)(p.download_url, d)))(part)
                if p.digest and file_digest(part, p.algo) != p.digest:
                    raise AssetError(f"checksum mismatch for {p.url}: the {p.algo} of the download is not the one "
                                     "the source publishes; the file was discarded")
                if dest.exists() and not p.replace:
                    raise AssetError(f"{p.file} appeared while downloading; pass --name to save under another name")
                before = (root / ASSETS_JSON).read_bytes() if p.replace else b""
                if p.replace:  # the new file is pending in the record until it is in place: ours if a crash comes
                    _pending(root, p.file, p.url, file_digest(part), p.recipe)
                try:
                    os.replace(part, dest)
                except BaseException:
                    if p.replace:  # not replaced: the record is as it was
                        (root / ASSETS_JSON).write_bytes(before)
                    raise
            done = True
        finally:
            part.unlink(missing_ok=True)
            if not done:  # no half asset: the files it reads go with it
                for w in written:
                    w.unlink(missing_ok=True)
    f = Fetched(p, dest, file_digest(dest), dest.stat().st_size, dest.name.lower().endswith(ARCHIVES))
    record(root, f, today or datetime.date.today())
    return f


# ---- records --------------------------------------------------------------------------------------------------


def load(root: Path) -> list[dict]:
    path = root / ASSETS_JSON
    if not path.is_file():
        return []
    try:
        return list(json.loads(path.read_text(encoding="utf-8")).get("assets", []))
    except (ValueError, AttributeError):
        raise AssetError(f"{ASSETS_JSON} is not valid JSON; fix or remove it") from None


def _pending(root: Path, rel: str, url: str, digest: str, recipe: str) -> None:
    """Mark the record of `rel` from `url` with the file about to replace it, keeping what it says of the file there
    now."""
    items = load(root)
    for e in items:
        if e.get("file") == rel and e.get("url") == url:
            e["pending"], e["pending_recipe"] = digest, recipe
    (root / ASSETS_JSON).write_text(json.dumps({"assets": items}, indent=2, ensure_ascii=False) + "\n",
                                    encoding="utf-8")


def record(root: Path, f: Fetched, today: datetime.date) -> None:
    p = f.plan
    entry = {"url": p.url, "page": p.page, "file": p.file, "sha256": f.sha256, "bytes": f.bytes,
             "licence": p.licence, "licence_stated": p.licence_stated, "licence_detected": p.licence_detected,
             "licence_basis": p.licence_basis, "credit": p.credit, "non_commercial": p.non_commercial,
             "fetched": today.isoformat()}
    if p.recipe:  # what the model was made from, so a changed recipe is built again
        entry["recipe"] = p.recipe
    if p.parts:  # the files it reads, beside it: covered by the same record
        entry["parts"] = [x.path for x in p.parts]
    items = [a for a in load(root) if a.get("file") != p.file] + [entry]
    path = root / ASSETS_JSON
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"assets": items}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _facts(root, entry)


def _facts(root: Path, e: dict) -> None:
    path = root / "FACTS.md"
    text = path.read_text(encoding="utf-8") if path.is_file() else "# Facts\n"
    marker = f"`{e['file']}`"
    where, credit = _one_line(e["page"] or e["url"]), _one_line(e["credit"])
    line = (f"- [EXTERNAL] {marker} — {where}. Licence: {e['licence']} ({e['licence_basis']}). "
            f"Credit on screen: \"{credit}\". {'Made' if e.get('recipe') else 'Fetched'} {e['fetched']}, "
            f"sha256 {e['sha256'][:12]}.")
    if e["non_commercial"]:
        line += " Non-commercial licence: this video must not be used commercially."
    if marker in text:
        old = re.compile(rf"^- \[EXTERNAL\] {re.escape(marker)} .*$", re.MULTILINE)
        if not e.get("recipe"):
            return
        # a model built again: its own line says what is there now, even reworded by hand, as long as it is still
        # an [EXTERNAL] line; other text that names the file is the user's, and a new line goes in below it
        mine = old if old.search(text) else re.compile(rf"^- \[EXTERNAL\][^`\n]*{re.escape(marker)}.*$",
                                                      re.MULTILINE)  # its first file is this one
        if mine.search(text):
            path.write_text(mine.sub(lambda _m: line, text, count=1), encoding="utf-8")
            return
    m = re.search(r"^## Assets\s*$", text, re.MULTILINE)
    if m is None:
        text = text.rstrip("\n") + "\n\n## Assets\n\n" + line + "\n"
    else:
        nxt = re.search(r"^## ", text[m.end():], re.MULTILINE)
        end = m.end() + nxt.start() if nxt else len(text)
        text = text[:end].rstrip("\n") + "\n" + line + "\n" + ("\n" + text[end:] if nxt else "")
    path.write_text(text, encoding="utf-8")

