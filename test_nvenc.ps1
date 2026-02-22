$avi = 'C:\Users\alexispace\Desktop\rtsp stream AI\dist\recordings\20240712_150236.avi'
$mp4 = 'C:\Users\alexispace\AppData\Local\Temp\test2.mp4'
$log = 'C:\Users\alexispace\AppData\Local\Temp\nvenc_test.log'

$args = "-i `"$avi`" -c:v h264_nvenc -rc vbr -cq 23 -c:a aac -movflags +faststart -y `"$mp4`""
Write-Host "Running: ffmpeg $args"

$proc = Start-Process -FilePath "ffmpeg" -ArgumentList $args -PassThru -WindowStyle Hidden -RedirectStandardError $log -Wait
Write-Host "Exit code: $($proc.ExitCode)"
Write-Host "--- FFmpeg output ---"
Get-Content $log
