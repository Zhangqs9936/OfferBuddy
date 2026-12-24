param(
    [string]$SourceBackend = 'offerbuddy-local-backend-1',
    [string]$WhisperModel = 'tiny'
)
$ErrorActionPreference = 'Stop'
$extensionRoot = Split-Path $PSScriptRoot -Parent
Push-Location $extensionRoot
try {
    function Run-Docker {
        & docker @args
        if ($LASTEXITCODE -ne 0) { throw "Docker command failed: $($args[0])" }
    }
    $sourceInfo = docker inspect $SourceBackend | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0) { throw 'Start the existing local backend first.' }
    $sourceEnvironment = $sourceInfo[0].Config.Env
    $sourceNetworks = @($sourceInfo[0].NetworkSettings.Networks.PSObject.Properties.Name)
    if ($sourceNetworks.Count -ne 1) { throw 'Expected one local backend network.' }
    $extensionNetwork = $sourceNetworks[0]
    Run-Docker build -f deploy/Dockerfile.extensions-local -t offerbuddy-extension-backend .
    Run-Docker build -f deploy/Dockerfile.extensions-frontend-local -t offerbuddy-extension-frontend .
    Run-Docker volume create offerbuddy-extension-data
    & docker run --rm --mount source=offerbuddy-extension-data,target=/app/data offerbuddy-extension-backend test -f /app/data/extensions-verified.db
    if ($LASTEXITCODE -ne 0) {
        Run-Docker run --rm --volumes-from "${SourceBackend}:ro" --mount source=offerbuddy-extension-data,target=/extension offerbuddy-local-backend sh -c 'cp -a /app/data/. /extension/'
        $copyArgs = @('run', '--rm', '--network', $extensionNetwork, '--mount', 'source=offerbuddy-extension-data,target=/app/data')
        foreach ($entry in $sourceEnvironment) {
            if ($entry -match '^(DATABASE_URL|JWT_SECRET)=') { $copyArgs += @('-e', $entry) }
        }
        $copyArgs += @('offerbuddy-extension-backend', 'python', '-m', 'checks.copy_local_database', '/app/data/extensions-verified.db')
        Run-Docker @copyArgs
    }
    # Recreate only these two named, isolated runtime containers; keep their data volume.
    foreach ($containerName in @('offerbuddy-extension-frontend', 'offerbuddy-extension-backend')) {
        $exists = docker ps -a --filter "name=^/${containerName}$" --format '{{.Names}}'
        if ($exists -eq $containerName) {
            Run-Docker stop $containerName
            Run-Docker rm $containerName
        }
    }
    $backendArgs = @('run', '-d', '--name', 'offerbuddy-extension-backend', '--network', $extensionNetwork,
        '-p', '127.0.0.1:8002:8001', '--mount', 'source=offerbuddy-extension-data,target=/app/data',
        '-e', 'DATABASE_URL=sqlite:////app/data/extensions-verified.db', '-e', "WHISPER_MODEL=$WhisperModel",
        '-e', 'FEISHU_WS_ENABLED=false', '-e', 'REDIS_URL=', '-e', 'CORS_ORIGINS=http://127.0.0.1:3002')
    foreach ($entry in $sourceEnvironment) {
        if ($entry -match '^JWT_SECRET=') { $backendArgs += @('-e', $entry) }
    }
    $backendArgs += 'offerbuddy-extension-backend'
    Run-Docker @backendArgs
    Run-Docker run -d --name offerbuddy-extension-frontend --network $extensionNetwork -p 127.0.0.1:3002:3000 offerbuddy-extension-frontend
    Write-Host 'Extensions: http://127.0.0.1:3002 ; original service remains at http://127.0.0.1:8080'
    Write-Host 'The first start copies local data; later starts reuse the independent snapshot.'
} finally {
    Pop-Location
}
