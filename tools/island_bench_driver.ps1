# Live-client driver for island-loading benchmarks.
# Automates the native client window (clicks, keys, chat commands) and
# waits for IslandBench events in bench/*.jsonl. Used to produce
# reproducible before/after measurements without manual play.
#
# Usage examples:
#   .\tools\island_bench_driver.ps1 -Action Teleport -Island "Tortuga" -BenchFile bench/baseline2.jsonl
#   .\tools\island_bench_driver.ps1 -Action Play
#   .\tools\island_bench_driver.ps1 -Action Screenshot -ShotPath "$env:TEMP\opencode\live.png"
param(
    [Parameter(Mandatory=$true)][string]$Action,
    [string]$Island = "",
    [string]$BenchFile = "bench/baseline2.jsonl",
    [string]$ShotPath = "",
    [int]$TimeoutSec = 240
)

$ErrorActionPreference = "Stop"

Add-Type @"
using System; using System.Runtime.InteropServices;
public class U {
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr a, int x, int y, int cx, int cy, uint f);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern short VkKeyScan(char c);
    [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
    [DllImport("user32.dll")] public static extern bool ClientToScreen(IntPtr h, ref POINT p);
    public struct POINT { public int x,y; }
    [DllImport("user32.dll")] public static extern uint SendInput(uint n, INPUT[] p, int cb);
    public struct RECT { public int Left,Top,Right,Bottom; }
    [StructLayout(LayoutKind.Sequential)] public struct MOUSEINPUT { public int dx,dy; public uint mouseData,flags,time; public IntPtr extraInfo; }
    [StructLayout(LayoutKind.Sequential)] public struct KEYBDINPUT { public ushort wVk,wScan; public uint dwFlags,time; public IntPtr extraInfo; }
    [StructLayout(LayoutKind.Sequential)] public struct HARDWAREINPUT { public uint uMsg, wParamL, wParamH; }
    [StructLayout(LayoutKind.Explicit)] public struct INPUT { [FieldOffset(0)] public uint type; [FieldOffset(8)] public MOUSEINPUT mi; [FieldOffset(8)] public KEYBDINPUT ki; [FieldOffset(8)] public HARDWAREINPUT hi; }
}
"@
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Windows.Forms

$VK_SHIFT = 0x10; $VK_RETURN = 0x0D; $VK_SPACE = 0x20
$KEYEVENTF_KEYUP = 0x0002; $KEYEVENTF_SCANCODE = 0x0008
$MOUSEEVENTF_MOVE = 0x0001; $MOUSEEVENTF_LEFTDOWN = 0x0002; $MOUSEEVENTF_LEFTUP = 0x0004; $MOUSEEVENTF_ABSOLUTE = 0x8000

function Get-GameWindow {
    $p = Get-Process | Where-Object { $_.MainWindowTitle -eq 'Pirates Online Classic' } | Sort-Object StartTime -Descending | Select-Object -First 1
    if (-not $p) { throw "Game window not found" }
    return $p
}

function Get-GameRect($proc) {
    $r = New-Object U+RECT
    [U]::GetWindowRect($proc.MainWindowHandle, [ref]$r) | Out-Null
    return $r
}

function Assert-Topmost($proc) {
    [U]::SetWindowPos($proc.MainWindowHandle, [IntPtr]::new(-1), 2900, 250, 816, 639, 0x0040) | Out-Null
    [U]::SetForegroundWindow($proc.MainWindowHandle) | Out-Null
    Start-Sleep -Milliseconds 600
}

function Send-Key([uint16]$vk, [bool]$up=$false) {
    $inp = New-Object U+INPUT[]
    $inp[0].type = 1
    $inp[0].ki.wVk = $vk
    $inp[0].ki.dwFlags = $(if ($up) { $KEYEVENTF_KEYUP } else { 0 })
    [U]::SendInput(1, $inp, [System.Runtime.InteropServices.Marshal]::SizeOf($inp[0])) | Out-Null
}

function Send-Char([char]$c) {
    $scan = [U]::VkKeyScan($c)
    $vk = [uint16]($scan -band 0xFF)
    $shift = (($scan -shr 8) -band 0xFF) -ne 0
    # VkKeyScan shift state bit 1 (0x02) means SHIFT in the high byte flags
    $needShift = (($scan -shr 8) -band 0x02) -ne 0
    if ($needShift) { Send-Key $VK_SHIFT }
    Send-Key $vk; Start-Sleep -Milliseconds 30; Send-Key $vk $true
    if ($needShift) { Send-Key $VK_SHIFT $true }
    Start-Sleep -Milliseconds 45
}

function Type-Text([string]$text) {
    foreach ($c in $text.ToCharArray()) {
        if ($c -eq ' ') { Send-Key $VK_SPACE; Send-Key $VK_SPACE $true; Start-Sleep -Milliseconds 45 }
        else { Send-Char $c }
    }
}

function Click-Screen([int]$x, [int]$y) {
    $scr = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $nx = [int]($x * 65535 / $scr.Width); $ny = [int]($y * 65535 / $scr.Height)
    $inp = New-Object U+INPUT[] 3
    $inp[0].type = 0; $inp[0].mi.dx = $nx; $inp[0].mi.dy = $ny; $inp[0].mi.flags = $MOUSEEVENTF_MOVE -bor $MOUSEEVENTF_ABSOLUTE
    $inp[1].type = 0; $inp[1].mi.flags = $MOUSEEVENTF_LEFTDOWN
    $inp[2].type = 0; $inp[2].mi.flags = $MOUSEEVENTF_LEFTUP
    [U]::SendInput(3, $inp, [System.Runtime.InteropServices.Marshal]::SizeOf($inp[0])) | Out-Null
}

