; Instalador do ColdMonitor (Inno Setup 6)
; Gerar: rode gerar-instalador.ps1 na pasta do projeto

#define Nome "ColdMonitor"
#define Versao "1.6.0"
; AppId da versao anterior ("Monitor de Saude do PC"), desinstalada automaticamente
#define AppIdAntigo "{6E3B2C1A-7F4D-4B8E-9C2A-5D1E8F0A3B7C}"

[Setup]
AppId={{A7C4E1F2-3B9D-4E6A-8C5F-1D2B7E9A0C34}
AppName={#Nome}
AppVersion={#Versao}
AppVerName={#Nome} {#Versao}
AppPublisher=LuckCold
AppPublisherURL=https://github.com/LuckCold/coldmonitor
VersionInfoCompany=LuckCold
VersionInfoDescription={#Nome} by LuckCold
DefaultDirName={autopf}\{#Nome}
DefaultGroupName={#Nome}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=saida
OutputBaseFilename={#Nome}-Setup-{#Versao}
SetupIconFile=..\icone.ico
UninstallDisplayIcon={app}\{#Nome}.exe
UninstallDisplayName={#Nome}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ShowLanguageDialog=yes
CloseApplications=force

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[CustomMessages]
brazilianportuguese.AbrirAgora=Abrir o ColdMonitor agora
english.AbrirAgora=Open ColdMonitor now
spanish.AbrirAgora=Abrir ColdMonitor ahora
brazilianportuguese.Driver=Instalando o driver de sensores (PawnIO)...
english.Driver=Installing the sensor driver (PawnIO)...
spanish.Driver=Instalando el controlador de sensores (PawnIO)...
brazilianportuguese.Tarefas=Configurando a inicialização com o Windows...
english.Tarefas=Setting up start with Windows...
spanish.Tarefas=Configurando el inicio con Windows...

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\{#Nome}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "tarefas.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "TERCEIROS.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "redist\PawnIO_setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall

[Icons]
; Os atalhos abrem pela tarefa agendada: o programa roda como admin sem pedir UAC
Name: "{group}\{#Nome}"; Filename: "{sys}\schtasks.exe"; Parameters: "/run /tn {#Nome}-Abrir"; IconFilename: "{app}\{#Nome}.exe"
Name: "{group}\{cm:UninstallProgram,{#Nome}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#Nome}"; Filename: "{sys}\schtasks.exe"; Parameters: "/run /tn {#Nome}-Abrir"; IconFilename: "{app}\{#Nome}.exe"; Tasks: desktopicon

[Run]
Filename: "{tmp}\PawnIO_setup.exe"; Parameters: "-install -silent"; StatusMsg: "{cm:Driver}"; Flags: waituntilterminated; Check: PrecisaPawnIO
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\tarefas.ps1"" -Exe ""{app}\{#Nome}.exe"""; StatusMsg: "{cm:Tarefas}"; Flags: runhidden waituntilterminated
Filename: "{sys}\schtasks.exe"; Parameters: "/run /tn {#Nome}-Abrir"; Description: "{cm:AbrirAgora}"; Flags: postinstall runhidden nowait

[UninstallRun]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\tarefas.ps1"" -Exe ""{app}\{#Nome}.exe"" -Remover"; Flags: runhidden waituntilterminated; RunOnceId: "RemoverTarefas"

[UninstallDelete]
Type: files; Name: "{app}\idioma.txt"

[Code]
function PrecisaPawnIO: Boolean;
begin
  Result := not RegKeyExists(HKLM64, 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO');
end;

{ Desinstala em silencio a versao com o nome antigo ("Monitor de Saude do PC"), se existir.
  Os dados do usuario (historico, config) ficam e sao migrados pelo ColdMonitor. }
procedure RemoverVersaoAntiga;
var
  Chave, Desinstalador: String;
  Codigo: Integer;
begin
  Chave := 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{#AppIdAntigo}_is1';
  if RegQueryStringValue(HKLM64, Chave, 'UninstallString', Desinstalador) or
     RegQueryStringValue(HKLM32, Chave, 'UninstallString', Desinstalador) then
    Exec(RemoveQuotes(Desinstalador), '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '',
         SW_HIDE, ewWaitUntilTerminated, Codigo);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
    RemoverVersaoAntiga;
  // O programa abre no idioma escolhido no instalador (enquanto estiver em "automatico")
  if CurStep = ssPostInstall then
    SaveStringToFile(ExpandConstant('{app}\idioma.txt'), ActiveLanguage, False);
end;
