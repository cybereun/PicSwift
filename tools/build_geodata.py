"""오프라인 지도·지명 데이터(picswift/data/*.gz) 만들기 — 개발용, 배포물에는 결과만 들어간다.

    python tools/build_geodata.py <원본 폴더>

원본 (같은 폴더에 내려받아 둔다):
  https://download.geonames.org/export/dump/  cities5000.zip  KR.zip  admin1CodesASCII.txt     (CC BY 4.0)
  https://github.com/nvkelso/natural-earth-vector/tree/master/geojson
      ne_50m_admin_0_countries  ne_10m_admin_0_countries  ne_10m_admin_1_states_provinces
      ne_10m_populated_places                                                                  (퍼블릭 도메인)
"""
from __future__ import annotations

import gzip
import json
import os
import re
import sys
import unicodedata
import zipfile

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "picswift", "data")
DETAILED = {"KR", "KP", "JP"}            # 해안선을 1:1000만으로 자세히 (나머지는 1:5000만)
SCALE = 1000                             # 좌표 = 도 × 1000 정수 (약 100 m)
COUNTRY_KO = {"KR": "대한민국", "KP": "북한", "CN": "중국", "TW": "대만", "US": "미국", "CZ": "체코",
              "HK": "홍콩", "MO": "마카오", "VA": "바티칸", "NL": "네덜란드", "PS": "팔레스타인",
              "TR": "튀르키예"}
ADMIN1_KO = {"KR.06": "강원특별자치도", "KR.03": "전북특별자치도",         # 바뀐 행정구역 이름
             "KR.01": "제주특별자치도", "KR.05": "충청북도", "KR.10": "부산광역시", "KR.11": "서울특별시",
             "KR.12": "인천광역시", "KR.13": "경기도", "KR.14": "경상북도", "KR.15": "대구광역시",
             "KR.16": "전라남도", "KR.17": "충청남도", "KR.18": "광주광역시", "KR.19": "대전광역시",
             "KR.20": "경상남도", "KR.21": "울산광역시", "KR.22": "세종특별자치시",
             "FR.11": "일드프랑스", "FR.93": "프로방스알프코트다쥐르", "FR.28": "노르망디", "FR.53": "브르타뉴",
             "FR.44": "그랑테스트", "FR.94": "코르시카", "FR.76": "옥시타니", "FR.75": "누벨아키텐",
             "FR.84": "오베르뉴론알프", "FR.32": "오드프랑스", "FR.24": "상트르발드루아르", "FR.52": "페이드라루아르",
             "FR.27": "부르고뉴프랑슈콩테", "ES.51": "안달루시아", "ES.53": "카나리아 제도", "ES.54": "카스티야라만차",
             "ES.55": "카스티야레온", "ES.56": "카탈루냐", "ES.57": "에스트레마두라", "ES.58": "갈리시아",
             "ES.59": "바스크", "ES.52": "아라곤", "IT.07": "라치오", "IT.09": "롬바르디아", "IT.16": "토스카나",
             "IT.20": "베네토", "IT.04": "캄파니아", "IT.15": "시칠리아", "IT.14": "사르데냐", "IT.08": "리구리아",
             "IT.12": "피에몬테", "IT.13": "풀리아", "IT.05": "에밀리아로마냐", "IT.18": "움브리아",
             "IT.17": "트렌티노알토아디제", "IT.03": "칼라브리아", "IT.19": "발레다오스타"}


def hangul(s: str) -> bool:
    return bool(s) and all("가" <= c <= "힣" or c in " ·-0123456789" for c in s) and any("가" <= c <= "힣" for c in s)


def korean(alternates: str, suffix: str = "") -> str:
    names = [n.strip() for n in alternates.split(",") if hangul(n.strip())]
    for n in names:                      # 행정 단위까지 붙은 이름(제주시, 애월읍)을 우선
        if suffix and n[-1] in suffix and len(n) > 1:
            return n
    return names[0] if names else ""


def plain(s: str) -> str:
    """악센트·기호·'Province' 같은 말을 뺀 비교용 이름."""
    s = "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if c.isalnum() or c == " ")
    return " ".join(w for w in s.split() if w not in ("province", "state", "prefecture", "region", "of", "city"))


def table(folder: str, name: str) -> list[list[str]]:
    with zipfile.ZipFile(os.path.join(folder, name + ".zip")) as z:
        return [ln.split("\t") for ln in z.read(name + ".txt").decode("utf-8").splitlines()]


def features(folder: str, name: str) -> list[dict]:
    with open(os.path.join(folder, name + ".geojson"), encoding="utf-8") as f:
        return json.load(f)["features"]


