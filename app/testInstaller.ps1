# Comprueba el portable y el instalador de una arquitectura: arrancan, el instalador actualiza sin
# duplicarse ni perder datos, y al desinstalar no queda nada. Usa la carpeta de datos real de la
# app, asi que se niega a seguir si ya existe.
param([string]$Architecture = "x64", [string]$DistDir = "$PSScriptRoot\dist", [string]$OldSetup, [switch]$WithDownload)
$ErrorActionPreference = "Stop"
$dataDir = "$env:LOCALAPPDATA\YT-Download"
$installDir = "$env:LOCALAPPDATA\Programs\YT-Download"
$runKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$uninstallKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*"
$shortcut = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\YT-Download.lnk"
$apiUrl = "http://127.0.0.1:5091/api"

function Assert([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw "FALLO: $Message" }
    Write-Host "  bien: $Message"
}
function Get-Entries { @(Get-ItemProperty $uninstallKey -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -like "YT-Download*" }) }
function Get-Autostart { (Get-ItemProperty $runKey -ErrorAction SilentlyContinue)."YT-Download" }
function Get-App { @(Get-Process | Where-Object { $_.Path -and (Split-Path $_.Path -Leaf) -like "YT-Download*.exe" -and $_.Path -notlike "*setup*" }) }
function Wait-Api {
    foreach ($attempt in 1..40) {
        try { return Invoke-RestMethod "$apiUrl/health" -TimeoutSec 3 } catch { Start-Sleep -Milliseconds 250 }
    }
    throw "FALLO: la app no responde"
}
function Get-Headers {
    $origin = "chrome-extension://gpeidapjlomcejcdanfeghhkgcanmnhl"
    $token = (Invoke-RestMethod "$apiUrl/pair" -Method Post -Headers @{ Origin = $origin }).token
    @{ Authorization = "Bearer $token" }
}
function Wait-Components($Headers) {
    foreach ($attempt in 1..240) {
        $status = Invoke-RestMethod "$apiUrl/status" -Headers $Headers
        if ($status.ytDlpVersion) { return $status }
        if ($status.componentsError) { throw "FALLO: $($status.componentsError)" }
        Start-Sleep -Milliseconds 500
    }
    throw "FALLO: los componentes no terminan de instalarse"
}
function Stop-App { Get-App | Stop-Process -Force; Start-Sleep 1 }
function Install([string]$Path) {
    # Sin -Wait, que esperaria tambien a la app que el instalador vuelve a abrir.
    $process = Start-Process $Path "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LANG=es" -PassThru
    $null = $process.Handle
    if (-not $process.WaitForExit(60000)) { throw "FALLO: el instalador no termina" }
    Assert ($process.ExitCode -eq 0) "instala $(Split-Path $Path -Leaf)"
}

if ((Test-Path $dataDir) -or (Test-Path $installDir) -or (Get-Entries) -or (Get-App)) {
    throw "Ya hay una instalacion de YT-Download en este equipo: no se toca."
}
$setup = (Get-Item "$DistDir\YT-Download-*-win-$Architecture-setup.exe").FullName
$portable = (Get-Item "$DistDir\YT-Download-*-win-$Architecture-portable.exe").FullName
if (-not $OldSetup) { $OldSetup = $setup }

