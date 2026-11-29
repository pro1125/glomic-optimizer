# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the macOS app bundle:  build_mac.sh  (or: pyinstaller --noconfirm GlomicOptimizerMac.spec)

a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=[('frontend', 'frontend')],
    hiddenimports=['keyring.backends.macOS', 'webview.platforms.cocoa'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='GlomicOptimizer',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,          # builds for the Mac you run it on (Apple Silicon -> arm64, Intel -> x86_64)
    codesign_identity=None,    # build_mac.sh signs ad-hoc afterwards; use a Developer ID here to distribute widely
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='GlomicOptimizer',
)
app = BUNDLE(
    coll,
    name='Glomic Optimizer.app',
    icon='assets/GlomicOptimizer.icns',
    bundle_identifier='com.glomic.optimizer',
    version='2.0.0',
    info_plist={
        'CFBundleName': 'Glomic Optimizer',
        'CFBundleDisplayName': 'Glomic Optimizer',
        'CFBundleShortVersionString': '2.0.0',
        'CFBundleVersion': '2.0.0',
        'LSMinimumSystemVersion': '12.0',
        'LSApplicationCategoryType': 'public.app-category.utilities',
        'NSHighResolutionCapable': True,
        # Shown by macOS the first time Glomic asks another app to quit (Optimizer > Background apps).
        'NSAppleEventsUsageDescription': 'Glomic asks an app to quit only when you choose to close it in the Optimizer.',
    },
)