def rings(geom: dict) -> list[list[int]]:
    """외곽선만, 정수 좌표의 차이값 [x0, y0, dx, dy, …]."""
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    out = []
    for poly in polys:
        for ring in poly:
            pts: list[tuple[int, int]] = []
            for x, y, *_ in ring:
                q = (round(x * SCALE), round(max(-85.0, min(85.0, y)) * SCALE))
                if not pts or q != pts[-1]:
                    pts.append(q)
            if len(pts) < 4:
                continue
            flat, px, py = [], 0, 0
            for x, y in pts:
                flat += [x - px, y - py]
                px, py = x, y
            out.append(flat)
    return out


def cc_of(p: dict) -> str:
    for k in ("ISO_A2_EH", "ISO_A2"):
        if len(p.get(k) or "") == 2 and p[k] != "-9":
            return p[k]
    return ""


def write(name: str, text: str) -> None:
    path = os.path.join(OUT, name)
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=9, mtime=0) as f:
        f.write(text.encode("utf-8"))
    print(f"{name}: {os.path.getsize(path) / 1024:.0f} KB")


def main(folder: str) -> None:
    os.makedirs(OUT, exist_ok=True)
    c10, c50 = features(folder, "ne_10m_admin_0_countries"), features(folder, "ne_50m_admin_0_countries")
    a1 = features(folder, "ne_10m_admin_1_states_provinces")

    # ---- 지도 모양
    shapes = [r for f in c50 if cc_of(f["properties"]) not in DETAILED for r in rings(f["geometry"])]
    shapes += [r for f in c10 if cc_of(f["properties"]) in DETAILED for r in rings(f["geometry"])]
    provinces = [r for f in a1 if f["properties"]["iso_a2"] == "KR" for r in rings(f["geometry"])]
    write("shapes.json.gz", json.dumps({"scale": SCALE, "land": shapes, "provinces": provinces}, separators=(",", ":")))

    # ---- 지명:  C 나라 / A 시도 / P 지점
    lines = []
    seen = set()
    for f in sorted(c10, key=lambda f: -(f["properties"].get("POP_EST") or 0)):   # 같은 코드의 부속 섬보다 본토 먼저
        p = f["properties"]
        if cc_of(p) and cc_of(p) not in seen:
            seen.add(cc_of(p))
            lines.append(["C", cc_of(p), COUNTRY_KO.get(cc_of(p), p.get("NAME_KO") or p["NAME"]), p["NAME_EN"] or p["NAME"]])
    # 두 자료의 시도 코드가 어긋나는 나라(프랑스 등)가 있어 코드가 아니라 (나라, 이름)으로 짝짓는다
    ko1 = {}
    for f in a1:
        p = f["properties"]
        for k in ("name", "name_en"):
            if p.get(k) and p.get("name_ko"):
                ko1.setdefault((p["iso_a2"], plain(p[k])), p["name_ko"])
    with open(os.path.join(folder, "admin1CodesASCII.txt"), encoding="utf-8") as fh:
        for ln in fh:
            code, name, *_ = ln.rstrip("\n").split("\t")
            lines.append(["A", code, ADMIN1_KO.get(code) or ko1.get((code[:2], plain(name))) or name, name])
    kr = table(folder, "KR")
    city = {(r[10], r[11]): (korean(r[3], "시군구") or r[1], r[1]) for r in kr if r[7] == "ADM2"}
    # GeoNames 의 한글 이름에는 옛 이름(레닌그라드 등)이 섞여 있어, 큰 도시는 Natural Earth 이름을 먼저 쓴다
    big = {str(int(p["GEONAMESID"])): p["NAME_KO"] for p in
           (f["properties"] for f in features(folder, "ne_10m_populated_places")) if p.get("GEONAMESID") and p.get("NAME_KO")}
    for r in table(folder, "cities5000"):
        if r[8] != "KR" and r[7] not in ("PPLX", "PPLA5") and not re.match(r"Paris \d", r[1]):   # 도시 안의 동네는 뺀다
            lines.append(["P", r[4], r[5], r[8], r[10], (big.get(r[0]) or korean(r[3]) or r[1]).removesuffix(" 시"), r[1], "", "", r[14]])
    for r in kr:
        if r[7] == "ADM1":               # 광역시·도: 지도 이름표용 (장소 찾기에는 쓰지 않음)
            lines.append(["L", r[4], r[5], "KR", r[10], "", "", "", "", r[14]])
        elif r[7] in ("ADM2", "ADM3", "ADM4"):
            c = city.get((r[10], r[11]))
            if r[7] == "ADM2":
                c, d = (korean(r[3], "시군구") or r[1], r[1]), ("", "")
            else:
                d = (korean(r[3], "읍면동가") or r[1], r[1])
            if r[10] == "22":            # 세종특별자치시: 시·군·구가 없다
                c = ("", "")
            if c is None or r[7] == "ADM4" and d[0].endswith("리"):
                continue
            lines.append(["P", r[4], r[5], "KR", r[10], c[0], c[1], d[0], d[1], r[14] if r[7] == "ADM2" else "0"])
    write("places.tsv.gz", "\n".join("\t".join(x) for x in lines))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1])
