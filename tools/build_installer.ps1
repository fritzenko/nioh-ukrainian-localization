$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$GameDir = Split-Path -Parent $Root
$ReleaseDir = Join-Path $Root "release"
$InstDir = Join-Path $Root "installer"
$Csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

Write-Host "=== 1/4 Building patched archives ==="
python (Join-Path $Root "tools\build_patch.py") build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "`n=== 2/4 Building compact Ukrainian payload & icon ==="
python (Join-Path $Root "tools\build_installer_payload.py")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "`n=== 3/4 Compiling Nioh_UK_Installer_v1.0.exe ==="
New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null
$OutExe = Join-Path $ReleaseDir "Nioh_UK_Installer_v1.0.exe"
& $Csc /nologo /target:winexe /platform:anycpu /optimize+ `
    "/win32icon:$InstDir\nioh_uk.ico" `
    "/resource:$InstDir\uk_patch_payload.dat,uk_patch_payload.dat" `
    /reference:System.Windows.Forms.dll `
    /reference:System.Drawing.dll `
    "/out:$OutExe" `
    "$InstDir\NiohUkInstaller.cs"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "`n=== 4/4 Packaging ZIP archive & SHA-256 checksums ==="
$OutZip = Join-Path $ReleaseDir "Nioh_UK_Installer_v1.0.zip"
if (Test-Path $OutZip) { Remove-Item $OutZip -Force }
Compress-Archive -Path $OutExe, (Join-Path $ReleaseDir "README_UK.txt") -DestinationPath $OutZip -CompressionLevel Optimal

$hExe = (Get-FileHash $OutExe -Algorithm SHA256).Hash
$hZip = (Get-FileHash $OutZip -Algorithm SHA256).Hash
$szExe = (Get-Item $OutExe).Length
$szZip = (Get-Item $OutZip).Length

$shaText = @"
SHA-256 контрольні суми (Nioh: Complete Edition — Українізатор v1.0)
Nioh_UK_Installer_v1.0.exe ($szExe байт): $hExe
Nioh_UK_Installer_v1.0.zip ($szZip байт): $hZip
"@
Set-Content -Path (Join-Path $ReleaseDir "SHA256.txt") -Value $shaText -Encoding UTF8
Write-Host $shaText
Write-Host "`n[DONE] Release artifacts ready in: $ReleaseDir"
