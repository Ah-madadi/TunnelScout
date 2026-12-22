# -*- mode: python ; coding: utf-8 -*-
import glob
import os
import platform
import re

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
SYS = platform.system()


def _read_app_version():
    init_path = os.path.join(ROOT, "src", "tunnelscout", "__init__.py")
    with open(init_path, "r", encoding="utf-8") as fh:
        match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', fh.read(), re.MULTILINE)
    return match.group(1) if match else "0.0.0"


APP_VER = _read_app_version()
version_info = None
if SYS == "Windows":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    _nums = [int(p) for p in re.findall(r"\d+", APP_VER)][:4]
    while len(_nums) < 4:
        _nums.append(0)
    _ver_tuple = tuple(_nums)
    version_info = VSVersionInfo(
        ffi=FixedFileInfo(
            filevers=_ver_tuple,
            prodvers=_ver_tuple,
            mask=0x3F,
            flags=0x0,
            OS=0x40004,
            fileType=0x1,
            subtype=0x0,
            date=(0, 0),
        ),
        kids=[
            StringFileInfo(
                [
                    StringTable(
                        "040904B0",
                        [
                            StringStruct("CompanyName", "Amir Hossein Madadi"),
                            StringStruct("FileDescription", "TunnelScout — Windscribe route, protocol, and throughput scout"),
                            StringStruct("FileVersion", APP_VER),
                            StringStruct("InternalName", "TunnelScout"),
                            StringStruct("LegalCopyright", "Copyright (c) 2026 Amir Hossein Madadi (AGPL-3.0-or-later)"),
                            StringStruct("OriginalFilename", "TunnelScout.exe"),
                            StringStruct("ProductName", "TunnelScout"),
                            StringStruct("ProductVersion", APP_VER),
                        ],
                    )
                ]
            ),
            VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
        ],
    )

icon_file = os.path.join(ROOT, "assets", "icons", "tunnelscout.ico")
if SYS == "Darwin":
    icon_file = os.path.join(ROOT, "assets", "icons", "tunnelscout.icns")
elif SYS == "Linux":
    icon_file = os.path.join(ROOT, "assets", "icons", "tunnelscout.png")

_icon_files = [
    os.path.join(ROOT, "assets", "icons", "tunnelscout.png"),
    *sorted(glob.glob(os.path.join(ROOT, "assets", "icons", "logo_*.png"))),
]
if SYS == "Windows":
    _icon_files.append(os.path.join(ROOT, "assets", "icons", "tunnelscout.ico"))
elif SYS == "Darwin":
    _icon_files.append(os.path.join(ROOT, "assets", "icons", "tunnelscout.icns"))

datas = [
    (os.path.join(ROOT, "assets", "fonts"), os.path.join("assets", "fonts")),
    *[(p, os.path.join("assets", "icons")) for p in _icon_files if os.path.isfile(p)],
    (os.path.join(ROOT, "assets", "flags"), os.path.join("assets", "flags")),
    (os.path.join(ROOT, "locations.json"), "."),
]

a = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "_tkinter",
        "customtkinter",
        "pytest",
        "_pytest",
        "unittest",
        "pydoc",
        "doctest",
        "PySide6.QtQml",
        "PySide6.QtQmlModels",
        "PySide6.QtQmlCore",
        "PySide6.QtQuick",
        "PySide6.QtQuickWidgets",
        "PySide6.QtQuickControls2",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebChannel",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "PySide6.QtSpatialAudio",
        "PySide6.QtNetwork",
        "PySide6.QtSql",
        "PySide6.QtTest",
        "PySide6.QtXml",
        "PySide6.QtDesigner",
        "PySide6.QtHelp",
        "PySide6.QtUiTools",
        "PySide6.QtOpenGL",
        "PySide6.QtOpenGLWidgets",
        "PySide6.QtPrintSupport",
        "PySide6.QtSvg",
        "PySide6.QtSvgWidgets",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.Qt3DInput",
        "PySide6.Qt3DLogic",
        "PySide6.Qt3DAnimation",
        "PySide6.Qt3DExtras",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
        "PySide6.QtGraphs",
        "PySide6.QtBluetooth",
        "PySide6.QtNfc",
        "PySide6.QtPositioning",
        "PySide6.QtLocation",
        "PySide6.QtSensors",
        "PySide6.QtSerialPort",
        "PySide6.QtSerialBus",
        "PySide6.QtRemoteObjects",
        "PySide6.QtScxml",
        "PySide6.QtStateMachine",
        "PySide6.QtTextToSpeech",
        "PySide6.QtVirtualKeyboard",
        *(["PySide6.QtDBus"] if SYS == "Windows" else []),
    ],
    noarchive=False,
    optimize=0,
)

