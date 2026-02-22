# GPU NVENC - 6 parallel jobs using PowerShell background jobs

$folders = @(
    "C:\Users\alexispace\Desktop\rtsp stream AI\recordings",
    "C:\Users\alexispace\Desktop\rtsp stream AI\dist\recordings"
)

$parallelJobs = 8

$allFiles = @()
foreach ($folder in $folders) {
    if (Test-Path $folder) {
        $allFiles += Get-ChildItem -Path $folder -Filter "*.avi"
    }
}

$total = $allFiles.Count
$completed = 0
$failed = 0
$idx = 0

Write-Host "Found $total .avi files - GPU h264_nvenc x$parallelJobs parallel" -ForegroundColor Cyan

$queue = [System.Collections.Generic.Queue[object]]::new()
foreach ($f in $allFiles) { $queue.Enqueue($f) }

$runningJobs = @{}

while ($queue.Count -gt 0 -or $runningJobs.Count -gt 0) {

    # Fill up to parallel limit
    while ($runningJobs.Count -lt $parallelJobs -and $queue.Count -gt 0) {
        $avi = $queue.Dequeue()
        $mp4 = [System.IO.Path]::ChangeExtension($avi.FullName, ".mp4")
        $idx++

        $job = Start-Job -ScriptBlock {
            param($aviPath, $mp4Path)
            & ffmpeg -i $aviPath -c:v h264_nvenc -rc vbr -cq 23 -c:a aac -movflags +faststart -y $mp4Path 2>&1 | Out-Null
            return @{ ExitCode = $LASTEXITCODE; Mp4 = $mp4Path; AviPath = $aviPath }
        } -ArgumentList $avi.FullName, $mp4

        $runningJobs[$job.Id] = @{ Job = $job; Avi = $avi; Mp4 = $mp4; Idx = $idx }
        Write-Host "  -> Started [$idx/$total] $($avi.Name)" -ForegroundColor Gray
    }

    # Check for finished jobs
    $doneIds = @()
    foreach ($id in $runningJobs.Keys) {
        $entry = $runningJobs[$id]
        if ($entry.Job.State -in 'Completed','Failed','Stopped') {
            $doneIds += $id
            $result = Receive-Job -Job $entry.Job
            Remove-Job -Job $entry.Job -Force

            $mp4Ok = (Test-Path $entry.Mp4) -and (Get-Item $entry.Mp4 -ErrorAction SilentlyContinue).Length -gt 0
            if ($result.ExitCode -eq 0 -and $mp4Ok) {
                $completed++
                Write-Host "  [OK]   [$($entry.Idx)/$total] $($entry.Avi.Name)" -ForegroundColor Green
                Remove-Item $entry.Avi.FullName -Force -ErrorAction SilentlyContinue
            } else {
                $failed++
                Write-Host "  [FAIL] [$($entry.Idx)/$total] $($entry.Avi.Name)" -ForegroundColor Red
                if (Test-Path $entry.Mp4) { Remove-Item $entry.Mp4 -Force }
            }
        }
    }
    foreach ($id in $doneIds) { $runningJobs.Remove($id) }

    if ($runningJobs.Count -gt 0) { Start-Sleep -Milliseconds 500 }
}

Write-Host "`n=== Done === Converted: $completed/$total  Failed: $failed" -ForegroundColor Cyan
