param([Parameter(Mandatory=$true)][string]$Destination)
$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $Destination) { throw 'Choose a new model directory; existing artifacts are not overwritten.' }
New-Item -ItemType Directory -Path $Destination | Out-Null
$revision = '75c43b069aac4d136ba6bc1122f995fedcfd2781'
$repo = 'Xenova/bge-small-zh-v1.5'
$files = [ordered]@{}
foreach ($artifact in @(@('tokenizer.json','tokenizer.json'), @('onnx/model_quantized.onnx','model_quantized.onnx'))) {
    $target = Join-Path $Destination $artifact[1]
    & curl.exe --ssl-no-revoke -fLsS --retry 1 --max-time 180 "https://huggingface.co/$repo/resolve/$revision/$($artifact[0])?download=true" -o $target
    if ($LASTEXITCODE -ne 0) { throw "Download failed: $($artifact[0]); discard this incomplete directory before retrying." }
    $files[$artifact[1]] = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant()
}
$manifest = [ordered]@{repository=$repo; revision=$revision; pooling='CLS'; normalized=$true; quantization='int8'; files=$files}
$manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $Destination 'manifest.json') -Encoding utf8
Write-Host "Frozen model artifacts: $Destination"
