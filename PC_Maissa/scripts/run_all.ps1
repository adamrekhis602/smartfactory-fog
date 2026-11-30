param(
    [ValidateSet("none", "docker", "native")]
    [string]$Broker = "none"
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$mqttHost = if ($env:MQTT_HOST) { $env:MQTT_HOST } else { "localhost" }
$mqttPort = if ($env:MQTT_PORT) { $env:MQTT_PORT } else { "1883" }
$mqttKeepalive = if ($env:MQTT_KEEPALIVE) { $env:MQTT_KEEPALIVE } else { "5" }

function Start-ProjectTerminal {
    param(
        [string]$Title,
        [string]$Command
    )

    $fullCommand = 'Set-Location -LiteralPath "{0}"; $Host.UI.RawUI.WindowTitle = "{1}"; {2}' -f `
        $repoRoot, $Title, $Command
    Start-Process -FilePath "powershell.exe" -ArgumentList @(
        "-NoExit",
        "-Command",
        $fullCommand
    )
}

if ($Broker -eq "docker") {
    $config = (Resolve-Path (Join-Path $repoRoot "mosquitto\mosquitto.conf")).Path.Replace("\", "/")
    $brokerCommand = 'docker run --rm --name smartfactory-mosquitto -p 1883:1883 -v "{0}:/mosquitto/config/mosquitto.conf:ro" eclipse-mosquitto:2' -f $config
    Start-ProjectTerminal -Title "SmartFactory Mosquitto" -Command $brokerCommand
} elseif ($Broker -eq "native") {
    $config = Join-Path $repoRoot "mosquitto\mosquitto.conf"
    $brokerCommand = 'mosquitto.exe -c "{0}" -v' -f $config
    Start-ProjectTerminal -Title "SmartFactory Mosquitto" -Command $brokerCommand
} else {
    Write-Output "Using existing broker at ${mqttHost}:${mqttPort}"
}

foreach ($nodeId in @("A", "B", "C")) {
    $peers = (@("A", "B", "C") | Where-Object { $_ -ne $nodeId }) -join ","
    $command = '$env:NODE_ID = "{0}"; $env:PEERS = "{1}"; $env:MQTT_HOST = "{2}"; $env:MQTT_PORT = "{3}"; $env:MQTT_KEEPALIVE = "{4}"; py ".\fog-node\main.py"' -f `
        $nodeId, $peers, $mqttHost, $mqttPort, $mqttKeepalive
    Start-ProjectTerminal -Title "Fog node $nodeId" -Command $command
}

foreach ($machineId in @("A", "B", "C")) {
    $command = '$env:NODE_ID = "{0}"; $env:MQTT_HOST = "{1}"; $env:MQTT_PORT = "{2}"; $env:MQTT_KEEPALIVE = "{3}"; py ".\machine-sim\main.py"' -f `
        $machineId, $mqttHost, $mqttPort, $mqttKeepalive
    Start-ProjectTerminal -Title "Machine $machineId" -Command $command
}

$watchCommand = '$env:MQTT_HOST = "{0}"; $env:MQTT_PORT = "{1}"; $env:MQTT_KEEPALIVE = "{2}"; py ".\scripts\watch.py"' -f `
    $mqttHost, $mqttPort, $mqttKeepalive
Start-ProjectTerminal -Title "SmartFactory MQTT watch" -Command $watchCommand

Write-Output "Started 3 Fog nodes, 3 machines, and the MQTT watcher in separate PowerShell windows."