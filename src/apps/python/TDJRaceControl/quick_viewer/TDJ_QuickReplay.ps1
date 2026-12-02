# TDJ Quick Replay v2.5.10: safe asynchronous renderer shutdown (incl. timeline reload).
# Never terminates or sends replay commands to acs.exe or Content Manager.
# Uses the TwinDriftEngine supplied by the judge; Assetto Corsa stays connected.
param([Parameter(Mandatory=$true)][string]$RequestFile)
$ErrorActionPreference = 'Stop'
trap {
    try {
        $dir = Join-Path $env:LOCALAPPDATA 'TDJRaceControl'
        if (-not (Test-Path -LiteralPath $dir)) { [void](New-Item -Path $dir -ItemType Directory -Force) }
        [IO.File]::AppendAllText((Join-Path $dir 'quick_replay_error.log'),
            ((Get-Date -Format s)+' | '+($_ | Out-String)+[Environment]::NewLine))
    } catch {}
    break
}
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Runtime.InteropServices;
using System.Diagnostics;
using System.Threading;
public static class TDJQuickNative {
    public delegate bool EnumProc(IntPtr h, IntPtr ctx);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc cb, IntPtr data);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder name, int size);
    [DllImport("user32.dll", SetLastError=true)] static extern IntPtr SetParent(IntPtr child, IntPtr parent);
    [DllImport("user32.dll")] static extern bool MoveWindow(IntPtr h,int x,int y,int w,int height,bool repaint);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h,int cmd);
    [DllImport("user32.dll", EntryPoint="SetWindowLongPtrW")] static extern IntPtr SetLong64(IntPtr h,int idx,IntPtr val);
    [DllImport("user32.dll", EntryPoint="GetWindowLongPtrW")] static extern IntPtr GetLong64(IntPtr h,int idx);
    [DllImport("user32.dll", EntryPoint="SetWindowLongW")] static extern IntPtr SetLong32(IntPtr h,int idx,IntPtr val);
    [DllImport("user32.dll", EntryPoint="GetWindowLongW")] static extern IntPtr GetLong32(IntPtr h,int idx);
    [DllImport("user32.dll", EntryPoint="PostMessageW")] static extern bool PostMessage(IntPtr h, uint msg, IntPtr key, IntPtr extra);
    static IntPtr GetStyle(IntPtr h) { return IntPtr.Size==8 ? GetLong64(h,-16):GetLong32(h,-16); }
    static void PutStyle(IntPtr h,IntPtr style) { if (IntPtr.Size==8) SetLong64(h,-16,style); else SetLong32(h,-16,style); }
    public static IntPtr Find(uint pid) {
        IntPtr output=IntPtr.Zero;
        EnumWindows((h,ctx)=> { uint owner; GetWindowThreadProcessId(h,out owner);
            if(owner!=pid) return true;
            StringBuilder buf=new StringBuilder(96);
            if(GetClassName(h,buf,buf.Capacity)>0 && buf.ToString()=="rustyAC") { output=h;return false; }
            return true; },IntPtr.Zero);
        return output;
    }
    public static bool Embed(IntPtr child,IntPtr parent) {
        if(child==IntPtr.Zero || parent==IntPtr.Zero) return false;
        long style=GetStyle(child).ToInt64();
        style=(style & ~unchecked((long)0x80000000)) | 0x40000000L | 0x10000000L;
        PutStyle(child,new IntPtr(style));
        SetParent(child,parent);
        ShowWindow(child,5);
        return true;
    }
    public static bool Fit(IntPtr child,int w,int h) {
        return child!=IntPtr.Zero && MoveWindow(child,0,0,Math.Max(1,w),Math.Max(1,h),true);
    }
    public static void HideHud(IntPtr child) {
        if(child==IntPtr.Zero) return;
        // rustyAC diagnostic UI is enabled by default under --no-gui.
        PostMessage(child,0x0100,new IntPtr(0x79),IntPtr.Zero); // F10 down
        PostMessage(child,0x0101,new IntPtr(0x79),IntPtr.Zero); // F10 up
    }
    // Post rather than Send: do not block this UI on another process' message pump.
    public static void RequestClose(IntPtr child) {
        if(child!=IntPtr.Zero) PostMessage(child,0x0010,IntPtr.Zero,IntPtr.Zero); // WM_CLOSE
    }
    // Wait/force-close only the process ID that THIS window launched.
    // Run outside PowerShell/WinForms UI thread so graphics-driver shutdown
    // cannot freeze the caller or leave the game in a stuck message loop.
    public static void StopRendererInBackground(int pid, int graceMs) {
        ThreadPool.QueueUserWorkItem(delegate(object unused) {
            try {
                using (Process proc = Process.GetProcessById(pid)) {
                    if (!proc.WaitForExit(Math.Max(250,graceMs))) {
                        try { proc.Kill(); } catch {}
                        proc.WaitForExit(2500);
                    }
                }
            } catch (ArgumentException) { } // process already exited
              catch (InvalidOperationException) { }
              catch (System.ComponentModel.Win32Exception) { }
        });
    }
}
'@

# Cross-process wheel observer: never consumes the mouse event; checks cursor is over video viewport.
try {
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Threading;
public static class TDJReplayWheel {
    private const int WH_MOUSE_LL = 14;
    private const int WM_MOUSEWHEEL = 0x020A;
    [StructLayout(LayoutKind.Sequential)] private struct Point { public int X; public int Y; }
    [StructLayout(LayoutKind.Sequential)] private struct MouseInfo { public Point Pt; public uint MouseData; public uint Flags; public uint Time; public IntPtr ExtraInfo; }
    private delegate IntPtr MouseProc(int code, IntPtr wParam, IntPtr lParam);
    private static MouseProc _callback = Callback;
    private static IntPtr _handle = IntPtr.Zero;
    private static int _steps = 0;
    private static int _left, _top, _right, _bottom;
    [DllImport("user32.dll",SetLastError=true)] private static extern IntPtr SetWindowsHookEx(int id, MouseProc proc, IntPtr module, uint threadId);
    [DllImport("user32.dll",SetLastError=true)] private static extern bool UnhookWindowsHookEx(IntPtr hook);
    [DllImport("user32.dll")] private static extern IntPtr CallNextHookEx(IntPtr hook, int code, IntPtr wParam, IntPtr lParam);
    [DllImport("kernel32.dll",CharSet=CharSet.Auto)] private static extern IntPtr GetModuleHandle(string name);
    public static void Start() { if (_handle == IntPtr.Zero) _handle = SetWindowsHookEx(WH_MOUSE_LL,_callback,GetModuleHandle(null),0); }
    public static void Stop() { if (_handle != IntPtr.Zero) { UnhookWindowsHookEx(_handle); _handle=IntPtr.Zero; } }
    public static void Rectangle(int x,int y,int w,int h) { _left=x; _top=y; _right=x+w; _bottom=y+h; }
    public static int Consume() { return Interlocked.Exchange(ref _steps,0); }
    private static IntPtr Callback(int code,IntPtr msg,IntPtr data) {
        if (code >= 0 && msg.ToInt32()==WM_MOUSEWHEEL) {
            MouseInfo info = (MouseInfo)Marshal.PtrToStructure(data,typeof(MouseInfo));
            if (info.Pt.X>=_left && info.Pt.X<_right && info.Pt.Y>=_top && info.Pt.Y<_bottom) {
                int amount = ((short)((info.MouseData >> 16) & 0xffff))/120;
                if (amount != 0) Interlocked.Add(ref _steps,amount);
            }
        }
        return CallNextHookEx(_handle,code,msg,data);
    }
}
'@
} catch { }

