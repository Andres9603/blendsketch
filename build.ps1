[CmdletBinding()]
param(
    [switch]$Viewport,
    [string]$BlenderExe = $env:BLENDER_EXE
)

$ErrorActionPreference = "Stop"
if (-not $BlenderExe) {
    $BlenderExe = "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
}
if (-not (Test-Path -LiteralPath $BlenderExe -PathType Leaf)) {
    throw "No se encuentra Blender. Indica el ejecutable con -BlenderExe o BLENDER_EXE."
}
$BlenderExe = (Resolve-Path -LiteralPath $BlenderExe).Path

# La version y el nombre del paquete proceden del manifiesto.
function Get-BlendSketchField([string]$Name) {
    $MatchesFound = Select-String -LiteralPath "blender_addon\blender_manifest.toml" -Pattern ('^\s*' + $Name + '\s*=\s*"([^"]+)"')
    if (@($MatchesFound).Count -ne 1) { throw "Campo de manifiesto invalido: $Name" }
    return $MatchesFound.Matches[0].Groups[1].Value
}

function Invoke-BlendSketchCheck([string]$Program, [string[]]$Arguments, [string]$Step) {
    Write-Host ">> $Step" -ForegroundColor Cyan
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Step fallo (codigo $LASTEXITCODE)." }
}

function Test-BlendSketchPackage([string]$Package) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $Zip = [System.IO.Compression.ZipFile]::OpenRead($Package)
    try {
        $Addon = (Resolve-Path -LiteralPath "blender_addon").Path
        $Files = Get-ChildItem -LiteralPath $Addon -File -Recurse |
            Where-Object { $_.Extension -in ".py", ".pyd", ".toml" }
        foreach ($File in $Files) {
            $Name = $File.FullName.Substring($Addon.Length + 1).Replace('\', '/')
            $Entry = $Zip.GetEntry($Name)
            if (-not $Entry) { throw "Falta $Name en el ZIP." }
            $Stream = $Entry.Open()
            try {
                $Packaged = (Get-FileHash -InputStream $Stream -Algorithm SHA256).Hash
                $Original = (Get-FileHash -LiteralPath $File.FullName -Algorithm SHA256).Hash
                if ($Original -ne $Packaged) { throw "El ZIP no coincide con $Name." }
            } finally {
                $Stream.Dispose()
            }
        }
    } finally {
        $Zip.Dispose()
    }
}

Push-Location -LiteralPath $PSScriptRoot
try {
    $Version = Get-BlendSketchField "version"
    $Id = Get-BlendSketchField "id"
    $ZipPath = Join-Path $PSScriptRoot "dist\$Id-$Version.zip"
    $Suites = @(Get-ChildItem -LiteralPath "tests" -Filter "test_blender_*.py" -File | Sort-Object Name)
    if (-not $Suites.Count) { throw "No hay pruebas de Blender en tests." }

    Invoke-BlendSketchCheck "cargo" @("test", "--offline", "--manifest-path", "rust_core/Cargo.toml", "--no-default-features") "Rust"
    Invoke-BlendSketchCheck "cargo" @("build", "--release", "--offline", "--manifest-path", "rust_core/Cargo.toml") "Release"
    Copy-Item -LiteralPath "rust_core\target\release\sketch_core.dll" -Destination "blender_addon\sketch_core.pyd" -Force

    foreach ($Suite in $Suites) {
        Invoke-BlendSketchCheck $BlenderExe @("--background", "--factory-startup", "--python-exit-code", "1", "--python", $Suite.FullName) $Suite.Name
    }
    if (-not (Test-Path -LiteralPath "dist")) { New-Item -ItemType Directory -Path "dist" | Out-Null }
    $Extension = @("--factory-startup", "--command", "extension")
    Invoke-BlendSketchCheck $BlenderExe ($Extension + @("build", "--source-dir", "blender_addon", "--output-dir", "dist")) "Empaquetar $Version"
    Invoke-BlendSketchCheck $BlenderExe ($Extension + @("validate", "blender_addon")) "Validar fuentes"
    Invoke-BlendSketchCheck $BlenderExe ($Extension + @("validate", $ZipPath)) "Validar ZIP"
    Test-BlendSketchPackage $ZipPath

    if ($Viewport) {
        $PreviousBlender = $env:BLENDER_EXE
        try {
            $env:BLENDER_EXE = $BlenderExe
            Invoke-BlendSketchCheck "python" @("-X", "utf8", "tests/run_viewport_qa.py") "Viewport en perfil temporal"
        } finally {
            $env:BLENDER_EXE = $PreviousBlender
        }
    }
    Write-Host "OK: $($Suites.Count) suites Blender y paquete validado en $ZipPath" -ForegroundColor Green
} finally {
    Pop-Location
}
