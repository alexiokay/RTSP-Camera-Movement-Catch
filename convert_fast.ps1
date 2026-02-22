# Fast parallel AVI to MP4 conversion - CPU ultrafast, 4 jobs at once
$folders = @(
    "C:\Users\alexispace\Desktop\rtsp stream AI\recordings",
    "C:\Users\alexispace\Desktop\rtsp stream AI\dist\recordings"
)

$parallelJobs = 2  # NVENC limit on consumer GPUs is ~3 sessions max

$allFiles = @()
foreach ($folder in $folders) {
    if (Test-Path $folder) {
        $allFiles += Get-ChildItem -Path $folder -Filter "*.avi"
    }
}

$total = $allFiles.Count
Write-Host "Found $total .avi files to convert (GPU h264_nvenc, $parallelJobs parallel)" -ForegroundColor Cyan

$completed = 0
$failed = 0
$queue = [System.Collections.Queue]::new()
foreach ($f in $allFiles) { $queue.Enqueue($f) }
$jobs = @{}

while ($queue.Count -gt 0 -or $jobs.Count -gt 0) {
    # Start new jobs up to limit
    while ($jobs.Count -lt $parallelJobs -and $queue.Count -gt 0) {
        $avi = $queue.Dequeue()
        $mp4 = [System.IO.Path]::ChangeExtension($avi.FullName, ".mp4")
        $proc = Start-Process -FilePath "ffmpeg" `
            -ArgumentList "-i `"$($avi.FullName)`" -c:v h264_nvenc -rc vbr -cq 23 -c:a aac -movflags +faststart -y `"$mp4`"" `
            -PassThru -WindowStyle Hidden -RedirectStandardError "$env:TEMP\ff_$($avi.BaseName).log"
        $jobs[$proc.Id] = @{ Process = $proc; Avi = $avi; Mp4 = $mp4 }
    }

    # Check completed
    $done = @()
    foreach ($id in $jobs.Keys) {
        $job = $jobs[$id]
        if ($job.Process.HasExited) {
            $done += $id
            if ($job.Process.ExitCode -eq 0 -and (Test-Path $job.Mp4) -and (Get-Item $job.Mp4).Length -gt 0) {
                $completed++
                Write-Host "  [OK] $($job.Avi.Name) ($completed/$total)" -ForegroundColor Green
                Remove-Item $job.Avi.FullName -Force
            } else {
                $failed++
                Write-Host "  [FAIL] $($job.Avi.Name)" -ForegroundColor Red
            }
            Remove-Item "$env:TEMP\ff_$($job.Avi.BaseName).log" -Force -ErrorAction SilentlyContinue
        }
    }
    foreach ($id in $done) { $jobs.Remove($id) }

    if ($jobs.Count -gt 0) { Start-Sleep -Milliseconds 300 }
}

Write-Host "`n=== Done === Converted: $completed/$total  Failed: $failed" -ForegroundColor Cyan
