param(
    [Parameter(Mandatory=$true)][ValidateSet('prepare','retrieval-pilot','retrieval-test','annotate-pilot','score-pilot','export-pilot','tg-pilot','tg-full','test','annotate-test','review-test','score-test','tg-review','report')][string]$Task,
    [int]$UserId=2,
    [string]$SourceBackend='offerbuddy-extension-backend'
)
$ErrorActionPreference='Stop'
$repoRoot=Split-Path $PSScriptRoot -Parent
$outputPath=Join-Path $repoRoot 'output'
New-Item -ItemType Directory -Force -Path $outputPath | Out-Null
$source=docker inspect $SourceBackend | ConvertFrom-Json
if($LASTEXITCODE -ne 0){throw 'Start the isolated extension backend first.'}
$networkNames=@($source[0].NetworkSettings.Networks.PSObject.Properties.Name)
if($networkNames.Count -ne 1){throw 'Expected one backend network.'}
$dockerArgs=@('run','--rm','--network',$networkNames[0],'--volumes-from',$SourceBackend,
    '--mount',"type=bind,source=$repoRoot\evaluation,target=/app/evaluation,readonly",
    '--mount',"type=bind,source=$outputPath,target=/results")
foreach($entry in $source[0].Config.Env){
    if($entry -match '^(DATABASE_URL|JWT_SECRET)='){$dockerArgs+=@('-e',$entry)}
}
$command=switch($Task){
    'prepare' { @('python','-m','evaluation.prepare','--out','/results/prepared-v1') }
    'test' { @('python','-m','unittest','evaluation.test_contracts','-v') }
    'retrieval-pilot' { @('python','-m','evaluation.retrieval','run','--prepared','/results/prepared-v1','--model','/results/bge-small-zh','--out','/results/retrieval-dev-pilot-v1','--user-id',"$UserId",'--split','dev','--limit','1') }
    'retrieval-test' { @('python','-m','evaluation.retrieval','run','--prepared','/results/prepared-v1','--model','/results/bge-small-zh','--out','/results/retrieval-test-v1','--user-id',"$UserId",'--split','test','--resume') }
    'annotate-test' { @('python','-m','evaluation.retrieval','annotate','--run','/results/retrieval-test-v1','--out','/results/labels-test-v1','--user-id',"$UserId",'--resume') }
    'review-test' { @('python','-m','evaluation.ai_review','--run','/results/retrieval-test-v1','--initial','/results/labels-test-v1','--out','/results/ai-reviewed-test-v1','--user-id',"$UserId",'--resume') }
    'score-test' { @('python','-m','evaluation.scoring','--run','/results/retrieval-test-v1','--labels','/results/ai-reviewed-test-v1','--out','/results/score-test-v1.json') }
    'tg-review' { @('python','-m','evaluation.tg_review','--run','/results/tg-full-v1','--out','/results/tg-reviewed-v1','--user-id',"$UserId",'--resume') }
    'report' { @('python','-m','evaluation.report','--root','/results','--out','/results/formal-report-v1') }
    'annotate-pilot' { @('python','-m','evaluation.retrieval','annotate','--run','/results/retrieval-dev-pilot-v1','--out','/results/labels-dev-pilot-v1','--user-id',"$UserId") }
    'score-pilot' { @('python','-m','evaluation.scoring','--run','/results/retrieval-dev-pilot-v1','--labels','/results/labels-dev-pilot-v1','--out','/results/score-dev-pilot-v1.json') }
    'export-pilot' { @('python','-m','evaluation.review','export','--run','/results/retrieval-dev-pilot-v1','--labels','/results/labels-dev-pilot-v1','--out','/results/review-dev-pilot-v1.csv') }
    'tg-pilot' { @('python','-m','evaluation.tg','--prepared','/results/prepared-v1','--out','/results/tg-cache-pilot-v1','--user-id',"$UserId",'--families','cache') }
    'tg-full' { @('python','-m','evaluation.tg','--prepared','/results/prepared-v1','--out','/results/tg-full-v1','--user-id',"$UserId",'--resume') }
}
$dockerArgs+=@($source[0].Config.Image)+$command
& docker @dockerArgs
if($LASTEXITCODE -ne 0){throw 'Evaluation failed; keep failed outputs and choose a new run directory for an explicit rerun.'}
