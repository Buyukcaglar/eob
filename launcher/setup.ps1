# SPDX-License-Identifier: GPL-3.0-or-later
# The setup sp00nznet's recomp-launcher runs (launcher/launcher.json): it puts the newest Windows build of
# Eye of the Beholder Trilogy 64bit beside this folder (the repository's root, where launcher.json's "play" finds eob.exe)
# and names the chosen game folder in eob.ini. No game files are downloaded or copied.
#   powershell -NoProfile -ExecutionPolicy Bypass -File launcher\setup.ps1 [-Yes] [-Game DIR]
param([switch]$Yes, [string]$Game)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $root = Split-Path $PSScriptRoot -Parent

    Write-Host '[1/3] Finding the newest Windows build'
    $rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/Buyukcaglar/eob/releases/latest' `
                             -Headers @{ 'User-Agent' = 'eob-setup'; 'Accept' = 'application/vnd.github+json' }
    $asset = $rel.assets | Where-Object { $_.name -like '*-Windows-x64.zip' } | Select-Object -First 1
    if (-not $asset) { throw "release $($rel.tag_name) has no Windows package" }

    Write-Host "[2/3] Downloading $($asset.name)"
    $zip = Join-Path ([IO.Path]::GetTempPath()) $asset.name
    Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zip -UseBasicParsing
    if ($asset.digest -and $asset.digest -like 'sha256:*') {
        $want = $asset.digest.Substring(7)
        $have = (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLower()
        if ($have -ne $want) { throw "$($asset.name): SHA-256 $have, the release says $want" }
    }
    Expand-Archive -Path $zip -DestinationPath $root -Force
    Remove-Item $zip

    Write-Host '[3/3] Naming the game folder'
    $ini = Join-Path $root 'eob.ini'
    if ($Game -and -not (Test-Path $ini)) {
        $id = $null
        if (Test-Path (Join-Path $Game 'EOBDATA1.PAK')) { $id = 'eob1' }
        elseif (Test-Path (Join-Path $Game 'DARKMOON.CPS')) { $id = 'eob2' }
        elseif (Test-Path (Join-Path $Game 'EYE.RES')) { $id = 'eob3' }
        if ($id) {
            [IO.File]::WriteAllText($ini, "[launcher]`r`nlast=$id`r`n`r`n[$id]`r`ngame=$Game`r`n")
            Write-Host "    $id`: $Game"
        }
    }
    Write-Host 'Done: start eob.exe; its launcher finds the other games ("Find games in a folder...").'
    exit 0
} catch {
    Write-Host "Setup stopped: $($_.Exception.Message)"
    exit 1
}
