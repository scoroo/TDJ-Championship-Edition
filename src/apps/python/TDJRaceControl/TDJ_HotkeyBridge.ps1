# Twin Drift Judge - Windows key helper for Assetto Corsa's restricted Python.
# Runs ONLY while the same acs.exe instance is alive; does not create an overlay,
# does not inject keys or launch the 3D renderer.
param(
    [Parameter(Mandatory=$true)][int]$GamePid,
    [Parameter(Mandatory=$true)][string]$EventPath,
    [Parameter(Mandatory=$true)][string]$PreferencePath,
    [Parameter(Mandatory=$true)][string]$CommandPath
)
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class TDJPhysicalKeys {
    [DllImport("user32.dll")] public static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr handle, out uint pid);
    [DllImport("user32.dll")] public static extern void keybd_event(byte key, byte scan, uint flags, UIntPtr extra);
    [DllImport("user32.dll")] public static extern uint MapVirtualKey(uint key, uint mapType);
    public static void RequestOrbitF5() {
        const byte vk = 0x74; // F5, the native Assetto Corsa orbit camera.
        byte scan = (byte)MapVirtualKey(vk, 0);
        keybd_event(vk, scan, 0, UIntPtr.Zero);
        System.Threading.Thread.Sleep(120); // game must see keydown before keyup
        keybd_event(vk, scan, 2, UIntPtr.Zero);
    }
    public static void RequestCspClipSave() {
        byte[] keys = new byte[] { 0x11, 0x10, 0x53 }; // Ctrl + Shift + S
        for (int i=0; i<keys.Length; i++) {
            byte key = keys[i];
            keybd_event(key, (byte)MapVirtualKey(key, 0), 0, UIntPtr.Zero);
            System.Threading.Thread.Sleep(25);
        }
        System.Threading.Thread.Sleep(75);
        for (int i=keys.Length-1; i>=0; i--) {
            byte key = keys[i];
            keybd_event(key, (byte)MapVirtualKey(key, 0), 2, UIntPtr.Zero);
        }
    }
}
'@
function Convert-TDJKey([string]$name) {
    if ($name -match '^NumPad([0-9])$') { return (0x60 + [int]$Matches[1]) }
    if ($name -match '^F([4-9]|1[0-2])$') { return (0x6F + [int]$Matches[1]) }
    if ($name -match '^[A-Z0-9]$') { return [int][char]$name }
    return -1
}
$keys = @{ Start1='NumPad1'; End='NumPad0' }
$held = @{Start1=$false;End=$false}
$checkedAt = [DateTime]::MinValue
$fileStamp = [DateTime]::MinValue
$lastGameCheck = [DateTime]::MinValue
$commandCount = 0
$parent = Split-Path -Parent $EventPath
if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
while ($true) {
    $now = [DateTime]::UtcNow
    if (($now-$lastGameCheck).TotalSeconds -ge 3) {
        $lastGameCheck = $now
        try { $process = Get-Process -Id $GamePid -ErrorAction Stop }
        catch { break }
        if ($process.HasExited) { break }
    }
    if (($now-$checkedAt).TotalSeconds -gt 1.5) {
        $checkedAt = $now
        if (Test-Path -LiteralPath $PreferencePath -PathType Leaf) {
            try {
                $stamp = (Get-Item -LiteralPath $PreferencePath).LastWriteTimeUtc
                if ($stamp -ne $fileStamp) {
                    $obj = Get-Content -LiteralPath $PreferencePath -Raw -Encoding UTF8 | ConvertFrom-Json
                    if ($obj.keys) {
                        $newKeys = @{}
                        foreach ($action in @('Start1','End')) {
                            $newKeys[$action] = [string]$keys[$action]
                            if ($obj.keys.$action -and (Convert-TDJKey ([string]$obj.keys.$action)) -ge 0) {
                                $newKeys[$action] = [string]$obj.keys.$action
                            }
                        }
                        if (@($newKeys.Values | Select-Object -Unique).Count -eq 2) {
                            $keys = $newKeys
                            $held = @{Start1=$false;End=$false}
                        }
                    }
                    $fileStamp = $stamp
                }
            } catch { }
        }
    }
    $focused = $false
    try {
        $window = [TDJPhysicalKeys]::GetForegroundWindow()
        if ($window -ne [IntPtr]::Zero) {
            [uint32]$foregroundPid = 0
            [void][TDJPhysicalKeys]::GetWindowThreadProcessId($window,[ref]$foregroundPid)
            $focused = ($foregroundPid -eq [uint32]$GamePid)
        }
    } catch { }
    foreach ($action in @('Start1','End')) {
        $vk = Convert-TDJKey ([string]$keys[$action])
        $pressed = ($vk -ge 0) -and (([int][TDJPhysicalKeys]::GetAsyncKeyState([int]$vk) -band 0x8000) -ne 0)
        if ($focused -and $pressed -and -not $held[$action]) {
            $event = '{"key":"' + $action + '","ts":' +
                ([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()/1000.0).ToString('0.000',[Globalization.CultureInfo]::InvariantCulture) + '}'
            try { [IO.File]::AppendAllText($EventPath, ($event + [Environment]::NewLine), [Text.UTF8Encoding]::new($false)) } catch { }
        }
        $held[$action] = $pressed
    }
    # Replay clip requests are issued by Python after the judge marks a round.
    # The native CSP shortcut is attempted only when Assetto Corsa has focus.
    if (Test-Path -LiteralPath $CommandPath -PathType Leaf) {
        try {
            $commands = @(Get-Content -LiteralPath $CommandPath -Encoding UTF8 -ErrorAction Stop)
            if ($commands.Count -lt $commandCount) { $commandCount = 0 }
            for ($index = $commandCount; $index -lt $commands.Count; $index++) {
                try {
                    $request = $commands[$index] | ConvertFrom-Json
                    $age = ([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()/1000.0) - [double]$request.ts
                    if ($age -ge 0 -and $age -lt 5 -and $focused) {
                        if ([string]$request.cmd -eq 'save') {
                            [TDJPhysicalKeys]::RequestCspClipSave()
                        } elseif ([string]$request.cmd -eq 'orbit') {
                            [TDJPhysicalKeys]::RequestOrbitF5()
                        }
                    }
                } catch { }
            }
            $commandCount = $commands.Count
        } catch { }
    }
    Start-Sleep -Milliseconds 85
}
