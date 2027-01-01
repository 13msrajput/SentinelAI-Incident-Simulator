# Render the archived precision-recall traces using the Windows .NET chart library.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms.DataVisualization
$folder = Join-Path $PSScriptRoot '../docs/ml/evidence'
$experiment = Get-Content -Raw (Join-Path $folder 'experiment.json') | ConvertFrom-Json
$chart = New-Object System.Windows.Forms.DataVisualization.Charting.Chart
try {
    $chart.Width = 1000
    $chart.Height = 540
    $area = $chart.ChartAreas.Add('held-out')
    $area.AxisX.Title = 'Recall on scored intervals'
    $area.AxisY.Title = 'Precision'
    foreach ($axis in @($area.AxisX, $area.AxisY)) {
        $axis.Minimum = 0
        $axis.Maximum = 1
        $axis.Interval = 0.2
        $axis.MajorGrid.LineColor = 'Gainsboro'
    }
    $chart.Titles.Add('Held-out precision and recall across 16 independent simulator runs') | Out-Null
    $chart.Legends.Add('Detectors') | Out-Null
    foreach ($entry in $experiment.candidates.PSObject.Properties) {
        $line = $chart.Series.Add($entry.Name)
        $line.ChartType = 'Line'
        $line.BorderWidth = 2
        $line.LegendText = '{0}   AP {1:N3}' -f $entry.Name, $entry.Value.test.ap
        foreach ($point in $entry.Value.pr_curve) {
            $line.Points.AddXY([double]$point[0], [double]$point[1]) | Out-Null
        }
    }
    $chart.SaveImage((Join-Path $folder 'precision-recall.png'), 'Png')
} finally {
    $chart.Dispose()
}

$diagnostics = Get-Content -Raw (Join-Path $folder 'diagnostics.json') | ConvertFrom-Json
$chart = New-Object System.Windows.Forms.DataVisualization.Charting.Chart
try {
    $chart.Width = 1250
    $chart.Height = 550
    $chart.Titles.Add('Training data | Mean service latency in simulated commerce traffic') | Out-Null
    $distribution = $chart.ChartAreas.Add('Scenarios')
    $distribution.Position = New-Object System.Windows.Forms.DataVisualization.Charting.ElementPosition 1,10,49,83
    $distribution.AxisX.Interval = 1
    $distribution.AxisX.MajorGrid.Enabled = $false
    $distribution.AxisY.Title = 'Median interval mean (ms)'
    $distribution.AxisY.MajorGrid.LineColor = 'Gainsboro'
    $bars = $chart.Series.Add('Training median')
    $bars.ChartArea = 'Scenarios'
    $bars.ChartType = 'Bar'
    $bars.Color = 'SteelBlue'
    foreach ($item in ($diagnostics.median_training_features_by_scenario.PSObject.Properties | Sort-Object { $_.Value[0] })) {
        $index = $bars.Points.AddY([double]$item.Value[0])
        $bars.Points[$index].AxisLabel = $item.Name -replace '_',' '
        if ($item.Name -eq 'healthy') { $bars.Points[$index].Color = 'DarkSlateGray' }
    }
    $timeline = $chart.ChartAreas.Add('Run')
    $timeline.Position = New-Object System.Windows.Forms.DataVisualization.Charting.ElementPosition 52,10,46,83
    $timeline.AxisX.Title = 'Seconds from run start'
    $timeline.AxisY.Title = 'Database mean latency (ms)'
    $timeline.AxisY.MajorGrid.LineColor = 'Gainsboro'
    $timeline.AxisX.MajorGrid.LineColor = 'Gainsboro'
    $line = $chart.Series.Add('Database latency')
    $line.ChartArea = 'Run'
    $line.ChartType = 'Line'
    $line.Color = 'DarkSlateGray'
    $line.BorderWidth = 2
    foreach ($point in $diagnostics.training_database_trace.points) {
        if ($null -ne $point.latency_ms) {
            $at = $line.Points.AddXY([double]$point.seconds,[double]$point.latency_ms)
            if ($point.affected) {
                $line.Points[$at].MarkerStyle = 'Diamond'
                $line.Points[$at].MarkerSize = 9
                $line.Points[$at].MarkerColor = 'DarkOrange'
            }
        }
    }
    $chart.Titles.Add(('Right: first training pool-exhaustion run, seed {0}. Diamonds mark fault-labeled intervals.' -f $diagnostics.training_database_trace.seed)) | Out-Null
    $chart.SaveImage((Join-Path $folder 'training-latency.png'), 'Png')
} finally {
    $chart.Dispose()
}
