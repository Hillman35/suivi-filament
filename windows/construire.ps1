# Construit l'installateur : powershell windows\construire.ps1 -Sortie dossier [-Version 1.2.3]
# Il faut Python 3.13, Inno Setup 6 et : pip install -r windows\requirements.txt
param([Parameter(Mandatory)][string]$Sortie, [string]$Version)
$ErrorActionPreference = 'Stop'
if (-not $Version) { $Version = (Get-Content "$PSScriptRoot\VERSION" -Raw).Trim() }
New-Item -ItemType Directory -Force $Sortie, "$PSScriptRoot\build" | Out-Null
$Sortie = (Resolve-Path $Sortie).Path
$numbers = (($Version + '.0.0.0').Split('.')[0..3]) -join ', '
@"
VSVersionInfo(ffi=FixedFileInfo(filevers=($numbers), prodvers=($numbers)),
  kids=[StringFileInfo([StringTable('040C04B0', [StringStruct('FileDescription', 'Suivi filament'), StringStruct('ProductName', 'Suivi filament'),
    StringStruct('CompanyName', 'Hillman'), StringStruct('FileVersion', '$Version'), StringStruct('ProductVersion', '$Version')])]),
  VarFileInfo([VarStruct('Translation', [1036, 1200])])])
"@ | Set-Content -Encoding utf8 "$PSScriptRoot\build\version.txt"
$mark = "$PSScriptRoot\..\app\version.txt"
Set-Content -Encoding ascii $mark $Version
try {
  python -m PyInstaller --noconfirm --clean --distpath "$PSScriptRoot\build\dist" --workpath "$PSScriptRoot\build\work" "$PSScriptRoot\SuiviFilament.spec"
  if ($LASTEXITCODE) { throw 'PyInstaller a échoué' }
} finally { Remove-Item $mark }
$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Inno Setup 6 est introuvable' }
& $iscc /Qp "/DVersion=$Version" "/DSortie=$Sortie" "/DProgramme=$PSScriptRoot\build\dist\SuiviFilament" "$PSScriptRoot\installateur.iss"
if ($LASTEXITCODE) { throw 'Inno Setup a échoué' }
