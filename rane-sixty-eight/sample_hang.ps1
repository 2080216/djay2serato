# Samples where a hung process's busiest thread is executing, by module.
# Usage: pwsh -File sample_hang.ps1 djayApp 40 [threadId]
param([string]$Name = 'djayApp', [int]$Samples = 40, [int]$ThreadId = 0)
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;

public static class HangSampler {
    [DllImport("kernel32.dll")] static extern IntPtr OpenThread(uint access, bool inherit, uint id);
    [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(uint access, bool inherit, int id);
    [DllImport("kernel32.dll")] static extern uint SuspendThread(IntPtr h);
    [DllImport("kernel32.dll")] static extern uint ResumeThread(IntPtr h);
    [DllImport("kernel32.dll")] static extern bool GetThreadContext(IntPtr h, IntPtr ctx);
    [DllImport("kernel32.dll")] static extern bool ReadProcessMemory(IntPtr p, IntPtr addr, byte[] buf, IntPtr size, out IntPtr read);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);

    public class Mod { public string Name; public long Base; public long End; }

    static string Where(long a, List<Mod> mods) {
        foreach (var m in mods) if (a >= m.Base && a < m.End) return m.Name + "+0x" + (a - m.Base).ToString("X");
        return null;
    }

    // Returns one line per sample: RIP location, then return addresses found on the stack.
    public static List<string> Sample(int pid, uint tid, List<Mod> mods, int samples) {
        var result = new List<string>();
        IntPtr th = OpenThread(0x0002 | 0x0008 | 0x0040, false, tid); // SUSPEND_RESUME | GET_CONTEXT | QUERY_INFORMATION
        IntPtr ph = OpenProcess(0x0010 | 0x0400, false, pid);         // VM_READ | QUERY_INFORMATION
        if (th == IntPtr.Zero || ph == IntPtr.Zero) { result.Add("open failed: " + Marshal.GetLastWin32Error()); return result; }
        IntPtr raw = Marshal.AllocHGlobal(1232 + 16);
        IntPtr ctx = new IntPtr((raw.ToInt64() + 15) & ~15L);
        var stack = new byte[8 * 400];
        for (int i = 0; i < samples; i++) {
            for (int b = 0; b < 1232; b++) Marshal.WriteByte(ctx, b, 0);
            Marshal.WriteInt32(ctx, 0x30, 0x10000B); // ContextFlags = CONTEXT_AMD64 | CONTROL | INTEGER
            SuspendThread(th);
            bool ok = GetThreadContext(th, ctx);
            long rip = Marshal.ReadInt64(ctx, 0xF8);
            long rsp = Marshal.ReadInt64(ctx, 0x98);
            IntPtr got;
            bool sr = ReadProcessMemory(ph, new IntPtr(rsp), stack, new IntPtr(stack.Length), out got);
            ResumeThread(th);
            if (!ok) { result.Add("GetThreadContext failed: " + Marshal.GetLastWin32Error()); break; }
            var frames = new List<string>();
            frames.Add(Where(rip, mods) ?? rip.ToString("X"));
            if (sr) for (int o = 0; o < got.ToInt64() && frames.Count < 14; o += 8) {
                string w = Where(BitConverter.ToInt64(stack, o), mods);
                if (w != null && !frames.Contains(w)) frames.Add(w);
            }
            result.Add(string.Join("  <  ", frames));
            System.Threading.Thread.Sleep(50);
        }
        Marshal.FreeHGlobal(raw); CloseHandle(th); CloseHandle(ph);
        return result;
    }
}
'@
$p = Get-Process $Name -ErrorAction Stop | Select-Object -First 1
$mods = [System.Collections.Generic.List[HangSampler+Mod]]::new()
foreach ($m in $p.Modules) {
    $o = [HangSampler+Mod]::new(); $o.Name = $m.ModuleName; $o.Base = [int64]$m.BaseAddress; $o.End = $o.Base + $m.ModuleMemorySize; $mods.Add($o)
}
$t = if ($ThreadId) { $p.Threads | Where-Object Id -eq $ThreadId } else { $p.Threads | Sort-Object TotalProcessorTime -Descending | Select-Object -First 1 }
"pid $($p.Id) busiest thread $($t.Id) cpu $([int]$t.TotalProcessorTime.TotalSeconds)s responding=$($p.Responding)"
[HangSampler]::Sample($p.Id, [uint32]$t.Id, $mods, $Samples) | Group-Object | Sort-Object Count -Descending | Select-Object -First 8 | ForEach-Object { "{0,3}x  {1}" -f $_.Count, $_.Name }
