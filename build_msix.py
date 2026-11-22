import shutil, subprocess, pathlib, glob
from PyQt6.QtGui import QImage, QPainter, QColor, QIcon
from PyQt6.QtCore import Qt

BASE = pathlib.Path(".").resolve()
DIST = BASE / "dist" / "SClip"
MSIX_DIR = BASE / "msix_build"
ASSETS = MSIX_DIR / "Assets"
OUTPUT = BASE / "SClip-1.0.0.0.msix"

if MSIX_DIR.exists():
    shutil.rmtree(MSIX_DIR)
ASSETS.mkdir(parents=True, exist_ok=True)

if DIST.exists():
    for item in DIST.iterdir():
        dest = MSIX_DIR / item.name
        shutil.copytree(item, dest) if item.is_dir() else shutil.copy2(item, dest)
else:
    shutil.copy2(BASE / "dist" / "SClip.exe", MSIX_DIR / "SClip.exe")

ico = BASE / "sclip.ico"
src = QImage(str(ico)) if ico.exists() else QImage()
if src.isNull():
    src = QImage(256, 256, QImage.Format.Format_ARGB32)
    src.fill(QColor(56, 189, 248, 255))

for name, size in [("StoreLogo.png", 50), ("Square44x44Logo.png", 44), ("Square150x150Logo.png", 150)]:
    src.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation).save(str(ASSETS / name), "PNG")

wide = QImage(310, 150, QImage.Format.Format_ARGB32)
wide.fill(QColor(15, 23, 42, 255))
icon = src.scaled(110, 110, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
p = QPainter(wide)
p.drawImage(100, 20, icon)
p.end()
wide.save(str(ASSETS / "Wide310x150Logo.png"), "PNG")

manifest = r"""<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
         xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
         xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
         IgnorableNamespaces="uap rescap">
  <Identity Name="Smartupworld.SClip-ClipboardManager"
            Publisher="CN=A10ED12C-0499-4FBE-8193-87C74DAFC0BB"
            Version="1.0.0.0"
            ProcessorArchitecture="x64" />
  <Properties>
    <DisplayName>SClip - Clipboard Manager</DisplayName>
    <PublisherDisplayName>Smartupworld</PublisherDisplayName>
    <Logo>Assets\StoreLogo.png</Logo>
  </Properties>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.17763.0" MaxVersionTested="10.0.26100.0" />
  </Dependencies>
  <Resources>
    <Resource Language="en-us" />
  </Resources>
  <Applications>
    <Application Id="SClipApp" Executable="SClip.exe" EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements DisplayName="SClip - Clipboard Manager"
                          Description="Lightweight Windows clipboard history manager."
                          BackgroundColor="transparent"
                          Square150x150Logo="Assets\Square150x150Logo.png"
                          Square44x44Logo="Assets\Square44x44Logo.png">
        <uap:DefaultTile Wide310x150Logo="Assets\Wide310x150Logo.png" />
      </uap:VisualElements>
    </Application>
  </Applications>
  <Capabilities>
    <rescap:Capability Name="runFullTrust" />
  </Capabilities>
</Package>"""

(MSIX_DIR / "AppxManifest.xml").write_text(manifest, encoding="utf-8")

sdks = sorted(glob.glob(r"C:\Program Files (x86)\Windows Kits\10\bin\10.0*\x64\makeappx.exe")) + sorted(glob.glob(r"C:\Program Files\Windows Kits\10\bin\10.0*\x64\makeappx.exe"))
if not sdks:
    raise FileNotFoundError("makeappx.exe not found.")
if OUTPUT.exists():
    OUTPUT.unlink()
subprocess.run([sdks[-1], "pack", "/d", str(MSIX_DIR), "/p", str(OUTPUT), "/o"], check=True)
print("BUILT SUCCESS:", OUTPUT)
