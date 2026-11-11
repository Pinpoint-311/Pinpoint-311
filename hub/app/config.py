"""Hub configuration: one JSON file (path in HUB_CONFIG) plus env vars for keys.

Everything place-specific -- the county, its towns, their Pinpoint addresses,
road owners -- lives in the config file supplied at deploy time. The repo only
carries a fictional example (config.example.json).
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
from pathlib import Path
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]{0,100}$")

DEFAULT_TRUSTED_CIDRS = [
    "127.0.0.0/8", "::1/128",
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _http_url(value: Optional[str], field: str) -> Optional[str]:
    if value is None or value == "":
        return None
    if not re.match(r"^https?://[^\s/]+", value):
        raise ValueError(f"{field} must be an http(s) URL")
    return value.rstrip("/")


class County(_Strict):
    name: str
    short_name: str
    bbox: Tuple[float, float, float, float]  # minx (lng), miny (lat), maxx, maxy
    center: Tuple[float, float]  # lat, lng
    zoom: int = Field(11, ge=3, le=19)
    demo_banner: Optional[str] = None
    languages: List[str] = ["en", "es"]

    @model_validator(mode="after")
    def _bbox_sane(self):
        minx, miny, maxx, maxy = self.bbox
        if not (-180 <= minx < maxx <= 180 and -90 <= miny < maxy <= 90):
            raise ValueError("county.bbox must be [minLng, minLat, maxLng, maxLat]")
        lat, lng = self.center
        if not (miny <= lat <= maxy and minx <= lng <= maxx):
            raise ValueError("county.center ([lat, lng]) must be inside county.bbox")
        return self

    def contains(self, lat: float, lng: float) -> bool:
        minx, miny, maxx, maxy = self.bbox
        return miny <= lat <= maxy and minx <= lng <= maxx


class GeoData(_Strict):
    municipalities_path: str
    municipality_name_property: str = "name"
    roads_path: Optional[str] = None
    road_owner_property: str = "owner"
    road_name_property: str = "name"
    road_distance_m: float = Field(25.0, gt=0, le=200)


class Member(_Strict):
    display_name: str
    municipality: Optional[str] = None  # name as in the geodata; None for the county
    base_url: str  # internal address the hub calls
    public_url: str  # residents' portal, for tracking links
    api_key_env: str
    color: str = "#6366f1"
    phone: Optional[str] = None
    road_categories: List[str] = []
    is_county: bool = False
    # Other names a town's own routing rule may use for this member, e.g. a
    # town that redirects county roads to "County of Lakemoor". Matched, like
    # display_name, without regard to case, punctuation or a leading "the".
    aliases: List[str] = []
    # A seal or logo for the "this falls within" card: a PNG, JPEG or WebP
    # file, relative to the config file. Served by the hub at /brand/seal/<id>.
    seal_path: Optional[str] = None

    @field_validator("base_url", "public_url")
    @classmethod
    def _urls(cls, v, info):
        return _http_url(v, info.field_name)

    @field_validator("color")
    @classmethod
    def _color(cls, v):
        if not _COLOR.match(v):
            raise ValueError("color must be #rrggbb")
        return v

    @field_validator("api_key_env")
    @classmethod
    def _env(cls, v):
        if not _ENV_NAME.match(v):
            raise ValueError("api_key_env must be an environment variable NAME, not a key")
        return v


class NonMember(_Strict):
    display_name: str
    phone: Optional[str] = None
    website: Optional[str] = None
    tool_name: Optional[str] = None
    tool_url: Optional[str] = None
    email: Optional[str] = None
    note: Optional[str] = None

    @field_validator("website", "tool_url")
    @classmethod
    def _urls(cls, v, info):
        return _http_url(v, info.field_name)


class Agency(_Strict):
    name: str
    phone: Optional[str] = None
    url: Optional[str] = None
    note: Optional[str] = None

    @field_validator("url")
    @classmethod
    def _url(cls, v):
        return _http_url(v, "url")


class RoadOwner(_Strict):
    member: Optional[str] = None
    agency: Optional[str] = None
    # Town category code -> owner's category code. Codes are matched as-is,
    # so towns that share a code (e.g. POTHOLE) need one entry.
    category_map: Dict[str, str] = {}
    # Per-town overrides: {member_id: {town code: owner code}}.
    category_map_by_member: Dict[str, Dict[str, str]] = {}
    default_category: Optional[str] = None

    @model_validator(mode="after")
    def _one_owner(self):
        if bool(self.member) == bool(self.agency):
            raise ValueError("each road_owners entry needs exactly one of member or agency")
        return self

    def target_code(self, from_member: str, code: str) -> Optional[str]:
        per = self.category_map_by_member.get(from_member) or {}
        return per.get(code) or self.category_map.get(code) or self.default_category


class FrontDoor(_Strict):
    """The page itself: which member's public endpoints back the shared portal
    components (map settings, address search, photo check), and which map
    vendor the Content-Security-Policy admits."""
    # Defaults to the county member, else the first member.
    member: Optional[str] = None
    # Must match the map provider that member's Pinpoint is set to; None
    # admits no map vendor (the address box still works, without a map).
    map_provider: Optional[Literal["google", "esri", "azure", "apple"]] = None
    # The county's own logo for the header (PNG, JPEG or WebP, relative to the
    # config file), served at /brand/logo. Without it the front-door member's
    # logo is used when that is an inline image, else none.
    logo_path: Optional[str] = None


class HubConfig(_Strict):
    county: County
    geodata: GeoData
    members: Dict[str, Member]
    non_members: Dict[str, NonMember] = {}
    agencies: Dict[str, Agency] = {}
    road_owners: Dict[str, RoadOwner] = {}
    proxy_trusted_cidrs: List[str] = DEFAULT_TRUSTED_CIDRS
    noindex: bool = False
    overview_days: int = Field(90, ge=1, le=366)
    # Optional per-language overrides of UI strings: {"en": {"key": "text"}}.
    strings: Dict[str, Dict[str, str]] = {}
    frontdoor: FrontDoor = FrontDoor()
    # Categories that are the same problem under different codes, for the
    # merged list a resident sees at a spot: {code: the code it counts as}.
    # Codes that are equal already match; this is only for different ones,
    # e.g. {"ROAD": "POTHOLE"} when a town's ROAD covers the county's POTHOLE.
    category_aliases: Dict[str, str] = {}

    @field_validator("members", "agencies")
    @classmethod
    def _ids(cls, v):
        for key in v:
            if not _ID.match(key):
                raise ValueError(f"id {key!r} must be lowercase letters, digits, - or _")
        return v

    @field_validator("proxy_trusted_cidrs")
    @classmethod
    def _cidrs(cls, v):
        for c in v:
            ipaddress.ip_network(c, strict=False)
        return v

    @model_validator(mode="after")
    def _refs(self):
        if not self.members:
            raise ValueError("at least one member is required")
        if self.frontdoor.member and self.frontdoor.member not in self.members:
            raise ValueError(f"frontdoor.member {self.frontdoor.member!r} is not a member")
        for code, owner in self.road_owners.items():
            if owner.member and owner.member not in self.members:
                raise ValueError(f"road_owners[{code}].member {owner.member!r} is not a member")
            if owner.agency and owner.agency not in self.agencies:
                raise ValueError(f"road_owners[{code}].agency {owner.agency!r} is not an agency")
        seen = {}
        for mid, m in self.members.items():
            if m.municipality:
                if m.municipality in seen:
                    raise ValueError(f"{m.municipality!r} is claimed by members {seen[m.municipality]} and {mid}")
                seen[m.municipality] = mid
                if m.municipality in self.non_members:
                    raise ValueError(f"{m.municipality!r} is both a member and a non-member")
        return self

    # -- lookups -----------------------------------------------------------
    def member_for_municipality(self, name: Optional[str]) -> Optional[str]:
        if not name:
            return None
        for mid, m in self.members.items():
            if m.municipality == name:
                return mid
        return None

    def portal_member(self) -> str:
        """The member whose public Pinpoint endpoints the page's shared components use."""
        return self.frontdoor.member or self.county_member() or next(iter(self.members))

    def canonical_code(self, code: str) -> str:
        return self.category_aliases.get(code, code)

    def member_for_name(self, name: Optional[str]) -> Optional[str]:
        """The member a town's routing rule names (display name or alias), if any."""
        want = _norm_name(name)
        if not want:
            return None
        for mid, m in self.members.items():
            names = [m.display_name, *(m.aliases or [])]
            if m.municipality:
                names.append(m.municipality)
            if any(_norm_name(n) == want for n in names):
                return mid
        return None

    def county_member(self) -> Optional[str]:
        for mid, m in self.members.items():
            if m.is_county:
                return mid
        return None


def _norm_name(name: Optional[str]) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).split()
    if words and words[0] == "the":
        words = words[1:]
    return " ".join(words)


def load_config(path: Optional[str] = None) -> HubConfig:
    path = path or os.environ.get("HUB_CONFIG") or "config.json"
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    cfg = HubConfig.model_validate(data)
    base = p.resolve().parent
    # Relative geodata paths are relative to the config file.
    for attr in ("municipalities_path", "roads_path"):
        value = getattr(cfg.geodata, attr)
        if value and not os.path.isabs(value):
            setattr(cfg.geodata, attr, str(base / value))
    for m in cfg.members.values():
        if m.seal_path and not os.path.isabs(m.seal_path):
            m.seal_path = str(base / m.seal_path)
    if cfg.frontdoor.logo_path and not os.path.isabs(cfg.frontdoor.logo_path):
        cfg.frontdoor.logo_path = str(base / cfg.frontdoor.logo_path)
    return cfg


def read_api_keys(cfg: HubConfig, environ=None) -> Dict[str, Optional[str]]:
    """Member id -> key from the env var the config names (None when unset)."""
    environ = os.environ if environ is None else environ
    return {mid: (environ.get(m.api_key_env) or None) for mid, m in cfg.members.items()}
