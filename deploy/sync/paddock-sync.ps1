<#
.SYNOPSIS
    Envoie à Paddock les trois fichiers d'export d'umadump et master.mdb.

.DESCRIPTION
    À lancer sur le PC Windows du joueur après un export d'umadump, à la main ou depuis le lanceur.
    Aucune dépendance : Windows PowerShell 5.1 ou PowerShell 7.

    Configuration : fichier JSON local (voir paddock-sync.config.example.json), par défaut
    %APPDATA%\Paddock\paddock-sync.config.json. Il donne l'adresse de Paddock, le dossier de l'export et le chemin
    de master.mdb.

    Jeton d'envoi : jamais en argument ni dans ce script. Il est lu dans un fichier chiffré pour l'utilisateur
    Windows courant (DPAPI), par défaut %APPDATA%\Paddock\upload-token.dpapi. S'il manque, il est demandé par une
    saisie masquée ; -SaveToken l'enregistre alors chiffré pour les lancements suivants.

    Contrat de l'envoi : docs/fr/roster.md, section « Envoi des fichiers ».

    Codes de sortie : 0 envoi accepté ; 1 configuration ou fichier local manquant ; 2 jeton refusé ;
    3 fichier refusé par Paddock ; 4 Paddock injoignable ou en erreur.

.PARAMETER ConfigPath
    Chemin du fichier de configuration.

.PARAMETER SaveToken
    Demande le jeton par une saisie masquée et l'enregistre chiffré (DPAPI), puis envoie.

