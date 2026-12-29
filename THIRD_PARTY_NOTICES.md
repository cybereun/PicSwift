# 오픈소스 구성요소 고지 (Third-Party Notices)

PicSwift 설치파일(`PicSwift_Setup_*.exe`)에는 아래 오픈소스 구성요소가 **수정 없이, 별도 파일(DLL/모듈) 형태로** 포함됩니다. (지명·지도 데이터는 표에 적은 대로 가공)
각 구성요소는 해당 라이선스를 따르며, 설치 폴더(`%LOCALAPPDATA%\Programs\PicSwift`)에서 원본 라이선스 파일을 확인할 수 있습니다.

| 구성요소 | 버전 | 라이선스 | 설치 폴더 안 라이선스 파일 | 소스 |
|---|---|---|---|---|
| Python (CPython) | 3.12.10 | PSF License 2.0 — 표준 라이브러리 구성요소(SQLite: 퍼블릭 도메인, OpenSSL: Apache-2.0, zlib 등)는 LICENSE.txt 에 함께 수록 | `python\LICENSE.txt` | https://www.python.org/downloads/source/ |
| Qt 6 (Core, Gui, Widgets, Network, Svg + 플러그인) | 6.12 | **LGPL-3.0** | `app\licenses\LGPL-3.0-only.txt`, `app\licenses\GPL-3.0-only.txt` | https://download.qt.io/official_releases/qt/ |
| PySide6-Essentials / shiboken6 (Qt for Python) | 6.12.1 | **LGPL-3.0** | 위와 같음, `python\Lib\site-packages\pyside6_essentials-*.dist-info\` | https://code.qt.io/cgit/pyside/pyside-setup.git/ |
| Pillow | 13.0.0 | MIT-CMU (HPND) — 내장 libjpeg-turbo, libpng, zlib, libwebp, libtiff, libavif 등 포함 | `python\Lib\site-packages\pillow-*.dist-info\licenses\LICENSE` | https://github.com/python-pillow/Pillow |
| pi-heif | 1.4.0 | BSD-3-Clause | `python\Lib\site-packages\pi_heif-*.dist-info\licenses\` | https://github.com/bigcat88/pillow_heif |
| libheif, libde265 (pi-heif 에 포함, HEIC **해독 전용**) | — | **LGPL-3.0** | `pi_heif-*.dist-info\licenses\LICENSES_bundled.txt` | https://github.com/strukturag/libheif · https://github.com/strukturag/libde265 |
| MinGW-w64 런타임 (libgcc_s, libstdc++, libwinpthread — pi-heif 에 포함) | — | GPL-3.0 + GCC Runtime Library Exception / MIT·BSD 계열 | — | https://www.mingw-w64.org/ |
| GeoNames 지명 데이터 (`picswift\data\places.tsv.gz`, 필요한 항목만 골라 **가공함**) | 2026-12 | **CC BY 4.0** (https://creativecommons.org/licenses/by/4.0/) | — | https://www.geonames.org/ |
| Natural Earth 지도·지명 (`picswift\data\*.gz`, 가공함) | 5.x | 퍼블릭 도메인 | — | https://www.naturalearthdata.com/ |
| Microsoft Visual C++ 런타임 (vcruntime140, msvcp140 등) | — | Microsoft 재배포 가능 구성요소 | — | — |

## LGPL 구성요소에 대해
- Qt / PySide6 / libheif / libde265 는 **동적 링크(별도 DLL)** 로만 사용하며 수정하지 않았습니다.
- 사용자는 설치 폴더의 해당 DLL을 호환되는 다른 버전으로 **직접 교체**할 수 있습니다.
- 위 "소스" 링크에서 각 구성요소의 소스 코드를 받을 수 있습니다.

## 인터넷 지도 (사용자가 켰을 때만)
- 지도 화면의 **상세 지도**는 OpenStreetMap 타일 서버에서 그림을 받아 옵니다. © OpenStreetMap contributors (ODbL, https://www.openstreetmap.org/copyright)

## 의도적으로 포함하지 않은 것
- HEIC **인코더(x265, GPL)** 는 포함하지 않습니다. PicSwift 는 HEIC/AVIF 를 읽기만 하며, 저장은 JPG/PNG/WebP 등으로 합니다.
  (`pillow-heif` 대신 해독 전용 `pi-heif` 를 쓰는 이유 — `docs/DEVELOPMENT_GUIDE.md` 13.6 참고)

## 개발·빌드 전용 도구 (배포물에 포함되지 않음)
NSIS(설치파일 제작), MinGW-w64 GCC(실행기 컴파일), pytest, PyInstaller(선택적 `build.bat`).
