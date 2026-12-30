# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

pdfium_datas, pdfium_binaries, pdfium_hiddenimports = collect_all('pypdfium2')

a = Analysis(
    ['ncert_highlighter_app.py'],
    pathex=[],
    binaries=pdfium_binaries,
    datas=[
        ('assets/spectrastudy_icon.png', 'assets'),
        ('assets/spectrastudy_icon.ico', 'assets'),
        ('assets/spectrastudy_folder.png', 'assets'),
        ('assets/spectrastudy_folder.ico', 'assets'),
        ('assets/spectrastudy_logo.png', 'assets'),
        ('assets/launch_animation.mp4', 'assets'),
        ('ui_studio.html', '.'),
        ('version.json', '.'),
    ] + pdfium_datas,
    hiddenimports=pdfium_hiddenimports + ['reportlab.pdfgen.canvas', 'PIL.Image'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['pymupdf', 'fitz'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='SpectraStudy',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/spectrastudy_icon.ico'],
)