$script:localData = Join-Path $env:LOCALAPPDATA 'TDJRaceControl'
$script:ipc = Join-Path $script:localData 'quick_ipc'
$script:runtime = Join-Path $env:LOCALAPPDATA 'TwinDriftJudge\QuickRendererData'
foreach ($dir in @($script:localData,$script:ipc,$script:runtime,(Join-Path $script:runtime 'cfg'))) {
    if (-not (Test-Path -LiteralPath $dir)) { [void](New-Item -Path $dir -ItemType Directory -Force) }
}
$script:log = Join-Path $script:localData 'quick_replay_status.log'
$script:command = Join-Path $script:ipc 'command.txt'
$script:response = Join-Path $script:ipc 'status.txt'
$script:engine = Join-Path $PSScriptRoot 'TwinDriftEngine.exe'
$script:game = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\..\..'))
$script:renderer = $null
$script:window = [IntPtr]::Zero
$script:docked = $false
$script:phase = 'off'
$script:restartAfterStop = ''
$script:stopStarted = [DateTime]::MinValue
$script:closeStarted = [DateTime]::MinValue
$script:isClosing = $false
$script:closeCompleted = $false
$script:shutdownRetryAt = [DateTime]::MinValue
$script:currentClip = ''
$script:target = $null
$script:lastToken = ''
$script:queue = New-Object 'System.Collections.Queue'
$script:pending = $null
$script:seq = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
$script:bootPingAt = [DateTime]::MinValue
$script:launchAt = [DateTime]::MinValue
$script:skipDriverEvent = $false
$script:lastLibraryFolder = ''
$script:libraryFolderMarker = Join-Path $script:localData 'quick_library_folder.txt'
try {
    if ([IO.File]::Exists($script:libraryFolderMarker)) {
        $remembered = [IO.File]::ReadAllText($script:libraryFolderMarker).Trim()
        if ([IO.Directory]::Exists($remembered)) { $script:lastLibraryFolder = $remembered }
    }
} catch {}
$script:libraryBrowser = $null
$script:libraryBrowserList = $null
$script:libraryBrowserSearch = $null
$script:libraryBrowserRecords = @()
$script:sourceClip = ''
$script:replayInfo = $null
$script:durationInfo = $null
$script:clipDurationString = 'UNKNOWN'
$script:seekReason = ''
$script:durationCache = @{}
$script:seekRequest = $null
$script:seekBase = 0.0
$script:progressSec = 0.0
$script:playing = $false
$script:playSpeed = 1.0
$script:lastProgressTick = [DateTime]::UtcNow
$script:draggingTimeline = $false
$script:cameraMode = 'CHASE'
$script:tempSeekFiles = New-Object 'System.Collections.Generic.List[string]'

$form = New-Object System.Windows.Forms.Form
$form.Text = 'TDJ QUICK REPLAY  |  SINGLE VIEW / SEEK / WHEEL ZOOM'
$form.StartPosition = 'CenterScreen'
$form.ClientSize = New-Object System.Drawing.Size(1280,795)
$form.MinimumSize = New-Object System.Drawing.Size(1250,560)
$form.BackColor = [System.Drawing.Color]::FromArgb(15,20,27)
$form.ForeColor = [System.Drawing.Color]::White
$form.Font = New-Object System.Drawing.Font('Segoe UI',10)
$videoPanel = New-Object System.Windows.Forms.Panel
$videoPanel.Dock = [System.Windows.Forms.DockStyle]::Fill
$videoPanel.BackColor = [System.Drawing.Color]::FromArgb(8,10,14)
$videoPanel.BorderStyle = 'FixedSingle'

$bottom = New-Object System.Windows.Forms.Panel
$bottom.Dock = [System.Windows.Forms.DockStyle]::Bottom
$bottom.Height = 145
$bottom.BackColor = [System.Drawing.Color]::FromArgb(27,34,45)
$form.Controls.Add($videoPanel)
$form.Controls.Add($bottom)

$fileLabel = New-Object System.Windows.Forms.Label
$fileLabel.Location = New-Object System.Drawing.Point(15,5)
$fileLabel.Size = New-Object System.Drawing.Size(980,23)
$fileLabel.AutoEllipsis = $true
$fileLabel.ForeColor = [System.Drawing.Color]::FromArgb(225,230,235)
$fileLabel.Text = 'Waiting for the saved replay...'
$bottom.Controls.Add($fileLabel)

$timeBar = New-Object System.Windows.Forms.TrackBar
$timeBar.Location = New-Object System.Drawing.Point(9,27)
$timeBar.Size = New-Object System.Drawing.Size(995,40)
$timeBar.Maximum = 1000
$timeBar.Minimum = 0
$timeBar.TickStyle = [System.Windows.Forms.TickStyle]::None
$timeBar.Enabled = $false
$timeBar.Anchor = 'Top,Left,Right'
$bottom.Controls.Add($timeBar)
$timeDisplay = New-Object System.Windows.Forms.Label
$timeDisplay.Location = New-Object System.Drawing.Point(1010,34)
$timeDisplay.Size = New-Object System.Drawing.Size(240,24)
$timeDisplay.TextAlign = [System.Drawing.ContentAlignment]::MiddleCenter
$timeDisplay.Text = 'DURATION: loading...'
$timeDisplay.ForeColor = [System.Drawing.Color]::FromArgb(218,232,245)
$timeDisplay.Anchor = 'Top,Right'
$bottom.Controls.Add($timeDisplay)
$timeBar.Add_MouseDown({ $script:draggingTimeline = $true })
$timeBar.Add_Scroll({
    if ($script:replayInfo -ne $null) {
        $estimate = $script:replayInfo.Duration * ($timeBar.Value / 1000.0)
        $timeDisplay.Text = ('SEEK ~' + (Format-TDJTime $estimate) + ' / ' + $script:clipDurationString)
    }
})
$timeBar.Add_MouseUp({
    $script:draggingTimeline = $false
    if ($script:phase -eq 'ready' -and $script:replayInfo -ne $null) {
        Start-TDJTimelineSeek ($script:replayInfo.Duration * ($timeBar.Value/1000.0))
    }
})

$statusLabel = New-Object System.Windows.Forms.Label
$statusLabel.Anchor = 'Bottom,Left,Right'
$statusLabel.Location = New-Object System.Drawing.Point(15,118)
$statusLabel.Size = New-Object System.Drawing.Size(1230,20)
$statusLabel.ForeColor = [System.Drawing.Color]::FromArgb(156,191,210)
$statusLabel.Text = 'Initializing...'
$bottom.Controls.Add($statusLabel)

function Set-QuickStatus([string]$message) {
    $statusLabel.Text = $message
    try { [IO.File]::AppendAllText($script:log, ((Get-Date -Format 's')+' '+$message+[Environment]::NewLine)) } catch {}
}
function Add-TDJButton([string]$name,[int]$x,[int]$w,[string]$command) {
    $button = New-Object System.Windows.Forms.Button
    $button.Text = $name
    $button.Location = New-Object System.Drawing.Point($x,76)
    $button.Size = New-Object System.Drawing.Size($w,32)
    $button.FlatStyle = 'Flat'
    $button.Tag = $command
    $button.BackColor = [System.Drawing.Color]::FromArgb(52,63,80)
    $button.ForeColor = [System.Drawing.Color]::White
    $button.Add_Click({ param($sender, $eventArgs) Queue-TDJCommand ([string]$sender.Tag) })
    $bottom.Controls.Add($button)
    return $button
}
$null = Add-TDJButton 'PLAY' 14 76 'PLAY'
$null = Add-TDJButton 'PAUSE' 96 80 'PAUSE'
$null = Add-TDJButton 'REWIND' 182 96 'REWIND'
$null = Add-TDJButton 'SLOW' 284 80 'SLOW'
$null = Add-TDJButton 'FAST' 370 80 'FAST'

$camLabel = New-Object System.Windows.Forms.Label
$camLabel.Text = 'CAMERA'
$camLabel.Location = New-Object System.Drawing.Point(464,82)
$camLabel.AutoSize = $true
$bottom.Controls.Add($camLabel)
$camBox = New-Object System.Windows.Forms.ComboBox
$camBox.Location = New-Object System.Drawing.Point(532,78)
$camBox.Size = New-Object System.Drawing.Size(121,28)
$camBox.DropDownStyle = 'DropDownList'
[void]$camBox.Items.AddRange([object[]]@('CHASE','DRIFT (BETA)','ORBIT','FREE','COCKPIT','TOP','TRACK'))
$camBox.SelectedIndex = 0
$camBox.Add_SelectedIndexChanged({
    if ($script:phase -eq 'ready') {
        $camera = [string]$camBox.Text
        $script:cameraMode = $camera
        if ($camera -eq 'DRIFT (BETA)') {
            # Current engine has no true slip-angle drift camera. Orbit-follow is a useful visual preset only.
            Queue-TDJCommand 'CAMERA|ORBIT'
            Queue-TDJCommand 'ANGLE|UP'
            Queue-TDJCommand 'ANGLE|RIGHT'
            Set-QuickStatus 'DRIFT BETA: orbit-follow preset; not the original TDJ drift camera.'
        } else {
            Queue-TDJCommand ('CAMERA|'+$camera)
        }
    }
})
$bottom.Controls.Add($camBox)

