"""Build a Microsoft Store MSIX from the frozen Windows directory."""

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from tailor.version import STORE_BUILD_MARKER, windows_version
from tailor.windows_package import MCP_ALIAS


def execution_alias(executable, alias, subsystem):
    return f"""
        <uap5:Extension Category="windows.appExecutionAlias" Executable={quoteattr(executable)}
                        EntryPoint="Windows.FullTrustApplication">
          <uap5:AppExecutionAlias desktop4:Subsystem={quoteattr(subsystem)}>
            <uap5:ExecutionAlias Alias={quoteattr(alias)} />
          </uap5:AppExecutionAlias>
        </uap5:Extension>"""


def manifest(name, publisher, publisher_display, display, version, *, mcp, local_test):
    aliases = execution_alias(MCP_ALIAS, MCP_ALIAS, "console") if mcp else ""
    multi_instance = ' desktop4:SupportsMultipleInstances="true"' if mcp else ""
    if local_test:
        if not mcp:
            aliases = execution_alias("Curve.exe", "curveplot-preview.exe", "windows")
        display = "CurvePlot Preview"
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
         xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
         xmlns:uap5="http://schemas.microsoft.com/appx/manifest/uap/windows10/5"
         xmlns:desktop4="http://schemas.microsoft.com/appx/manifest/desktop/windows10/4"
         xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
         IgnorableNamespaces="uap uap5 desktop4 rescap">
  <Identity Name={quoteattr(name)} Publisher={quoteattr(publisher)}
            Version={quoteattr(version)} ProcessorArchitecture="x64" />
  <Properties>
    <DisplayName>{escape(display)}</DisplayName>
    <PublisherDisplayName>{escape(publisher_display)}</PublisherDisplayName>
    <Logo>Assets\\StoreLogo.png</Logo>
  </Properties>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.19041.0" MaxVersionTested="10.0.26100.0" />
  </Dependencies>
  <Resources>
    <Resource Language="zh-CN" />
    <Resource Language="en-US" />
  </Resources>
  <Applications>
    <Application Id="CurvePlot" Executable="Curve.exe" EntryPoint="Windows.FullTrustApplication"{multi_instance}>
      <uap:VisualElements DisplayName={quoteattr(display)} Description="CurvePlot"
                          BackgroundColor="transparent" Square150x150Logo="Assets\\Square150x150Logo.png"
                          Square44x44Logo="Assets\\Square44x44Logo.png" />
      <Extensions>
        <uap:Extension Category="windows.fileTypeAssociation">
          <uap:FileTypeAssociation Name="curveplot-project">
            <uap:DisplayName>CurvePlot Project</uap:DisplayName>
            <uap:SupportedFileTypes>
              <uap:FileType>.cur</uap:FileType>
            </uap:SupportedFileTypes>
          </uap:FileTypeAssociation>
        </uap:Extension>{aliases}
      </Extensions>
    </Application>
  </Applications>
  <Capabilities>
    <rescap:Capability Name="runFullTrust" />
  </Capabilities>
</Package>
"""


def write_logos(directory):
    from PIL import Image

    source = REPO / "src/tailor/resources/curve-light.png"
    with Image.open(source) as artwork:
        rgba = artwork.convert("RGBA")
    artwork = rgba.crop(rgba.getchannel("A").getbbox())
    directory.mkdir()
    for name, size in (("StoreLogo", 50), ("Square150x150Logo", 150), ("Square44x44Logo", 44)):
        logo = artwork.copy()
        logo.thumbnail((size, size), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (size, size))
        canvas.paste(logo, ((size - logo.width) // 2, (size - logo.height) // 2))
        canvas.save(directory / (name + ".png"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--makeappx", type=Path, required=True)
    parser.add_argument("--dist", type=Path, required=True, help="Frozen Curve directory")
    parser.add_argument("--name", required=True, help="Partner Center Package/Identity/Name")
    parser.add_argument("--publisher", required=True, help="Partner Center Package/Identity/Publisher")
    parser.add_argument("--publisher-display", required=True)
    parser.add_argument("--display-name", required=True, help="Reserved Microsoft Store app name")
    parser.add_argument("--mcp", action="store_true")
    parser.add_argument("--local-test", action="store_true", help="Use a separate identity for local testing")
    parser.add_argument("--revision", type=int, help="Override the third package version field")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    major, minor, patch, _ = windows_version(store=True)
    revision = args.revision if args.revision is not None else patch
    if not 0 <= revision <= 65535:
        parser.error("The package revision must be between 0 and 65535.")
    version = f"{major}.{minor}.{revision}.0"
    name = args.name + ".Preview" if args.local_test else args.name

    required_files = ("Curve.exe", MCP_ALIAS) if args.mcp else ("Curve.exe",)
    for executable in required_files:
        if not (args.dist / executable).is_file():
            parser.error(f"Missing frozen executable: {args.dist / executable}")
    if not (args.dist / "_internal").is_dir():
        parser.error("The frozen directory must contain its _internal runtime.")
    if not (args.dist / "_internal" / STORE_BUILD_MARKER).is_file():
        parser.error("Build the Windows directory with CURVE_WINDOWS_STORE=1 before packaging MSIX.")
    args.output = args.output.resolve()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="curve-msix-", dir=args.output.parent) as work:
        staging = Path(work) / "package"
        staging.mkdir()
        for executable in required_files:
            shutil.copy2(args.dist / executable, staging)
        shutil.copytree(args.dist / "_internal", staging / "_internal")
        licenses = staging / "_internal" / "licenses"
        licenses.mkdir(exist_ok=True)
        shutil.copy2(REPO / "packaging/PyWinRT-LICENSE.txt", licenses)
        write_logos(staging / "Assets")
        (staging / "AppxManifest.xml").write_text(
            manifest(name, args.publisher, args.publisher_display, args.display_name, version,
                     mcp=args.mcp, local_test=args.local_test),
            encoding="utf-8",
        )
        package = Path(work) / args.output.name
        subprocess.run([str(args.makeappx.resolve()), "pack", "/d", str(staging), "/p", str(package)],
                       check=True)
        package.replace(args.output)


if __name__ == "__main__":
    main()
