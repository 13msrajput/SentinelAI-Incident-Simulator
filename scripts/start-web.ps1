$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
npm.cmd --prefix frontend run dev
exit $LASTEXITCODE