$driverLabel = New-Object System.Windows.Forms.Label
$driverLabel.Text = 'DRIVER'
$driverLabel.Location = New-Object System.Drawing.Point(671,82)
$driverLabel.AutoSize = $true
$bottom.Controls.Add($driverLabel)
$driverBox = New-Object System.Windows.Forms.ComboBox
$driverBox.Location = New-Object System.Drawing.Point(739,78)
$driverBox.Size = New-Object System.Drawing.Size(279,28)
$driverBox.DropDownStyle = 'DropDownList'
$driverBox.Add_SelectedIndexChanged({
    if (-not $script:skipDriverEvent -and $script:phase -eq 'ready' -and $driverBox.SelectedIndex -ge 0) {
        Queue-TDJCommand ('FOCUS|'+$driverBox.SelectedIndex)
    }
})
$bottom.Controls.Add($driverBox)

# Browse other saved clips without returning to Content Manager or restarting the game.
$libraryButton = New-Object System.Windows.Forms.Button
$libraryButton.Text = 'OPEN LIBRARY'
$libraryButton.Location = New-Object System.Drawing.Point(1028,77)
$libraryButton.Size = New-Object System.Drawing.Size(180,33)
$libraryButton.FlatStyle = 'Flat'
$libraryButton.BackColor = [System.Drawing.Color]::FromArgb(38,98,75)
$libraryButton.ForeColor = [System.Drawing.Color]::White
$libraryButton.Add_Click({ Show-ReplayLibrary })
$bottom.Controls.Add($libraryButton)

# Seek support for saved AC .acreplay v16. No arbitrary seek command exists in this engine build.
# Validate every field before cutting; unsupported layouts disable the timeline instead of corrupting data.
function Get-TDJU32([byte[]]$data,[int]$pos) {
    if ($pos -lt 0 -or ($pos+4) -gt $data.Length) { throw 'Replay field outside file.' }
    return [BitConverter]::ToUInt32($data,$pos)
}
function Skip-TDJString([byte[]]$data,[int]$pos) {
    $length = [int](Get-TDJU32 $data $pos)
    if ($length -lt 0 -or $length -gt 2048 -or ($pos+4+$length) -gt $data.Length) { throw 'Invalid replay string.' }
    return $pos+4+$length
}
function Format-TDJTime([double]$seconds) {
    if ($seconds -lt 0) { $seconds=0 }
    $whole=[int][Math]::Floor($seconds)
    return ('{0:00}:{1:00}' -f [int][Math]::Floor($whole/60),[int]($whole%60))
}
# Metadata-only duration parser: reads from disk without loading full multi-car replay
# into RAM. The native v16 format has both 4- and 220-byte time tables.
# Unsupported formats are labelled UNKNOWN instead of displaying guessed seconds.
function Get-TDJReplayDurationHeader([string]$clip) {
    $fs=[System.IO.FileStream]::new($clip,[System.IO.FileMode]::Open,[System.IO.FileAccess]::Read,[System.IO.FileShare]::ReadWrite)
    $reader=[System.IO.BinaryReader]::new($fs)
    try {
        if ($fs.Length -lt 100 -or $reader.ReadUInt32() -ne 16) { throw 'Not a supported v16 replay.' }
        $fs.Position=12
        for($j=0;$j -lt 3;$j++) {
            $length=[long]$reader.ReadUInt32()
            if ($length -gt 2048 -or ($fs.Position+$length) -gt $fs.Length) { throw 'Invalid replay header strings.' }
            $null=$fs.Seek($length,[System.IO.SeekOrigin]::Current)
        }
        $cars=[long]$reader.ReadUInt32()
        $frames=[long]$reader.ReadUInt32()
        $alternate=[long]$reader.ReadUInt32()
        $null=$reader.ReadUInt32() # reserved
        if ($cars -lt 1 -or $cars -gt 32 -or $frames -lt 2 -or $frames -gt 300000 -or $frames -ne $alternate) {
            throw 'Replay header/frame count is not supported.'
        }
        $staticStart=[long]$fs.Position
        foreach($stride in @(4,220)) {
            try {
                $staticEnd=$staticStart + $frames*$stride
                if ($staticEnd -ge $fs.Length) { continue }
                $fs.Position=$staticEnd
                for($car=0;$car -lt $cars;$car++) {
                    for($j=0;$j -lt 3;$j++) {
                        $n=[long]$reader.ReadUInt32()
                        if ($n -gt 2048 -or $fs.Position+$n -gt $fs.Length) { throw 'Invalid car string.' }
                        $null=$fs.Seek($n,[System.IO.SeekOrigin]::Current)
                    }
                    $null=$reader.ReadUInt32()
                    $n=[long]$reader.ReadUInt32()
                    if ($n -gt 2048 -or $fs.Position+$n -gt $fs.Length) { throw 'Invalid skin name.' }
                    $null=$fs.Seek($n,[System.IO.SeekOrigin]::Current)
                    if ([long]$reader.ReadUInt32() -ne $frames) { throw 'Car frame count mismatch.' }
                    if ([long]$reader.ReadUInt32() -gt 8) { throw 'Invalid wheel count.' }
                    $null=$fs.Seek(16,[System.IO.SeekOrigin]::Current)
                    $null=$fs.Seek(([long]$frames*288),[System.IO.SeekOrigin]::Current)
                    if ($fs.Position -gt $fs.Length) { throw 'Incomplete car frame data.' }
                }
                if ($fs.Position + 12 -ne $fs.Length) { throw 'Unknown frame trailer.' }
                foreach($v in $reader.ReadBytes(12)) { if ($v -ne 0) { throw 'Unknown trailer values.' } }
                $fs.Position=$staticStart
                $microseconds=[double]0
                for($j=0;$j -lt $frames;$j++) {
                    $us=[long]$reader.ReadUInt32()
                    if ($us -lt 1000 -or $us -gt 1000000) { throw 'Invalid frame timestamp.' }
                    $microseconds+=$us
                    if ($stride -gt 4) { $null=$fs.Seek(($stride-4),[System.IO.SeekOrigin]::Current) }
                }
                return [pscustomobject]@{Duration=($microseconds/1000000.0);FrameCount=$frames;Stride=$stride;CarCount=$cars}
            } catch { continue }
        }
        throw 'Replay layout not supported; exact duration unavailable.'
    } finally { $reader.Dispose(); $fs.Dispose() }
}
function Format-TDJPreciseTime([double]$seconds) {
    $ms=[long][Math]::Round([Math]::Max(0,$seconds)*1000)
    $hours=[long][Math]::Floor($ms/3600000)
    $mins=[long][Math]::Floor(($ms%3600000)/60000)
    $secs=[long][Math]::Floor(($ms%60000)/1000)
    $frac=[long]($ms%1000)
    if ($hours -gt 0) { return ('{0:00}:{1:00}:{2:00}.{3:000}' -f $hours,$mins,$secs,$frac) }
    return ('{0:00}:{1:00}.{2:000}' -f $mins,$secs,$frac)
}
function Format-TDJClipTitle([string]$clip) {
    $label=[IO.Path]::GetFileName($clip)+'  |  DURATION: '+$script:clipDurationString
    if ($script:replayInfo -eq $null) { $label+='  |  SEEK NOT AVAILABLE' }
    return $label
}
function Get-TDJLibraryDuration([object]$entry) {
    $key=([string]$entry.FullName)+'|'+([string]$entry.Length)+'|'+([string]$entry.LastWriteTimeUtc.Ticks)
    if ($script:durationCache.ContainsKey($key)) { return [string]$script:durationCache[$key] }
    try { $value=Format-TDJPreciseTime ((Get-TDJReplayDurationHeader ([string]$entry.FullName)).Duration) }
    catch { $value='UNKNOWN' }
    $script:durationCache[$key]=$value
    return $value
}

