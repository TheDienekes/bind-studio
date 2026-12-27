@echo off
rem Builds overlay\bin\BindStudioOverlay.exe with the C# compiler that comes with Windows.
setlocal
cd /d "%~dp0overlay"
set FW=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319
if not exist bin\fonts mkdir bin\fonts
"%FW%\csc.exe" /nologo /target:winexe /platform:x64 /optimize+ /win32icon:..\assets\icon.ico /win32manifest:overlay.manifest /out:bin\BindStudioOverlay.exe ^
  /r:"%FW%\WPF\PresentationFramework.dll" /r:"%FW%\WPF\PresentationCore.dll" /r:"%FW%\WPF\WindowsBase.dll" /r:"%FW%\System.Xaml.dll" ^
  /r:System.Web.Extensions.dll /r:System.Windows.Forms.dll /r:System.Drawing.dll Overlay.cs VirtualSticks.cs || exit /b 1
copy /y fonts\*.ttf bin\fonts >nul
echo Built: %~dp0overlay\bin\BindStudioOverlay.exe
endlocal
