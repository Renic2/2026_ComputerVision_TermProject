"""관측·그룹 저장소 (server/storage/results.json + thumbs/).

원본 사진은 저장하지 않는다. 디스크에는 JSON과 빗물받이 주변 이미지만 남는다.
  thumbs/{관측id}.jpg      자른 사진
  thumbs/{관측id}_seg.jpg  YOLO-Seg 결과 (같은 영역)
  thumbs/{관측id}_bev.jpg  위에서 본 격자 (leaf_bev visualize 두 번째 패널)
"""
import json
import os
import threading
from datetime import datetime
from pathlib import Path

from drain import config as C
from drain import geo


VIEW_KINDS = ("photo", "seg", "bev")      # 정보창 전환 순서


def _view_file(obs_id: int, kind: str) -> str:
    return f"{int(obs_id)}.jpg" if kind == "photo" else f"{int(obs_id)}_{kind}.jpg"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.thumbs = self.root / "thumbs"
        self.thumbs.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "results.json"
        self.lock = threading.Lock()
        self.data = self._load()

    def _load(self) -> dict:
        if self.path.exists():
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        return dict(next_obs_id=1, next_group_id=1, observations=[], groups=[])

    def _save(self):
        tmp = self.path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)        # 중간에 꺼져도 파일이 깨지지 않게

    # ------------------------------------------------------------ 조회
    def has_group_near(self, lat: float, lon: float) -> bool:
        with self.lock:
            return geo.find_group(self.data["groups"], lat, lon) is not None

    def group_obs(self, gid: int) -> list[dict]:
        return [o for o in self.data["observations"] if o.get("group_id") == gid]

    def _obs(self, oid) -> dict | None:
        return next((o for o in self.data["observations"] if o["id"] == oid), None)

    def public_group(self, g: dict) -> dict:
        """/results 한 항목 (SPEC 6절 형식 + views: 정보창에서 전환할 이미지 주소)."""
        o = self._obs(g.get("thumb_obs")) if g.get("thumb_obs") else None
        kinds = (o.get("views") or ["photo"]) if o else []
        views = {k: (f"/thumb/{g['id']}" if k == "photo" else f"/thumb/{g['id']}/{k}")
                 for k in VIEW_KINDS if k in kinds}
        return dict(id=g["id"], lat=round(g["lat"], 7), lon=round(g["lon"], 7),
                    open_ratio=None if g["open_ratio"] is None else round(g["open_ratio"], 3),
                    grade=g["grade"],
                    confidence=None if g["confidence"] is None else round(g["confidence"], 3),
                    n_obs=g["n_obs"], thumb=views.get("photo"), views=views,
                    updated_at=g["updated_at"])

    def results(self) -> list[dict]:
        with self.lock:
            return [self.public_group(g) for g in self.data["groups"]]

    def thumb_path(self, gid: int, kind: str = "photo") -> Path | None:
        if kind not in VIEW_KINDS:
            return None
        with self.lock:
            g = next((g for g in self.data["groups"] if g["id"] == gid), None)
            if g is None or not g.get("thumb_obs"):
                return None
            p = self.thumbs / _view_file(g["thumb_obs"], kind)
        return p if p.exists() else None

    # ------------------------------------------------------------ 추가
    def add_observation(self, obs: dict, images: dict[str, bytes] | None) -> tuple[dict, dict | None]:
        """obs: judge_observation 결과 + lat, lon, accuracy_m, gps_source, taken_at.
        images: {'photo'|'seg'|'bev': JPEG} — photo가 있어야 정보창에 이미지가 뜬다.
        정확도가 나쁘면 held=True로 저장만 하고 그룹에 넣지 않는다. → (저장된 obs, 공개 그룹 or None)"""
        with self.lock:
            d = self.data
            obs = dict(obs, id=d["next_obs_id"], received_at=now_iso(), group_id=None)
            d["next_obs_id"] += 1
            acc = obs.get("accuracy_m")
            obs["held"] = acc is not None and acc > C.ACCURACY_HOLD_M
            images = {k: v for k, v in (images or {}).items() if k in VIEW_KINDS and v}
            if images.get("photo"):
                for k, v in images.items():
                    (self.thumbs / _view_file(obs["id"], k)).write_bytes(v)
                obs["has_thumb"] = True
                obs["views"] = [k for k in VIEW_KINDS if k in images]
            d["observations"].append(obs)

            group = None
            if not obs["held"]:
                group = geo.find_group(d["groups"], obs["lat"], obs["lon"])
                if group is None:
                    group = dict(id=d["next_group_id"])
                    d["next_group_id"] += 1
                    d["groups"].append(group)
                obs["group_id"] = group["id"]
                members = self.group_obs(group["id"])
                group.update(geo.summarize_group(members), updated_at=now_iso())
                with_thumb = [o for o in members if o.get("has_thumb")]
                group["thumb_obs"] = with_thumb[-1]["id"] if with_thumb else None
            self._save()
            return obs, (self.public_group(group) if group else None)
