# Resets two djay preferences that can stop it from starting properly:
#  - ASIO Safety Mode (djay turns off all ASIO devices after a driver crashes)
#  - the saved main-window geometry (a bad size makes djay's UI layout loop forever at launch)
# Run with djay closed. A timestamped backup of the preferences file is kept next to it.
$ErrorActionPreference = 'Stop'
$log = Join-Path $PSScriptRoot 'reset_djay_prefs.log'
$f = Join-Path $env:LOCALAPPDATA 'Packages\59BEBC1A.djay_e3tqh12mt5rj6\LocalCache\Local\Algoriddim\djay\Preferences\com.algoriddim.djay-windows.plist'
try {
    if (Get-Process djayApp -ErrorAction SilentlyContinue) { throw 'djay is running; close it first.' }
    $backup = "$f.bak-$(Get-Date -Format yyyyMMdd-HHmmss)"
    Copy-Item $f $backup
    $t = [IO.File]::ReadAllText($f)
    $n = $t
    $n = [regex]::Replace($n, '\s*<key>DJASIOAudioSafetyMode</key>\s*<integer>\d+</integer>', '')
    $n = [regex]::Replace($n, '\s*<key>DJASIOAudioSafetyModeCrashedDriverName</key>\s*<string>[^<]*</string>', '')
    # Saved main-window size/position: a bad value makes djay's UI layout loop forever at startup.
    $n = [regex]::Replace($n, '(?s)\s*<key>DJMainWindowGeometry</key>\s*<dict>.*?</dict>', '')
    $null = [xml]$n   # make sure the result is still valid XML before writing it
    [IO.File]::WriteAllText($f, $n, (New-Object Text.UTF8Encoding $false))
    "OK removed $($t.Length - $n.Length) chars; backup: $backup" | Set-Content $log
} catch {
    "ERROR $_" | Set-Content $log
}