try {
    Write-Host "Metadatos"
    foreach ($path in $setup, $portable) {
        $info = (Get-Item $path).VersionInfo
        Assert ($info.ProductName.Trim() -eq "YT-Download" -and $info.CompanyName.Trim() -eq "FranciscoFdez05" -and
            $info.LegalCopyright.Trim() -eq "$([char]0xA9) 2026 FranciscoFdez05" -and $info.FileDescription.Trim() -and
            (Split-Path $path -Leaf) -like "YT-Download-$($info.ProductVersion.Trim())-*") (Split-Path $path -Leaf)
    }

    Write-Host "Portable"
    Start-Process $portable
    Assert (Wait-Api).ok "arranca"
    Assert ((Get-App).Path -eq $portable) "se ejecuta desde su sitio, sin copiarse"
    $status = Wait-Components (Get-Headers)
    Assert ($status.ytDlpVersion -match "^\d{4}\.") "instala sus componentes (yt-dlp $($status.ytDlpVersion))"
    foreach ($tool in "ffmpeg.exe", "qjs.exe", "yt-dlp.exe") { Assert (Test-Path "$dataDir\bin\$tool") "tiene $tool" }
    Stop-App

    Write-Host "Instalar y actualizar"
    Install $OldSetup
    Assert (Test-Path "$installDir\YT-Download.exe") "copia el programa"
    Assert ((Test-Path "$installDir\LICENSE.txt") -and (Test-Path "$installDir\THIRD-PARTY-NOTICES.txt")) "copia las licencias"
    Assert (Test-Path $shortcut) "crea el acceso del menu Inicio"
    Start-Process "$installDir\YT-Download.exe"
    Wait-Api | Out-Null
    $headers = Get-Headers
    $autostart = Invoke-RestMethod "$apiUrl/autostart" -Method Put -Headers $headers -Body '{"isEnabled":true}'
    Assert ($autostart.isAutostartEnabled -and (Get-Autostart) -eq "`"$installDir\YT-Download.exe`" --background") "activa el inicio con Windows"
    $oldId = (Get-App).Id

    Install $setup
    Assert (Wait-Api).ok "vuelve a abrir la app que estaba en marcha"
    Assert (@(Get-App).Count -eq 1 -and (Get-App).Id -ne $oldId) "sustituye al proceso anterior"
    $status = Wait-Components $headers
    Assert ("$($status.version)" -eq (Get-Item $setup).VersionInfo.ProductVersion.Trim()) "queda la version $($status.version) y conserva el token"
    Assert ($status.isAutostartEnabled) "conserva el inicio con Windows"
    Assert (@(Get-Entries).Count -eq 1) "hay una sola instalacion"
    $entry = @(Get-Entries)[0]
    Assert ($entry.Publisher -eq "FranciscoFdez05" -and $entry.URLInfoAbout -eq "https://github.com/FranciscoFdez05" -and
        $entry.HelpLink -eq "https://github.com/FranciscoFdez05/YT-Download/issues") "datos del editor en Aplicaciones instaladas"

    if ($WithDownload) {
        $body = '{"url":"https://www.youtube.com/watch?v=jNQXAC9IVRw"}'
        $jobId = (Invoke-RestMethod "$apiUrl/downloads" -Method Post -Headers $headers -Body $body).jobId
        do { Start-Sleep 1; $job = Invoke-RestMethod "$apiUrl/downloads/$jobId" -Headers $headers } until ($job.status -in "ready", "error")
        Assert ($job.status -eq "ready" -and $job.sizeBytes -gt 100000) "descarga un video ($($job.sizeBytes) bytes) $($job.error)"
    }

    Write-Host "Desinstalar"
    # Recien abierta, cuando esta ejecutando yt-dlp: nada debe quedar bloqueando sus archivos.
    Stop-App
    Start-Process "$installDir\YT-Download.exe"
    Wait-Api | Out-Null
    $uninstaller = $entry.UninstallString.Trim('"')
    Start-Process $uninstaller "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART" -Wait
    foreach ($attempt in 1..40) { if (Test-Path $installDir) { Start-Sleep -Milliseconds 250 } }
    Assert (-not (Get-App)) "cierra la app"
    Assert (-not (Test-Path $installDir) -and -not (Test-Path $dataDir) -and -not (Test-Path $shortcut)) "borra programa, datos y acceso"
    Assert (-not (Get-Autostart) -and -not (Get-Entries)) "quita el inicio con Windows y su entrada"
    Write-Host "Todo correcto en $Architecture"
} finally {
    Stop-App
}
