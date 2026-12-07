# Loads an installed ASIO driver outside any DJ app and reports whether it starts.
# Usage: pwsh -File asio_probe.ps1 "Rane SIXTY-EIGHT"
param([string]$DriverName = 'Rane SIXTY-EIGHT', [switch]$HighResTimer, [int]$StreamSeconds = 5, [switch]$TimeInfo)

$clsid = (Get-ItemProperty "HKLM:\SOFTWARE\ASIO\$DriverName" -ErrorAction Stop).CLSID
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

public static class AsioProbe {
    [DllImport("ole32.dll")] static extern int CoInitialize(IntPtr r);
    [DllImport("ole32.dll")] static extern int CoCreateInstance(ref Guid clsid, IntPtr outer, uint ctx, ref Guid iid, out IntPtr obj);
    [DllImport("user32.dll")] static extern IntPtr GetDesktopWindow();
    [UnmanagedFunctionPointer(CallingConvention.ThisCall)] delegate int InitFn(IntPtr self, IntPtr hwnd);
    [UnmanagedFunctionPointer(CallingConvention.ThisCall)] delegate void NameFn(IntPtr self, StringBuilder name);
    [UnmanagedFunctionPointer(CallingConvention.ThisCall)] delegate int VerFn(IntPtr self);
    [UnmanagedFunctionPointer(CallingConvention.ThisCall)] delegate int ChanFn(IntPtr self, out int ins, out int outs);
    [UnmanagedFunctionPointer(CallingConvention.ThisCall)] delegate int RateFn(IntPtr self, out double rate);
    [UnmanagedFunctionPointer(CallingConvention.ThisCall)] delegate uint RelFn(IntPtr self);
    [UnmanagedFunctionPointer(CallingConvention.ThisCall)] delegate int InfoFn(IntPtr self, IntPtr info);
    [UnmanagedFunctionPointer(CallingConvention.ThisCall)] delegate int BufFn(IntPtr self, out int min, out int max, out int pref, out int gran);
    [UnmanagedFunctionPointer(CallingConvention.ThisCall)] delegate int CanRateFn(IntPtr self, double rate);
    [UnmanagedFunctionPointer(CallingConvention.ThisCall)] delegate int CreateFn(IntPtr self, IntPtr infos, int n, int size, IntPtr callbacks);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate void BufSwitchFn(int index, int direct);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate void RateChangedFn(double rate);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate IntPtr AsioMsgFn(int selector, int value, IntPtr msg, IntPtr opt);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate IntPtr BufSwitchTIFn(IntPtr p, int index, int direct);
    static int passes; public static int streamMs = 5000;
    static int calls, lateCalls; static long lastTicks; static double maxGapMs, bufferMs;
    static void Tick() {
        long now = System.Diagnostics.Stopwatch.GetTimestamp();
        if (lastTicks != 0) {
            double gap = (now - lastTicks) * 1000.0 / System.Diagnostics.Stopwatch.Frequency;
            if (gap > maxGapMs) maxGapMs = gap;
            if (gap > 2 * bufferMs) lateCalls++;
        }
        lastTicks = now; calls++;
    }
    static double rateNow(IntPtr obj) { double r; Fn<RateFn>(obj, 13)(obj, out r); return r > 0 ? r : 48000; }
    static BufSwitchFn bufSwitch = (i, d) => Tick();
    static RateChangedFn rateChanged = r => { };
    // kAsioSelectorSupported=1, kAsioEngineVersion=2, kAsioSupportsTimeInfo=7. With timeInfo on, answer like a modern host (djay).
    public static bool timeInfo; static int tiCalls;
    static AsioMsgFn asioMsg = (s, v, m, o) => {
        if (s == 1) return new IntPtr((v == 2 || (timeInfo && v == 7)) ? 1 : 0);
        if (s == 2) return new IntPtr(2);
        if (s == 7) return new IntPtr(timeInfo ? 1 : 0);
        return IntPtr.Zero;
    };
    static BufSwitchTIFn bufSwitchTI = (p, i, d) => { tiCalls++; Tick(); return p; };

    static T Fn<T>(IntPtr obj, int slot) {
        IntPtr vt = Marshal.ReadIntPtr(obj);
        return Marshal.GetDelegateForFunctionPointer<T>(Marshal.ReadIntPtr(vt, slot * IntPtr.Size));
    }

