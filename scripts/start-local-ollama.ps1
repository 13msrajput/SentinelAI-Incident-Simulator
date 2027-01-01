$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$exe = Join-Path $repo '.local\ollama-0.40.22-cpu\ollama.exe'
$env:OLLAMA_MODELS = Join-Path $repo '.local\ollama-models'
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
    throw 'Install the official CPU runtime described in the optional inference section of REPRODUCING.md.'
}
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_NO_CLOUD = '1'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
$env:OLLAMA_CONTEXT_LENGTH = '2048'
$env:OLLAMA_KEEP_ALIVE = '15s'
& $exe serve
exit $LASTEXITCODE