.PARAMETER SkipMaster
    N'envoie pas master.mdb (seulement les fichiers d'export).

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\paddock-sync.ps1 -SaveToken
#>
[CmdletBinding()]
param(
    [string]$ConfigPath = (Join-Path $env:APPDATA 'Paddock\paddock-sync.config.json'),
    [switch]$SaveToken,
    [switch]$SkipMaster
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

$ExportFiles = @('card_data.json', 'support_card_data.json', 'trained_chara_data.json')
$UploadPath = '/api/roster/upload'
$TimeoutSeconds = 300

function Stop-Sync([int]$Code, [string]$Message) {
    Write-Host "Paddock : $Message" -ForegroundColor Red
    exit $Code
}

function Read-Config([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        Stop-Sync 1 "fichier de configuration introuvable : $Path (modèle : paddock-sync.config.example.json)"
    }
    try {
        $config = Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
    } catch {
        Stop-Sync 1 "fichier de configuration illisible (JSON attendu) : $Path"
    }
    foreach ($key in @('ServerUrl', 'ExportDir')) {
        if (-not ($config.PSObject.Properties.Name -contains $key) -or [string]::IsNullOrWhiteSpace($config.$key)) {
            Stop-Sync 1 "clé « $key » absente du fichier de configuration"
        }
    }
    $uri = $null
    if (-not [Uri]::TryCreate([string]$config.ServerUrl, [UriKind]::Absolute, [ref]$uri)) {
        Stop-Sync 1 "ServerUrl n'est pas une adresse valide"
    }
    if ($uri.Scheme -ne 'https' -and -not $uri.IsLoopback) {
        Stop-Sync 1 "ServerUrl doit être en https (le jeton ne circule jamais en clair)"
    }
    return $config
}

function Get-TokenPath($Config) {
    if ($Config.PSObject.Properties.Name -contains 'TokenFile' -and $Config.TokenFile) {
        return [Environment]::ExpandEnvironmentVariables([string]$Config.TokenFile)
    }
    return Join-Path $env:APPDATA 'Paddock\upload-token.dpapi'
}

function Read-Token([string]$TokenPath, [bool]$Save) {
    if (-not $Save -and (Test-Path -LiteralPath $TokenPath -PathType Leaf)) {
        try {
            $secure = (Get-Content -LiteralPath $TokenPath -Raw).Trim() | ConvertTo-SecureString
        } catch {
            Stop-Sync 1 "jeton enregistré illisible (autre utilisateur Windows ?) : relancez avec -SaveToken"
        }
    } else {
        $secure = Read-Host -AsSecureString 'Jeton d''envoi Paddock (saisie masquée)'
        if ($secure.Length -eq 0) { Stop-Sync 1 'aucun jeton saisi' }
        if ($Save) {
            $folder = Split-Path -Parent $TokenPath
            if (-not (Test-Path -LiteralPath $folder)) { New-Item -ItemType Directory -Path $folder | Out-Null }
            # ConvertFrom-SecureString sans clé : chiffrement DPAPI, lisible du seul utilisateur Windows courant.
            $secure | ConvertFrom-SecureString | Set-Content -LiteralPath $TokenPath -Encoding ASCII
            Write-Host "Jeton enregistré chiffré dans $TokenPath"
        }
    }
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

function Get-UploadFiles($Config, [bool]$WithMaster) {
    $exportDir = [Environment]::ExpandEnvironmentVariables([string]$Config.ExportDir)
    $files = @()
    foreach ($name in $ExportFiles) {
        $path = Join-Path $exportDir $name
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            Stop-Sync 1 "fichier d'export introuvable : $path"
        }
        $files += Get-Item -LiteralPath $path
    }
    if ($WithMaster) {
        if (-not ($Config.PSObject.Properties.Name -contains 'MasterMdbPath') -or -not $Config.MasterMdbPath) {
            Stop-Sync 1 "clé « MasterMdbPath » absente de la configuration (ou lancez avec -SkipMaster)"
        }
        $master = [Environment]::ExpandEnvironmentVariables([string]$Config.MasterMdbPath)
        if (-not (Test-Path -LiteralPath $master -PathType Leaf)) { Stop-Sync 1 "master.mdb introuvable : $master" }
        $files += Get-Item -LiteralPath $master
    }
    return $files
}

function Send-Files($Config, [string]$Token, $Files) {
    Add-Type -AssemblyName System.Net.Http
    $client = New-Object System.Net.Http.HttpClient
    $client.Timeout = [TimeSpan]::FromSeconds($TimeoutSeconds)
    $content = New-Object System.Net.Http.MultipartFormDataContent
    $streams = @()
    try {
        foreach ($file in $Files) {
            # Partage en lecture et écriture : le jeu peut garder master.mdb ouvert.
            $stream = [IO.File]::Open($file.FullName, [IO.FileMode]::Open, [IO.FileAccess]::Read,
                                      [IO.FileShare]::ReadWrite)
            $streams += $stream
            $part = New-Object System.Net.Http.StreamContent($stream)
            $part.Headers.ContentType = [System.Net.Http.Headers.MediaTypeHeaderValue]::Parse(
                'application/octet-stream')
            $name = $file.Name
            if ($name -ieq 'master.mdb') { $name = 'master.mdb' }
            $content.Add($part, 'files', $name)
        }
        $request = New-Object System.Net.Http.HttpRequestMessage([System.Net.Http.HttpMethod]::Post,
            ([Uri]::new([Uri]([string]$Config.ServerUrl), $UploadPath)))
        $request.Headers.Authorization = New-Object System.Net.Http.Headers.AuthenticationHeaderValue(
            'Bearer', $Token)
        $request.Headers.Add('X-Paddock-Client', 'paddock-sync/1')
        $request.Content = $content
        try {
            $response = $client.SendAsync($request).GetAwaiter().GetResult()
        } catch {
            Stop-Sync 4 "Paddock injoignable ($($_.Exception.GetBaseException().Message))"
        }
        $body = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult()
        return @{ Status = [int]$response.StatusCode; Body = $body }
    } finally {
        foreach ($stream in $streams) { $stream.Dispose() }
        $content.Dispose()
        $client.Dispose()
    }
}

function Show-Result([string]$Body) {
    try { $result = $Body | ConvertFrom-Json } catch { Write-Host 'Envoi accepté (réponse illisible).'; return }
    if ($result.PSObject.Properties.Name -contains 'import_id') {
        Write-Host "Envoi accepté : import n° $($result.import_id), $($result.changes) changement(s)." `
            -ForegroundColor Green
    } else {
        Write-Host 'Envoi accepté.' -ForegroundColor Green
    }
    if ($result.PSObject.Properties.Name -contains 'umas') {
        Write-Host ("  Umas : {0} nouvelle(s), {1} modifiée(s)" -f @($result.umas.new).Count,
                    @($result.umas.changed).Count)
    }
    if ($result.PSObject.Properties.Name -contains 'supports') {
        Write-Host ("  Cartes support : {0} nouvelle(s), {1} modifiée(s)" -f @($result.supports.new).Count,
                    @($result.supports.changed).Count)
    }
    if ($result.PSObject.Properties.Name -contains 'veterans') {
        Write-Host ("  Vétérans : {0} nouveau(x), {1} sorti(s), {2} rétabli(s)" -f @($result.veterans.new).Count,
                    @($result.veterans.left).Count, @($result.veterans.restored).Count)
    }
    if (($result.PSObject.Properties.Name -contains 'reference') -and $null -ne $result.reference) {
        switch ($result.reference.status) {
            'imported' {
                $changed = if ($result.reference.comparison -and $result.reference.comparison.changed) {
                    'modifié depuis le précédent envoi' } else { 'sans changement détecté' }
                Write-Host "  Référentiel (master.mdb) : importé, $changed."
            }
            'refused' { Write-Host "  Référentiel (master.mdb) : $($result.reference.reason)" -ForegroundColor Yellow }
        }
    }
}

$config = Read-Config $ConfigPath
$files = Get-UploadFiles $config (-not $SkipMaster)
$token = Read-Token (Get-TokenPath $config) $SaveToken.IsPresent
try {
    $answer = Send-Files $config $token $files
} finally {
    $token = $null
}

switch ($answer.Status) {
    200 { Show-Result $answer.Body; exit 0 }
    { $_ -in 401, 403 } { Stop-Sync 2 'jeton d''envoi refusé : vérifiez-le ou relancez avec -SaveToken' }
    { $_ -in 400, 413, 422 } {
        $message = $answer.Body
        try {
            $parsed = $answer.Body | ConvertFrom-Json
            if ($parsed.PSObject.Properties.Name -contains 'detail') { $message = $parsed.detail }
        } catch { }
        Stop-Sync 3 "fichier refusé ($($answer.Status)) : $message"
    }
    default { Stop-Sync 4 "réponse inattendue de Paddock ($($answer.Status))" }
}
