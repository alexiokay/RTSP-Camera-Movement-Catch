# Fast GPU-accelerated AVI to MP4 conversion using NVENC
# Runs multiple conversions in parallel

$folders = @(
    "C:\Users\alexispace\Desktop\rtsp stream AI\recordings",
    "C:\Users\alexispace\Desktop\rtsp stream AI\dist\recordings"
)

$parallelJobs = 4  # Number of simultaneous conversions

# Collect all remaining .avi files
$allFiles = @()
foreach ($folder in $folders) {
    if (Test-Path $folder) {
        $allFiles += Get-ChildItem -Path $folder -Filter "*.avi"
    }
}

Write-Host "Found $($allFiles.Count) .avi files remaining to convert" -ForegroundColor Cyan
Write-Host "Using GPU (h264_nvenc) with $parallelJobs parallel jobs`n" -ForegroundColor Cyan

$completed = 0
$failed = 0
$total = $allFiles.Count

# Process in batches
$queue = [System.Collections.Queue]::new()
foreach ($f in $allFiles) { $queue.Enqueue($f) }

$jobs = @{}

while ($queue.Count -gt 0 -or $jobs.Count -gt 0) {
    # Start new jobs up to parallel limit
    while ($jobs.Count -lt $parallelJobs -and $queue.Count -gt 0) {
        $avi = $queue.Dequeue()
        $mp4 = [System.IO.Path]::ChangeExtension($avi.FullName, ".mp4")

        $proc = Start-Process -FilePath "ffmpeg" `
            -ArgumentList "-i `"$($avi.FullName)`" -c:v h264_nvenc -rc vbr -cq 23 -c:a aac -movflags +faststart -y `"$mp4`"" `
            -PassThru -WindowStyle Hidden -RedirectStandardError "$env:TEMP\ffmpeg_$($avi.BaseName).log"

        $jobs[$proc.Id] = @{ Process = $proc; Avi = $avi; Mp4 = $mp4 }
        Write-Host "  Started: $($avi.Name)" -ForegroundColor Gray
    }

    # Check for completed jobs
    $finishedIds = @()
    foreach ($id in $jobs.Keys) {
        $job = $jobs[$id]
        if ($job.Process.HasExited) {
            $finishedIds += $id
            $mp4Exists = (Test-Path $job.Mp4) -and (Get-Item $job.Mp4).Length -gt 0

            if ($job.Process.ExitCode -eq 0 -and $mp4Exists) {
                $completed++
                Write-Host "  [OK] $($job.Avi.Name)  ($completed/$total)" -ForegroundColor Green
                Remove-Item $job.Avi.FullName -Force
            } else {
                $failed++
                Write-Host "  [FAILED] $($job.Avi.Name) - trying CPU fallback..." -ForegroundColor Yellow
                # Fallback to CPU ultrafast
                $fb = Start-Process -FilePath "ffmpeg" `
                    -ArgumentList "-i `"$($job.Avi.FullName)`" -c:v libx264 -preset ultrafast -crf 23 -c:a aac -movflags +faststart -y `"$($job.Mp4)`"" `
                    -PassThru -WindowStyle Hidden -Wait -RedirectStandardError "$env:TEMP\ffmpeg_fb_$($job.Avi.BaseName).log"
                if ($fb.ExitCode -eq 0 -and (Test-Path $job.Mp4) -and (Get-Item $job.Mp4).Length -gt 0) {
                    $failed--
                    $completed++
                    Write-Host "  [OK via CPU] $($job.Avi.Name)  ($completed/$total)" -ForegroundColor Green
                    Remove-Item $job.Avi.FullName -Force
                }
            }
            # Clean up log
            Remove-Item "$env:TEMP\ffmpeg_$($job.Avi.BaseName).log" -Force -ErrorAction SilentlyContinue
        }
    }
    foreach ($id in $finishedIds) { $jobs.Remove($id) }

    if ($jobs.Count -gt 0) { Start-Sleep -Milliseconds 500 }
}

Write-Host "`n=== Done ===" -ForegroundColor Cyan
Write-Host "Converted: $completed / $total" -ForegroundColor Green
if ($failed -gt 0) { Write-Host "Failed: $failed" -ForegroundColor Red }