function Click-Rel([int]$dx, [int]$dy) {
    # PostMessage click in window-client coordinates (works without focus).
    $proc = Get-GameWindow; $r = Get-GameRect $proc
    $pt = New-Object U+POINT; $pt.x = 0; $pt.y = 0
    [U]::ClientToScreen($proc.MainWindowHandle, [ref]$pt) | Out-Null
    $cx = ($r.Left + $dx) - $pt.x; $cy = ($r.Top + $dy) - $pt.y
    $lp = [IntPtr](($cy -shl 16) -bor ($cx -band 0xFFFF))
    [U]::PostMessage($proc.MainWindowHandle, 0x0200, [IntPtr]::Zero, $lp) | Out-Null
    Start-Sleep -Milliseconds 120
    [U]::PostMessage($proc.MainWindowHandle, 0x0201, [IntPtr]1, $lp) | Out-Null
    Start-Sleep -Milliseconds 120
    [U]::PostMessage($proc.MainWindowHandle, 0x0202, [IntPtr]0, $lp) | Out-Null
}

function Post-Key([uint16]$vk, [bool]$up=$false) {
    $proc = Get-GameWindow
    $msg = $(if ($up) { 0x0101 } else { 0x0100 })
    [U]::PostMessage($proc.MainWindowHandle, $msg, [IntPtr]$vk, [IntPtr]::Zero) | Out-Null
}

function Post-Char([char]$c) {
    $scan = [U]::VkKeyScan($c)
    $vk = [uint16]($scan -band 0xFF)
    $needShift = (($scan -shr 8) -band 0x02) -ne 0
    if ($needShift) { Post-Key $VK_SHIFT }
    Post-Key $vk; Start-Sleep -Milliseconds 35; Post-Key $vk $true
    if ($needShift) { Post-Key $VK_SHIFT $true }
    Start-Sleep -Milliseconds 50
}

function Post-CharWM([char]$c) {
    $proc = Get-GameWindow
    [U]::PostMessage($proc.MainWindowHandle, 0x0102, [IntPtr][int]$c, [IntPtr]1) | Out-Null
    Start-Sleep -Milliseconds 60
}

function Type-TextPM([string]$text) {
    # WM_CHAR only: Panda translates synthetic KEYDOWNs into chars as well,
    # which double-types. WM_CHAR delivers exactly one char per message.
    foreach ($c in $text.ToCharArray()) { Post-CharWM $c }
}

function Take-Screenshot([string]$path) {
    $proc = Get-GameWindow; $r = Get-GameRect $proc
    $w = $r.Right - $r.Left; $h = $r.Bottom - $r.Top
    $bmp = New-Object System.Drawing.Bitmap $w, $h
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen($r.Left, $r.Top, 0, 0, $bmp.Size)
    $bmp.Save($path)
    $g.Dispose(); $bmp.Dispose()
}

function Wait-BenchEvent([string]$file, [string]$event, [string]$islandContains, [int]$timeoutSec) {
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    $seen = 0
    if (Test-Path $file) { $seen = (Get-Content $file).Count }
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 500
        if (Test-Path $file) {
            $lines = Get-Content $file
            for ($i = $seen; $i -lt $lines.Count; $i++) {
                if ($lines[$i] -match "`"event`": `"$event`"") {
                    if ($islandContains -eq "" -or $lines[$i] -match [regex]::Escape($islandContains)) {
                        return $lines[$i]
                    }
                }
            }
            $seen = $lines.Count
        }
    }
    throw "Timeout waiting for bench event $event ($islandContains) in $file"
}

$proc = Get-GameWindow
Assert-Topmost $proc

switch ($Action) {
    "Play" {
        # PLAY button centre measured from a live screenshot (816x639 window)
        Click-Rel 326 582
        Write-Host "clicked PLAY"
    }
    "Teleport" {
        # Open chat on the 'enter' key event, type chars, submit with enter.
        Post-Key $VK_RETURN; Post-Key $VK_RETURN $true
        Start-Sleep -Milliseconds 700
        Type-TextPM "~tp $Island"
        Post-Key $VK_RETURN; Post-Key $VK_RETURN $true
        Write-Host "sent ~tp $Island"
        $line = Wait-BenchEvent $BenchFile "loadZoneLevel0Complete" $Island $TimeoutSec
        Write-Host "ARRIVED: $line"
        Start-Sleep -Seconds 2
    }
    "Chat" {
        Post-Key $VK_RETURN; Post-Key $VK_RETURN $true
        Start-Sleep -Milliseconds 700
        Type-TextPM $Island
        Post-Key $VK_RETURN; Post-Key $VK_RETURN $true
        Write-Host "sent chat: $Island"
    }
    "Screenshot" {
        if ($ShotPath -eq "") { throw "ShotPath required" }
        Take-Screenshot $ShotPath
        Write-Host "saved $ShotPath"
    }
    "ClickRel" {
        Click-Rel ([int]$Island.Split(',')[0]) ([int]$Island.Split(',')[1])
        Write-Host "clicked rel $Island"
    }
}
