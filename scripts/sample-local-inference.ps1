param([Parameter(Mandatory=$true)][int]$WorkerId,
      [Parameter(Mandatory=$true)][string]$RuntimeDirectory,
      [Parameter(Mandatory=$true)][string]$Samples,
      [Parameter(Mandatory=$true)][string]$StopFile)
$ErrorActionPreference = 'Stop'
$available = New-Object Diagnostics.PerformanceCounter('Memory','Available MBytes')
$pagesIn = New-Object Diagnostics.PerformanceCounter('Memory','Pages Input/sec')
$pagesOut = New-Object Diagnostics.PerformanceCounter('Memory','Pages Output/sec')
$pageFile = New-Object Diagnostics.PerformanceCounter('Paging File','% Usage','_Total')
$worker = Get-Process -Id $WorkerId
$runtimeRoot = (Resolve-Path -LiteralPath $RuntimeDirectory).Path + '\'
$writer = [IO.StreamWriter]::new($Samples, $false)
try {
    $writer.AutoFlush = $true
    $null = $pagesIn.NextValue()
    $null = $pagesOut.NextValue()
    while (-not (Test-Path -LiteralPath $StopFile)) {
        $worker.Refresh()
        $processes = @(Get-Process -Name 'ollama','llama-server' -ErrorAction SilentlyContinue |
            Where-Object { $_.Path -and $_.Path.StartsWith($runtimeRoot, [StringComparison]::OrdinalIgnoreCase) })
        $runtimeBytes = ($processes | Measure-Object WorkingSet64 -Sum).Sum
        $writer.WriteLine(([ordered]@{
            epoch_ms = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
            backend_mib = [Math]::Round($worker.WorkingSet64 / 1MB, 2)
            ollama_mib = [Math]::Round($runtimeBytes / 1MB, 2)
            combined_mib = [Math]::Round(($worker.WorkingSet64 + $runtimeBytes) / 1MB, 2)
            runtime_processes = $processes.Count
            available_mib = $available.NextValue()
            pages_in_s = [Math]::Round($pagesIn.NextValue(), 1)
            pages_out_s = [Math]::Round($pagesOut.NextValue(), 1)
            pagefile_pct = [Math]::Round($pageFile.NextValue(), 2)
        } | ConvertTo-Json -Compress))
        Start-Sleep -Milliseconds 500
    }
} finally {
    $writer.Dispose()
    foreach ($counter in @($available, $pagesIn, $pagesOut, $pageFile)) { $counter.Dispose() }
}
