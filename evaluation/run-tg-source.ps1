param([switch]$Development)
$ErrorActionPreference='Stop'
$repoRoot=Split-Path $PSScriptRoot -Parent
$source=docker inspect offerbuddy-extension-backend | ConvertFrom-Json
if($LASTEXITCODE -ne 0){throw 'Isolated backend unavailable'}
$network=@($source[0].NetworkSettings.Networks.PSObject.Properties.Name)
if($network.Count -ne 1){throw 'Expected one network'}
$dockerArgs=@('run','--rm','--network',$network[0],'--volumes-from','offerbuddy-extension-backend',
    '--mount',"type=bind,source=$repoRoot\evaluation,target=/app/evaluation,readonly",
    '--mount',"type=bind,source=$repoRoot\output,target=/results")
foreach($entry in $source[0].Config.Env){
    if($entry -match '^(DATABASE_URL|JWT_SECRET)='){$dockerArgs+=@('-e',$entry)}
}
$outputDirectory='/results/tg-source-confirm-v1'
if($Development){$outputDirectory='/results/tg-source-dev-v1'}
$dockerArgs+=@($source[0].Config.Image,'python','-m','evaluation.tg_source_validation',
    '--source','/results/tg-full-v1','--out',$outputDirectory,'--user-id','2')
if($Development){$dockerArgs+='--development'}
& docker @dockerArgs
if($LASTEXITCODE -ne 0){throw 'Validation interrupted; preserve artifacts and inspect before resuming'}