    public static string Run(string clsidText) {
        string result = null;
        var t = new Thread(() => {
            try {
                CoInitialize(IntPtr.Zero);
                Guid id = new Guid(clsidText);
                IntPtr obj;
                int hr = CoCreateInstance(ref id, IntPtr.Zero, 1, ref id, out obj);
                if (hr != 0) { result = "CoCreateInstance failed 0x" + hr.ToString("X8"); return; }
                // IASIO vtable: 0-2 IUnknown, 3 init, 4 getDriverName, 5 getDriverVersion,
                // 6 getErrorMessage, 7 start, 8 stop, 9 getChannels, 10 getLatencies,
                // 11 getBufferSize, 12 canSampleRate, 13 getSampleRate
                int ok = Fn<InitFn>(obj, 3)(obj, GetDesktopWindow());
                var sb = new StringBuilder(256);
                Fn<NameFn>(obj, 4)(obj, sb);
                int ver = Fn<VerFn>(obj, 5)(obj);
                if (ok == 0) {
                    var err = new StringBuilder(256);
                    Fn<NameFn>(obj, 6)(obj, err);
                    result = "init FAILED (" + sb + " v" + ver + "): " + err;
                } else {
                    int ins, outs; double rate;
                    int ce = Fn<ChanFn>(obj, 9)(obj, out ins, out outs);
                    Fn<RateFn>(obj, 13)(obj, out rate);
                    result = "init OK: " + sb + " v" + ver + ", inputs=" + ins + ", outputs=" + outs +
                             " (getChannels=" + ce + "), sample rate=" + rate;
                    int mn, mx, pref, gran;
                    int be = Fn<BufFn>(obj, 11)(obj, out mn, out mx, out pref, out gran);
                    result += "\n  buffer sizes (getBufferSize=" + be + "): min=" + mn + " max=" + mx + " preferred=" + pref + " granularity=" + gran;
                    foreach (double r in new double[] { 44100, 48000, 88200, 96000 })
                        result += "\n  canSampleRate " + r + ": " + (Fn<CanRateFn>(obj, 12)(obj, r) == 0 ? "yes" : "no");
                    // Try createBuffers (slot 19) / disposeBuffers (slot 20) with 2 outputs at several sizes.
                    var cb = Marshal.AllocHGlobal(4 * IntPtr.Size);
                    Marshal.WriteIntPtr(cb, 0, Marshal.GetFunctionPointerForDelegate(bufSwitch));
                    Marshal.WriteIntPtr(cb, IntPtr.Size, Marshal.GetFunctionPointerForDelegate(rateChanged));
                    Marshal.WriteIntPtr(cb, 2 * IntPtr.Size, Marshal.GetFunctionPointerForDelegate(asioMsg));
                    Marshal.WriteIntPtr(cb, 3 * IntPtr.Size, Marshal.GetFunctionPointerForDelegate(bufSwitchTI));
                    int nAll = ins + outs;
                    foreach (int size in new int[] { pref, pref, 128 }) {
                        // First pass: 2 outputs. Second pass (same size): every input and output, as djay opens them.
                        bool all = size == pref && passes++ == 1;
                        int n = all ? nAll : 2;
                        var bi = Marshal.AllocHGlobal(n * 24);
                        for (int c = 0; c < n; c++) {
                            bool isIn = all && c < ins;
                            Marshal.WriteInt32(bi, c * 24, isIn ? 1 : 0); Marshal.WriteInt32(bi, c * 24 + 4, all ? (isIn ? c : c - ins) : c);
                            Marshal.WriteIntPtr(bi, c * 24 + 8, IntPtr.Zero); Marshal.WriteIntPtr(bi, c * 24 + 16, IntPtr.Zero);
                        }
                        int cr = Fn<CreateFn>(obj, 19)(obj, bi, n, size, cb);
                        result += "\n  createBuffers(" + (all ? "all " + ins + " in + " + outs + " out" : "2 outputs") + ", " + size + "): " + (cr == 0 ? "OK" : "FAILED " + cr);
                        if (cr == 0 && size == pref) {
                            // Stream silence for 5 s (start = slot 7, stop = slot 8) and time the driver's callbacks.
                            calls = 0; tiCalls = 0; maxGapMs = 0; lateCalls = 0; lastTicks = 0; bufferMs = size * 1000.0 / rateNow(obj);
                            var sw = System.Diagnostics.Stopwatch.StartNew();
                            int st = Fn<VerFn>(obj, 7)(obj);
                            Thread.Sleep(streamMs);
                            Fn<VerFn>(obj, 8)(obj);
                            double secs = sw.Elapsed.TotalSeconds;
                            double expected = secs * 1000.0 / bufferMs;
                            result += "\n  stream test (start=" + st + "): " + calls + " callbacks in " + secs.ToString("0.0") +
                                      " s, expected about " + expected.ToString("0") + "; buffer " + bufferMs.ToString("0.0") +
                                      " ms (time-info callbacks " + tiCalls + "); longest gap " + maxGapMs.ToString("0.0") + " ms; gaps over 2x buffer: " + lateCalls;
                        }
                        if (cr == 0) Fn<VerFn>(obj, 20)(obj);
                        Marshal.FreeHGlobal(bi);
                    }
                    Marshal.FreeHGlobal(cb);
                    // ASIOChannelInfo: long channel, long isInput, long isActive, long group, long type, char name[32]
                    IntPtr ci = Marshal.AllocHGlobal(52);
                    for (int dir = 1; dir >= 0; dir--) {
                        int n = dir == 1 ? ins : outs;
                        for (int c = 0; c < n; c++) {
                            Marshal.WriteInt32(ci, 0, c); Marshal.WriteInt32(ci, 4, dir);
                            int e = Fn<InfoFn>(obj, 18)(obj, ci);
                            result += "\n  " + (dir == 1 ? "in " : "out") + " " + (c + 1).ToString().PadLeft(2) + ": " +
                                      (e == 0 ? Marshal.PtrToStringAnsi(ci + 20) : "error " + e);
                        }
                    }
                    Marshal.FreeHGlobal(ci);
                }
                Fn<RelFn>(obj, 2)(obj);
            } catch (Exception e) { result = "exception: " + e.Message; }
        });
        t.SetApartmentState(ApartmentState.STA);
        t.Start();
        if (!t.Join(streamMs * 3 + 20000)) return "timed out (driver hung)";
        return result;
    }
}
'@
if ($HighResTimer) {
    Add-Type -Namespace W -Name T -MemberDefinition '[DllImport("winmm.dll")] public static extern uint timeBeginPeriod(uint p);'
    "timeBeginPeriod(1) = $([W.T]::timeBeginPeriod(1))"
}
[AsioProbe]::streamMs = $StreamSeconds * 1000; [AsioProbe]::timeInfo = [bool]$TimeInfo; [AsioProbe]::Run($clsid)