# Strip unused giant Qt6 binaries, frameworks (macOS names omit "6"), plugins, and translations.
# Keep Core/Gui/Widgets (+ DBus on Linux) and ICO/JPEG/PNG imageformats.
_DROP_BINARY_SUBSTRS = (
    "opengl32sw.dll",
    "d3dcompiler_47.dll",
    "qt6opengl",
    "qtopengl",
    "qt6qml",
    "qtqml",
    "qt6quick",
    "qtquick",
    "qt6pdf",
    "qtpdf",
    "qt6svg",
    "qtsvg",
    "qt6network",
    "qtnetwork",
    "qt6virtualkeyboard",
    "qtvirtualkeyboard",
    "qt6printsupport",
    "qtprintsupport",
    "qt6sql",
    "qtsql",
    "qt6shadertools",
    "qtshadertools",
    "qt6labs",
    "qtlabs",
    "qt6multimedia",
    "qtmultimedia",
    "qt6charts",
    "qtcharts",
    "qt6graphs",
    "qtgraphs",
    "qt63d",
    "qt3d",
    "qt6webengine",
    "qtwebengine",
    "qt6sensors",
    "qtsensors",
    "qt6positioning",
    "qtpositioning",
    "qt6serialport",
    "qtserialport",
    "qt6bluetooth",
    "qtbluetooth",
    "qt6nfc",
    "qtnfc",
    "qt6texttospeech",
    "qttexttospeech",
    "qt6spatialaudio",
    "qtspatialaudio",
    "qt6statemachine",
    "qtstatemachine",
    "qt6scxml",
    "qtscxml",
    "qt6remoteobjects",
    "qtremoteobjects",
    "qt6help",
    "qthelp",
    "qt6designer",
    "qtdesigner",
    "qt6test",
    "qttest",
    *(["qt6dbus", "qtdbus"] if SYS == "Windows" else []),
    "qsvg",
    "qgif",
    "qwebp",
    "qtiff",
    "qicns",
    "qjp2",
    "qtga",
    "qwbmp",
    "qmng",
    "qpdf",
    "plugins/sqldrivers/",
    "plugins/tls/",
    "plugins/networkinformation/",
    "plugins/printsupport/",
    "plugins/qmltooling/",
    "plugins/sceneparsers/",
    "plugins/renderers/",
    "plugins/multimedia/",
    "plugins/position/",
    "plugins/sensors/",
    "plugins/texttospeech/",
    "plugins/assetimporters/",
    "plugins/geometryloaders/",
    "plugins/canbus/",
    "plugins/generic/",
    "plugins/webview/",
)
_DROP_DATA_SUBSTRS = (
    "pyside6/translations/",
    "pyside6/qml/",
    "pyside6\\translations\\",
    "pyside6\\qml\\",
    "pyside6/qt/libexec/",
    "pyside6\\qt\\libexec\\",
    "pyside6/qt/resources/",
    "pyside6\\qt\\resources\\",
    "pyside6/include/",
    "pyside6\\include\\",
    "shiboken6/include/",
    "shiboken6\\include\\",
    "qt6/translations/",
    "qt6/qml/",
    ".pyi",
)


def _keep_toc_entry(entry, drop_substrs):
    dest = entry[0].lower().replace("\\", "/")
    src = (entry[1] if len(entry) > 1 and isinstance(entry[1], str) else "").lower().replace("\\", "/")
    if dest.startswith(("assets/", "locations.json")):
        return True
    for needle in drop_substrs:
        n = needle.replace("\\", "/")
        if n in dest or n in src:
            return False
    return True


a.binaries = [e for e in a.binaries if _keep_toc_entry(e, _DROP_BINARY_SUBSTRS)]
a.datas = [e for e in a.datas if _keep_toc_entry(e, _DROP_DATA_SUBSTRS)]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="TunnelScout",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_file,
    version=version_info,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="TunnelScout",
)

if SYS == "Darwin":
    app = BUNDLE(
        coll,
        name="TunnelScout.app",
        icon=icon_file,
        bundle_identifier="com.ahmadadi.tunnelscout",
        info_plist={
            "CFBundleShortVersionString": "2.0.2",
            "CFBundleVersion": "2.0.2",
            "NSHighResolutionCapable": True,
        },
    )
