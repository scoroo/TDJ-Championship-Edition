# TDJ Drift Camera RMB drag helper. No global hooks, key injection, or network access.
# Independent of the replay recorder; failure does NOT affect replay saving.
param(
    [Parameter(Mandatory=$true)][int]$GamePid,
    [Parameter(Mandatory=$true)][string]$OutPath
)
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class TDJCameraMouse {
    [StructLayout(LayoutKind.Sequential)] public struct Point { public int X; public int Y; }
    [DllImport("user32.dll")] public static extern bool GetCursorPos(out Point point);
    [DllImport("user32.dll")] public static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
}
'@
$dir = Split-Path -Parent $OutPath
if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
$old = $null
$lastGameCheck = [DateTime]::MinValue
while ($true) {
    $now = [DateTime]::UtcNow
    if (($now-$lastGameCheck).TotalSeconds -ge 3) {
        $lastGameCheck = $now
        try { if ((Get-Process -Id $GamePid -ErrorAction Stop).HasExited) { break } }
        catch { break }
    }
    try {
        [uint32]$owner = 0
        $h = [TDJCameraMouse]::GetForegroundWindow()
        if ($h -ne [IntPtr]::Zero) {
            [void][TDJCameraMouse]::GetWindowThreadProcessId($h, [ref]$owner)
        }
        $held = ($owner -eq [uint32]$GamePid) -and
            (([int][TDJCameraMouse]::GetAsyncKeyState(2) -band 0x8000) -ne 0)
        if ($held) {
            $point = New-Object 'TDJCameraMouse+Point'
            if ([TDJCameraMouse]::GetCursorPos([ref]$point)) {
                if ($null -ne $old) {
                    $dx = [int]$point.X - [int]$old.X
                    $dy = [int]$point.Y - [int]$old.Y
                    if (($dx -ne 0 -or $dy -ne 0) -and
                        [Math]::Abs($dx) -lt 160 -and [Math]::Abs($dy) -lt 160) {
                        $seq = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
                        [IO.File]::WriteAllText($OutPath, "$seq|$dx|$dy`n", [Text.UTF8Encoding]::new($false))
                    }
                }
                $old = $point
            }
        } else { $old = $null }
    } catch { $old = $null }
    Start-Sleep -Milliseconds 40
}
