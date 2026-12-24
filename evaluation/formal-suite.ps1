param([string]$LatencyContainer='offerbuddy-eval-latency-v1')
$ErrorActionPreference='Stop'
while($true){
    $runtimeInfo=docker inspect $LatencyContainer | ConvertFrom-Json
    if($LASTEXITCODE -ne 0){throw 'Timing container missing; inspect before starting other model jobs.'}
    if(-not $runtimeInfo[0].State.Running){
        if($runtimeInfo[0].State.ExitCode -ne 0){throw 'Timing benchmark did not complete successfully.'}
        break
    }
    Start-Sleep -Seconds 5
}
Write-Output 'Timing benchmark completed. Starting formal retrieval and TG suite.'
foreach($stage in @('retrieval-test','annotate-test','review-test','score-test','tg-full','tg-review','report')){
    Write-Output "STAGE START $stage $([DateTime]::UtcNow.ToString('o'))"
    & (Join-Path $PSScriptRoot 'run-local.ps1') -Task $stage
    Write-Output "STAGE END $stage $([DateTime]::UtcNow.ToString('o'))"
}
