; Bind Studio one-package installer (Inno Setup 6 - https://jrsoftware.org/isinfo.php)
;
; What one download gives the user:
;   1. BindStudio.exe + runtime      (PyInstaller onedir from build-exe.cmd - no Python needed)
;   2. vJoy driver                   (redist\vJoySetup.exe, silent, only if not installed)
;   3. HidHide driver                (redist\HidHide_Setup.exe, silent /qn, only if not installed)
;   4. WebView2 runtime              (redist\MicrosoftEdgeWebview2Setup.exe, only if missing - Win10 pre-2022)
;   5. Start-menu + desktop shortcut; first launch seeds %LOCALAPPDATA%\BindStudio
; Then inside the app: "Set up vJoy..." and "Hide sticks from game..." finish the driver config
; (both one UAC prompt each). Drivers may ask for a reboot; the installer relays that.
;
; Build: build-installer.cmd (fetches the redists into installer\redist, builds the exe, runs ISCC).

#define AppName "Bind Studio"
#ifndef AppVersion
  #define AppVersion "1.3.1"
#endif
#define Publisher "Bind Studio"
#define ExeName "BindStudio.exe"

[Setup]
AppId={{9289EC71-7DDD-43C8-B7E3-B3807F4399B2}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#Publisher}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
UninstallDisplayIcon={app}\{#ExeName}
OutputDir=..\dist
OutputBaseFilename=BindStudio-Setup-{#AppVersion}
SetupIconFile=..\assets\icon.ico
WizardImageFile=..\assets\setup-side.bmp
WizardSmallImageFile=..\assets\setup-corner.bmp
CloseApplications=force
Compression=lzma2/max
SolidCompression=yes
; the two drivers exist for Intel and AMD only, not for Windows on ARM
ArchitecturesAllowed=x64os
MinVersion=10.0
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
WizardStyle=modern
DisableProgramGroupPage=yes
DisableWelcomePage=no
SetupLogging=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
; the app (everything PyInstaller put in dist\BindStudio)
Source: "..\dist\BindStudio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; drivers - copied to {tmp} and run below only when the Check says they are missing
Source: "redist\vJoySetup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: not VJoyInstalled
Source: "redist\HidHide_Setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: not HidHideInstalled
Source: "redist\MicrosoftEdgeWebview2Setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: not WebView2Installed
Source: "THIRD-PARTY.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\LICENCES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#ExeName}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#ExeName}"; Tasks: desktopicon

[Run]
; WebView2 first (the window needs it), then the two drivers. Each only if absent.
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "Installing Microsoft WebView2 runtime..."; Flags: waituntilterminated; Check: not WebView2Installed
; vJoy 2.1.9.1 (jshafer817, attestation-signed). Its own installer is made with Inno Setup too.
Filename: "{tmp}\vJoySetup.exe"; Parameters: "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"; StatusMsg: "Installing vJoy virtual joystick driver..."; Flags: waituntilterminated; Check: not VJoyInstalled
; HidHide 1.5.x (Nefarius), made with Advanced Installer; the switches are the ones in its winget manifest. May request a reboot.
Filename: "{tmp}\HidHide_Setup.exe"; Parameters: "/exenoui /qn /norestart"; StatusMsg: "Installing HidHide device firewall..."; Flags: waituntilterminated; Check: not HidHideInstalled
; let Bind Studio see sticks that are hidden from games. Harmless when HidHide isn't there or needs a restart first.
Filename: "{app}\{#ExeName}"; Parameters: "--hidhide-allow"; StatusMsg: "Letting Bind Studio see your controllers..."; Flags: runhidden waituntilterminated; Check: HidHideInstalled
Filename: "{app}\{#ExeName}"; Description: "Launch {#AppName} now"; Flags: postinstall nowait skipifsilent
; an update the app started (bindstudio\updates.py): open the app again, as the user and not as administrator
Filename: "{app}\{#ExeName}"; Flags: nowait runasoriginaluser; Check: IsUpdate

[UninstallRun]
Filename: "{app}\{#ExeName}"; Parameters: "--hidhide-forget"; Flags: runhidden waituntilterminated; RunOnceId: "HidHideForget"

[UninstallDelete]
; user data stays in %LOCALAPPDATA%\BindStudio on purpose (profiles, calibrations)

[Code]
var
  HidHideWasMissing: Boolean;

function HidHideInstalled: Boolean; forward;

function IsUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

function InitializeSetup(): Boolean;
begin
  // Windows gave permission: this tells the app that it can close now
  if IsUpdate then
    CreateMutex('Local\BindStudio.Updating');
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Waited: Integer;
begin
  // give the app time to let go of the controllers; after that CloseApplications ends it
  Waited := 0;
  while IsUpdate and CheckForMutexes('Local\BindStudio.OneWindow') and (Waited < 20000) do
  begin
    Sleep(200);
    Waited := Waited + 200;
  end;
  Result := '';
end;

procedure InitializeWizard();
begin
  HidHideWasMissing := not HidHideInstalled;
  WizardForm.WelcomeLabel2.Caption := 'Every button, where you want it.' + #13#10#13#10 +
    'This installs Bind Studio and everything it needs: a virtual joystick (vJoy), a tool that hides your real sticks from the game (HidHide) and the Windows web view. What you already have is left alone.';
end;

function InitializeUninstall(): Boolean;
begin
  // files of a running app can't be removed
  Result := True;
  while Result and CheckForMutexes('Local\BindStudio.OneWindow') and not UninstallSilent do
    Result := MsgBox('Bind Studio is open. Close it, then press OK.', mbInformation, MB_OKCANCEL) = IDOK;
end;

function VJoyInstalled: Boolean;
begin
  Result := FileExists(ExpandConstant('{commonpf64}\vJoy\x64\vJoyInterface.dll'))
         or FileExists(ExpandConstant('{commonpf32}\vJoy\x64\vJoyInterface.dll'));
end;

function HidHideInstalled: Boolean;
begin
  // the two keys HidHide's README documents for package integration
  Result := RegKeyExists(HKEY_CLASSES_ROOT, 'Installer\Dependencies\NSS.Drivers.HidHide.x64')
         or FileExists(ExpandConstant('{commonpf64}\Nefarius Software Solutions\HidHide\x64\HidHideCLI.exe'));
end;

function WebView2Installed: Boolean;
begin
  // Evergreen runtime registration (per-machine, then per-user)
  Result := RegKeyExists(HKEY_LOCAL_MACHINE, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}')
         or RegKeyExists(HKEY_CURRENT_USER, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}');
end;

function NeedRestart(): Boolean;
begin
  // HidHide's driver starts working after a reboot; nothing else needs one
  Result := HidHideWasMissing and HidHideInstalled;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    if not HidHideInstalled then
      SuppressibleMsgBox('HidHide did not report itself as installed. If Windows asked for a reboot, reboot and run the installer again; '
             + 'otherwise the game will see the physical sticks as well as vJoy.', mbInformation, MB_OK, IDOK);
  end;
end;
