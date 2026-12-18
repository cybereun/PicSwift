#!/usr/bin/env bash
# PicSwift Windows 설치파일 빌드 (Linux/WSL 에서 실행, Windows 불필요)
#   필요: nsis(makensis), mingw-w64, python3 + pip, curl, unzip
#   결과: installer/out/PicSwift_Setup_<버전>.exe
set -euo pipefail
cd "$(dirname "$0")"
PYVER=3.12.10
VERSION=$(python3 -c "import re;print(re.search(r'__version__ = \"(.+?)\"', open('../picswift/__init__.py').read()).group(1))")
echo "PicSwift $VERSION"
WORK=build; STAGE=stage
rm -rf "$WORK" "$STAGE" out && mkdir -p "$WORK/wheels" "$STAGE/python" out

echo "[1/6] Windows용 Python $PYVER (공식 NuGet 패키지)"
curl -sSfL -o "$WORK/python.nupkg" "https://api.nuget.org/v3-flatcontainer/python/$PYVER/python.$PYVER.nupkg"
unzip -q "$WORK/python.nupkg" 'tools/*' -d "$WORK/py"
cp -r "$WORK/py/tools/." "$STAGE/python/"

echo "[2/6] Windows용 PySide6-Essentials / Pillow 휠"
python3 -m pip download -q --platform win_amd64 --python-version 3.12 --implementation cp \
  --only-binary=:all: -r ../requirements.txt -d "$WORK/wheels"
SP="$STAGE/python/Lib/site-packages"; mkdir -p "$SP"
for w in "$WORK"/wheels/*.whl; do unzip -q -o "$w" -d "$SP"; done
# 휠의 *.data/{platlib,purelib} 는 pip 이 site-packages 루트로 옮기는 내용 (예: libheif.dll) → 똑같이 처리
for d in "$SP"/*.data; do
  [ -d "$d" ] || continue
  for sub in platlib purelib; do
    [ -d "$d/$sub" ] && cp -r "$d/$sub/." "$SP/"
  done
  rm -rf "$d"
done

echo "[3/6] 불필요한 구성요소 제거 (QtCore/QtGui/QtWidgets/QtNetwork 만 사용)"
( cd "$STAGE/python"
  rm -rf include libs Lib/test Lib/idlelib Lib/tkinter Lib/turtledemo Lib/ensurepip Lib/lib2to3 \
         Lib/pydoc_data DLLs/_tkinter.pyd DLLs/tcl*.dll DLLs/tk*.dll tcl Lib/site-packages/pip* )
( cd "$SP/PySide6"
  rm -rf ./*.exe qml metatypes include typesystems glue scripts doc examples resources opengl32sw.dll \
         pyside6qml*.dll vcamp140.dll vccorlib140.dll \
         plugins/{designer,networkinformation,qmltooling,sqldrivers,tls,vectorimageformats,platforminputcontexts,generic} \
         plugins/imageformats/qpdf.dll plugins/platforms/{qdirect2d,qminimal,qoffscreen}.dll
  find . -name '*.pyi' -delete
  ls ./*.pyd | grep -vE '/(QtCore|QtGui|QtWidgets|QtNetwork)\.' | xargs -r rm -f
  ls ./Qt6*.dll | grep -vE '/Qt6(Core|Gui|Widgets|Svg|Network)\.dll$' | xargs -r rm -f
  ls translations | grep -vE '^(qt|qtbase)_ko\.qm$' | sed 's#^#translations/#' | xargs -r rm -f )

echo "[4/6] DLL 의존성 검사 (번들 DLL 이 서로를 모두 찾을 수 있는지)"
python3 - "$STAGE" <<'PY'
import os, re, subprocess, sys
root = sys.argv[1]
# Windows 에 기본으로 있는 DLL 이 아닌 "같이 배포해야 하는" DLL 이름 패턴
BUNDLED = re.compile(r"^(qt6|pyside6|shiboken6|python3|vcruntime|msvcp|concrt|lib|zlib|_)", re.I)
dirs = {}
for r, _, fs in os.walk(root):
    for f in fs:
        if f.lower().endswith((".dll", ".pyd")):
            dirs.setdefault(r, set()).add(f.lower())
py_dir = os.path.join(root, "python")
bad = []
for r, names in dirs.items():
    for f in names:
        out = subprocess.run(["x86_64-w64-mingw32-objdump", "-p", os.path.join(r, f)],
                             capture_output=True, text=True).stdout
        for line in out.splitlines():
            if "DLL Name:" not in line:
                continue
            d = line.split(":", 1)[1].strip().lower()
            if not BUNDLED.match(d):
                continue
            # Windows DLL 검색: 같은 폴더 → python 폴더(실행 파일 위치). PySide6/shiboken6 는 서로의 폴더를 추가 등록
            search = [r, py_dir, os.path.join(py_dir, "Lib", "site-packages", "PySide6"),
                      os.path.join(py_dir, "Lib", "site-packages", "shiboken6")]
            if not any(d in dirs.get(s, ()) for s in search):
                bad.append(f"{os.path.relpath(os.path.join(r, f), root)} -> {d}")
if bad:
    sys.exit("누락된 DLL:\n  " + "\n  ".join(sorted(set(bad))))
print("  OK")
PY

echo "[5/6] 실행기 PicSwift.exe + 앱 파일"
x86_64-w64-mingw32-windres launcher.rc -O coff -o "$WORK/launcher.res"
x86_64-w64-mingw32-gcc -O2 -s -municode -mwindows -finput-charset=UTF-8 -o "$STAGE/PicSwift.exe" \
  launcher.c "$WORK/launcher.res"
mkdir -p "$STAGE/app"
cp -r ../picswift ../assets ../licenses ../PicSwift.pyw ../README.md ../LICENSE ../THIRD_PARTY_NOTICES.md "$STAGE/app/"
find "$STAGE/app" -name __pycache__ -prune -exec rm -rf {} +

echo "[6/6] 설치파일 생성 (NSIS)"
makensis -V2 -DVERSION="$VERSION" PicSwift.nsi
ls -la out/
