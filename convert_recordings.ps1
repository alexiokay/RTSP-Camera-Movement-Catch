# Convert all .avi files in recordings folders to H.264 MP4
# Deletes originals after successful conversion

$folders = @(
    "C:\Users\alexispace\Desktop\rtsp stream AI\recordings",
    "C:\Users\alexispace\Desktop\rtsp stream AI\dist\recordings"
)

$totalConverted = 0
$totalFailed = 0
$totalDeleted = 0

foreach ($folder in $folders) {
    if (-not (Test-Path $folder)) {
        Write-Host "Folder not found, skipping: $folder" -ForegroundColor Yellow
        continue
    }

    $aviFiles = Get-ChildItem -Path $folder -Filter "*.avi"
    Write-Host "`nProcessing folder: $folder ($($aviFiles.Count) files)" -ForegroundColor Cyan

    foreach ($avi in $aviFiles) {
        $mp4 = [System.IO.Path]::ChangeExtension($avi.FullName, ".mp4")

        Write-Host "  Converting: $($avi.Name) -> $([System.IO.Path]::GetFileName($mp4))" -NoNewline

        # Run ffmpeg conversion
        & ffmpeg -i $avi.FullName -c:v libx264 -crf 23 -preset fast -c:a aac -movflags +faststart -y $mp4 2>&1 | Out-Null

        if ($LASTEXITCODE -eq 0 -and (Test-Path $mp4) -and (Get-Item $mp4).Length -gt 0) {
            Write-Host " [OK]" -ForegroundColor Green
            $totalConverted++

            # Delete original .avi
            Remove-Item $avi.FullName -Force
            $totalDeleted++
        } else {
            Write-Host " [FAILED]" -ForegroundColor Red
            $totalFailed++
            # Remove partial output if it exists
            if (Test-Path $mp4) { Remove-Item $mp4 -Force }
        }
    }
}

Write-Host "`n=== Done ===" -ForegroundColor Cyan
Write-Host "Converted: $totalConverted" -ForegroundColor Green
Write-Host "Deleted originals: $totalDeleted" -ForegroundColor Green
if ($totalFailed -gt 0) {
    Write-Host "Failed: $totalFailed" -ForegroundColor Red
}
