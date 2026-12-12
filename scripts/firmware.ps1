param(
    [ValidateSet('Verify','Upload','Monitor')][string]$Action = 'Verify',
    [string]$Port = '',
    [string]$CliPath = '',
    [string]$ConfigPath = ''
)
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$TaskRoot = Split-Path -Parent (Split-Path -Parent $ProjectRoot)
$PortableRoot = Join-Path $TaskRoot 'work\csi-studio\tools'
$ShortToolRoot = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Codex\esp32-tools'
if (-not $CliPath) {
    $CliCommand = Get-Command arduino-cli -ErrorAction SilentlyContinue
    if ((Test-Path -LiteralPath (Join-Path $ShortToolRoot 'arduino-cli\arduino-cli.exe')) -and
        (Test-Path -LiteralPath (Join-Path $ShortToolRoot 'arduino-cli.yaml'))) {
        $PortableRoot = $ShortToolRoot
        $CliPath = Join-Path $PortableRoot 'arduino-cli\arduino-cli.exe'
        if (-not $ConfigPath) { $ConfigPath = Join-Path $PortableRoot 'arduino-cli.yaml' }
    } elseif ($CliCommand) {
        $CliPath = $CliCommand.Source
    } elseif (Test-Path -LiteralPath (Join-Path $PortableRoot 'arduino-cli\arduino-cli.exe')) {
        $CliPath = Join-Path $PortableRoot 'arduino-cli\arduino-cli.exe'
        if (-not $ConfigPath) { $ConfigPath = Join-Path $PortableRoot 'arduino-cli.yaml' }
    } else {
        throw 'Install Arduino CLI and ESP32 core 3.2.0 first. See docs\VSCODE_GUIDE.md.'
    }
}
$CliArguments = @()
if ($ConfigPath) { $CliArguments += @('--config-file', $ConfigPath) }
$Sketch = Join-Path $ProjectRoot 'firmware\csi_tx'
$BuildPath = Join-Path $ProjectRoot '.cache\firmware-build'
if ($PortableRoot -eq $ShortToolRoot) {
    $BuildPath = Join-Path $ShortToolRoot 'csi-tx-build'
}
if ($Action -eq 'Verify' -or $Action -eq 'Upload') {
    $LogDirectory = Join-Path $ProjectRoot 'reports'
    New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
    $BuildLog = Join-Path $LogDirectory 'firmware-build.log'
    # Windows PowerShell treats native stderr as error records. Preserve those
    # diagnostics without stopping before the compiler's exit code is checked.
    $PreviousErrorPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $CliPath compile --fqbn esp32:esp32:esp32 --build-path $BuildPath @CliArguments $Sketch 2>&1 |
            Tee-Object -FilePath $BuildLog
        $BuildExitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $PreviousErrorPreference
    }
    Write-Host "Full build output saved to: $BuildLog"
    if ($BuildExitCode -ne 0) {
        throw "Firmware compilation failed; nothing was uploaded. Open reports\firmware-build.log for the actual compiler error. Exit code: $BuildExitCode"
    }
    Write-Host 'Firmware compilation PASSED.'
}
if ($Action -eq 'Upload' -or $Action -eq 'Monitor') {
    if ($Port -notmatch '^COM[1-9][0-9]*$') { throw 'Enter the actual CP2102 port, e.g. COM3, from Device Manager.' }
    if ($Action -eq 'Upload') {
        & $CliPath upload --fqbn esp32:esp32:esp32 --port $Port --input-dir $BuildPath @CliArguments $Sketch
    } else {
        # Avoid asserting the board's reset/boot control lines while reading logs.
        & $CliPath monitor --port $Port --config baudrate=115200,dtr=off,rts=off @CliArguments
    }
    if ($LASTEXITCODE -ne 0) { throw 'The requested ESP32 action failed. Read the output above.' }
}