function Get-TDJReplayInfo([string]$clip) {
    $file = [IO.FileInfo]::new($clip)
    if ($file.Length -gt 125MB -or $file.Length -lt 100) { throw 'Unsupported replay size.' }
    $data=[IO.File]::ReadAllBytes($clip)
    if ((Get-TDJU32 $data 0) -ne 16) { throw 'Only replay version 16 supports the timeline.' }
    $p=12
    for($j=0;$j -lt 3;$j++) { $p=Skip-TDJString $data $p }
    $carCount=[int](Get-TDJU32 $data $p);$p+=4
    if ($carCount -lt 1 -or $carCount -gt 32) { throw 'Invalid car count.' }
    $countOffset=$p
    $frameCount=[int](Get-TDJU32 $data $p)
    if ($frameCount -lt 2 -or $frameCount -gt 300000 -or (Get-TDJU32 $data ($p+4)) -ne $frameCount) { throw 'Invalid frame counts.' }
    $staticStart=$countOffset+12
    foreach($stride in @(4,220)) {
        try {
            $end=[long]$staticStart + [long]$stride*$frameCount
            if ($end -ge $data.Length) { continue }
            $carRecords=New-Object 'System.Collections.Generic.List[object]'
            $q=[int]$end
            for($car=0;$car -lt $carCount;$car++) {
                $begin=$q
                for($j=0;$j -lt 3;$j++) { $q=Skip-TDJString $data $q }
                $q+=4
                $q=Skip-TDJString $data $q
                $countAt=$q
                if ((Get-TDJU32 $data $q) -ne $frameCount) { throw 'Car frame counts mismatch.' }
                $q+=4
                $wheels=Get-TDJU32 $data $q
                if ($wheels -gt 8) { throw 'Invalid replay wheels metadata.' }
                $q+=20
                $streamStart=$q
                $q=[int]([long]$q+[long]$frameCount*288)
                if ($q -gt $data.Length) { throw 'Car frame stream truncated.' }
                $carRecords.Add([pscustomobject]@{MetaStart=$begin;CountAt=$countAt;StreamStart=$streamStart;StreamEnd=$q})
            }
            if ($q+12 -ne $data.Length) { throw 'Unknown replay trailer.' }
            for($j=0;$j -lt 12;$j++) { if($data[$q+$j] -ne 0) { throw 'Unknown replay trailer.' } }
            $times=New-Object 'System.Collections.Generic.List[double]'
            $total=0.0
            for($j=0;$j -lt $frameCount;$j++) {
                $micros=Get-TDJU32 $data ([int]($staticStart+$j*$stride))
                if ($micros -lt 1000 -or $micros -gt 1000000) { throw 'Invalid frame timing.' }
                $elapsed=$micros/1000000.0
                $times.Add($elapsed)
                $total+=$elapsed
            }
            return [pscustomobject]@{Path=$clip;Data=$data;FrameCount=$frameCount;CountOffset=$countOffset;StaticStart=$staticStart;StaticEnd=[int]$end;Stride=$stride;Cars=@($carRecords.ToArray());Times=@($times.ToArray());Duration=$total}
        } catch { continue }
    }
    throw 'Replay layout not supported for seeking; existing playback remains available.'
}
function Export-TDJReplayFrom([object]$replay,[double]$seconds) {
    $n=[int]$replay.FrameCount
    $frame=0
    $actual=0.0
    for($j=0;$j -lt ($n-2);$j++) {
        if ($actual -ge $seconds) { break }
        $actual += [double]$replay.Times[$j]
        $frame++
    }
    if ($frame -lt 1) { return [pscustomobject]@{Path=$replay.Path;Base=0.0} }
    $keep=$n-$frame
    $mem=New-Object System.IO.MemoryStream
    $writer=New-Object System.IO.BinaryWriter($mem)
    try {
        $data=$replay.Data
        $writer.Write($data,0,[int]$replay.CountOffset)
        $writer.Write([uint32]$keep)
        $writer.Write([uint32]$keep)
        $writer.Write($data,($replay.CountOffset+8),($replay.StaticStart-$replay.CountOffset-8))
        $writer.Write($data,($replay.StaticStart+$frame*$replay.Stride),($keep*$replay.Stride))
        foreach($car in $replay.Cars) {
            $writer.Write($data,[int]$car.MetaStart,[int]($car.CountAt-$car.MetaStart))
            $writer.Write([uint32]$keep)
            $writer.Write($data,[int]($car.CountAt+4),[int]($car.StreamStart-$car.CountAt-4))
            $writer.Write($data,[int]($car.StreamStart+$frame*288),[int]($keep*288))
        }
        $writer.Write($data,($data.Length-12),12)
        $path=Join-Path $script:ipc ('tdj_seek_'+[guid]::NewGuid().ToString('N')+'.acreplay')
        [IO.File]::WriteAllBytes($path,$mem.ToArray())
        try { $check=Get-TDJReplayInfo $path } catch {
            Remove-Item -LiteralPath $path -ErrorAction SilentlyContinue
            throw ('Seek clip could not be verified: '+$_.Exception.Message)
        }
        if ($check.FrameCount -ne $keep) { throw 'Seek clip has an inconsistent frame count.' }
        $script:tempSeekFiles.Add($path)
        return [pscustomobject]@{Path=$path;Base=$actual}
    } finally { $writer.Dispose();$mem.Dispose() }
}
function Update-TDJProgressLabel {
    if ($script:durationInfo -eq $null) { return }
    $duration=[double]$script:durationInfo.Duration
    if ($script:playing) {
        $now=[DateTime]::UtcNow
        $diff=($now-$script:lastProgressTick).TotalSeconds
        if ($diff -gt 0 -and $diff -lt 2) { $script:progressSec=[Math]::Min($duration,$script:progressSec+$diff*$script:playSpeed) }
        $script:lastProgressTick=$now
    } else { $script:lastProgressTick=[DateTime]::UtcNow }
    if (-not $script:draggingTimeline) {
        if ($timeBar.Enabled) {
            $timeBar.Value=[int][Math]::Max(0,[Math]::Min(1000,1000*$script:progressSec/[Math]::Max(0.01,$duration)))
            $timeDisplay.Text=('~'+(Format-TDJTime $script:progressSec)+' / '+$script:clipDurationString)
        } else {
            $timeDisplay.Text=('DUR '+$script:clipDurationString+' | NO SEEK')
        }
    }
}
function Start-TDJTimelineSeek([double]$second) {
    if ($script:replayInfo -eq $null -or $script:phase -ne 'ready') { return }
    $second=[Math]::Max(0,[Math]::Min($second,$script:replayInfo.Duration-0.1))
    try {
        $piece=Export-TDJReplayFrom $script:replayInfo $second
        $script:seekRequest=$piece
        $script:queue.Clear()
        $script:queue.Enqueue(@{Verb=('LOAD|'+[string]$piece.Path);Timeout=45000})
        $script:playing=$false
        Set-QuickStatus ('Seeking to ~'+(Format-TDJTime $piece.Base)+' (reloading the saved replay segment)...')
    } catch {
        Set-QuickStatus ('Timeline seek unavailable: '+$_.Exception.Message)
    }
}

