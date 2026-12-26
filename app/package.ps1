# Genera en app/dist el instalador y el portable de cada arquitectura. Lo usa tambien el CI.
#     ./package.ps1                                   todas las arquitecturas
#     ./package.ps1 -Architectures x64 -Iscc C:\...\ISCC.exe
param(
    [string[]]$Architectures = @("x64", "x86", "arm64"),
    [string]$Iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    [string]$OutputDir = "$PSScriptRoot\dist"
)
$ErrorActionPreference = "Stop"
$rustTargets = @{ x64 = "x86_64-pc-windows-msvc"; x86 = "i686-pc-windows-msvc"; arm64 = "aarch64-pc-windows-msvc" }

# Sin esto, un programa que falla no detiene el script.
function Invoke-Native([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE) { throw "$Program ha fallado ($LASTEXITCODE)" }
}

Push-Location $PSScriptRoot
try {
    $version = [regex]::Match((Get-Content Cargo.toml -Raw), '(?m)^version = "(.+)"').Groups[1].Value
    New-Item -ItemType Directory -Force $OutputDir | Out-Null
    foreach ($architecture in $Architectures) {
        $target = $rustTargets[$architecture]
        Invoke-Native cargo @("build", "--locked", "--release", "--target", $target)
        $targetDir = if ($env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR } else { "$PSScriptRoot\target" }
        $exePath = "$targetDir\$target\release\YT-Download.exe"
        # La ruta exacta de lo que genera build.rs depende de la version de Cargo.
        $iconPath = Get-ChildItem "$targetDir\$target\release\build" -Recurse -Filter app.ico |
            Sort-Object LastWriteTime | Select-Object -Last 1 -ExpandProperty FullName
        if (-not $iconPath) { throw "No se encuentra el icono generado por build.rs" }
        Copy-Item $exePath "$OutputDir\YT-Download-$version-win-$architecture-portable.exe"
        Invoke-Native $Iscc @(
            "/Qp", "/DAppVersion=$version", "/DArch=$architecture", "/DSourceExe=$exePath",
            "/DIconFile=$iconPath", "/DOutputDir=$OutputDir", "installer.iss"
        )
    }
} finally {
    Pop-Location
}
