; Version values are passed by tools/package_windows.py from version.py.
[Setup]
AppId={{CA3F3C57-873D-41DF-9F15-3264E20BF04F}
AppName=CurvePlot
AppVersion={#ProductVersion}
AppVerName=CurvePlot {#ProductLabel}
AppPublisher=NolinReid
AppComments=Based on Tailor by David Fokkema and contributors; GPL-3.0-or-later
AppMutex=CurvePlot.Windows.Running
DefaultDirName={localappdata}\Programs\Curve
DefaultGroupName=Curve
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#OutputPath}
OutputBaseFilename=CurvePlot-{#ProductVersion}-Windows-x64-Setup
SetupIconFile=Curve.ico
UninstallDisplayIcon={app}\Curve.exe
VersionInfoVersion={#FileVersion}
VersionInfoTextVersion={#ProductLabel}
VersionInfoProductName=CurvePlot
VersionInfoProductVersion={#FileVersion}
VersionInfoProductTextVersion={#ProductLabel}
LicenseFile=..\LICENSE
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
CloseApplications=no
RestartApplications=no
DisableProgramGroupPage=yes
UsePreviousAppDir=yes
Uninstallable=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[CustomMessages]
english.CurveMcpInUse=An AI client is still running Curve MCP from this installation. Quit the client using Curve MCP, then run Setup again. No installation files have been changed.
chinesesimplified.CurveMcpInUse=此安装目录的 Curve MCP 仍被 AI 客户端占用。请完全退出正在使用 Curve MCP 的客户端，再重新运行安装器。安装文件尚未改动。

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#AppSource}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Curve"; Filename: "{app}\Curve.exe"; AppUserModelID: "local.physicsplot.desktop"
Name: "{autodesktop}\Curve"; Filename: "{app}\Curve.exe"; Tasks: desktopicon; AppUserModelID: "local.physicsplot.desktop"

[Registry]
Root: HKCU; Subkey: "Software\Classes\CurvePlot.Project"; ValueType: string; ValueData: "CurvePlot 项目"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\CurvePlot.Project\DefaultIcon"; ValueType: string; ValueData: """{app}\Curve.exe"",0"
Root: HKCU; Subkey: "Software\Classes\CurvePlot.Project\shell\open\command"; ValueType: string; ValueData: """{app}\Curve.exe"" ""%1"""
Root: HKCU; Subkey: "Software\Classes\.cur\OpenWithProgids"; ValueType: string; ValueName: "CurvePlot.Project"; ValueData: ""; Flags: uninsdeletevalue uninsdeletekeyifempty
Root: HKCU; Subkey: "Software\Classes\Applications\Curve.exe\shell\open\command"; ValueType: string; ValueData: """{app}\Curve.exe"" ""%1"""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Curve.exe\SupportedTypes"; ValueType: string; ValueName: ".cur"; ValueData: ""

[Run]
Filename: "{app}\Curve.exe"; Description: "{cm:LaunchProgram,CurvePlot}"; Flags: nowait postinstall skipifsilent unchecked

[Code]
function CurveMcpInUse(const Directory: String): Boolean;
var
  Locator, Service, Processes, Process, ImagePath: Variant;
  Index: Integer;
  ExpectedPath: String;
begin
  Result := False;
  ExpectedPath := AddBackslash(Directory) + 'curveplot-mcp.exe';
  if not FileExists(ExpectedPath) then
    Exit;

  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Service := Locator.ConnectServer('.', 'root\CIMV2');
    Processes := Service.ExecQuery(
      'SELECT Name, ExecutablePath FROM Win32_Process WHERE Name = "curveplot-mcp.exe"',
      'WQL', 0);
    for Index := 0 to Processes.Count - 1 do
    begin
      Process := Processes.ItemIndex(Index);
      ImagePath := Process.ExecutablePath;
      if not VarIsNull(ImagePath) and not VarIsEmpty(ImagePath) then
      begin
        if CompareText(ImagePath, ExpectedPath) = 0 then
        begin
          Log('Curve MCP is running from the selected installation directory.');
          Result := True;
          Exit;
        end;
      end;
    end;
  except
    Log('Could not query Curve MCP processes: ' + GetExceptionMessage);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if CurveMcpInUse(ExpandConstant('{app}')) then
    Result := CustomMessage('CurveMcpInUse');
end;