# Do not use the game's replay command. Only saved .acreplay files are loaded.
function Quote-Arg([string]$val) { return '"'+$val.Replace('"','')+'"' }
function Queue-TDJCommand([string]$cmd,[int]$timeoutMs=6000) {
    if ($script:phase -eq 'ready') {
        if ($cmd -eq 'REWIND' -and $script:seekBase -gt 0) {
            Start-TDJTimelineSeek 0
            return
        }
        $script:queue.Enqueue(@{ Verb=$cmd; Timeout=$timeoutMs })
    }
}
function Queue-AfterLoaded {
    $preferred=[string]$script:cameraMode
    if ($preferred -eq 'DRIFT (BETA)') { $preferred='ORBIT' }
    if ($preferred -notin @('CHASE','ORBIT','FREE','COCKPIT','TOP','TRACK')) { $preferred='CHASE' }
    $script:queue.Enqueue(@{Verb=('CAMERA|'+$preferred);Timeout=6000})
    if ($script:cameraMode -eq 'DRIFT (BETA)') {
        $script:queue.Enqueue(@{Verb='ANGLE|UP';Timeout=6000})
        $script:queue.Enqueue(@{Verb='ANGLE|RIGHT';Timeout=6000})
    }
    $script:queue.Enqueue(@{Verb='CARS';Timeout=6000})
}
function Log-TDJShutdown([string]$message) {
    try {
        [IO.File]::AppendAllText((Join-Path $script:localData 'quick_replay_shutdown.log'),
            ((Get-Date -Format s)+' | '+$message+[Environment]::NewLine))
    } catch {}
}
function Release-QuickRenderer {
    # Only dispose after the renderer has actually stopped: the embedded GPU
    # window must disappear before the WinForms parent is destroyed.
    if ($script:renderer -ne $null) {
        try { if (-not $script:renderer.HasExited) { return $false } } catch { return $false }
        try { $script:renderer.Dispose() } catch {}
    }
    $script:renderer = $null
    $script:window = [IntPtr]::Zero
    $script:docked = $false
    $script:pending = $null
    $script:queue.Clear()
    $script:phase = 'off'
    return $true
}
function Request-QuickRendererStop([string]$nextClip='') {
    if ($script:renderer -eq $null) { return }
    if ($nextClip -ne '') { $script:restartAfterStop = $nextClip }
    if ($script:phase -eq 'stopping') { return }
    try {
        if ($script:renderer.HasExited) { return }
        $pidToStop = [int]$script:renderer.Id
        $script:phase = 'stopping'
        $script:queue.Clear()
        $script:pending = $null
        $script:stopStarted = [DateTime]::UtcNow
        Log-TDJShutdown ('Requesting graceful shutdown of TwinDriftEngine PID '+$pidToStop)
        try { [TDJQuickNative]::RequestClose($script:window) } catch {}
        # Do not call Process.Kill on the WinForms UI thread while embedded.
        [TDJQuickNative]::StopRendererInBackground($pidToStop,1600)
    } catch {
        Log-TDJShutdown ('Shutdown request failed: '+$_.Exception.Message)
    }
}
function Start-QuickRenderer([string]$clip) {
    # Timeline seeks can reload the renderer. Do not create a new GPU window
    # until the previous embedded process has closed completely.
    if ($script:renderer -ne $null) {
        try {
            if (-not $script:renderer.HasExited) {
                Request-QuickRendererStop $clip
                Set-QuickStatus 'Closing previous renderer before replay reload...'
                return
            }
        } catch { }
    }
    if (-not (Release-QuickRenderer)) {
        Request-QuickRendererStop $clip
        return
    }
    $script:restartAfterStop = ''
    if (-not (Test-Path -LiteralPath $script:engine -PathType Leaf)) { throw 'TwinDriftEngine.exe is missing from the Quick Replay folder.' }
    if (-not (Test-Path -LiteralPath (Join-Path $script:game 'content') -PathType Container) -or
        -not (Test-Path -LiteralPath (Join-Path $script:game 'system') -PathType Container)) {
        throw ('Assetto Corsa root not found: '+$script:game)
    }
    # Use independent IPC files; never alter Studio's dual_preview files.
    foreach ($item in @($script:command,$script:response)) {
        try { if (Test-Path -LiteralPath $item) { Remove-Item -LiteralPath $item -Force } } catch {}
    }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $script:engine
    $psi.WorkingDirectory = $script:runtime
    $psi.Arguments = ('--replay '+(Quote-Arg $clip)+' --windowed --no-focus --no-shm --no-steam --offline '+
        '--no-gui --no-telemetry --camera chase --width 1280 --height 720 --graphics low --aa 1 '+
        '--post 0 --fxaa 0 --cube-faces 0 --mirror-size 0 --cfg-dir '+(Quote-Arg (Join-Path $script:runtime 'cfg')))
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.EnvironmentVariables['AC_ROOT'] = $script:game
    $psi.EnvironmentVariables['TWIN_DRIFT_CONTROL_FILE'] = $script:command
    $psi.EnvironmentVariables['TWIN_DRIFT_STATUS_FILE'] = $script:response
    # Leave TWIN_DRIFT_DUAL_PREVIEW disabled: the renderer runs ONE camera only.
    if ($psi.EnvironmentVariables.ContainsKey('TWIN_DRIFT_DUAL_PREVIEW')) {
        $psi.EnvironmentVariables.Remove('TWIN_DRIFT_DUAL_PREVIEW')
    }
    $psi.EnvironmentVariables['TWIN_DRIFT_EMBEDDED'] = '1'
    $script:renderer = [System.Diagnostics.Process]::Start($psi)
    if ($script:renderer -eq $null) { throw 'GPU renderer did not start.' }
    $script:launchAt = [DateTime]::UtcNow
    $script:bootPingAt = [DateTime]::MinValue
    $script:phase = 'loading'
    $script:currentClip = $clip
    $fileLabel.Text = Format-TDJClipTitle $clip
    Set-QuickStatus 'Loading the saved clip; Assetto Corsa stays in the live session...'
}
function Issue-QuickCommand([string]$verb,[int]$timeout) {
    $script:seq += 1
    $id = [string]$script:seq
    $temp = $script:command+'.'+$id+'.tmp'
    [IO.File]::WriteAllText($temp,($id+'|'+$verb),[Text.UTF8Encoding]::new($false))
    if ([IO.File]::Exists($script:command)) {
        $backup = $script:command+'.'+$id+'.bak'
        [IO.File]::Replace($temp,$script:command,$backup)
        if ([IO.File]::Exists($backup)) { [IO.File]::Delete($backup) }
    } else { [IO.File]::Move($temp,$script:command) }
    $script:pending = @{Id=$id;Verb=$verb;Since=[DateTime]::UtcNow;Timeout=$timeout}
}
function On-QuickAck([string]$verb,[string]$line) {
    $ok = $line.Contains('|OK|')
    if ($verb -eq 'PING') {
        if ($ok -and $line.Contains('|READY')) {
            $script:phase = 'ready'
            if ($script:target -and -not [string]::Equals($script:currentClip,([string]$script:target.path),[StringComparison]::OrdinalIgnoreCase)) {
                $script:queue.Enqueue(@{Verb=('LOAD|'+[string]$script:target.path);Timeout=45000})
            } else { Queue-AfterLoaded }
            Set-QuickStatus 'Replay loaded; preparing the selected driver...'
        }
        return
    }
    if ($verb.StartsWith('LOAD|')) {
        if ($script:seekRequest -ne $null -and [string]::Equals($verb.Substring(5),[string]$script:seekRequest.Path,[StringComparison]::OrdinalIgnoreCase)) {
            if ($ok) {
                $script:currentClip = [string]$script:seekRequest.Path
                $script:seekBase = [double]$script:seekRequest.Base
                $script:progressSec = $script:seekBase
                $script:seekRequest = $null
                $script:playing = $false
                Queue-AfterLoaded
                Set-QuickStatus ('Timeline loaded at ~'+(Format-TDJTime $script:seekBase))
            } else {
                $script:seekRequest = $null
                Set-QuickStatus ('Renderer rejected this seek. Original replay file is intact.')
            }
            return
        }
        if ($ok) {
            $script:currentClip = $verb.Substring(5)
            if ($script:target -and -not [string]::Equals($script:currentClip,([string]$script:target.path),[StringComparison]::OrdinalIgnoreCase)) {
                $script:queue.Enqueue(@{Verb=('LOAD|'+[string]$script:target.path);Timeout=45000})
            } else { Queue-AfterLoaded }
        } else {
            # Renderer cannot load other track/roster in place; restart this viewer only.
            Set-QuickStatus 'Replay layout changed. Reinitializing the quick viewer...'
            Start-QuickRenderer ([string]$script:target.path)
        }
        return
    }
    if ($verb -eq 'CARS') {
        if (-not $ok) { Set-QuickStatus 'Car roster could not be read; use the replay viewer controls.'; return }
        $parts = $line.Split('|',4)
        if ($parts.Length -lt 4) { return }
        $names = @($parts[3].Split(';') | Where-Object { $_ -ne '' })
        $script:skipDriverEvent = $true
        try {
            $driverBox.Items.Clear()
            foreach ($name in $names) { [void]$driverBox.Items.Add($name) }
            $found = -1
            if ($script:target -and $script:target.driver) {
                $wanted = [string]$script:target.driver
                for ($i=0;$i -lt $names.Count;$i++) {
                    if ([string]::Equals(([string]$names[$i]).Trim(),$wanted.Trim(),[StringComparison]::OrdinalIgnoreCase)) {
                        $found = $i; break
                    }
                }
            }
            if ($found -ge 0) {
                $driverBox.SelectedIndex = $found
                $script:queue.Enqueue(@{Verb=('FOCUS|'+$found);Timeout=6000})
                Set-QuickStatus ('Ready | Focused on: '+[string]$names[$found])
            } else {
                Set-QuickStatus ('Ready | '+[string]$script:target.driver+' is not in this replay; select driver manually.')
            }
        } finally { $script:skipDriverEvent = $false }
        $script:queue.Enqueue(@{Verb='REWIND';Timeout=6000})
        $script:queue.Enqueue(@{Verb='PLAY';Timeout=6000})
        return
    }
    if ($ok) {
        if ($verb -eq 'PLAY') { $script:playing=$true;$script:lastProgressTick=[DateTime]::UtcNow }
        elseif ($verb -eq 'PAUSE') { $script:playing=$false }
        elseif ($verb -eq 'REWIND') { $script:progressSec=$script:seekBase;$script:lastProgressTick=[DateTime]::UtcNow }
        elseif ($verb -eq 'SLOW') { $script:playSpeed=[Math]::Max(0.125,$script:playSpeed/2) }
        elseif ($verb -eq 'FAST') { $script:playSpeed=[Math]::Min(8,$script:playSpeed*2) }
    }
    if (-not $ok) { Set-QuickStatus ('Viewer command: '+$verb+' | '+$line) }
}
function On-Request([object]$data) {
    $clip = [string]$data.path
    if ([string]::IsNullOrWhiteSpace($clip) -or -not $clip.EndsWith('.acreplay',[StringComparison]::OrdinalIgnoreCase) -or
        -not [IO.File]::Exists($clip)) {
        Set-QuickStatus 'Replay file is missing or not .acreplay. Save a new clip in Race Control.'
        return
    }
    $fi = [IO.FileInfo]::new($clip)
    if ($fi.Length -lt 1024) { Set-QuickStatus 'Replay is too small or incomplete.'; return }
    $script:target = $data
    $script:sourceClip = $clip
    $script:seekBase = 0.0
    $script:progressSec = 0.0
    $script:playSpeed = 1.0
    $script:playing = $false
    $script:seekRequest = $null
    $script:replayInfo = $null
    $script:durationInfo = $null
    $script:seekReason = ''
    try {
        # The duration comes from replay frame timing, not the REC wall clock.
        $script:durationInfo = Get-TDJReplayDurationHeader $clip
        $script:clipDurationString = Format-TDJPreciseTime $script:durationInfo.Duration
    } catch {
        $script:clipDurationString = 'UNKNOWN'
        $script:seekReason = $_.Exception.Message
    }
    if ($script:durationInfo -ne $null) {
        try {
            $script:replayInfo = Get-TDJReplayInfo $clip
        } catch {
            # A long replay can still show its measured length without loading it
            # into memory or attempting to rewrite hundreds of megabytes.
            $script:seekReason = $_.Exception.Message
        }
    }
    $timeBar.Enabled = $script:replayInfo -ne $null
    $timeBar.Value = 0
    $timeDisplay.Text = ('00:00 / '+$script:clipDurationString)
    if ($script:replayInfo -eq $null) {
        $timeDisplay.Text = ('DUR '+$script:clipDurationString+' | NO SEEK')
        Set-QuickStatus ('Seek unavailable: '+$script:seekReason+' | playback remains available.')
    }
    $script:queue.Clear()
    $fileLabel.Text = Format-TDJClipTitle $clip
    if ($script:renderer -eq $null -or $script:phase -eq 'off') {
        Start-QuickRenderer $clip
    } elseif ($script:phase -eq 'loading') {
        # New click during first load: load it once the engine is ready.
        Set-QuickStatus 'New replay queued; waiting for renderer startup.'
    } elseif ($script:phase -eq 'stopping') {
        # A new file was chosen while the old viewer was shutting down.
        $script:restartAfterStop = $clip
        Set-QuickStatus 'Next replay queued; waiting for GPU renderer to close...'
    } elseif ($script:phase -eq 'ready') {
        if ([string]::Equals($script:currentClip,$clip,[StringComparison]::OrdinalIgnoreCase)) {
            $script:queue.Enqueue(@{Verb='CARS';Timeout=6000})
        } else {
            $script:queue.Enqueue(@{Verb=('LOAD|'+$clip);Timeout=45000})
            Set-QuickStatus 'Loading the next saved replay in the warm viewer...'
        }
    }
}
# Replay library: browse local CSP/TDJ clips; never touch the live game session.
function Get-TDJReplayFolders {
    $roots = New-Object 'System.Collections.Generic.List[string]'
    if ($script:lastLibraryFolder) { $roots.Add($script:lastLibraryFolder) }
    if ($script:currentClip) { $roots.Add([IO.Path]::GetDirectoryName($script:currentClip)) }
    if ($script:target -and $script:target.path) {
        $roots.Add([IO.Path]::GetDirectoryName([string]$script:target.path))
    }
    $prefFile = Join-Path $script:localData 'preferences.json'
    try {
        if ([IO.File]::Exists($prefFile)) {
            $prefs = Get-Content -LiteralPath $prefFile -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($prefs.replayFolder -and [IO.Directory]::Exists([string]$prefs.replayFolder)) {
                $roots.Add([string]$prefs.replayFolder)
            }
        }
    } catch {}
    $docs = New-Object 'System.Collections.Generic.List[string]'
    $myDocs = [Environment]::GetFolderPath('MyDocuments')
    if ($myDocs) { $docs.Add($myDocs) }
    foreach ($envKey in @('OneDrive','OneDriveConsumer','OneDriveCommercial')) {
        $cloud = [Environment]::GetEnvironmentVariable($envKey)
        if ($cloud) { $docs.Add((Join-Path $cloud 'Documents')) }
    }
    if ($env:USERPROFILE) {
        $docs.Add((Join-Path $env:USERPROFILE 'Documents'))
        $docs.Add((Join-Path $env:USERPROFILE 'OneDrive\Documents'))
    }
    foreach ($doc in $docs) {
        $replay = Join-Path $doc 'Assetto Corsa\replay'
        $roots.Add((Join-Path $replay 'clips'))
        $roots.Add($replay)
    }
    $seen = @{}
    foreach ($folder in $roots) {
        if ($folder -and -not $seen.ContainsKey($folder) -and [IO.Directory]::Exists($folder)) {
            $seen[$folder] = $true
            Write-Output $folder
        }
    }
}
function Refresh-TDJReplayLibrary {
    $found = @{}
    $records = New-Object 'System.Collections.Generic.List[object]'
    foreach ($folder in @(Get-TDJReplayFolders)) {
        try {
            foreach ($entry in @(Get-ChildItem -LiteralPath $folder -File -Filter '*.acreplay' -ErrorAction Stop)) {
                if ($entry.Length -lt 1024 -or $found.ContainsKey($entry.FullName)) { continue }
                if ($entry.Directory.Name -ieq '_tdj_rawbackup') { continue }
                $found[$entry.FullName] = $true
                $records.Add($entry)
            }
        } catch {}
    }
    $script:libraryBrowserRecords = @($records | Sort-Object -Property LastWriteTime -Descending | Select-Object -First 500)
}
function Update-TDJReplayLibraryList([string]$filter) {
    if ($script:libraryBrowserList -eq $null) { return }
    $view = $script:libraryBrowserList
    $view.BeginUpdate()
    try {
        $view.Items.Clear()
        $needle = $filter.Trim()
        foreach ($entry in $script:libraryBrowserRecords) {
            if ($needle -and $entry.Name.IndexOf($needle,[StringComparison]::OrdinalIgnoreCase) -lt 0 -and
                $entry.DirectoryName.IndexOf($needle,[StringComparison]::OrdinalIgnoreCase) -lt 0) { continue }
            $item = [System.Windows.Forms.ListViewItem]::new([string]$entry.Name)
            [void]$item.SubItems.Add($entry.LastWriteTime.ToString('yyyy-MM-dd  HH:mm'))
            [void]$item.SubItems.Add(('{0:N1} MB' -f ($entry.Length / 1MB)))
            [void]$item.SubItems.Add((Get-TDJLibraryDuration $entry))
            [void]$item.SubItems.Add([string]$entry.DirectoryName)
            $item.Tag = [string]$entry.FullName
            [void]$view.Items.Add($item)
        }
    } finally { $view.EndUpdate() }
}
function Accept-TDJLibrarySelection {
    if ($script:libraryBrowserList.SelectedItems.Count -ne 1) { return }
    $path = [string]$script:libraryBrowserList.SelectedItems[0].Tag
    if (-not [IO.File]::Exists($path)) {
        [System.Windows.Forms.MessageBox]::Show($script:libraryBrowser,'This replay file no longer exists.',
            'TDJ Replay Library','OK','Warning') | Out-Null
        return
    }
    $script:libraryBrowser.Tag = $path
    $script:libraryBrowser.DialogResult = [System.Windows.Forms.DialogResult]::OK
    $script:libraryBrowser.Close()
}
function Browse-TDJReplayFile {
    $picker = New-Object System.Windows.Forms.OpenFileDialog
    $picker.Title = 'Open Assetto Corsa replay'
    $picker.Filter = 'Assetto Corsa replay (*.acreplay)|*.acreplay'
    $picker.CheckFileExists = $true
    $picker.Multiselect = $false
    if ($script:lastLibraryFolder -and [IO.Directory]::Exists($script:lastLibraryFolder)) {
        $picker.InitialDirectory = $script:lastLibraryFolder
    } elseif ($script:currentClip -and [IO.File]::Exists($script:currentClip)) {
        $picker.InitialDirectory = [IO.Path]::GetDirectoryName($script:currentClip)
    } else {
        $picker.InitialDirectory = [Environment]::GetFolderPath('MyDocuments')
    }
    if ($picker.ShowDialog($script:libraryBrowser) -eq [System.Windows.Forms.DialogResult]::OK) {
        if (([IO.FileInfo]::new($picker.FileName)).Length -lt 1024) {
            [System.Windows.Forms.MessageBox]::Show($script:libraryBrowser,
                'Replay is too small or not finished saving.','TDJ Replay Library','OK','Warning') | Out-Null
            $picker.Dispose()
            return
        }
        $script:libraryBrowser.Tag = [string]$picker.FileName
        $script:libraryBrowser.DialogResult = [System.Windows.Forms.DialogResult]::OK
        $script:libraryBrowser.Close()
    }
    $picker.Dispose()
}
function Show-ReplayLibrary {
    $script:libraryBrowser = New-Object System.Windows.Forms.Form
    $dialog = $script:libraryBrowser
    $dialog.Text = 'TDJ REPLAY LIBRARY  |  SELECT A SAVED CLIP'
    $dialog.StartPosition = 'CenterParent'
    $dialog.ClientSize = New-Object System.Drawing.Size(945,565)
    $dialog.MinimumSize = New-Object System.Drawing.Size(795,440)
    $dialog.BackColor = [System.Drawing.Color]::FromArgb(20,27,36)
    $dialog.ForeColor = [System.Drawing.Color]::White
    $dialog.Font = New-Object System.Drawing.Font('Segoe UI',10)

    $help = New-Object System.Windows.Forms.Label
    $help.Text = 'Search by driver, round, or filename'
    $help.Location = New-Object System.Drawing.Point(14,10)
    $help.Size = New-Object System.Drawing.Size(430,20)
    $dialog.Controls.Add($help)
    $search = New-Object System.Windows.Forms.TextBox
    $search.Location = New-Object System.Drawing.Point(14,32)
    $search.Size = New-Object System.Drawing.Size(500,28)
    $search.Anchor = 'Top,Left,Right'
    $script:libraryBrowserSearch = $search
    $dialog.Controls.Add($search)

    $refresh = New-Object System.Windows.Forms.Button
    $refresh.Text = 'REFRESH'
    $refresh.Location = New-Object System.Drawing.Point(528,31)
    $refresh.Size = New-Object System.Drawing.Size(120,30)
    $refresh.Anchor = 'Top,Right'
    $refresh.Add_Click({
        Refresh-TDJReplayLibrary
        Update-TDJReplayLibraryList $script:libraryBrowserSearch.Text
    })
    $dialog.Controls.Add($refresh)
    $browse = New-Object System.Windows.Forms.Button
    $browse.Text = 'BROWSE FILE...'
    $browse.Location = New-Object System.Drawing.Point(657,31)
    $browse.Size = New-Object System.Drawing.Size(267,30)
    $browse.Anchor = 'Top,Right'
    $browse.Add_Click({ Browse-TDJReplayFile })
    $dialog.Controls.Add($browse)

    $view = New-Object System.Windows.Forms.ListView
    $view.View = [System.Windows.Forms.View]::Details
    $view.FullRowSelect = $true
    $view.HideSelection = $false
    $view.MultiSelect = $false
    $view.Location = New-Object System.Drawing.Point(14,75)
    $view.Size = New-Object System.Drawing.Size(910,405)
    $view.Anchor = 'Top,Bottom,Left,Right'
    $view.BackColor = [System.Drawing.Color]::FromArgb(29,38,50)
    $view.ForeColor = [System.Drawing.Color]::White
    [void]$view.Columns.Add('REPLAY NAME',308)
    [void]$view.Columns.Add('SAVED',137)
    [void]$view.Columns.Add('SIZE',86)
    [void]$view.Columns.Add('DURATION',112)
    [void]$view.Columns.Add('FOLDER',267)
    $script:libraryBrowserList = $view
    $dialog.Controls.Add($view)
    $view.Add_DoubleClick({ Accept-TDJLibrarySelection })
    $search.Add_TextChanged({ Update-TDJReplayLibraryList $script:libraryBrowserSearch.Text })

    $hint = New-Object System.Windows.Forms.Label
    $hint.Text = 'Double-click a replay or select one and press OPEN. BROWSE FILE supports other folders.'
    $hint.Location = New-Object System.Drawing.Point(15,490)
    $hint.Size = New-Object System.Drawing.Size(650,25)
    $hint.Anchor = 'Bottom,Left,Right'
    $hint.ForeColor = [System.Drawing.Color]::FromArgb(154,180,196)
    $dialog.Controls.Add($hint)

    $open = New-Object System.Windows.Forms.Button
    $open.Text = 'OPEN REPLAY'
    $open.Location = New-Object System.Drawing.Point(657,520)
    $open.Size = New-Object System.Drawing.Size(132,32)
    $open.Anchor = 'Bottom,Right'
    $open.BackColor = [System.Drawing.Color]::FromArgb(38,98,75)
    $open.ForeColor = [System.Drawing.Color]::White
    $open.Add_Click({ Accept-TDJLibrarySelection })
    $dialog.Controls.Add($open)
    $cancel = New-Object System.Windows.Forms.Button
    $cancel.Text = 'CANCEL'
    $cancel.Location = New-Object System.Drawing.Point(799,520)
    $cancel.Size = New-Object System.Drawing.Size(125,32)
    $cancel.Anchor = 'Bottom,Right'
    $cancel.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
    $dialog.Controls.Add($cancel)
    $dialog.CancelButton = $cancel

    Refresh-TDJReplayLibrary
    Update-TDJReplayLibraryList ''
    $selection = ''
    try {
        if ($dialog.ShowDialog($form) -eq [System.Windows.Forms.DialogResult]::OK) {
            $selection = [string]$dialog.Tag
        }
    } finally {
        $dialog.Dispose()
        $script:libraryBrowser = $null
        $script:libraryBrowserList = $null
        $script:libraryBrowserSearch = $null
    }
    if ($selection -and [IO.File]::Exists($selection)) {
        $script:lastLibraryFolder = [IO.Path]::GetDirectoryName($selection)
        try { [IO.File]::WriteAllText($script:libraryFolderMarker,$script:lastLibraryFolder) } catch {}
        $driverName = ''
        if ($driverBox.SelectedIndex -ge 0) {
            $driverName = [string]$driverBox.SelectedItem
        } elseif ($script:target -and $script:target.driver) {
            $driverName = [string]$script:target.driver
        }
        On-Request ([pscustomobject]@{
            path = $selection
            driver = $driverName
            index = -1
        })
    }
}

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 180
$timer.Add_Tick({
    try {
        Update-TDJProgressLabel
        try {
            if ($script:phase -eq 'ready' -and $script:docked) {
                $screen=$videoPanel.PointToScreen([System.Drawing.Point]::Empty)
                [TDJReplayWheel]::Rectangle($screen.X,$screen.Y,$videoPanel.ClientSize.Width,$videoPanel.ClientSize.Height)
                $wheel=[TDJReplayWheel]::Consume()
                if ($wheel -ne 0 -and $script:cameraMode -in @('DRIFT (BETA)','ORBIT','FREE','CHASE','TOP','TRACK')) {
                    for($j=0;$j -lt [Math]::Min(5,[Math]::Abs($wheel));$j++) {
                        if ($wheel -gt 0) { Queue-TDJCommand 'ANGLE|IN' }
                        else { Queue-TDJCommand 'ANGLE|OUT' }
                    }
                }
            }
        } catch {}
        if (Test-Path -LiteralPath $RequestFile -PathType Leaf) {
            $request = Get-Content -LiteralPath $RequestFile -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($request.token -and [string]$request.token -ne $script:lastToken) {
                $script:lastToken = [string]$request.token
                On-Request $request
            }
        }
        if ($script:renderer -eq $null) { return }
        $script:renderer.Refresh()
        if ($script:renderer.HasExited) {
            $exit = $script:renderer.ExitCode
            $nextClip = $script:restartAfterStop
            [void](Release-QuickRenderer)
            $script:restartAfterStop = ''
            if ($nextClip -ne '' -and -not $script:isClosing) {
                Log-TDJShutdown ('Renderer exited; loading next clip. Code: '+$exit)
                Start-QuickRenderer $nextClip
            } else {
                Set-QuickStatus ('Quick viewer exited (code '+$exit+').')
            }
            return
        }
        if ($script:phase -eq 'stopping') {
            # The background worker is waiting for clean shutdown or a bounded
            # force-stop. Never send commands or re-parent another window here.
            if (([DateTime]::UtcNow-$script:stopStarted).TotalSeconds -gt 6 -and
                ([DateTime]::UtcNow-$script:shutdownRetryAt).TotalSeconds -gt 5) {
                $script:shutdownRetryAt = [DateTime]::UtcNow
                try { [TDJQuickNative]::StopRendererInBackground([int]$script:renderer.Id,300) } catch {}
                Log-TDJShutdown 'Renderer still stopping; retrying process-only shutdown.'
            }
            return
        }
        if (-not $script:docked) {
            $hwnd = [TDJQuickNative]::Find([uint32]$script:renderer.Id)
            if ($hwnd -ne [IntPtr]::Zero) {
                $script:window = $hwnd
                $script:docked = [TDJQuickNative]::Embed($hwnd,$videoPanel.Handle)
                [void][TDJQuickNative]::Fit($hwnd,$videoPanel.ClientSize.Width,$videoPanel.ClientSize.Height)
                [TDJQuickNative]::HideHud($hwnd)
            }
        }
        if ($script:pending -ne $null) {
            $ack = ''
            if ([IO.File]::Exists($script:response)) {
                try {
                    $lines = [IO.File]::ReadAllLines($script:response)
                    if ($lines.Length -gt 0) { $ack = $lines[$lines.Length-1] }
                } catch {}
            }
            if ($ack.StartsWith(($script:pending.Id)+'|')) {
                $cmd = $script:pending.Verb
                $script:pending = $null
                On-QuickAck $cmd $ack.Trim()
            } elseif (([DateTime]::UtcNow-$script:pending.Since).TotalMilliseconds -gt $script:pending.Timeout) {
                $cmd = $script:pending.Verb
                $script:pending = $null
                if ($cmd -eq 'PING') { $script:bootPingAt = [DateTime]::MinValue }
                elseif ($cmd.StartsWith('LOAD|')) {
                    Set-QuickStatus 'Loading replay timed out. Restarting the independent viewer...'
                    Start-QuickRenderer ([string]$script:target.path)
                } else { Set-QuickStatus ('Viewer did not acknowledge '+$cmd) }
            }
        }
        if ($script:pending -eq $null) {
            if ($script:phase -eq 'loading') {
                if (([DateTime]::UtcNow-$script:launchAt).TotalSeconds -gt 55) {
                    Request-QuickRendererStop
                    Set-QuickStatus 'GPU renderer load timed out; safely stopping only the viewer.'
                    return
                }
                if (([DateTime]::UtcNow-$script:bootPingAt).TotalMilliseconds -gt 900) {
                    $script:bootPingAt = [DateTime]::UtcNow
                    Issue-QuickCommand 'PING' 2500
                }
            } elseif ($script:queue.Count -gt 0) {
                $next = $script:queue.Dequeue()
                Issue-QuickCommand ([string]$next.Verb) ([int]$next.Timeout)
            }
        }
    } catch {
        Set-QuickStatus ('Quick viewer error: '+$_.Exception.Message)
    }
})
$videoPanel.Add_Resize({
    if ($script:docked -and $script:window -ne [IntPtr]::Zero) {
        [void][TDJQuickNative]::Fit($script:window,$videoPanel.ClientSize.Width,$videoPanel.ClientSize.Height)
    }
})
# Closing is two-phase. NEVER destroy the parent while the embedded GPU
# child still exists; it can join window input queues and hang AC/Windows.
$closeTimer = New-Object System.Windows.Forms.Timer
$closeTimer.Interval = 120
$closeTimer.Add_Tick({
    try {
        $exited = ($script:renderer -eq $null)
        if (-not $exited) { try { $exited = $script:renderer.HasExited } catch { } }
        if ($exited) {
            if ($script:renderer -ne $null) {
                Log-TDJShutdown ('Renderer stopped (code '+$script:renderer.ExitCode+'); closing UI.')
                [void](Release-QuickRenderer)
            }
            $closeTimer.Stop()
            foreach($path in $script:tempSeekFiles) {
                try { if ([IO.File]::Exists($path)) { [IO.File]::Delete($path) } } catch {}
            }
            $script:closeCompleted = $true
            $form.Close()
            return
        }
        $seconds = ([DateTime]::UtcNow - $script:closeStarted).TotalSeconds
        if ($seconds -gt 6 -and ([DateTime]::UtcNow-$script:shutdownRetryAt).TotalSeconds -gt 5) {
            $script:shutdownRetryAt = [DateTime]::UtcNow
            Log-TDJShutdown 'Renderer not yet stopped after six seconds; retrying isolated shutdown.'
            try { [TDJQuickNative]::StopRendererInBackground([int]$script:renderer.Id,300) } catch {}
        }
        if ($seconds -gt 3) { Set-QuickStatus 'Closing GPU renderer safely; game remains independent...' }
    } catch {
        Log-TDJShutdown ('Close timer error: '+$_.Exception.Message)
    }
})
$form.Add_FormClosing({
    param($sender,$eventArgs)
    if ($script:closeCompleted) { return }
    $eventArgs.Cancel = $true
    if ($script:isClosing) { return }
    $script:isClosing = $true
    $script:closeStarted = [DateTime]::UtcNow
    $script:restartAfterStop = ''
    $timer.Stop()
    try { [TDJReplayWheel]::Stop() } catch {}
    Set-QuickStatus 'Closing Quick Replay and its GPU renderer...'
    # Do not disable the WinForms parent while the foreign renderer is still
    # embedded: WM_ENABLE may synchronously touch its UI thread.
    Log-TDJShutdown 'Viewer close requested.'
    Request-QuickRendererStop
    $closeTimer.Start()
})
try { [TDJReplayWheel]::Start() } catch { }
$timer.Start()
Set-QuickStatus 'Quick Replay: DRIFT BETA, wheel zoom, and replay timeline. Timeline time is approximate.'
[void][System.Windows.Forms.Application]::Run($form)
